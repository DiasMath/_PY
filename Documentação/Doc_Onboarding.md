# 📖 Playbook de Engenharia: Onboarding de Novo Cliente (Tenant)

## 1. Visão Geral
Este documento detalha o Procedimento Operacional Padrão (SOP) para incluir um novo cliente no ecossistema de dados. Nossa arquitetura é **Multi-Tenant**, o que significa que cada cliente possui suas configurações, credenciais e regras de negócio isoladas dentro do diretório `tenants/`.

---

## 2. Passo a Passo: Criação da Estrutura

Para este guia, assumiremos que fechamos contrato com um novo cliente chamado **NOVA_EMPRESA**.

### Passo 2.1: Estrutura de Diretórios
Navegue até a pasta raiz do projeto e crie a seguinte árvore de diretórios:

```text
tenants/
└── NOVA_EMPRESA/
    ├── config/
        ├── .env              # Variáveis de ambiente deste cliente
        └── .gitkeep
    ├── data/             # Pasta para arquivos estáticos locais    (CSV, Excel) ou temporários
        └── .gitkeep
    ├── pipelines/        # Onde reside a lógica de ETL do cliente
        ├── __init__.py
        ├── jobs.py       # Orquestração das chamadas
        └── mappings.py   # Contratos de dados e traduções

Passo 2.2: Configuração do .env interno
Crie o arquivo tenants/NOVA_EMPRESA/config/.env. Aqui ficarão os tokens da API e as credenciais do Banco de Dados (Staging) deste cliente específico.

Exemplo com OAuth2:
```bash
# tenants/NOVA_EMPRESA/config/.env

# IDENTIFICAÇÃO
TENANT_ID=NOVA_EMPRESA

# CREDENCIAIS DE BANCO DE DADOS (Staging Area do Cliente)
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root_nova_empresa
DB_PASS=senha_super_segura_123
DB_NAME=stg_nova_empresa

# CREDENCIAIS OAUTH2 (Bling, Tiny, etc)
OAUTH_CLIENT_ID=seu_client_id_aqui
OAUTH_CLIENT_SECRET=seu_client_secret_aqui
OAUTH_TOKEN_URL=https://api.erp-cliente.com.br/oauth/token
OAUTH_REDIRECT_URI=http://localhost:8000/callback
```

Exemplo com API Key:
```bash
# tenants/NOVA_EMPRESA/config/.env

# IDENTIFICAÇÃO
TENANT_ID=NOVA_EMPRESA

# CREDENCIAIS DE BANCO DE DADOS
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root_nova_empresa
DB_PASS=senha_super_segura_123
DB_NAME=stg_nova_empresa

# CREDENCIAIS DE API (API Key)
API_INTERNA_KEY=sua_chave_api_aqui_123456
```

Exemplo com Basic Auth:
```bash
# tenants/NOVA_EMPRESA/config/.env

# IDENTIFICAÇÃO
TENANT_ID=NOVA_EMPRESA

# CREDENCIAIS DE BANCO DE DADOS
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root_nova_empresa
DB_PASS=senha_super_segura_123
DB_NAME=stg_nova_empresa

# CREDENCIAIS DE API (Basic Auth)
API_LEGADA_USER=meu_usuario
API_LEGADA_PASS=minha_senha_segura
```

### Passo 2.3: Configuração do Power BI

Adicione as variáveis de ambiente do Power BI no `.env` do tenant:

```bash
# tenants/NOVA_EMPRESA/config/.env

