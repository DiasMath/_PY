"""Monitor de validade do segredo Power BI via Microsoft Graph (sem rede real)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import pytest

from core.powerbi.secret_monitor import check_pbi_secret_expiry


NOW = datetime(2026, 11, 3, 12, tzinfo=timezone.utc)
ENV = {
    "PBI_TENANT_ID": "directory",
    "PBI_CLIENT_ID": "application",
    "PBI_CLIENT_SECRET": "private-value",
    "PBI_CLIENT_SECRET_ID": "key-in-use",
}


def _response(status, body):
    response = Mock(status_code=status)
    response.json.return_value = body
    return response


@pytest.mark.parametrize(
    "days,status",
    [(45, "OK"), (29, "EXPIRING"), (6, "EXPIRING"), (-1, "EXPIRED")],
)
def test_expiry_for_configured_secret_only(days, status):
    credentials = [
        {"keyId": "another-key", "endDateTime": (NOW - timedelta(days=10)).isoformat()},
        {"keyId": "key-in-use", "endDateTime": (NOW + timedelta(days=days)).isoformat()},
    ]
    with patch.dict("os.environ", ENV):
        with patch("core.powerbi.secret_monitor.requests.post", return_value=_response(200, {"access_token": "graph-token"})) as post:
            with patch("core.powerbi.secret_monitor.requests.get", return_value=_response(200, {"appId": "application", "passwordCredentials": credentials})) as get:
                result, message = check_pbi_secret_expiry(now=NOW)
    assert result == status
    assert (message == "") == (status == "OK")
    assert "private-value" not in message and "graph-token" not in message
    assert post.call_args.kwargs["data"]["scope"] == "https://graph.microsoft.com/.default"
    assert get.call_args.kwargs["params"] == {"$select": "appId,passwordCredentials"}


def test_missing_secret_id_skips_network():
    with patch.dict("os.environ", {**ENV, "PBI_CLIENT_SECRET_ID": ""}):
        with patch("core.powerbi.secret_monitor.requests.post") as post:
            status, message = check_pbi_secret_expiry(now=NOW)
    assert status == "ERROR"
    assert "PBI_CLIENT_SECRET_ID" in message
    post.assert_not_called()


def test_unmatched_secret_does_not_assume_another_expiration():
    body = {"appId": "application", "passwordCredentials": [{"keyId": "another-key", "endDateTime": NOW.isoformat()}]}
    with patch.dict("os.environ", ENV):
        with patch("core.powerbi.secret_monitor.requests.post", return_value=_response(200, {"access_token": "token"})):
            with patch("core.powerbi.secret_monitor.requests.get", return_value=_response(200, body)):
                status, message = check_pbi_secret_expiry(now=NOW)
    assert status == "ERROR" and "não encontrado" in message


@pytest.mark.parametrize("token_status,graph_status", [(401, None), (200, 403)])
def test_auth_or_permission_error_does_not_expose_response(token_status, graph_status):
    with patch.dict("os.environ", ENV):
        with patch("core.powerbi.secret_monitor.requests.post", return_value=_response(token_status, {"access_token": "token"})):
            with patch("core.powerbi.secret_monitor.requests.get", return_value=_response(graph_status, {"error": {"message": "private-value"}})):
                status, message = check_pbi_secret_expiry(now=NOW)
    assert status == "ERROR"
    assert "private-value" not in message
