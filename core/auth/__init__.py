"""
Módulo de Autenticação do DataMat.

Fornece:
  - BaseAuthClient: Interface base para todos os clients de auth
  - OAuth2Client: Cliente para fluxo OAuth2 Authorization Code
  - ApiKeyClient: Cliente para autenticação via API Key
  - BasicAuthClient: Cliente para HTTP Basic Authentication
  - create_auth_client(): Factory que cria o client correto baseado no 'kind'
  - validate_auth_config(): Valida a configuração de auth de um job

Auth types suportados:
  - oauth2_generic: OAuth2 (Bling, etc.)
  - api_key: API Key via header ou query string
  - basic_auth: HTTP Basic Authentication
  - service_account: Google Service Account (tratado pelos Google adapters)
  - none: Sem autenticação

Uso típico:
    from core.auth import create_auth_client, validate_auth_config

    # Validar antes de rodar
    errors = validate_auth_config(job.name, job.auth)

    # Criar client
    client = create_auth_client(job.auth)
    if client:
        client.check_health()
"""
from .base import BaseAuthClient
from .oauth2_client import OAuth2Client
from .api_key_client import ApiKeyClient
from .basic_auth_client import BasicAuthClient
from .factory import create_auth_client, validate_auth_config

__all__ = [
    "BaseAuthClient",
    "OAuth2Client",
    "ApiKeyClient",
    "BasicAuthClient",
    "create_auth_client",
    "validate_auth_config",
]