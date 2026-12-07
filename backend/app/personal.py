"""Persistent settings for the app's single local account."""
from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, ValidationError

from . import crypto
from .db import get_db
from .sandbox.base import K8sSandbox, LIVE_SANDBOXES

router = APIRouter(prefix="/api/v1/settings")
REFERRAL_CREDITS = 2500
computer_use_lock = asyncio.Lock()


def read_setting(key: str, default=None):
    rows = get_db().x("SELECT value FROM personal_settings WHERE key=?", (key,))
    return rows[0]["value"] if rows else default


def write_setting(key: str, value) -> None:
    get_db().x("INSERT INTO personal_settings(key,value) VALUES(?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def computer_use_enabled() -> bool:
    return bool(read_setting("computer_use", 1))


def agent_preferences() -> str:
    nickname = read_setting("nickname", "")
    instructions = get_db().x("SELECT name,instructions FROM personal_skills WHERE enabled=1 ORDER BY created DESC")
    parts = [f"Preferred name: {nickname}"] if nickname else []
    parts.extend(f"Skill: {row['name']}\n{row['instructions']}" for row in instructions)
    return "\n\n".join(parts)[:12000]


class Preferences(BaseModel):
    name: str | None = Field(None, max_length=80)
    nickname: str | None = Field(None, max_length=80)
    theme: Literal["system", "light", "dark"] | None = None
    language: Literal["system", "en", "ko"] | None = None
    computer_use: bool | None = None


@router.get("")
def preferences():
    return {
        "name": read_setting("name", ""),
        "nickname": read_setting("nickname", ""),
        "theme": read_setting("theme", "system"),
        "language": read_setting("language", "system"),
        "computer_use": computer_use_enabled(),
    }


@router.patch("")
async def update_preferences(body: Preferences):
    async with computer_use_lock:
        for key, value in body.model_dump(exclude_none=True).items():
            write_setting(key, value.strip() if isinstance(value, str) else int(value))
        if body.computer_use is False:
            results = await asyncio.gather(
                *(sbx.revoke_vnc() for sbx in LIVE_SANDBOXES.values() if isinstance(sbx, K8sSandbox)),
                return_exceptions=True,
            )
            if any(isinstance(result, Exception) for result in results):
                raise HTTPException(503, "Could not revoke all Computer Use connections; retry disabling it")
    return preferences()


class Recovery(BaseModel):
    email: SecretStr = Field(max_length=254)
    backup_codes: list[SecretStr] = Field(min_length=1, max_length=20)


@router.get("/recovery")
def recovery_status():
    return {"configured": read_setting("recovery") is not None}


@router.put("/recovery")
async def save_recovery(request: Request):
    try:
        body = Recovery.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(400, "Invalid recovery details") from None
    email = body.email.get_secret_value().strip()
    codes = [code.get_secret_value().strip() for code in body.backup_codes]
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or any(not 1 <= len(code) <= 128 for code in codes):
        raise HTTPException(400, "Invalid recovery details")
    write_setting("recovery", crypto.enc(json.dumps({"email": email, "backup_codes": codes})))
    return recovery_status()


class SkillUpload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    instructions: str = Field(min_length=1, max_length=12000)


class Enabled(BaseModel):
    enabled: bool


@router.get("/skills")
def list_skills():
    return [dict(row) for row in get_db().x("SELECT id,name,enabled FROM personal_skills ORDER BY created DESC")]


@router.post("/skills", status_code=201)
def upload_skill(body: SkillUpload):
    name, instructions = body.name.strip(), body.instructions.strip()
    if not name.lower().endswith(".md") or not instructions:
        raise HTTPException(400, "A non-empty Markdown skill is required")
    sid = uuid.uuid4().hex
    get_db().x("INSERT INTO personal_skills VALUES(?,?,?,?,?)", (sid, name, instructions, 0, time.time()))
    return {"id": sid, "name": name, "enabled": False}


@router.patch("/skills/{sid}")
def toggle_skill(sid: str, body: Enabled):
    rows = get_db().x("UPDATE personal_skills SET enabled=? WHERE id=? RETURNING id,name,enabled",
                      (int(body.enabled), sid))
    if not rows:
        raise HTTPException(404, "No such skill")
    return dict(rows[0])


@router.get("/referrals")
def referrals():
    db = get_db()
    invites = db.x("SELECT token,created FROM referral_invites ORDER BY created DESC")
    ledger = db.x("SELECT credits,created FROM referral_ledger ORDER BY created DESC")
    return {"invites": [dict(row) for row in invites], "ledger": [dict(row) for row in ledger],
            "balance": sum(row["credits"] for row in ledger)}


@router.post("/referrals", status_code=201)
def create_invite():
    token = secrets.token_urlsafe(24)
    get_db().x("INSERT INTO referral_invites VALUES(?,?)", (token, time.time()))
    return {"token": token}


@router.post("/referrals/{token}/redeem")
def redeem_invite(token: str):
    db = get_db()
    if not db.x("SELECT 1 FROM referral_invites WHERE token=?", (token,)):
        raise HTTPException(404, "No such invite")
    rows = db.x("INSERT INTO referral_ledger SELECT token,?,? FROM referral_invites WHERE token=? "
                "ON CONFLICT(token) DO NOTHING RETURNING credits", (REFERRAL_CREDITS, time.time(), token))
    return {"credited": bool(rows)}
