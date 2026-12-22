"""Refresh do modelo semântico após uma carga manual completa."""

import logging
import os
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

import requests

log = logging.getLogger(__name__)


class PowerBIRefreshError(RuntimeError):
    """A solicitação ou o acompanhamento do refresh falhou."""


class PowerBIRefreshFailed(PowerBIRefreshError):
    """O Power BI concluiu o refresh com falha."""


def _ensure_two_refresh_slots(session, headers, workspace_id, base_url):
    """Deixa espaço para dois refreshes manuais e um agendado."""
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
    if recent > 5:
        raise PowerBIRefreshError(
            "Capacidade compartilhada: menos de três vagas de refresh na janela conservadora de 24h"
        )


def _request_and_wait(session, base_url, headers, timeout_seconds, poll_seconds):
    response = session.post(
        base_url, headers=headers, json={"notifyOption": "NoNotification"}, timeout=30
    )
    if response.status_code != 202:
        raise PowerBIRefreshError(f"Power BI recusou o refresh: HTTP {response.status_code}")

    request_id = response.headers.get("x-ms-request-id")
    if not request_id:
        request_id = response.headers.get("Location", "").rstrip("/").rsplit("/", 1)[-1]
    try:
        request_id = str(UUID(request_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise PowerBIRefreshError("Power BI não retornou um ID de refresh válido") from exc

    deadline = time.monotonic() + timeout_seconds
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


def refresh_after_manual_load(execution_logger, execution_id):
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
        raise PowerBIRefreshError(f"Configuração Power BI incompleta: {', '.join(missing)}")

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
        _ensure_two_refresh_slots(
            session, headers, os.environ["PBI_WORKSPACE_ID"], base_url
        )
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
        # refresh, mas deve fazer o comando manual falhar visivelmente.
        _request_and_wait(session, base_url, headers, timeout_seconds, poll_seconds)
        log.info("StatusGateway=OK sincronizado no modelo Power BI para execução %s", execution_id)
