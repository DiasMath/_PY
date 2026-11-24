from __future__ import annotations
import time
import logging
from datetime import datetime, timedelta
from typing import Optional

import requests

from core.errors.exceptions import AuthenticationError, ConfigurationError
from core.auth.base import BaseAuthClient

log = logging.getLogger(__name__)


class ClientCredentialsClient(BaseAuthClient):
    """
    Cliente para o fluxo OAuth2 Client Credentials (Service Principal).

    Diferente do OAuth2Client (Authorization Code, com refresh_token e
    interação humana), este fluxo é 100% máquina-a-máquina: com
    client_id + client_secret, obtemos um novo access_token diretamente,
    sem necessidade de login de usuário nem refresh_token.

    Uso típico: Azure AD / Microsoft Entra ID para acessar APIs como
    Power BI REST API (Execute Queries, Refreshes, etc.) via Service Principal.

    O token é mantido em cache em memória (não em arquivo, como o OAuth2Client),
    porque tokens de client credentials são de vida curta (~1h) e baratos de
    reobter — não há necessidade de persistir em disco entre execuções.

    Herda de BaseAuthClient — implementa ensure_access_token() e check_health().
    """

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        scope: str,
        expiry_buffer: int = 300,
        http_post=None,
    ):
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.scope = scope
        self._http_post = http_post or requests.post

        # Buffer de segurança: renova o token se faltar menos de X segundos
        # para expirar (padrão: 5 minutos).
        self.expiry_buffer = expiry_buffer

        self._token_cache: Optional[str] = None
        self._token_expiry: Optional[datetime] = None

        if not self.client_id or not self.client_secret:
            raise ConfigurationError(
                "ClientCredentialsClient: client_id e client_secret são obrigatórios."
            )
        if not self.token_url:
            raise ConfigurationError(
                "ClientCredentialsClient: token_url é obrigatório."
            )

    def check_health(self) -> bool:
        """
        Valida se conseguimos obter um token válido.

        Método ideal para pré-validação antes de iniciar um batch/job.
        Não retorna o token — apenas verifica se está tudo ok.

        Returns:
            True se o token foi obtido (ou já está em cache) com sucesso.

        Raises:
            AuthenticationError: Se a autenticação falhar.
        """
        self.ensure_access_token()
        log.info("🔑 Client Credentials: autenticação OK.")
        return True

    def ensure_access_token(self) -> str:
        """
        Retorna um Access Token válido.

        1. Se houver token em cache e ainda não estiver perto de expirar, reutiliza.
        2. Caso contrário, solicita um novo token via client_credentials grant.

        Returns:
            Access token válido (string).

        Raises:
            AuthenticationError: Se a chamada ao token_url falhar.
        """
        now = datetime.now()
        if self._token_cache and self._token_expiry and now < self._token_expiry:
            return self._token_cache

        log.info("🔄 Solicitando novo token (client_credentials)...")

        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        if self.scope:
            payload["scope"] = self.scope

        try:
            response = self._http_post(self.token_url, data=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
        except requests.exceptions.RequestException as e:
            status = f" HTTP {e.response.status_code}" if e.response is not None else ""
            raise AuthenticationError(f"Falha ao obter token client_credentials{status}") from e

        access_token = data.get("access_token")
        if not access_token:
            raise AuthenticationError(
                "Resposta do token_url não contém 'access_token'"
            )

        expires_in = int(data.get("expires_in", 3600))
        self._token_cache = access_token
        # Mantenha uma margem proporcional quando o token dura menos que o buffer padrão.
        refresh_margin = min(max(self.expiry_buffer, 0), max(expires_in // 10, 1))
        self._token_expiry = now + timedelta(seconds=max(expires_in - refresh_margin, 0))

        log.info(f"✅ Token obtido. Expira em ~{expires_in // 60} minutos.")
        return access_token
