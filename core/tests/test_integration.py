"""
Testes de Integração - Usam dados reais do .env do cliente
Estes testes executam cenários reais contra:
- API do Bling (paginação, retry, parent-child)
- Database (queries reais)
- Retry behavior
Testar:
    python core/tests/run_tests.py LOJAJUNTOS --test integration
"""
from __future__ import annotations
import os
import sys
import time
import tempfile
from pathlib import Path
import requests
import threading

def print_flush(*args, **kwargs):
    """Print com flush forçado para aparecer imediatamente."""
    print(*args, **kwargs)
    sys.stdout.flush()
import signal
import threading

def print_flush(*args, **kwargs):
    """Print com flush forçado para aparecer imediatamente."""
    print(*args, **kwargs)
    sys.stdout.flush()

# Timeout wrapper para Windows (signal.SIGALRM não funciona no Windows)
def run_with_timeout(func, timeout_seconds=60):
    result = [None]
    error = [None]
    
    def target():
        try:
            result[0] = func()
        except Exception as e:
            error[0] = e
    
    thread = threading.Thread(target=target)
    thread.daemon = True
    thread.start()
    thread.join(timeout_seconds)
    
    if thread.is_alive():
        raise TimeoutError(f"Timeout de {timeout_seconds}s excedido")
    if error[0]:
        raise error[0]
    return result[0]

# Garante path para imports absolutos
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))
from core.tests.test_utils import load_test_envs
from core.adapters.api_adapter import APISourceAdapter, _RateLimiter
from core.adapters.db_adapter import DatabaseSourceAdapter
def run_integration_tests(client_id: str) -> bool:
    """
    Orquestrador principal dos testes de integração.
    Executa todos os testes e retorna bool para o run_tests.py.
    """
    print(f"\n{'='*60}")
    print(f"🔄 [INTEGRATION] Testes de Integração para {client_id}")
    print(f"{'='*60}")
    
    load_test_envs(client_id)
    
    print("\n📋 Executando testes...")
    print("-" * 40)
    
    print("1️⃣  API Pagination...")
    result1 = test_api_pagination()
    print(f"   Resultado: {'✅ PASSOU' if result1 else '❌ FALHOU'}")
    print()
    
    print("2️⃣  API Row Limit...")
    result2 = test_api_row_limit()
    print(f"   Resultado: {'✅ PASSOU' if result2 else '❌ FALHOU'}")
    print()
    
    print("3️⃣  API Param Matrix...")
    result3 = test_api_param_matrix()
    print(f"   Resultado: {'✅ PASSOU' if result3 else '❌ FALHOU'}")
    print()
    
    print("4️⃣  API Retry Behavior...")
    result4 = test_api_retry_behavior()
    print(f"   Resultado: {'✅ PASSOU' if result4 else '❌ FALHOU'}")
    print()
    
    print("5️⃣  Database Query...")
    result5 = test_db_query()
    print(f"   Resultado: {'✅ PASSOU' if result5 else '❌ FALHOU'}")
    print()
    
    print("6️⃣  Parent-Child Sync...")
    result6 = test_parent_child_sync()
    print(f"   Resultado: {'✅ PASSOU' if result6 else '❌ FALHOU'}")
    print()
    
    print("7️⃣  Rate Limiting...")
    result7 = test_rate_limiting()
    print(f"   Resultado: {'✅ PASSOU' if result7 else '❌ FALHOU'}")
    print("-" * 40)
    
    results = {
        "API Pagination": result1,
        "API Row Limit": result2,
        "API Param Matrix": result3,
        "API Retry Behavior": result4,
        "Database Query": result5,
        "Parent-Child Sync": result6,
        "Rate Limiting": result7,
    }
    
    passed = sum(1 for v in results.values() if v)
    total = len(results)
    
    print(f"\n{'='*60}")
    print(f"📊 Resultado: {passed}/{total} passaram")
    print(f"{'='*60}")
    
    return passed == total
