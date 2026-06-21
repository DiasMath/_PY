"""
Basic Auth Client — Autenticação via HTTP Basic Authentication.

Gera o header Authorization: Basic base64(username:password).

Exemplo de uso no jobs.py:
    BASIC_AUTH_CONFIG = {
        "kind": "basic_auth",
        "username_env": "API_USERNAME",    # Nome da variável de ambiente
        "password_env": "API_PASSWORD",    # Nome da variável de ambiente
    }

Best practices aplicadas:
  - Validação obrigatória no __init__
  - check_health() com logs informativos
  - Password como atributo privado (nunca expor em logs)
  - Validação de tamanho mínimo para password
  - Encoding correto em UTF-8
  - Docstrings completas com exemplos
"""
import base64
import logging
from typing import Dict, Optional

from core.auth.base import BaseAuthClient
from core.errors.exceptions import ConfigurationError

log = logging.getLogger(__name__)


class BasicAuthClient(BaseAuthClient):
    """
    Client para autenticação via HTTP Basic Authentication.

    Gera o header Authorization: Basic base64(username:password).
    Credenciais estáticas — não suporta refresh (não necessário).

    Attributes:
        username: Nome de usuário.
        _password: Senha (atributo privado, nunca exposto em logs).
    """

    def __init__(self, username: str, password: str):
        """
        Inicializa o client de Basic Auth.

        Args:
            username: Nome de usuário.
            password: Senha.

        Raises:
            ConfigurationError: Se username ou password estão vazios.
        """
        # Validação obrigatória
        if not username:
            raise ConfigurationError(
                "BasicAuthClient: username é obrigatório. "
                "Verifique a variável de ambiente correspondente."
            )
        if not password:
            raise ConfigurationError(
                "BasicAuthClient: password é obrigatório. "
                "Verifique a variável de ambiente correspondente."
            )

        self.username = username
        self._password = password  # Privado: nunca expor em logs

    def ensure_access_token(self) -> str:
        """
        Retorna o token base64(username:password) pronto para o header.

        Credenciais estáticas — não há renovação.

        Returns:
            String base64 codificada (username:password).
        """
        credentials = f"{self.username}:{self._password}"
        return base64.b64encode(credentials.encode("utf-8")).decode("utf-8")

    def check_health(self) -> bool:
        """
        Valida se username e password estão configurados.

        Verifica:
          - Username não está vazio
          - Password não está vazio
          - Password tem tamanho mínimo (aviso se curto)
          - Log seguro (não expõe a senha)

        Returns:
            True se as credenciais são válidas.

        Raises:
            ConfigurationError: Se username ou password não estão definidos.
        """
        if not self.username:
            raise ConfigurationError(
                "BasicAuthClient: username não configurado. "
                "Verifique a variável de ambiente correspondente."
            )

        if not self._password:
            raise ConfigurationError(
                "BasicAuthClient: password não configurado. "
                "Verifique a variável de ambiente correspondente."
            )

        # Validação de tamanho mínimo (senhas curtas são inseguras)
        if len(self._password) < 8:
            log.warning(
                f"⚠️ Password curto ({len(self._password)} caracteres). "
                f"Considere usar uma senha mais forte."
            )

        log.info(f"🔑 Basic Auth válido (user: {self.username}).")
        return True

    def get_auth_headers(self) -> Dict[str, str]:
        """
        Retorna o header Authorization: Basic {token}.

        Returns:
            Dict com header de autenticação.
        """
        token = self.ensure_access_token()
        return {"Authorization": f"Basic {token}"}

    def refresh(self) -> None:
        """
        Basic Auth não suporta refresh — credenciais são estáticas.

        Returns:
            None (refresh não disponível).
        """
        return None
