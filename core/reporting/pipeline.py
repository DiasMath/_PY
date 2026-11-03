"""
pipeline.py — Liga o PowerBIDaxAdapter ao pptx_builder.

Fluxo: carrega o .env do tenant -> lê reporting_kpis.json -> consulta os
valores reais via API para cada módulo -> monta o dict de dados no formato
que o pptx_builder espera -> gera o .pptx na pasta do cliente.

Esta é a peça que faltava entre "temos a conexão" (core/adapters/powerbi_dax_adapter.py)
e "temos o gerador de slides" (core/reporting/pptx_builder.py).
"""
from __future__ import annotations
import os
import json
import logging
from datetime import date
from typing import Any, Dict, Tuple

from core.env import get_tenant_config_dir, get_client_output_dir, load_tenant_env
from core.errors.exceptions import ConfigurationError
from core.auth.factory import create_auth_client
from core.adapters.powerbi_dax_adapter import PowerBIDaxAdapter
from core.reporting.pptx_builder import build_report

log = logging.getLogger(__name__)


def _load_kpis_config(tenant_id: str) -> Dict[str, Any]:
    path = get_tenant_config_dir(tenant_id) / "reporting_kpis.json"
    if not path.exists():
        raise ConfigurationError(
            f"reporting_kpis.json não encontrado em {path}. "
            f"Crie esse arquivo antes de gerar o relatório."
        )
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _resolve_powerbi_ids() -> Tuple[str, str]:
    ws = os.getenv("PBI_WORKSPACE_ID")
    ds = os.getenv("PBI_DATASET_ID")
    if not ws or not ds:
        raise ConfigurationError(
            "PBI_WORKSPACE_ID / PBI_DATASET_ID não configurados no .env do tenant."
        )
    return ws, ds


def _formatar_valor(valor: Any, formato: str) -> str:
    """
    Formata o valor cru vindo da API segundo o tipo declarado em
    reporting_kpis.json (a API não informa isso — declaramos manualmente).
    """
    if valor is None:
        return "N/D"

    if formato == "moeda":
        return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if formato == "moeda_absoluta":
        # para medidas que vêm negativas por convenção contábil (ex: Despesas Total)
        return f"R$ {abs(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if formato == "percentual":
        return f"{valor:.1%}".replace(".", ",")
    if formato == "numero":
        return f"{int(valor):,}".replace(",", ".")
    if formato == "numero_decimal":
        return f"{valor:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if formato == "texto":
        return str(valor)
    # formato desconhecido — não inventa, mostra cru com aviso no log
    log.warning(f"Formato '{formato}' não reconhecido — exibindo valor cru.")
    return str(valor)


def fetch_module_kpis(
    modulo_config: Dict[str, Any],
    periodo: Tuple[date, date],
    auth_client,
    workspace_id: str,
    dataset_id: str,
) -> list[dict]:
    """
    Consulta os KPIs de um módulo via API e devolve no formato de lista de
    KPI cards que o pptx_builder espera:
        [{"label", "value", "delta", "trend", "status"}, ...]
    """
    kpis_dax = modulo_config["kpis"]
    formatos = modulo_config.get("formatos", {})

    adapter = PowerBIDaxAdapter(
        workspace_id=workspace_id, dataset_id=dataset_id,
        kpis=kpis_dax, auth_client=auth_client,
    )
    df = adapter.extract_raw(periodo=periodo)

    cards = []
    for _, row in df.iterrows():
        nome = row["kpi"]
        valor = row["valor"]
        formato = formatos.get(nome, "texto")
        cards.append({
            "label": nome,
            "value": _formatar_valor(valor, formato),
            "delta": "Fonte: Power BI (API)",
            "trend": "flat",
            "status": "ruim" if valor is None else "ok",
        })
    return cards


def generate_report(
    tenant_id: str,
    periodo_inicio: date,
    periodo_fim: date,
    periodo_pill: str,
    titulo_capa: str = "Desempenho Comercial, Financeiro\ne Operacional",
    periodo_extenso: str | None = None,
) -> str:
    """
    Gera o relatório completo para um tenant, com dados reais do Power BI.

    Só consulta os módulos que já estão "no nível principal" do
    reporting_kpis.json (ou seja, fora de "_pendente_validacao") — módulos
    ainda não validados não entram no relatório automaticamente, evitando
    expor um número que ninguém conferiu ainda.
    """
    log.info(f"🚀 Gerando relatório para {tenant_id} — período {periodo_inicio} a {periodo_fim}")

    load_tenant_env(tenant_id)
    config = _load_kpis_config(tenant_id)
    workspace_id, dataset_id = _resolve_powerbi_ids()
    auth_client = create_auth_client({"kind": "oauth2_client_credentials"})
    auth_client.check_health()

    modulos_validados = {
        nome: cfg for nome, cfg in config.items()
        if not nome.startswith("_")
    }
    if not modulos_validados:
        raise ConfigurationError(
            f"Nenhum módulo validado em reporting_kpis.json para {tenant_id} "
            f"(tudo está em '_pendente_validacao')."
        )

    modulos_data = []
    for nome, modulo_config in modulos_validados.items():
        log.info(f"  📊 Consultando módulo: {nome}")
        kpis = fetch_module_kpis(modulo_config, (periodo_inicio, periodo_fim),
                                   auth_client, workspace_id, dataset_id)
        modulos_data.append({
            "nome": nome.capitalize(),
            "kicker": "Resumo Executivo — dado real (API)",
            "periodo_pill": periodo_pill,
            "kpis": kpis,
            "insight_bottom": {
                "kicker": "Nota de Validação",
                "items": [{
                    "title": "Valores consultados ao vivo —",
                    "desc": f"direto do modelo semântico do Power BI, filtrado para {periodo_pill}.",
                }],
            },
        })

    data = {
        "meta": {
            "titulo_capa": titulo_capa,
            "kicker_capa": "RELATÓRIO EXECUTIVO",
            "periodo_extenso": periodo_extenso or periodo_pill,
            "nome_consultoria": os.getenv("CONSULTORIA_NOME", "NOME DA CONSULTORIA BI"),
        },
        "sumario": [m["nome"] for m in modulos_data],
        "modulos": modulos_data,
    }

    output_dir = get_client_output_dir(tenant_id)
    nome_arquivo = f"relatorio_{periodo_pill.replace('/', '_')}.pptx"
    output_path = output_dir / nome_arquivo

    resultado = build_report(data, str(output_path))
    log.info(f"✅ Relatório gerado: {resultado}")
    return resultado