def test_api_pagination() -> bool:
    """
    Testa paginação real da API.
    Usa TEST_API_ENDPOINT e TEST_API_PAGE_SIZE do .env.
    """
    print("\n📡 [TEST] API Pagination...")
    
    endpoint = os.getenv("TEST_API_ENDPOINT", "produtos")
    page_size = int(os.getenv("TEST_API_PAGE_SIZE", 50))
    paging_mode = os.getenv("TEST_PAGINATION_MODE", "page")
    data_path = os.getenv("TEST_API_DATA_PATH", "data")
    row_limit = int(os.getenv("TEST_API_ROW_LIMIT", 100))
    
    paging_config = {
        "mode": paging_mode,
        "page_param": os.getenv("TEST_PAGINATION_PAGE_PARAM", "page"),
        "size_param": os.getenv("TEST_PAGINATION_SIZE_PARAM", "limit"),
        "size": page_size,
        "start_page": int(os.getenv("TEST_PAGINATION_START_PAGE", 1))
    }
    
    client_id = os.getenv("OAUTH_CLIENT_ID", os.getenv("BLING_CLIENT_ID"))
    token_file = f".secrets/oauth2_tokens_{client_id}.json"
    
    print(f"   -> Endpoint: {endpoint}")
    print(f"   -> Data path: {data_path}")
    print(f"   -> Token file: {token_file}")
    
    try:
        print_flush("   -> Criando APISourceAdapter...")
        adapter = APISourceAdapter(
            endpoint=endpoint,
            paging=paging_config,
            data_path=data_path,
            max_passes=1,
            row_limit=row_limit,
            auth={
                "kind": "oauth2_generic",
                "token_url_env": "OAUTH_TOKEN_URL",
                "client_id_env": "OAUTH_CLIENT_ID",
                "client_secret_env": "OAUTH_CLIENT_SECRET",
                "redirect_uri_env": "OAUTH_REDIRECT_URI"
            }
        )
        print_flush("   -> Adapter criado, chamando extract_raw()...")
        
        def do_extract():
            return adapter.extract_raw()
        
        try:
            data = run_with_timeout(do_extract, timeout_seconds=60)
            print_flush("   -> extract_raw() completou!")
        except TimeoutError as e:
            print_flush(f"   ⏰ TIMEOUT! O teste travou por mais de 60s: {e}")
            return False
        
        if len(data) > 0:
            print(f"   ✅ OK: Retornou {len(data)} registros")
            return True
        else:
            print(f"   ⚠️ AVISO: API retornou 0 registros (verificar endpoint)")
            return True  # Não é erro, pode não ter dados
            
    except Exception as e:
        print(f"   ❌ FALHA: {str(e)}")
        import traceback
        traceback.print_exc()
        return False
def test_api_row_limit() -> bool:
    """
    Testa row_limit com API real.
    Usa TEST_API_ROW_LIMIT do .env.
    """
    print("\n📡 [TEST] API Row Limit...")
    
    endpoint = os.getenv("TEST_API_ENDPOINT", "produtos")
    row_limit = int(os.getenv("TEST_API_ROW_LIMIT", 10))
    page_size = int(os.getenv("TEST_API_PAGE_SIZE", 50))
    
    paging_config = {
        "mode": "page",
        "page_param": "page",
        "size_param": "limit",
        "size": page_size,
        "start_page": 1
    }
    
    try:
        adapter = APISourceAdapter(
            endpoint=endpoint,
            paging=paging_config,
            row_limit=row_limit,
            auth={
                "kind": "oauth2_generic",
                "token_url_env": "OAUTH_TOKEN_URL",
                "client_id_env": "OAUTH_CLIENT_ID",
                "client_secret_env": "OAUTH_CLIENT_SECRET",
                "redirect_uri_env": "OAUTH_REDIRECT_URI"
            }
        )
        
        data = adapter.extract_raw()
        
        if len(data) <= row_limit:
            print(f"   ✅ OK: Retornou {len(data)} (limit={row_limit})")
            return True
        else:
            print(f"   ❌ FALHA: Retornou {len(data)} > limit={row_limit}")
            return False
            
    except Exception as e:
        print(f"   ❌ FALHA: {str(e)}")
        import traceback
        traceback.print_exc()
        return False
def test_api_param_matrix() -> bool:
    """
    Testa param_matrix com API real.
    Crucia múltiplas combinações de parâmetros.
    """
    print("\n📡 [TEST] API Param Matrix...")
    
    # Exemplo: testar múltiplas situações
    param_matrix = {"situacao": [1, 2]}
    
    try:
        adapter = APISourceAdapter(
            endpoint=os.getenv("TEST_API_ENDPOINT", "produtos"),
            param_matrix=param_matrix,
            max_passes=1,
            auth={
                "kind": "oauth2_generic",
                "token_url_env": "OAUTH_TOKEN_URL",
                "client_id_env": "OAUTH_CLIENT_ID",
                "client_secret_env": "OAUTH_CLIENT_SECRET",
                "redirect_uri_env": "OAUTH_REDIRECT_URI"
            }
        )
        
        data = adapter.extract_raw()
        
        print(f"   ✅ OK: param_matrix executou (result={len(data)} registros)")
        return True
        
    except Exception as e:
        print(f"   ❌ FALHA: {str(e)}")
        return False
