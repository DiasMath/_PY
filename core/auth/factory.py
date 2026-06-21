"""
Auth Factory — Único lugar que conhece a estrutura do auth config dict.

Responsabilidades:
  - Mapear o campo 'kind' do auth config para o client correto
  - Ler variáveis de ambiente a partir dos nomes definidos no dict
  - Criar e retornar a instância do client de autenticação
  - Validar a configuração de auth antes de criar o client

Por que factory e não classmethod no client:
  - O OAuth2Client é genérico: recebe parâmetros diretos (token_url, client_id, etc.)
  - A factory é o ÚNICO lugar que sabe como o dict de config do job se mapeia
    para os parâmetros do client
  - Para adicionar novo auth type (API Key, Basic Auth, etc.), basta adicionar
    uma nova função _create_xxx_client() e um elif no create_auth_client()

Auth types suportados:
  - oauth2_generic: OAuth2 Authorization Code (Bling, etc.)
  - api_key: API Key via header ou query string
  - basic_auth: HTTP Basic Authentication
  - service_account: Google Service Account (tratado pelos Google adapters)
  - none: Sem autenticação

Fluxo de uso:
  from core.auth.factory import create_auth_client
  client = create_auth_client(job.auth)
  if client:
      client.check_health()  # pré-validação
"""
import os
import logging
from pathlib import Path
from typing import Optional, Any, List

from core.errors.exceptions import ConfigurationError

log = logging.getLogger(__name__)


def create_auth_client(auth_config: Optional[dict] = None) -> Optional[Any]:
    """
    Factory principal: cria o client de auth correto baseado no campo 'kind'.

    Args:
        auth_config: Dict de configuração de auth definido no jobs.py.
                     Exemplo para OAuth2:
                     {
                         "kind": "oauth2_generic",
                         "client_id_env": "OAUTH_CLIENT_ID",
                         "client_secret_env": "OAUTH_CLIENT_SECRET",
                         "token_url_env": "OAUTH_TOKEN_URL",
                         "redirect_uri_env": "OAUTH_REDIRECT_URI",
                         "scope_env": "OAUTH_SCOPE"
                     }
                     Exemplo para API Key:
                     {
                         "kind": "api_key",
                         "key_env": "MINHA_API_KEY",
                         "header_name": "X-API-Key",
                         "send_as": "header"
                     }
                     Exemplo para Basic Auth:
                     {
                         "kind": "basic_auth",
                         "username_env": "API_USERNAME",
                         "password_env": "API_PASSWORD"
                     }

    Returns:
        Instância do client de auth (BaseAuthClient) ou None se kind == "none".

    Raises:
        ConfigurationError: Se o kind é conhecido mas a config é inválida.
    """
    # auth_config pode ser None ou dict vazio para jobs sem autenticação
    if not auth_config:
        return None

    kind = auth_config.get("kind", "none")

    # --- Roteamento por kind ---
    if kind == "oauth2_generic":
        return _create_oauth2_client(auth_config)

    elif kind == "api_key":
        return _create_api_key_client(auth_config)

    elif kind == "basic_auth":
        return _create_basic_auth_client(auth_config)

    # --- service_account não passa pela factory ---
    # É tratado diretamente pelos Google adapters (GoogleSheetsAdapter, GoogleDriveAdapter)
    # Apenas logamos para debug
    elif kind == "service_account":
        log.debug(f"Auth kind 'service_account' é tratado pelos Google adapters.")
        return None

    elif kind == "none":
        return None

    else:
        # Kind desconhecido: loga aviso mas não quebra (pode ser auth None)
        log.warning(f"Auth kind '{kind}' não reconhecido pela factory. Retornando None.")
        return None


