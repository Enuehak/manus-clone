import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import crypto, db, scheduler
from app.main import app
from app.models import keychat
from app.personal import agent_preferences
from app.sandbox.base import LIVE_SANDBOXES


BASE = "/api/v1/settings"


@pytest.fixture
def personal(tmp_path, monkeypatch):
    database = db.DB(str(tmp_path / "settings.sqlite"))
    monkeypatch.setattr(db, "_db", database)
    return TestClient(app), database


def test_preferences_roundtrip(personal):
    c, _ = personal
    assert c.get(BASE).json()["language"] == "system"
    assert c.patch(BASE, json={"theme": "dark", "language": "ko", "name": "Local", "nickname": "Tester"}).status_code == 200
    assert c.get(BASE).json() == {"theme": "dark", "language": "ko", "name": "Local", "nickname": "Tester", "computer_use": True}
    assert agent_preferences() == "Preferred name: Tester"
    assert c.patch(BASE, json={"theme": "invalid"}).status_code == 422


def test_model_connection_still_available_without_billing(personal):
    c, _ = personal
    assert c.get("/api/models").json()[0]["id"] == "builtin"
    assert c.get(BASE + "/billing").status_code == 404


def test_recovery_is_write_only_and_encrypted(personal):
    c, database = personal
    url = BASE + "/recovery"
    fixture = {"email": "fixture@example.invalid", "backup_codes": ["placeholder-code"]}
    assert c.get(url).json() == {"configured": False}
    assert c.put(url, json=fixture).json() == {"configured": True}
    assert c.get(url).json() == {"configured": True}
    stored = database.x("SELECT value FROM personal_settings WHERE key='recovery'")[0]["value"]
    assert all(value.encode() not in stored for value in [fixture["email"], *fixture["backup_codes"]])
    assert json.loads(crypto.dec(stored)) == fixture
    invalid = c.put(url, json={**fixture, "backup_codes": fixture["backup_codes"] * 21})
    assert invalid.status_code == 400
    assert fixture["backup_codes"][0] not in invalid.text


def test_referral_credit_is_persistent_and_idempotent(personal):
    c, _ = personal
    url = BASE + "/referrals"
    assert c.get(url).json()["balance"] == 0
    created = c.post(url)
    assert created.status_code == 201
    token = created.json()["token"]
    assert c.post(f"{url}/{token}/redeem").json() == {"credited": True}
    assert c.post(f"{url}/{token}/redeem").json() == {"credited": False}
    assert c.post(url + "/not-an-invite/redeem").status_code == 404
    result = c.get(url).json()
    assert result["invites"][0]["token"] == token
    assert result["balance"] == 2500 and len(result["ledger"]) == 1


def test_skills_are_only_applied_when_enabled(personal):
    c, _ = personal
    url = BASE + "/skills"
    assert c.get(url).json() == []
    assert c.post(url, json={"name": "notes.txt", "instructions": "text"}).status_code == 400
    uploaded = c.post(url, json={"name": "example.md", "instructions": "Use short paragraphs."})
    assert uploaded.status_code == 201
    sid = uploaded.json()["id"]
    assert c.get(url).json()[0]["enabled"] == 0
    assert agent_preferences() == ""
    assert c.patch(url + "/" + sid, json={"enabled": True}).json()["enabled"] == 1
    assert agent_preferences() == "Skill: example.md\nUse short paragraphs."
    c.patch(url + "/" + sid, json={"enabled": False})
    assert agent_preferences() == ""


def test_automation_add_list_toggle_and_scheduler_flag(personal, monkeypatch):
    c, _ = personal
    url = "/api/v1/schedules"
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    assert c.get(url + "/status").json() == {"enabled": False}
    scheduled = c.post(url, json={"prompt": "Scheduled fixture", "delay_seconds": 120, "interval_seconds": 60})
    sid = scheduled.json()["schedule_id"]
    assert c.get(url).json()[0]["id"] == sid
    assert c.patch(url + "/" + sid, json={"enabled": False}).json()["enabled"] == 0
    assert asyncio.run(scheduler.tick(time.time() + 300)) == []
    assert c.patch(url + "/" + sid, json={"enabled": True}).json()["enabled"] == 1
    assert c.patch(url + "/unknown", json={"enabled": True}).status_code == 404


def test_automation_sanitizes_prompt_before_saving(personal):
    c, database = personal
    fixture = "sk-ant-api03-" + "Z" * 30
    prompt = f"Do not use {fixture}"
    expected = keychat.sanitize(prompt)
    assert expected != prompt
    response = c.post("/api/v1/schedules", json={"prompt": prompt})
    assert response.json()["prompt"] == expected
    assert database.x("SELECT prompt FROM schedules")[0]["prompt"] == expected


def test_automation_preserves_full_git_commit_hash(personal):
    c, database = personal
    commit = "a1b2" * 10
    prompt = f"Build Git commit {commit}"
    response = c.post("/api/v1/schedules", json={"prompt": prompt})
    assert response.json()["prompt"] == prompt
    assert database.x("SELECT prompt FROM schedules")[0]["prompt"] == prompt