# ============================ POWER BI ============================ #
PBI_WORKSPACE_ID=xxx-xxx-xxx
PBI_DATASET_ID=yyy-yyy-yyy
```

**Observação**: As credenciais de autenticação do Power BI (`PBI_CLIENT_ID`, `PBI_CLIENT_SECRET`, `PBI_TENANT_ID`) ficam no `.env` global, pois são compartilhadas entre todos os tenants. Já os IDs de workspace e dataset são específicos de cada tenant.

### Passo 2.4: Executar Setup Inicial no DW

Execute o script `spSetup_InicialCliente` no banco de dados do cliente:

```sql
USE NOVA_EMPRESA_DW;
CALL spSetup_InicialCliente('2020-01-01', '2030-12-31');
```

Este script cria automaticamente:
- Tabela de Layout da DRE (`tbDimLayoutDRE`)
- Tabela Dimensão Tempo (`tbDimTempo`)
- Tabela de Log de Execuções (`tbInfra_LogCargaExecucao`)
- Tabela de Log de Erros (`tbInfra_LogCargaErros`)

3. Implementação das Regras de Negócio
Agora vamos criar as regras no diretório pipelines/. Vamos exemplificar dois cenários comuns:

Extração via API: Busca de Clientes.

Extração via Arquivo (File): Carga de uma planilha local de Metas de Vendas CSV.

Passo 3.1: Criando os Contratos em mappings.py
Crie e edite tenants/NOVA_EMPRESA/pipelines/mappings.py.

Python
# tenants/NOVA_EMPRESA/pipelines/mappings.py

from dataclasses import dataclass, field
from typing import Dict, List, Optional

@dataclass
class MappingSpec:
    src_to_tgt: Dict[str, str]
    key_cols: List[str]
    validation_rules: Dict[str, Dict] = field(default_factory=dict)
    # ... (outros parâmetros padrão do seu motor omitidos para brevidade)

MAPPINGS = {
    # ==========================================
    # MAPEAMENTO 1: CLIENTES VIA API REST
    # ==========================================
    "map_api_clientes": MappingSpec(
        src_to_tgt={
            "id_cliente": "CodCliente",
            "razao_social": "NomeRazaoSocial",
            "documento.cnpj": "CNPJ",
            "status": "Situacao",
        },
        key_cols=["CodCliente"],   
        validation_rules={
            "CodCliente": {"nullable": False, "unique": True},
            "CNPJ": {"nullable": False}
        }               
    ),

    # ==========================================
    # MAPEAMENTO 2: METAS VIA ARQUIVO PLANO (CSV)
    # ==========================================
    "map_file_metas_vendas": MappingSpec(
        src_to_tgt={
            "Mês/Ano": "Competencia",
            "Vendedor ID": "CodVendedor",
            "Valor Meta R$": "ValorMeta",
        },
        key_cols=["Competencia", "CodVendedor"], # Chave composta para evitar duplicar meta do mês  
        validation_rules={
            "Competencia": {"nullable": False},
            "CodVendedor": {"nullable": False},
        }               
    ),
}
Passo 3.2: Criando as Tarefas em jobs.py
O arquivo jobs.py diz ao motor Python principal como executar as extrações definidas no mapeamento.
Crie e edite tenants/NOVA_EMPRESA/pipelines/jobs.py.

```python
# tenants/NOVA_EMPRESA/pipelines/jobs.py

from typing import List, Dict, Any
import os
from core.models import Job

# 1. Configurações Globais do Tenant (Reutilizáveis)

# Configuração de Autenticação via API Key (via header)
API_AUTH_CONFIG: Dict[str, Any] = {
    "kind": "api_key",
    "key_env": "API_INTERNA_KEY",          # Nome da var no .env
    "header_name": "X-API-Key",            # Opcional
    "send_as": "header",                   # Padrão
}

# Configuração de Paginação
PAGING_CONFIG: Dict[str, Any] = {
    "mode": "page",
    "page_param": "pagina",
    "size_param": "limite",
    "size": 100,
}