def test_api_retry_behavior() -> bool:
    """
    Testa comportamento de retry com mock de falha.
    Simula erro 500 e verifica que faz retry.
    """
    print("\n📡 [TEST] API Retry Behavior...")
    
    from unittest.mock import Mock
    
    fail_count = [0]
    
    def mock_http_get_fails_twice(*args, **kwargs):
        fail_count[0] += 1
        if fail_count[0] <= 2:
            mock_resp = Mock(spec=requests.Response)
            mock_resp.status_code = 500
            mock_resp.raise_for_status.side_effect = requests.exceptions.HTTPError("500 Server Error")
            return mock_resp
        else:
            mock_resp = Mock(spec=requests.Response)
            mock_resp.status_code = 200
            mock_resp.raise_for_status = Mock()
            return mock_resp
    
    try:
        adapter = APISourceAdapter(
            endpoint="test",
            _http_get=mock_http_get_fails_twice
        )
        
        limiter = _RateLimiter(requests_per_minute=None)
        result = adapter._make_request("https://test.com/api", {}, limiter)
        
        if result.status_code == 200 and fail_count[0] == 3:
            print(f"   ✅ OK: Retry funcionou ({fail_count[0]} tentativas)")
            return True
        else:
            print(f"   ❌ FALHA: Retry não funcionou como esperado")
            return False
            
    except Exception as e:
        print(f"   ❌ FALHA: {str(e)}")
        return False
def test_db_query() -> bool:
    """
    Testa DatabaseSourceAdapter com query real.
    Usa TEST_DB_QUERY e TEST_DB_URL do .env.
    """
    print("\n🗄️  [TEST] Database Query...")
    
    db_url = os.getenv("TEST_DB_URL", "sqlite:///:memory:")
    query = os.getenv("TEST_DB_QUERY", "SELECT 1 as test")
    
    try:
        adapter = DatabaseSourceAdapter(
            source_url=db_url,
            query=query
        )
        
        result = adapter.extract_raw()
        
        if len(result) > 0:
            print(f"   ✅ OK: Query executou ({len(result)} linhas)")
            return True
        else:
            print(f"   ⚠️ AVISO: Query retornou 0 linhas")
            return True
            
    except Exception as e:
        print(f"   ❌ FALHA: {str(e)}")
        return False
# ============================================================
# Testes Avançados (opcionais - comentar se não usar)
# ============================================================
def test_parent_child_sync() -> bool:
    """
    Testa parent-child sync (ex: produtos -> estoques/saldos).
    O parent busca os produtos e o child busca os estoques injetando os IDs.
    """
    print("\n🔗 [TEST] Parent-Child Sync...")
    
    parent_endpoint = os.getenv("TEST_PARENT_ENDPOINT", "produtos")
    child_endpoint = os.getenv("TEST_CHILD_ENDPOINT", "estoques/saldos")
    chunk_size = int(os.getenv("TEST_PARENT_CHUNK_SIZE", 50))
    param_name = os.getenv("TEST_CHILD_PARAM_NAME", "idsProdutos[]")
    inject_as = os.getenv("TEST_CHILD_INJECT_AS", "param")
    
    try:
        adapter = APISourceAdapter(
            endpoint=child_endpoint,
            parent_sync={
                "endpoint": parent_endpoint,
                "url_param_field": "id",
                "chunk_size": chunk_size,
                "param_name": param_name,
                "inject_as": inject_as
            },
            row_limit=5,
            auth={
                "kind": "oauth2_generic",
                "token_url_env": "OAUTH_TOKEN_URL",
                "client_id_env": "OAUTH_CLIENT_ID",
                "client_secret_env": "OAUTH_CLIENT_SECRET",
                "redirect_uri_env": "OAUTH_REDIRECT_URI"
            }
        )
        
        data = adapter.extract_raw()
        
        if len(data) > 0:
            print(f"   ✅ OK: Parent-child executou ({len(data)} registros)")
            # Mostrar primeiro registro como exemplo
            print(f"   -> Exemplo: {data[0]}")
            return True
        else:
            print(f"   ⚠️ AVISO: Retornou 0 registros")
            return True
            
    except Exception as e:
        print(f"   ❌ FALHA: {str(e)}")
        import traceback
        traceback.print_exc()
        return False
def test_rate_limiting() -> bool:
    """
    Testa que rate limiter respeita o delay configurado.
    """
    print("\n⏱️  [TEST] Rate Limiting...")
    
    delay_ms = int(os.getenv("TEST_API_DELAY_BETWEEN_MS", 500))
    
    try:
        limiter = _RateLimiter(requests_per_minute=60)
        
        # 1ª chamada: deve ser imediata (sem espera)
        limiter.wait()
        
        # 2ª chamada: deve esperar ~1 segundo (60 RPM = 1 req/seg)
        start = time.time()
        limiter.wait()
        elapsed = time.time() - start
        
        # Com 60 RPM, delay deve ser ~1 segundo
        if elapsed >= 0.9:
            print(f"   ✅ OK: Rate limiter delays correctly ({elapsed:.2f}s)")
            return True
        else:
            print(f"   ⚠️ AVISO: Delay menor que esperado ({elapsed:.2f}s)")
            return False
            
    except Exception as e:
        print(f"   ❌ FALHA: {str(e)}")
        return False
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python -m core.tests.test_integration CLIENTE")
        sys.exit(1)
    
    client = sys.argv[1]
    success = run_integration_tests(client)
    sys.exit(0 if success else 1)