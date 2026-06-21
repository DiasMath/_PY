"""
conftest.py — Fixtures compartilhadas para testes unitários DataMat.

Este arquivo define fixtures pytest reutilizáveis por todos os módulos de teste
unitário. As fixtures criam objetos mock que simulam dependências externas
(banco de dados, APIs, filesystem) permitindo testes rápidos e isolados.

Fixtures disponíveis:
- mock_job: Job dataclass com campos mínimos para testes
- mock_mapping: MappingSpec simples com src_to_tgt e key_cols
- mock_datamat: Mock do orquestrador DataMat com métodos essenciais
- mock_log: Mock logger com métodos .info/.warning/.error/.critical
"""
import pytest
from unittest.mock import Mock, MagicMock, patch
from core.models import Job


# ============================================================================
# FIXTURE: mock_job
# ============================================================================
@pytest.fixture
def mock_job():
    """
    Cria um Job dataclass com campos mínimos para testes.
    
    Campos obrigatórios preenchidos:
    - name: "Test Job" (para identificação nos logs)
    - type: "file" (tipo mais simples, sem dependências externas)
    - map_id: "test" (chave para lookup no MAPPINGS)
    - db_name: "DB_STG" (variável de env para nome do banco)
    - table: "tbSTG_Test" (tabela destino no MySQL)
    
    Campos opcionais ficam com None/False (defaults do dataclass).
    Atributos dinâmicos (_original_*, _delete_period) NÃO são pré-criados —
    cada teste deve criá-los conforme necessário.
    """
    return Job(
        name="Test Job",
        type="file",
        map_id="test",
        db_name="DB_STG",
        table="tbSTG_Test",
        file="test_data.csv"
    )


# ============================================================================
# FIXTURE: mock_mapping
# ============================================================================
@pytest.fixture
def mock_mapping():
    """
    Cria um MappingSpec simples para testes.
    
    Usa um Mock com atributos que espelham a estrutura real:
    - src_to_tgt: mapeamento fonte->destino (dict)
    - key_cols: colunas-chave para merge (list)
    - date_col: coluna de data para delete por período (str ou None)
    """
    mapping = Mock()
    mapping.src_to_tgt = {"id": "ID", "nome": "Nome", "valor": "Valor"}
    mapping.key_cols = ["ID"]
    mapping.date_col = None
    mapping.compare_cols = None
    mapping.validation_rules = {}
    return mapping


# ============================================================================
# FIXTURE: mock_mapping_with_date
# ============================================================================
@pytest.fixture
def mock_mapping_with_date():
    """
    Cria um MappingSpec com date_col definido.
    
    Usado para testar o cenário onde _delete_period é populado
    durante o incremental_config (quando mapping_spec.date_col existe).
    """
    mapping = Mock()
    mapping.src_to_tgt = {"id": "ID", "data": "DataEmissao", "valor": "Valor"}
    mapping.key_cols = ["ID"]
    mapping.date_col = "DataEmissao"
    mapping.compare_cols = None
    mapping.validation_rules = {}
    return mapping


# ============================================================================
# FIXTURE: mock_datamat
# ============================================================================
@pytest.fixture
def mock_datamat():
    """
    Cria um Mock do orquestrador DataMat com métodos essenciais.
    
    Métodos configurados:
    - run_etl_job(): retorna (job_name, inserted, updated, deleted)
    - export_job_to_excel(): retorna None (side effect only)
    - run_etl_job_extract_only(): retorna DataFrame simples
    - log_etl_error(): retorna None (side effect only)
    
    Todos os métodos podem ser reconfigurados nos testes via:
        mock_datamat.run_etl_job.side_effect = Exception("error")
    """
    dm = Mock()
    # Sucesso padrão: 10 inserts, 5 updates, 0 deletes
    dm.run_etl_job.return_value = ("Test Job", 10, 5, 0)
    dm.export_job_to_excel.return_value = None
    dm.run_etl_job_extract_only.return_value = Mock(head=Mock(return_value=Mock(to_string=Mock(return_value="DataFrame"))))
    dm.log_etl_error.return_value = None
    return dm


# ============================================================================
# FIXTURE: mock_log
# ============================================================================
@pytest.fixture
def mock_log():
    """
    Cria um Mock logger com métodos de log padrão.
    
    Permite verificar se mensagens específicas foram logadas:
        mock_log.info.assert_any_call("mensagem esperada")
    """
    log = Mock()
    log.info = Mock()
    log.warning = Mock()
    log.error = Mock()
    log.critical = Mock()
    return log
