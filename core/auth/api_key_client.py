"""
API Key Client — Autenticação via API Key (header ou query string).

Suporta dois modos de envio:
  - Header HTTP (padrão): X-API-Key: {key}
  - Query string: ?api_key={key}

Exemplo de uso no jobs.py:
    API_KEY_CONFIG = {
        "kind": "api_key",
        "key_env": "MINHA_API_KEY",          # Nome da variável de ambiente
        "header_name": "X-API-Key",          # Opcional: nome do header (padrão: X-API-Key)
        "send_as": "header",                 # Opcional: "header" ou "query" (padrão: header)
        "key_prefix": "",                    # Opcional: prefixo antes da key (ex: "Bearer ")
    }

Best practices aplicadas:
  - Validação obrigatória no __init__
  - check_health() com logs informativos
  - Mascaramento de secrets nos logs
  - Validação de tamanho mínimo
  - Suporte a header customizado e query string
  - Docstrings completas com exemplos
"""
import logging
from typing import Dict, Optional

from core.auth.base import BaseAuthClient
from core.errors.exceptions import ConfigurationError

log = logging.getLogger(__name__)


class ApiKeyClient(BaseAuthClient):
    """
    Client para autenticação via API Key.

    Suporta envio via header HTTP ou query string.
    Chave estática — não suporta refresh (não necessário).

    Attributes:
        api_key: A API Key (valor bruto).
        header_name: Nome do header HTTP (ex: "X-API-Key").
        send_as: Modo de envio ("header" ou "query").
        key_prefix: Prefixo opcional antes da key (ex: "Bearer ").
    """

    def __init__(
        self,
        api_key: str,
        header_name: str = "X-API-Key",
        send_as: str = "header",
        key_prefix: str = ""
    ):
        """
        Inicializa o client de API Key.

        Args:
            api_key: A API Key (valor bruto).
            header_name: Nome do header HTTP ou parâmetro de query.
                         Padrão: "X-API-Key".
            send_as: Modo de envio — "header" ou "query". Padrão: "header".
            key_prefix: Prefixo antes da key no header (ex: "Bearer ").

        Raises:
            ConfigurationError: Se api_key está vazia ou send_as é inválido.
        """
        # Validação obrigatória
        if not api_key:
            raise ConfigurationError(
                "ApiKeyClient: api_key é obrigatória. "
                "Verifique a variável de ambiente correspondente."
            )

        # Validação de modo
        if send_as not in ("header", "query"):
            raise ConfigurationError(
                f"ApiKeyClient: send_as deve ser 'header' ou 'query', "
                f"recebido '{send_as}'."
            )

        self.api_key = api_key
        self.header_name = header_name
        self.send_as = send_as
        self.key_prefix = key_prefix

    def ensure_access_token(self) -> str:
        """
        Retorna a API Key completa (com prefixo se definido).

        Chave estática — não há renovação.

        Returns:
            API Key com prefixo aplicado.
        """
        return f"{self.key_prefix}{self.api_key}"

    def check_health(self) -> bool:
        """
        Valida se a API Key está configurada e tem formato aceitável.

        Verifica:
          - Key não está vazia
          - Key tem tamanho mínimo (aviso se curta)
          - Log com mascaramento para segurança

        Returns:
            True se a key é válida.

        Raises:
            ConfigurationError: Se a key não está configurada.
        """
        if not self.api_key:
            raise ConfigurationError(
                "ApiKeyClient: API Key não configurada. "
                "Verifique a variável de ambiente correspondente."
            )

        # Validação de tamanho mínimo (muitas APIs exigem pelo menos 16 chars)
        if len(self.api_key) < 16:
            log.warning(
                f"⚠️ API Key curta ({len(self.api_key)} caracteres). "
                f"Verifique se está correta."
            )

        # Log com mascaramento (mostra só os 4 primeiros e últimos chars)
        masked_key = self._mask_value(self.api_key)
        log.info(
            f"🔑 API Key válida ({masked_key}, "
            f"header: {self.header_name}, modo: {self.send_as})."
        )

        return True

    def get_auth_headers(self) -> Optional[Dict[str, str]]:
        """
        Retorna o header de autenticação no formato correto.

        Se send_as='query', retorna vazio (auth vai via query string).
        Se send_as='header', retorna {header_name: key}.

        Returns:
            Dict com header de auth ou dict vazio.
        """
        if self.send_as == "query":
            # Query string é tratada pelo adapter via get_auth_params()
            return {}
        return {self.header_name: self.ensure_access_token()}

    def get_auth_params(self) -> Optional[Dict[str, str]]:
        """
        Retorna o parâmetro de query string (se send_as='query').

        Returns:
            Dict com parâmetro de query ou None.
        """
        if self.send_as == "query":
            return {self.header_name: self.api_key}
        return None

    @staticmethod
    def _mask_value(value: str, visible_chars: int = 4) -> str:
        """
        Mascara um valor sensível para logs.

        Exemplos:
            "abcdefghijklmnop" → "abcd...mnop"
            "short"            → "*****"
            "12345678"         → "****"

        Args:
            value: Valor a ser mascarado.
            visible_chars: Número de visíveis no início e fim.

        Returns:
            Valor mascarado para exibição segura em logs.
        """
        if len(value) <= visible_chars * 2:
            return "*" * len(value)
        return f"{value[:visible_chars]}...{value[-visible_chars:]}"
