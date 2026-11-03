"""
Teste manual de ponta a ponta: autentica via Client Credentials e consulta
KPIs reais via Power BI Execute Queries, usando o .env real do tenant.

Uso:
    python -m core.tests.check_powerbi_dax LOJAJUNTOS

Requer no .env global (ou do tenant):
    PBI_CLIENT_ID, PBI_CLIENT_SECRET, PBI_TENANT_ID

Requer no config.json do tenant (tenants/<CLIENTE>/config/config.json):
    {
      "powerbi": {
        "workspace_id": "...",
        "dataset_id": "..."
      }
    }
"""
from __future__ import annotations
import os
import sys
import json
from datetime import date
from pathlib import Path

from .test_utils import load_test_envs
from core.auth.factory import create_auth_client
from core.adapters.powerbi_dax_adapter import PowerBIDaxAdapter
from core.env import ROOT_DIR

# KPIs de teste — ajuste os nomes das medidas conforme a aba "Medidas DAX"
# da planilha de documentação (nomes exatos, sem os colchetes aqui).
KPIS_DE_TESTE = {
    "Receita Total (Vendas)": "[Faturamento]",
    "Receita Operacional Liquida (Financeiro)": "[Receita Operacional Líquida]",
    "Lucro Liquido": "[Lucro Líquido]",
    "Despesas Total": "[Despesas Total]",
    "Margem Liquida": "[% | Margem Líquida]",
}

# Filtro de período do teste — ajuste para o mês que você quer comparar
# com o painel. Usamos a coluna de data (DataCompleta) por ser inequívoca,
# em vez de colunas como AnoMes/MesAno cujo formato não confirmamos ainda.
PERIODO_INICIO = date(2026, 8, 1)
PERIODO_FIM = date(2026, 8, 31)


def _build_dax_com_filtro(kpis: dict, inicio: date, fim: date) -> str:
    colunas = ",\n        ".join(f'"{nome}", {medida}' for nome, medida in kpis.items())
    return (
        "EVALUATE\n"
        "CALCULATETABLE(\n"
        f"    ROW(\n        {colunas}\n    ),\n"
        f"    DATESBETWEEN('Dim Tempo'[DataCompleta], "
        f"DATE({inicio.year},{inicio.month},{inicio.day}), "
        f"DATE({fim.year},{fim.month},{fim.day}))\n"
        ")"
    )


def _resolve_powerbi_ids(client_id: str) -> tuple[str | None, str | None, str]:
    """
    Resolve workspace_id/dataset_id checando, nesta ordem:
      1. config.json do tenant -> chave "powerbi" (workspace_id / dataset_id)
      2. Variáveis de ambiente PBI_WORKSPACE_ID / PBI_DATASET_ID
         (mesma convenção de nome de PBI_CLIENT_ID / PBI_TENANT_ID)

    Retorna (workspace_id, dataset_id, origem) para diagnóstico claro.
    """
    config_path = ROOT_DIR / "tenants" / client_id / "config" / "config.json"
    if config_path.exists():
        config = json.loads(config_path.read_text(encoding="utf-8"))
        pbi_config = config.get("powerbi", {})
        ws = pbi_config.get("workspace_id")
        ds = pbi_config.get("dataset_id")
        if ws and ds:
            return ws, ds, "config.json (chave 'powerbi')"

    ws_env = os.getenv("PBI_WORKSPACE_ID")
    ds_env = os.getenv("PBI_DATASET_ID")
    if ws_env and ds_env:
        return ws_env, ds_env, ".env (PBI_WORKSPACE_ID / PBI_DATASET_ID)"

    return None, None, ""


def check_powerbi_dax(client_id: str):
    print(f"🔍 Testando conexão Power BI (Execute Queries) para {client_id}")
    print(f"   Período do filtro: {PERIODO_INICIO} a {PERIODO_FIM}")
    load_test_envs(client_id)

    workspace_id, dataset_id, origem = _resolve_powerbi_ids(client_id)

    if not workspace_id or not dataset_id:
        print(
            "❌ Não encontrei workspace_id/dataset_id em nenhum dos dois lugares:\n"
            "   1. config.json do tenant -> chave 'powerbi': {'workspace_id', 'dataset_id'}\n"
            "   2. Variáveis de ambiente PBI_WORKSPACE_ID / PBI_DATASET_ID no .env\n"
            "   Confira o nome exato usado no seu .env do tenant."
        )
        return

    print(f"   -> workspace_id: {workspace_id}  (via {origem})")
    print(f"   -> dataset_id:   {dataset_id}  (via {origem})")

    try:
        auth_client = create_auth_client({"kind": "oauth2_client_credentials"})
        auth_client.check_health()
    except Exception as e:
        print(f"❌ Falha na autenticação: {e}")
        return

    try:
        adapter = PowerBIDaxAdapter(
            workspace_id=workspace_id,
            dataset_id=dataset_id,
            kpis=KPIS_DE_TESTE,
            auth_client=auth_client,
        )
        # Sobrescreve a query padrão do adapter para incluir o filtro de período.
        # (No adapter de produção, isso deve virar um parâmetro de contexto de filtro
        # em vez de um monkeypatch — aqui é só para o teste manual.)
        adapter._build_dax_query = lambda: _build_dax_com_filtro(
            KPIS_DE_TESTE, PERIODO_INICIO, PERIODO_FIM
        )
        df = adapter.extract_raw()
    except Exception as e:
        print(f"❌ Falha na consulta DAX: {e}")
        return

    print("\n📋 Resultado (com filtro de período):")
    print(df.to_string(index=False))
    print(
        f"\nCompare com um cartão/visual do Power BI filtrado para "
        f"{PERIODO_INICIO.strftime('%m/%Y')}."
    )
    print(
        "Nota: 'Despesas Total' pode vir negativa por convenção contábil "
        "(ver campo FatorSinal em Dim Categoria Financeira) — isso é esperado."
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python -m core.tests.check_powerbi_dax <CLIENTE>")
        sys.exit(1)
    check_powerbi_dax(sys.argv[1])