def validate_auth_config(job_name: str, auth_config: Optional[dict] = None) -> List[str]:
    """
    Valida a configuração de auth de um job, retornando lista de erros.
    
    Útil para detectar problemas de configuração ANTES de rodar o pipeline.
    Não valida variáveis de ambiente (isso é feito pela factory em runtime).
    Valida apenas a estrutura do dict de config.
    
    Args:
        job_name: Nome do job (para mensagens de erro claras).
        auth_config: Dict de configuração de auth do job.
    
    Returns:
        Lista de strings com descrições dos erros. Vazia se tudo ok.
    
    Exemplo:
        from core.auth.factory import validate_auth_config
        errors = validate_auth_config("Carga Bling Pedidos", job.auth)
        if errors:
            print(f"Problemas: {errors}")
    """
    errors = []
    
    # Se não tem auth, não há nada para validar
    if not auth_config:
        return errors
    
    kind = auth_config.get("kind", "")
    
    # --- Validação para OAuth2 ---
    if kind == "oauth2_generic":
        recommended_fields = [
            ("client_id_env",     "OAUTH_CLIENT_ID",     "Client ID"),
            ("client_secret_env", "OAUTH_CLIENT_SECRET", "Client Secret"),
            ("token_url_env",     "OAUTH_TOKEN_URL",     "Token URL"),
            ("redirect_uri_env",  "OAUTH_REDIRECT_URI",  "Redirect URI"),
        ]
        
        for config_key, default_env, description in recommended_fields:
            if config_key not in auth_config:
                log.debug(
                    f"Job '{job_name}': campo '{config_key}' não definido no auth config. "
                    f"Usando fallback padrão: {default_env}"
                )
    
    # --- Validação para API Key ---
    elif kind == "api_key":
        if "key_env" not in auth_config:
            errors.append(
                f"Job '{job_name}': auth kind='api_key' "
                f"mas campo 'key_env' não definido."
            )
        
        # Validação de send_as se fornecido
        send_as = auth_config.get("send_as", "header")
        if send_as not in ("header", "query"):
            errors.append(
                f"Job '{job_name}': auth kind='api_key' "
                f"mas send_as='{send_as}' é inválido. Use 'header' ou 'query'."
            )
    
    # --- Validação para Basic Auth ---
    elif kind == "basic_auth":
        required_fields = [
            ("username_env", "API_USERNAME", "Username"),
            ("password_env", "API_PASSWORD", "Password"),
        ]
        
        for config_key, default_env, description in required_fields:
            if config_key not in auth_config:
                log.debug(
                    f"Job '{job_name}': campo '{config_key}' não definido no auth config. "
                    f"Usando fallback padrão: {default_env}"
                )
    
    # --- Validação para Service Account ---
    elif kind == "service_account":
        if "credentials_path" not in auth_config:
            errors.append(
                f"Job '{job_name}': auth kind='service_account' "
                f"mas campo 'credentials_path' não definido."
            )
    
    # --- Kind desconhecido ---
    elif kind and kind != "none":
        errors.append(
            f"Job '{job_name}': auth kind='{kind}' não é reconhecido. "
            f"Kinds suportados: 'oauth2_generic', 'api_key', 'basic_auth', "
            f"'service_account', 'none'."
        )
    
    return errors


def _create_oauth2_client(auth_config: dict):
    """
    Cria uma instância do OAuth2Client a partir do dict de config do job.

    Lê as variáveis de ambiente usando os nomes definidos no auth_config.
    Cada campo *_env é o NOME da variável de ambiente, não o valor.

    Valida TODOS os campos obrigatórios antes de criar o client,
    para dar mensagens de erro claras e precoces.

    Args:
        auth_config: Dict com os campos *_env para mapear variáveis de ambiente.

    Returns:
        OAuth2Client configurado e pronto para uso.

    Raises:
        ConfigurationError: Se variáveis de ambiente obrigatórias não estão definidas.
    """
    # Importa aqui para evitar dependência circular (factory não deve importar
    # OAuth2Client no nível do módulo)
    from core.auth.oauth2_client import OAuth2Client

    # --- Campos obrigatórios para OAuth2 ---
    # Cada tupla é (nome_campo_no_dict, nome_variavel_ambiente_padrao, descricao_erro)
    required_fields = [
        ("client_id_env",     "OAUTH_CLIENT_ID",     "Client ID"),
        ("client_secret_env", "OAUTH_CLIENT_SECRET", "Client Secret"),
        ("token_url_env",     "OAUTH_TOKEN_URL",     "Token URL"),
        ("redirect_uri_env",  "OAUTH_REDIRECT_URI",  "Redirect URI"),
    ]

    # Validação antecipada de TODOS os campos obrigatórios
    # Isso garante mensagens de erro claras antes de criar o client
    missing_fields = []
    resolved_values = {}

    for config_key, default_env_var, description in required_fields:
        env_var = auth_config.get(config_key, default_env_var)
        value = os.getenv(env_var)
        if not value:
            missing_fields.append(f"  - {description}: variável '{env_var}' não definida")
        else:
            resolved_values[config_key] = value

    # Se há campos faltando, relança TODOS de uma vez (fail-fast completo)
    if missing_fields:
        error_msg = (
            f"Configuração OAuth2 incompleta. "
            f"Variáveis de ambiente faltando:\n"
            + "\n".join(missing_fields)
            + "\nVerifique o arquivo .env do tenant."
        )
        raise ConfigurationError(error_msg)

    # Monta o caminho do cache de tokens usando o client_id
    # Isso garante que cada client OAuth2 tem seu próprio arquivo de cache
    client_id = resolved_values["client_id_env"]
    new_cache_path = Path(f".secrets/oauth2_tokens_{client_id}.json")

    # Migração automática: se o arquivo antigo (bling_) existir e o novo não, renomeia
    old_cache_path = Path(f".secrets/bling_tokens_{client_id}.json")
    if old_cache_path.exists() and not new_cache_path.exists():
        old_cache_path.rename(new_cache_path)
        log.info(f"📦 Migrado cache de tokens: {old_cache_path.name} → {new_cache_path.name}")

    token_cache_path = str(new_cache_path)

    # Resolve campos opcionais (scope pode não ser necessário)
    scope = os.getenv(auth_config.get("scope_env", "OAUTH_SCOPE"), "")

    log.debug(
        f"Criando OAuth2Client para client_id={client_id[:8]}... "
        f"(token_url={resolved_values['token_url_env'][:30]}...)"
    )

    return OAuth2Client(
        token_url=resolved_values["token_url_env"],
        client_id=client_id,
        client_secret=resolved_values["client_secret_env"],
        redirect_uri=resolved_values["redirect_uri_env"],
        scope=scope,
        cache_path=token_cache_path,
    )


