import asyncio

from qa.patterns.checks import (
    compaction_preserves_goal_and_latest_evidence,
    limits_stop_usage,
    search_changes_source,
)
from qa.patterns.measure import measure


def test_offline_agent_patterns():
    assert asyncio.run(measure()) == {
        "search_completed": 1,
        "identical_search_executions": 1,
        "replan_completed": 1,
        "replan_events": 1,
        "memory_in_planner": 1,
        "memory_events": 1,
        "captcha_paused_and_premature_resume_blocked": 1,
        "captcha_completed_after_resume": 1,
        "code_paused_and_premature_resume_blocked": 1,
        "code_completed_after_resume": 1,
    }


def test_empty_search_changes_source():
    asyncio.run(search_changes_source())


def test_context_compaction():
    compaction_preserves_goal_and_latest_evidence()


def test_time_and_estimated_token_limits():
    asyncio.run(limits_stop_usage())
