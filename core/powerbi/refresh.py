"""Refresh do modelo semântico após uma carga completa."""

import logging
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import UUID

import requests

log = logging.getLogger(__name__)


class PowerBIRefreshError(RuntimeError):
    """A solicitação ou o acompanhamento do refresh falhou."""

    def __init__(self, message, gateway_status="API_ERROR"):
        super().__init__(message)
        self.gateway_status = gateway_status


class PowerBIRefreshFailed(PowerBIRefreshError):
    """O Power BI concluiu o refresh com falha."""

    def __init__(self, message):
        super().__init__(message, gateway_status="FAILED")


class PowerBIModelSyncFailed(PowerBIRefreshError):
    """O primeiro refresh concluiu, mas o status não entrou no modelo."""

    def __init__(self, message):
        super().__init__(message, gateway_status="MODEL_SYNC_FAILED")


def _ensure_two_refresh_slots(
    session, headers, workspace_id, base_url,
    reserve_future_slots=2, require_schedule_disabled=False,
):
    """Confere o agendamento e a margem para dois refreshes completos."""
    if require_schedule_disabled:
        schedule_url = base_url.removesuffix("/refreshes") + "/refreshSchedule"
        schedule = session.get(schedule_url, headers=headers, timeout=30)
        if schedule.status_code != 200:
            raise PowerBIRefreshError(
                f"Falha ao consultar agendamento Power BI: HTTP {schedule.status_code}",
                gateway_status="NOT_CHECKED",
            )
        if schedule.json().get("enabled"):
            raise PowerBIRefreshError(
                "Refresh agendado do Power BI ainda está ativo; desative-o antes do disparo noturno por API",
                gateway_status="NOT_CHECKED",
            )

    workspace = session.get(
        f"https://api.powerbi.com/v1.0/myorg/groups/{workspace_id}",
        headers=headers, timeout=30,
    )
    if workspace.status_code != 200:
        raise PowerBIRefreshError(f"Falha ao consultar capacidade do workspace: HTTP {workspace.status_code}")
    if workspace.json().get("isOnDedicatedCapacity"):
        return

    history = session.get(base_url, headers=headers, params={"$top": 60}, timeout=30)
    if history.status_code != 200:
        raise PowerBIRefreshError(f"Falha ao consultar cota de refresh: HTTP {history.status_code}")
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    recent = 0
    for item in history.json().get("value", []):
        started = item.get("startTime")
        if not started:
            recent += 1
            continue
        try:
            started_at = datetime.fromisoformat(started.replace("Z", "+00:00"))
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            recent += 1
            continue
        if started_at >= cutoff:
            recent += 1
    if recent + 2 + reserve_future_slots > 8:
        raise PowerBIRefreshError(
            "Capacidade compartilhada: vagas insuficientes para dois refreshes e a reserva futura",
            gateway_status="NOT_CHECKED",
        )


def _valid_refresh_id(value):
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = urlsplit(value).path.rstrip("/").rsplit("/", 1)[-1]
    try:
        return str(UUID(candidate))
    except (ValueError, TypeError, AttributeError):
        return None


def _recover_refresh_id_from_history(session, base_url, headers, requested_at, deadline, poll_seconds):
    """Localiza um refresh aceito quando o POST não traz um ID utilizável."""
    discovery_deadline = min(deadline, time.monotonic() + 60)
    while True:
        history = session.get(base_url, headers=headers, params={"$top": 10}, timeout=30)
        if history.status_code != 200:
            raise PowerBIRefreshError(f"Power BI aceitou o refresh, mas o histórico retornou HTTP {history.status_code}")

        candidates = set()
        for item in history.json().get("value", []):
            if item.get("refreshType") != "ViaApi":
                continue
            started = item.get("startTime")
            try:
                started_at = datetime.fromisoformat(started.replace("Z", "+00:00"))
                if started_at.tzinfo is None:
                    started_at = started_at.replace(tzinfo=timezone.utc)
            except (AttributeError, ValueError, TypeError):
                continue
            if started_at < requested_at - timedelta(seconds=10):
                continue
            request_id = _valid_refresh_id(item.get("requestId"))
            if request_id:
                candidates.add(request_id)

        if len(candidates) == 1:
            request_id = candidates.pop()
            log.warning("ID do refresh recuperado pelo histórico do Power BI: %s", request_id)
            return request_id
        if len(candidates) > 1:
            raise PowerBIRefreshError("Power BI aceitou o refresh, mas o histórico contém solicitações simultâneas")
        if time.monotonic() >= discovery_deadline:
            raise PowerBIRefreshError("Power BI aceitou o refresh, mas não foi possível localizar seu ID no histórico")
        time.sleep(poll_seconds)


