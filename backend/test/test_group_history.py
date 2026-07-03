"""测试组历史 API 服务层测试。"""

from app.services.test_group_service import (
    _has_execution_history_data,
    _is_round_completed_for_history,
)


def test_has_execution_history_data_with_done_step():
    assert _has_execution_history_data(
        [{"step": 1, "status": "done"}],
        [],
    )


def test_has_execution_history_data_pending_only():
    assert not _has_execution_history_data(
        [{"step": 1, "status": "pending"}],
        [],
    )


def test_has_execution_history_data_setup_events():
    assert _has_execution_history_data([], [{"method": "ready_game"}])


def test_is_round_completed_for_running_group():
    assert _is_round_completed_for_history("running", 0, 0, 1, 1, True)
    assert _is_round_completed_for_history("running", 1, 0, 1, 1, True)
    assert not _is_round_completed_for_history("running", 1, 1, 1, 1, True)
    assert not _is_round_completed_for_history("running", 2, 0, 1, 1, True)


def test_is_round_completed_for_completed_group():
    assert _is_round_completed_for_history("completed", 2, 3, 0, 0, False)
