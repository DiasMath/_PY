"""Refresh automático do modelo após uma carga completa."""

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, MagicMock, call

import pytest

from core.powerbi import refresh


REFRESH_ID_1 = "11111111-1111-1111-1111-111111111111"
REFRESH_ID_2 = "22222222-2222-2222-2222-222222222222"


def _response(status_code, status=None, request_id=None):
    response = Mock(status_code=status_code)
    response.headers = {"x-ms-request-id": request_id} if request_id else {}
    response.json.return_value = {"status": status}
    return response


@pytest.fixture
def configured(monkeypatch):
    for name in ("PBI_TENANT_ID", "PBI_CLIENT_ID", "PBI_CLIENT_SECRET", "PBI_WORKSPACE_ID", "PBI_DATASET_ID"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("PBI_REFRESH_POLL_SECONDS", "1")
    monkeypatch.setattr(refresh.time, "sleep", lambda seconds: None)


def test_two_refreshes_confirm_and_import_gateway_status(configured, monkeypatch):
    monkeypatch.setattr(refresh, "_ensure_two_refresh_slots", lambda *args, **kwargs: None)
    logger = Mock()
    logger._get_pbi_token.return_value = "token"
    session = Mock()
    session.post.side_effect = [_response(202, request_id=REFRESH_ID_1), _response(202, request_id=REFRESH_ID_2)]
    session.get.side_effect = [_response(202, "Unknown"), _response(200, "Completed"), _response(200, "Completed")]
    context = MagicMock()
    context.__enter__.return_value = session
    monkeypatch.setattr(refresh.requests, "Session", lambda: context)

    refresh.refresh_after_successful_load(logger, 126)

    assert logger.update_gateway_status.call_args_list == [call(126, "PENDING"), call(126, "OK")]
    assert session.post.call_count == 2
    assert REFRESH_ID_1 in session.get.call_args_list[0].args[0]
    assert REFRESH_ID_2 in session.get.call_args_list[2].args[0]


def test_failed_first_refresh_does_not_mark_gateway_ok(configured, monkeypatch):
    monkeypatch.setattr(refresh, "_ensure_two_refresh_slots", lambda *args, **kwargs: None)
    logger = Mock()
    logger._get_pbi_token.return_value = "token"
    session = Mock()
    session.post.return_value = _response(202, request_id=REFRESH_ID_1)
    session.get.return_value = _response(200, "Failed")
    context = MagicMock()
    context.__enter__.return_value = session
    monkeypatch.setattr(refresh.requests, "Session", lambda: context)

    with pytest.raises(refresh.PowerBIRefreshFailed):
        refresh.refresh_after_successful_load(logger, 126)

    assert logger.update_gateway_status.call_args_list == [call(126, "PENDING"), call(126, "FAILED")]
    assert session.post.call_count == 1


def test_failed_second_refresh_preserves_first_confirmation(configured, monkeypatch):
    monkeypatch.setattr(refresh, "_ensure_two_refresh_slots", lambda *args, **kwargs: None)
    logger = Mock()
    logger._get_pbi_token.return_value = "token"
    session = Mock()
    session.post.side_effect = [_response(202, request_id=REFRESH_ID_1), _response(202, request_id=REFRESH_ID_2)]
    session.get.side_effect = [_response(200, "Completed"), _response(200, "Failed")]
    context = MagicMock()
    context.__enter__.return_value = session
    monkeypatch.setattr(refresh.requests, "Session", lambda: context)

    with pytest.raises(refresh.PowerBIModelSyncFailed):
        refresh.refresh_after_successful_load(logger, 126)

    assert logger.update_gateway_status.call_args_list == [call(126, "PENDING"), call(126, "OK")]


def test_missing_configuration_skips_refresh(monkeypatch):
    monkeypatch.delenv("PBI_DATASET_ID", raising=False)
    logger = Mock()
    with pytest.raises(refresh.PowerBIRefreshError, match="PBI_DATASET_ID"):
        refresh.refresh_after_successful_load(logger, 126)
    logger.update_gateway_status.assert_called_once_with(126, "NOT_CONFIGURED")


def test_shared_capacity_requires_two_available_slots():
    session = Mock()
    workspace = _response(200)
    workspace.json.return_value = {"isOnDedicatedCapacity": False}
    history = _response(200)
    history.json.return_value = {"value": [{"startTime": None}] * 5}
    session.get.side_effect = [workspace, history]

    with pytest.raises(refresh.PowerBIRefreshError, match="vagas insuficientes"):
        refresh._ensure_two_refresh_slots(session, {}, "workspace", "refreshes")

    session.post.assert_not_called()


def test_nightly_refuses_active_scheduled_refresh():
    session = Mock()
    schedule = _response(200)
    schedule.json.return_value = {"enabled": True}
    session.get.return_value = schedule

    with pytest.raises(refresh.PowerBIRefreshError, match="agendado") as error:
        refresh._ensure_two_refresh_slots(
            session, {}, "workspace", "https://api.powerbi.com/refreshes",
            reserve_future_slots=0, require_schedule_disabled=True,
        )

    assert error.value.gateway_status == "NOT_CHECKED"
    assert session.get.call_count == 1


def test_nightly_uses_two_remaining_slots_when_schedule_disabled():
    session = Mock()
    schedule = _response(200)
    schedule.json.return_value = {"enabled": False}
    workspace = _response(200)
    workspace.json.return_value = {"isOnDedicatedCapacity": False}
    history = _response(200)
    history.json.return_value = {"value": [{"startTime": None}] * 6}
    session.get.side_effect = [schedule, workspace, history]

    refresh._ensure_two_refresh_slots(
        session, {}, "workspace", "https://api.powerbi.com/refreshes",
        reserve_future_slots=0, require_schedule_disabled=True,
    )

    assert session.get.call_count == 3


def test_refresh_timeout_never_reports_completed(monkeypatch):
    session = Mock()
    session.post.return_value = _response(202, request_id=REFRESH_ID_1)
    session.get.return_value = _response(202, "Unknown")
    ticks = iter([0, 2])
    monkeypatch.setattr(refresh.time, "monotonic", lambda: next(ticks))

    with pytest.raises(refresh.PowerBIRefreshError, match="Tempo esgotado"):
        refresh._request_and_wait(session, "refreshes", {}, 1, 1)


def test_post_rejection_does_not_poll():
    session = Mock()
    session.post.return_value = _response(429)

    with pytest.raises(refresh.PowerBIRefreshError, match="HTTP 429"):
        refresh._request_and_wait(session, "refreshes", {}, 1, 1)

    session.get.assert_not_called()


def test_location_id_is_used_when_request_header_is_invalid():
    session = Mock()
    response = _response(202)
    response.headers = {
        "x-ms-request-id": "correlation-not-a-refresh-id",
        "Location": f"https://api.powerbi.com/refreshes/{REFRESH_ID_1}?source=api",
    }
    session.post.return_value = response
    session.get.return_value = _response(200, "Completed")

    assert refresh._request_and_wait(session, "refreshes", {}, 30, 1) == REFRESH_ID_1
    session.get.assert_called_once_with(f"refreshes/{REFRESH_ID_1}", headers={}, timeout=30)


def test_accepted_refresh_without_headers_is_recovered_from_history():
    session = Mock()
    session.post.return_value = _response(202)
    history = _response(200)
    history.json.return_value = {"value": [
        {"refreshType": "OnDemand", "startTime": datetime.now(timezone.utc).isoformat(),
         "requestId": REFRESH_ID_2},
        {"refreshType": "ViaApi", "startTime": datetime.now(timezone.utc).isoformat(),
         "requestId": REFRESH_ID_1},
        {"refreshType": "ViaApi", "startTime": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
         "requestId": REFRESH_ID_2},
    ]}
    session.get.side_effect = [history, _response(200, "Completed")]

    assert refresh._request_and_wait(session, "refreshes", {}, 30, 1) == REFRESH_ID_1
    assert session.post.call_count == 1
    assert session.get.call_args_list[0].args == ("refreshes",)
    assert session.get.call_args_list[1].args == (f"refreshes/{REFRESH_ID_1}",)


def test_missing_headers_do_not_guess_between_simultaneous_refreshes():
    session = Mock()
    session.post.return_value = _response(202)
    history = _response(200)
    history.json.return_value = {"value": [
        {"refreshType": "ViaApi", "startTime": datetime.now(timezone.utc).isoformat(),
         "requestId": request_id}
        for request_id in (REFRESH_ID_1, REFRESH_ID_2)
    ]}
    session.get.return_value = history

    with pytest.raises(refresh.PowerBIRefreshError, match="solicitações simultâneas"):
        refresh._request_and_wait(session, "refreshes", {}, 30, 1)
    assert session.post.call_count == 1
