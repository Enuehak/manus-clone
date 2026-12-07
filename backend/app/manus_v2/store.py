import json
import time
from uuid import uuid4

from ..db import get_db


def db():
    conn = get_db()
    conn.x("""CREATE TABLE IF NOT EXISTS manus_resources (
        kind TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(kind,id))""")
    return conn


def new_id(prefix):
    return f"{prefix}_{uuid4().hex}"


def now():
    return int(time.time())


def get(kind, key):
    rows = db().x("SELECT data FROM manus_resources WHERE kind=? AND id=?", (kind, key))
    return json.loads(rows[0]["data"]) if rows else None


def entries(kind):
    return [json.loads(r["data"]) for r in db().x(
        "SELECT data FROM manus_resources WHERE kind=?", (kind,))]


def put(kind, key, data):
    db().x("INSERT OR REPLACE INTO manus_resources VALUES(?,?,?)", (kind, key, json.dumps(data)))
    return data


def insert(kind, key, data):
    return bool(db().x("INSERT OR IGNORE INTO manus_resources VALUES(?,?,?) RETURNING id",
                       (kind, key, json.dumps(data))))


def take(kind, key):
    rows = db().x("DELETE FROM manus_resources WHERE kind=? AND id=? RETURNING data", (kind, key))
    return json.loads(rows[0]["data"]) if rows else None


def settings_value(key, create):
    value = get("settings", key)
    if value is None:
        insert("settings", key, create())
        value = get("settings", key)
    return value