def _create_api_key_client(auth_config: dict):
    """
    Cria uma instância do ApiKeyClient a partir do dict de config do job.

    Lê a API Key de uma variável de ambiente.
    Suporta envio via header HTTP ou query string.

    Args:
        auth_config: Dict com os campos de configuração da API Key.

    Returns:
        ApiKeyClient configurado e pronto para uso.

    Raises:
        ConfigurationError: Se a variável de ambiente não está definida.
    """
    from core.auth.api_key_client import ApiKeyClient

    # Campo obrigatório: key_env
    key_var = auth_config.get("key_env", "API_KEY")
    api_key = os.getenv(key_var)
    if not api_key:
        raise ConfigurationError(
            f"Configuração API Key incompleta.\n"
            f"  - Variável '{key_var}' não definida.\n"
            f"  - Verifique o arquivo .env do tenant."
        )

    # Campos opcionais com fallbacks
    header_name = auth_config.get("header_name", "X-API-Key")
    send_as = auth_config.get("send_as", "header")
    key_prefix = auth_config.get("key_prefix", "")

    # Validação de send_as
    if send_as not in ("header", "query"):
        raise ConfigurationError(
            f"Configuração API Key inválida: send_as='{send_as}'. "
            f"Use 'header' ou 'query'."
        )

    masked_key = api_key[:4] + "..." + api_key[-4:] if len(api_key) > 8 else "****"
    log.debug(f"Criando ApiKeyClient (key: {masked_key}, header: {header_name})")

    return ApiKeyClient(
        api_key=api_key,
        header_name=header_name,
        send_as=send_as,
        key_prefix=key_prefix
    )


def _create_basic_auth_client(auth_config: dict):
    """
    Cria uma instância do BasicAuthClient a partir do dict de config do job.

    Lê username e password de variáveis de ambiente.
    Gera o header Authorization: Basic base64(user:pass).

    Args:
        auth_config: Dict com os campos de configuração do Basic Auth.

    Returns:
        BasicAuthClient configurado e pronto para uso.

    Raises:
        ConfigurationError: Se username ou password não estão definidos.
    """
    from core.auth.basic_auth_client import BasicAuthClient

    # Campos obrigatórios: username_env e password_env
    user_var = auth_config.get("username_env", "BASIC_AUTH_USER")
    pass_var = auth_config.get("password_env", "BASIC_AUTH_PASS")

    username = os.getenv(user_var)
    password = os.getenv(pass_var)

    # Validação de TODOS os campos obrigatórios (fail-fast)
    missing_fields = []
    if not username:
        missing_fields.append(f"  - Username: variável '{user_var}' não definida")
    if not password:
        missing_fields.append(f"  - Password: variável '{pass_var}' não definida")

    if missing_fields:
        raise ConfigurationError(
            f"Configuração Basic Auth incompleta.\n"
            + "\n".join(missing_fields)
            + "\nVerifique o arquivo .env do tenant."
        )

    log.debug(f"Criando BasicAuthClient (user: {username})")

    return BasicAuthClient(username=username, password=password)

