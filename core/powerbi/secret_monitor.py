"""Consulta no Microsoft Graph a expiração do segredo usado pelo Power BI."""

import os
import logging
from math import ceil
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)


def check_pbi_secret_expiry(now: datetime | None = None) -> tuple[str, str]:
    """Retorna (OK|EXPIRING|EXPIRED|ERROR, aviso). Nunca inclui tokens/segredos."""
    tenant_id = os.getenv("PBI_TENANT_ID")
    client_id = os.getenv("PBI_CLIENT_ID")
    client_secret = os.getenv("PBI_CLIENT_SECRET")
    secret_id = os.getenv("PBI_CLIENT_SECRET_ID")
    if not all((tenant_id, client_id, client_secret, secret_id)):
        return "ERROR", "⚠️ Monitoramento do segredo PBI: configure PBI_CLIENT_SECRET_ID e as credenciais PBI no .env global."

    try:
        response = requests.post(
            f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": "https://graph.microsoft.com/.default",
            },
            timeout=30,
        )
        if response.status_code != 200:
            return "ERROR", f"⚠️ Monitoramento do segredo PBI: token Graph recusado (HTTP {response.status_code})."
        token = response.json().get("access_token")
        if not token:
            return "ERROR", "⚠️ Monitoramento do segredo PBI: resposta Graph sem token."

        response = requests.get(
            f"https://graph.microsoft.com/v1.0/applications(appId='{client_id}')",
            params={"$select": "appId,passwordCredentials"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        if response.status_code != 200:
            return "ERROR", f"⚠️ Monitoramento do segredo PBI: consulta Graph falhou (HTTP {response.status_code})."
        data = response.json()
        if data.get("appId", "").lower() != client_id.lower():
            return "ERROR", "⚠️ Monitoramento do segredo PBI: aplicativo retornado não corresponde ao configurado."
        credential = next(
            (item for item in data.get("passwordCredentials", [])
             if str(item.get("keyId", "")).lower() == secret_id.lower()),
            None,
        )
        if credential is None or not credential.get("endDateTime"):
            return "ERROR", "⚠️ Monitoramento do segredo PBI: ID do segredo não encontrado ou sem data de expiração no Graph."

        expires_at = datetime.fromisoformat(credential["endDateTime"].replace("Z", "+00:00"))
        if expires_at.tzinfo is None:
            raise ValueError("endDateTime sem fuso horário")
        now = now or datetime.now(timezone.utc)
        remaining = expires_at - now.astimezone(timezone.utc)
        date = expires_at.astimezone(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
        if remaining <= timedelta(0):
            return "EXPIRED", f"🚨 Segredo do aplicativo Power BI expirou em {date}. Renove no Entra e atualize o .env global."
        if remaining <= timedelta(days=30):
            days = max(1, ceil(remaining.total_seconds() / 86400))
            icon = "🚨" if remaining <= timedelta(days=7) else "⚠️"
            return "EXPIRING", f"{icon} Segredo do aplicativo Power BI expira em {days} dia(s), em {date}. Renove no Entra e atualize o .env global."
        return "OK", ""
    except (requests.exceptions.RequestException, ValueError, TypeError, KeyError, AttributeError) as exc:
        log.warning("Monitoramento do segredo PBI indisponível (%s)", type(exc).__name__)
        return "ERROR", "⚠️ Monitoramento do segredo PBI: falha ao consultar a expiração no Microsoft Graph."
