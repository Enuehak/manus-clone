from ..db import get_db
from . import store
from .common import method, required, string

DEFAULT_AGENT = "agent-default"
DEFAULT_TASK = "agent-default-main_task"


def default():
    agent = store.settings_value("default_agent", lambda: {
        "id": DEFAULT_AGENT, "task_id": store.new_id("task"), "nickname": "Manus", "about": ""
    })
    if not get_db().get_session(agent["task_id"]):
        get_db().create_session(agent["nickname"], sid=agent["task_id"])
        get_db().update_session(agent["task_id"], status="completed")
    return agent


def get(identifier):
    return required(default() if identifier == DEFAULT_AGENT else None, "Agent")


@method("agent.list", "GET")
async def list_agents(_request, _data, _key):
    return {"data": [default()]}


@method("agent.detail", "GET")
async def detail(_request, data, _key):
    return {"agent": get(string(data, "agent_id", mandatory=True))}


@method("agent.update", "POST", 40)
async def update(_request, data, _key):
    agent = get(string(data, "agent_id", mandatory=True))
    for key in ("nickname", "about"):
        if key in data:
            agent[key] = string(data, key, empty=key == "about")
    return {"agent": store.put("settings", "default_agent", agent)}
