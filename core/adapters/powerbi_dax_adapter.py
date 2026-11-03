from __future__ import annotations
import logging
from datetime import date
from typing import Dict, Optional

import requests
import pandas as pd

from core.errors.exceptions import DataExtractionError, ConfigurationError
from core.auth.base import BaseAuthClient

log = logging.getLogger(__name__)

POWERBI_API_BASE = "https://api.powerbi.com/v1.0/myorg"


class PowerBIDaxAdapter:
    """
    Adapter para extrair valores de medidas DAX já existentes no modelo
    semântico publicado no Power BI Service, via API REST "Execute Queries".

    Diferente do DatabaseSourceAdapter (que roda SQL cru no DW), este adapter
    reaproveita a lógica de negócio JÁ VALIDADA no Power BI (as 276 medidas
    documentadas em '_Medidas') — não recalcula nada, apenas consulta o valor
    já pronto. Isso garante que os números do relatório automatizado nunca
    divergem do painel que a Diretoria já usa.

    Segue o mesmo contrato dos demais adapters (extract_raw() -> pd.DataFrame),
    então pode ser plugado num Job do pipeline como qualquer outro (type='api',
    type='db', etc.) ou usado de forma avulsa pelo módulo de geração de relatório.

    Uso típico (dict de KPIs -> referência da medida DAX):
        kpis = {
            "Receita Total": "[Faturamento]",
            "Despesas Total": "[Despesas Total]",
            "Margem Liquida": "[% | Margem Líquida]",
        }
        adapter = PowerBIDaxAdapter(
            workspace_id="...",   # tenants/<CLIENTE>/config/config.json -> powerbi.workspace_id
            dataset_id="...",     # tenants/<CLIENTE>/config/config.json -> powerbi.dataset_id
            kpis=kpis,
            auth_client=auth_client,  # core.auth.factory.create_auth_client(...)
        )
        df = adapter.extract_raw()
        # df: colunas ['kpi', 'valor']
    """

    def __init__(
        self,
        workspace_id: str,
        dataset_id: str,
        kpis: Dict[str, str],
        auth_client: BaseAuthClient,
        timeout: int = 30,
        date_column: str = "'Dim Tempo'[DataCompleta]",
    ):
        if not workspace_id or not dataset_id:
            raise ConfigurationError(
                "PowerBIDaxAdapter: workspace_id e dataset_id são obrigatórios "
                "(configure em PBI_WORKSPACE_ID / PBI_DATASET_ID no .env do tenant)."
            )
        if not kpis:
            raise ConfigurationError(
                "PowerBIDaxAdapter: dicionário 'kpis' vazio — nada para consultar."
            )

        self.workspace_id = workspace_id
        self.dataset_id = dataset_id
        self.kpis = kpis
        self.auth_client = auth_client
        self.timeout = timeout
        # Coluna de data usada para filtrar o período (ajustável por tabela fato,
        # já que tabelas diferentes podem ter papéis de data diferentes ativos).
        self.date_column = date_column

    def _build_dax_query(self, periodo: Optional[tuple[date, date]] = None) -> str:
        """
        Monta uma única consulta DAX combinando todos os KPIs pedidos numa
        única linha (EVALUATE ROW), para minimizar o número de chamadas à API.

        Se 'periodo' for informado (data_inicio, data_fim), envolve a consulta
        num CALCULATETABLE com DATESBETWEEN — essencial para qualquer relatório
        mensal/semanal, já que sem filtro a medida soma o histórico inteiro.

        Power BI Pro/PPU tem limite de 40 requisições/minuto por usuário —
        combinar N medidas numa só chamada evita esbarrar nesse limite conforme
        o número de KPIs por módulo crescer.
        """
        colunas = ",\n    ".join(
            f'"{nome}", {medida}' for nome, medida in self.kpis.items()
        )
        row_expr = f"ROW(\n    {colunas}\n)"

        if periodo is None:
            return f"EVALUATE\n{row_expr}"

        inicio, fim = periodo
        filtro = (
            f"DATESBETWEEN({self.date_column}, "
            f"DATE({inicio.year},{inicio.month},{inicio.day}), "
            f"DATE({fim.year},{fim.month},{fim.day}))"
        )
        return f"EVALUATE\nCALCULATETABLE(\n    {row_expr},\n    {filtro}\n)"

    def extract_raw(self, periodo: Optional[tuple[date, date]] = None) -> pd.DataFrame:
        """
        Executa a consulta DAX combinada e retorna um DataFrame no formato
        longo (uma linha por KPI): colunas ['kpi', 'valor'].

        Args:
            periodo: Tupla opcional (data_inicio, data_fim) para filtrar o
                     período. Sem isso, a consulta soma o histórico inteiro —
                     use apenas para KPIs que já são naturalmente acumulados
                     (ex: "SKUs Ativos"), nunca para KPIs de fluxo (receita,
                     despesa, pedidos) sem querer.

        Raises:
            DataExtractionError: Se a API retornar erro ou resposta em formato
                                  inesperado.
        """
        token = self.auth_client.ensure_access_token()
        dax_query = self._build_dax_query(periodo)

        url = (
            f"{POWERBI_API_BASE}/groups/{self.workspace_id}"
            f"/datasets/{self.dataset_id}/executeQueries"
        )
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        body = {
            "queries": [{"query": dax_query}],
            "serializerSettings": {"includeNulls": True},
        }

        log.info(f"📊 Consultando {len(self.kpis)} KPI(s) via Power BI Execute Queries...")
        log.debug(f"DAX enviado:\n{dax_query}")

        try:
            response = requests.post(url, headers=headers, json=body, timeout=self.timeout)
            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            msg = f"Falha na chamada Execute Queries: {e}"
            if e.response is not None:
                msg += f" | Resposta: {e.response.text}"
            raise DataExtractionError(msg) from e

        try:
            payload = response.json()
            linha = payload["results"][0]["tables"][0]["rows"][0]
        except (KeyError, IndexError, ValueError) as e:
            raise DataExtractionError(
                f"Resposta da API em formato inesperado: {response.text}"
            ) from e

        # Colunas criadas via ROW("Nome", ...) voltam como "[Nome]" (com colchetes).
        # Tentamos os dois formatos para não quebrar se a API mudar o comportamento.
        registros = []
        for nome_kpi in self.kpis:
            valor = linha.get(f"[{nome_kpi}]", linha.get(nome_kpi))
            registros.append({"kpi": nome_kpi, "valor": valor})

        df = pd.DataFrame(registros)
        log.info(f"✅ {len(df)} KPI(s) extraído(s) com sucesso.")
        return df