def test_pause_wins_before_schedule_dispatch_claim(personal, monkeypatch):
    _, database = personal
    sid = scheduler.add_schedule("Repeat fixture", interval_seconds=60)["schedule_id"]
    execute = database.x

    def pause_after_selection(sql, args=()):
        rows = execute(sql, args)
        if sql.startswith("SELECT ") and "FROM schedules WHERE enabled=1" in sql:
            scheduler.toggle_schedule(sid, False)
        return rows

    monkeypatch.setattr(database, "x", pause_after_selection)
    assert asyncio.run(scheduler.tick()) == []
    row = scheduler.list_schedules()[0]
    assert row["enabled"] == 0 and row["last_session_id"] is None
    assert database.list_sessions() == []


def test_schedule_runs_with_selected_model(personal, monkeypatch):
    from app.agent import loop

    c, database = personal
    record = keychat.store_key("fixture-only", "anthropic", model="fixture-model", db=database)
    captured = []

    class StubRunner:
        def __init__(self, sid, model, options):
            captured.append((sid, model, options))

        async def run(self, prompt):
            assert prompt == "Scheduled fixture"

    monkeypatch.setattr(loop, "Runner", StubRunner)
    monkeypatch.setattr(loop, "runners", {})
    response = c.post("/api/v1/schedules", json={"prompt": "Scheduled fixture", "model_id": record["id"]})
    assert response.status_code == 200
    assert c.get("/api/v1/schedules").json()[0]["model_id"] == record["id"]

    async def dispatch():
        started = await scheduler.tick()
        await asyncio.gather(*(loop.runners[sid].task for sid in started))
        return started[0]

    sid = asyncio.run(dispatch())
    assert database.get_session(sid)["model_id"] == record["id"]
    assert captured == [(sid, "anthropic/fixture-model", {"api_key": "fixture-only", "api_base": None, "key_pool": "anthropic"})]


def test_only_unrun_one_time_schedules_can_resume(personal):
    c, database = personal
    url = "/api/v1/schedules"
    sid = c.post(url, json={"prompt": "One-time fixture"}).json()["schedule_id"]
    assert c.patch(f"{url}/{sid}", json={"enabled": False}).json()["enabled"] == 0
    assert c.patch(f"{url}/{sid}", json={"enabled": True}).json()["enabled"] == 1
    database.x("UPDATE schedules SET enabled=0,last_session_id=? WHERE id=?", ("finished-run", sid))
    assert c.patch(f"{url}/{sid}", json={"enabled": True}).status_code == 409
    assert asyncio.run(scheduler.tick()) == []


def test_unreadable_model_key_does_not_consume_one_time_schedule(personal):
    c, database = personal
    model_id = keychat.store_key("fixture-only", "anthropic", model="fixture-model", db=database)["id"]
    database.x("UPDATE api_keys SET key_enc=? WHERE id=?", (b"invalid-fernet-token", model_id))
    response = c.post("/api/v1/schedules", json={"prompt": "One-time fixture", "model_id": model_id})
    sid = response.json()["schedule_id"]

    assert asyncio.run(scheduler.tick()) == []
    row = scheduler.list_schedules()[0]
    assert row["enabled"] == 1 and row["last_session_id"] is None
    assert database.list_sessions() == []
    assert c.patch(f"/api/v1/schedules/{sid}", json={"enabled": False}).status_code == 200
    assert c.patch(f"/api/v1/schedules/{sid}", json={"enabled": True}).status_code == 200


def test_chat_created_schedule_inherits_settings_selected_model(personal, monkeypatch):
    from app import main
    from app.agent.tools import schedule_task

    _, database = personal
    model_id = keychat.store_key("fixture-only", "anthropic", model="fixture-model", db=database)["id"]
    sid = database.create_session()
    assert database.get_session(sid)["model_id"] is None

    class StubRunner:
        def __init__(self, sid, model, options, thinking_mode=None):
            self.sid = sid
            assert model == "anthropic/fixture-model"

        async def run(self, prompt):
            schedule_task({"prompt": prompt}, self.sid)

    monkeypatch.setattr(main, "Runner", StubRunner)
    monkeypatch.setattr(main, "runners", {})

    async def chat():
        await main._chat_message(sid, "Schedule fixture", model_id, None, None)
        await main.runners[sid].task

    asyncio.run(chat())
    assert scheduler.list_schedules()[0]["model_id"] == model_id


def test_computer_use_setting_gates_live_control(personal, monkeypatch):
    c, _ = personal

    async def info():
        return {"mode": "screenshot"}

    monkeypatch.setitem(LIVE_SANDBOXES, "computer-fixture", SimpleNamespace(vnc_info=info))
    url = "/api/v1/sandbox/computer-fixture"
    assert c.patch(BASE, json={"computer_use": False}).json()["computer_use"] is False
    assert c.get(url + "/vnc").status_code == 403
    assert c.post(url + "/input", json={"action": "screenshot"}).status_code == 403
    assert c.patch(BASE, json={"computer_use": True}).json()["computer_use"] is True
    assert c.get(url + "/vnc").json() == {"mode": "screenshot"}