def _request_and_wait(session, base_url, headers, timeout_seconds, poll_seconds):
    requested_at = datetime.now(timezone.utc)
    response = session.post(
        base_url, headers=headers, json={"notifyOption": "NoNotification"}, timeout=30
    )
    if response.status_code != 202:
        raise PowerBIRefreshError(f"Power BI recusou o refresh: HTTP {response.status_code}")

    deadline = time.monotonic() + timeout_seconds
    request_id = (
        _valid_refresh_id(response.headers.get("Location"))
        or _valid_refresh_id(response.headers.get("x-ms-request-id"))
    )
    if not request_id:
        log.warning(
            "Refresh aceito sem ID utilizável nos headers (Location=%s, x-ms-request-id=%s); consultando histórico.",
            bool(response.headers.get("Location")), bool(response.headers.get("x-ms-request-id")),
        )
        request_id = _recover_refresh_id_from_history(
            session, base_url, headers, requested_at, deadline, poll_seconds
        )

    while True:
        result = session.get(f"{base_url}/{request_id}", headers=headers, timeout=30)
        if result.status_code not in (200, 202):
            raise PowerBIRefreshError(f"Falha ao consultar refresh: HTTP {result.status_code}")
        status = result.json().get("status")
        if result.status_code == 200 and status == "Completed":
            log.info("Refresh Power BI concluído: %s", request_id)
            return request_id
        if status in ("Failed", "Disabled"):
            raise PowerBIRefreshFailed(f"Refresh Power BI terminou com status {status}")
        if time.monotonic() >= deadline:
            raise PowerBIRefreshError("Tempo esgotado aguardando refresh Power BI")
        time.sleep(poll_seconds)


def refresh_after_successful_load(
    execution_logger, execution_id, *, reserve_future_slots=2,
    require_schedule_disabled=False,
):
    """Confirma o refresh e sincroniza o StatusGateway no modelo Import.

    O primeiro refresh importa os dados da carga. Após ele concluir, o status
    é gravado no MySQL. O segundo refresh importa esse status no próprio modelo.
    """
    required = (
        "PBI_TENANT_ID", "PBI_CLIENT_ID", "PBI_CLIENT_SECRET",
        "PBI_WORKSPACE_ID", "PBI_DATASET_ID",
    )
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        execution_logger.update_gateway_status(execution_id, "NOT_CONFIGURED")
        raise PowerBIRefreshError(
            f"Configuração Power BI incompleta: {', '.join(missing)}",
            gateway_status="NOT_CONFIGURED",
        )

    token = execution_logger._get_pbi_token(
        os.environ["PBI_CLIENT_ID"], os.environ["PBI_CLIENT_SECRET"], os.environ["PBI_TENANT_ID"]
    )
    if not token:
        execution_logger.update_gateway_status(execution_id, "API_ERROR")
        raise PowerBIRefreshError("Não foi possível obter token Power BI")

    base_url = (
        "https://api.powerbi.com/v1.0/myorg/groups/"
        f"{os.environ['PBI_WORKSPACE_ID']}/datasets/{os.environ['PBI_DATASET_ID']}/refreshes"
    )
    headers = {"Authorization": f"Bearer {token}"}
    timeout_seconds = max(1, int(os.getenv("PBI_REFRESH_TIMEOUT_SECONDS", "1800")))
    poll_seconds = max(1, int(os.getenv("PBI_REFRESH_POLL_SECONDS", "15")))

    with requests.Session() as session:
        try:
            _ensure_two_refresh_slots(
                session, headers, os.environ["PBI_WORKSPACE_ID"], base_url,
                reserve_future_slots=reserve_future_slots,
                require_schedule_disabled=require_schedule_disabled,
            )
        except PowerBIRefreshError as exc:
            execution_logger.update_gateway_status(execution_id, exc.gateway_status)
            raise
        execution_logger.update_gateway_status(execution_id, "PENDING")
        try:
            _request_and_wait(session, base_url, headers, timeout_seconds, poll_seconds)
        except PowerBIRefreshFailed:
            execution_logger.update_gateway_status(execution_id, "FAILED")
            raise
        except Exception:
            execution_logger.update_gateway_status(execution_id, "API_ERROR")
            raise

        execution_logger.update_gateway_status(execution_id, "OK")
        # A tabela de log está em modo Import: o status OK só entra no modelo
        # depois de outro refresh. Uma falha aqui mantém o OK do primeiro
        # refresh, mas deve informar a falha da sincronização.
        try:
            _request_and_wait(session, base_url, headers, timeout_seconds, poll_seconds)
        except Exception as exc:
            raise PowerBIModelSyncFailed(
                "O refresh de dados concluiu, mas a sincronização do StatusGateway no modelo falhou"
            ) from exc
        log.info("StatusGateway=OK sincronizado no modelo Power BI para execução %s", execution_id)
