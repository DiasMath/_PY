"""
Base Auth Client — Interface base para todos os clients de autenticação.

Define o contrato que todo client de auth DEVE implementar.
Qualquer novo auth type (API Key, Basic Auth, Bearer Static, etc.)
deve herdar desta classe e implementar os métodos abstratos.

Por que ABC:
  - Garante que métodos essenciais existam em tempo de desenvolvimento
  - Se esquecer de implementar um método, dá erro na criação da classe
  - Facilita testes e type hints em toda a aplicação

Métodos obrigatórios:
  - ensure_access_token() → retorna o token/chave válida
  - check_health() → valida se está ok (pré-validação)

Métodos opcionais (com implementação padrão):
  - refresh() → renova o token (se suportado)
  - get_auth_headers() → headers customizados (se não usa Bearer)
  - get_auth_params() → query params customizados (se envia auth via query)
"""
from abc import ABC, abstractmethod
from typing import Dict, Optional


class BaseAuthClient(ABC):
    """
    Interface base para todos os clients de autenticação do DataMat.

    Qualquer novo auth type DEVE implementar ensure_access_token() e check_health().
    Outros métodos são opcionais com implementação padrão segura.

    Exemplo de uso:
        class MeuAuthClient(BaseAuthClient):
            def ensure_access_token(self) -> str:
                return "meu_token"

            def check_health(self) -> bool:
                return True
    """

    @abstractmethod
    def ensure_access_token(self) -> str:
        """
        Retorna um token/chave válida.

        Se o token expirou e é possível renovar, deve renovar automaticamente.
        Se não é possível renovar, deve levantar AuthenticationError.

        Returns:
            Token/chave válida (string).

        Raises:
            AuthenticationError: Se o token não existe ou não pode ser renovado.
        """
        ...

    @abstractmethod
    def check_health(self) -> bool:
        """
        Valida se o token/chave está ok.

        Método ideal para pré-validação antes de iniciar um batch/job.
        Não retorna o token — apenas verifica se está tudo ok.

        Returns:
            True se o token/chave é válido.

        Raises:
            AuthenticationError: Se o token/chave não existe ou é inválido.
            ConfigurationError: Se a configuração está incompleta.
        """
        ...

    def refresh(self) -> Optional[Dict]:
        """
        Renova o token. Opcional — nem todos os auth types suportam.

        Padrão: retorna None (sem refresh disponível).
        OAuth2Client sobrescreve este método para implementar refresh real.

        Returns:
            Dict com novos tokens ou None se refresh não é suportado.
        """
        return None

    def get_auth_headers(self) -> Optional[Dict[str, str]]:
        """
        Retorna headers de auth customizados.

        Padrão: None → adapter usa Bearer token padrão.
        Exemplo: API Key retorna {"X-API-Key": "xxx"}
                 Basic Auth retorna {"Authorization": "Basic xxx"}

        Returns:
            Dict com headers ou None para usar Bearer padrão.
        """
        return None

    def get_auth_params(self) -> Optional[Dict[str, str]]:
        """
        Retorna parâmetros de query string para envio de auth.

        Padrão: None → adapter não envia auth via query string.
        Exemplo: API Key via query retorna {"api_key": "xxx"}

        Returns:
            Dict com parâmetros de query ou None.
        """
        return None