# 2. Lista de Execução (Pipeline)
JOBS: List[Job] = [
    
    # ==========================================
    # JOB 1: EXTRAÇÃO TIPO API (Ex: Clientes)
    # ==========================================
    Job(
        name="Carga STG API Clientes",
        map_id="map_api_clientes",          # Referência ao MappingSpec (contrato de dados)
        type="api",                         # Motor de extração HTTP
        db_name="DB_STG_NAME",              # Variável do banco no .env
        table="tbSTG_ERP_Clientes",         # Tabela destino no MySQL
        endpoint="clientes",                # Rota da API
        auth=API_AUTH_CONFIG,               # Injeta a configuração de autenticação
        paging=PAGING_CONFIG,               # Injeta a regra de paginação
        data_path="data",                   # Onde buscar a lista no JSON de retorno
        requests_per_minute=100,            # Controle de Rate Limit (Evita bloqueio 429)
        truncate=True                       # Full Load: Limpa a tabela antes de inserir
    ),

    # ==========================================
    # JOB 2: EXTRAÇÃO TIPO API COM CARGA INCREMENTAL (Ex: Notas Fiscais)
    # ==========================================
    # Exemplo avançado utilizando a matriz de parâmetros e carga incremental.
    Job(
        name="Carga STG API Notas Fiscais",
        map_id="map_api_notas_fiscais",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_ERP_NotasFiscais",
        endpoint="notas-fiscais",
        auth=API_AUTH_CONFIG,
        paging=PAGING_CONFIG,
        data_path="data",
        requests_per_minute=100,
        truncate=False,                     # Carga Incremental não faz Truncate
        
        # Parâmetros base da requisição
        params={
            "dataEmissaoInicial": "2026-01-01",
        },
        # Param Matrix: O motor fará um loop para cada situação listada
        param_matrix={
            "situacao": [1, 2, 3] # Ex: 1-Emitida, 2-Cancelada, 3-Devolvida
        },
        # Lógica de atualização inteligente para buscar apenas os últimos X dias
        incremental_config={
            "enabled": True,
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
            "days_to_load": 30
        }
    ),

    # ==========================================
    # JOB 3: EXTRAÇÃO TIPO FILE (Ex: Arquivo CSV Local)
    # ==========================================
    Job(
        name="Carga STG Arquivo Metas de Vendas",
        map_id="map_file_metas_vendas",
        type="file",                        # Motor de extração de arquivos planos
        db_name="DB_STG_NAME",
        table="tbSTG_CSV_Metas",
        file="tenants/NOVA_EMPRESA/data/metas_vendas.csv", # Caminho físico do arquivo
        delimiter=";",                      # Delimitador do CSV
        truncate=True
    ),

    # ==========================================
    # JOB 4: EXTRAÇÃO TIPO API COM INCREMENTAL E FULL LOAD DOMINICAL
    # ==========================================
    Job(
        name="Carga STG API Notas Fiscais",
        map_id="map_api_notas_fiscais",
        type="api",
        db_name="DB_STG_NAME",
        table="tbSTG_ERP_NotasFiscais",
        endpoint="notas-fiscais",
        auth=API_AUTH_CONFIG,
        paging=PAGING_CONFIG,
        data_path="data",
        requests_per_minute=100,
        
        # O Truncate padrão fica False, pois no dia a dia fazemos UPSERT/MERGE
        truncate=False,                     
        
        # Parâmetros base da requisição (Filtros padrão da API)
        params={
            "dataEmissaoInicial": "2026-01-01",
        },
        
        # Param Matrix: O motor fará um loop para cada situação listada
        param_matrix={
            "situacao": [1, 2, 3] # Ex: 1-Emitida, 2-Cancelada, 3-Devolvida
        },
        
        # ================= CARGA DIÁRIA (SEG A SÁB) =================
        # Busca apenas as notas que foram emitidas ou alteradas nos últimos 30 dias.
        incremental_config={
            "enabled": True,
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
            "days_to_load": 30 
        },
        
        # ================= CARGA DE INTEGRIDADE (DOMINGOS) =================
        # Ignora o incremental, limpa a tabela e busca todo o histórico ano a ano.
        full_load_config={
            "weekday": 6,          # 6 = Domingo (O motor só ativa isso neste dia da semana)
            "truncate": True,      # Limpa a tabela Staging inteira para evitar lixo legado
            "years": [2024, 2025, 2026, 2027], # Matriz de anos para quebrar a extração e não estourar o limite da API
            "date_param_start": "dataEmissaoInicial",
            "date_param_end": "dataEmissaoFinal",
        }
    ),
]

# 3. Definição das Procedures de Processamento (Pós-Carga)
# Executadas no banco de dados após a extração dos Jobs.
PROC_GRP_GERAL = [ 
    {"name": "spCarga_DW_NovaEmpresa", "sql": "spCarga_DW_NovaEmpresa", "use_out_params": False} 
]
PROCS = [ PROC_GRP_GERAL ]
]

4. Checklist Final de Deploy
Antes de acionar o Orquestrador (ex: main.py) para este cliente, verifique:

[ ] A pasta do cliente possui o __init__.py dentro de pipelines/ para que o Python a reconheça como módulo.

[ ] O .env contém todas as variáveis exigidas pelos conectores de banco e API.

[ ] As variáveis PBI_WORKSPACE_ID e PBI_DATASET_ID foram adicionadas ao .env do tenant.

[ ] O script spSetup_InicialCliente foi executado no banco DW do cliente.

[ ] Caso use type="file", o arquivo físico existe na pasta data/.

[ ] Todos os map_id referenciados no jobs.py existem e estão importados corretamente a partir de mappings.py.
```
