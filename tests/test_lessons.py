import asyncio
import json

from fastapi.testclient import TestClient

from app.agent.loop import Runner
from app.db import DB, get_db
from app.llm import MockLLM
from app.main import app
from app.ops import lessons


def test_lesson_retention_and_api(monkeypatch):
    db = DB(":memory:")
    monkeypatch.setattr(lessons, "get_db", lambda: db)
    monkeypatch.setattr("app.personal.get_db", lambda: db)
    monkeypatch.setattr(lessons, "CAP", 2)
    secret = "an unrecognizable user-supplied password"
    for _ in range(2):
        lessons.record("code", secret, secret, "failed")
    with TestClient(app) as client:
        path = "/api/v1/settings/lessons"
        rows = client.get(path).json()["lessons"]
        assert len(rows) == 1 and rows[0]["occurrences"] == 2
        assert secret not in json.dumps(rows)
        assert lessons.planning_note("code")
        assert not lessons.planning_note("browser")
        client.patch(path, json={"enabled": False}).raise_for_status()
        lessons.record("code", "shell_exec", "exit_nonzero", "failed")
        assert not lessons.planning_note("code")
        assert len(client.get(path).json()["lessons"]) == 1
        client.patch(path, json={"enabled": True}).raise_for_status()
        lessons.record("browser", "browser_navigate", "tool_error", "failed")
        lessons.record("code", "shell_exec", "exit_nonzero", "failed")
        rows = client.get(path).json()["lessons"]
        assert len(rows) == 2 and all(r["occurrences"] == 1 for r in rows)
        assert client.delete(f"{path}/{rows[0]['id']}").json() == {"deleted": True}
        db.x("UPDATE lessons SET expires=0")
        assert client.get(path).json()["lessons"] == []


def test_tool_recovery_is_recalled_in_next_plan(monkeypatch):
    db = DB(":memory:")
    monkeypatch.setattr(lessons, "get_db", lambda: db)
    monkeypatch.setattr("app.personal.get_db", lambda: db)
    planner_context = []

    class Model(MockLLM):
        async def complete(self, messages):
            if "PLANNER" in messages[0]["content"]:
                planner_context.append(messages[1]["content"])
            return await super().complete(messages)

    prompt = "Run Python code.\nMOCK_SCRIPT: " + json.dumps([
        ["shell_exec", {"command": "exit 1"}], ["shell_exec", {"command": "echo recovered"}],
    ])
    async def run():
        for _ in range(2):
            runner = Runner(get_db().create_session(), "mock")
            runner.llm = runner.planner = Model()
            await runner.run(prompt)

    asyncio.run(run())
    assert "Lessons from comparable tasks" not in planner_context[0]
    assert "shell_exec (exit_nonzero)" in planner_context[1]
    row, = lessons.list_lessons()["lessons"]
    assert row["strategy"] == "recovered_same_tool" and row["occurrences"] == 2
