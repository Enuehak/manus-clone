import json

from jsonschema import Draft202012Validator

from ..db import get_db
from ..events import streams
from . import store
from .common import invalid, required


async def register_pending_action(task_id, event_id, event_type, schema):
    """Record a confirmation wait for an API task; general chat questions do not use this hook."""
    if not store.get("task", task_id):
        return None
    Draft202012Validator.check_schema(schema)
    detail = {"waiting_for_event_id": event_id, "waiting_for_event_type": event_type,
              "confirm_input_schema": schema}
    store.put("pending", task_id, detail)
    get_db().update_session(task_id, status="waiting")
    return await streams.get(task_id).emit("status_update", {"agent_status": "waiting", "status_detail": detail})


def consume(task_id, event_id, decision):
    action = store.get("pending", task_id)
    if not action or action["waiting_for_event_id"] != event_id:
        required(None, "Pending action")
    if not Draft202012Validator(action["confirm_input_schema"]).is_valid(decision):
        invalid("input does not match the confirmation schema")
    store.take("pending", task_id)
    return json.dumps(decision, ensure_ascii=False)
