"""Adiciona a origem ao log de cargas. Execute antes de publicar o código novo.

Exemplo: python scripts/migrate_execution_origin.py LOJAJUNTOS --manual-id 126
"""

import argparse
import os
import re
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.env import load_tenant_env_sandbox


def identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value or ""):
        raise ValueError("Nome de schema ou tabela inválido")
    return value


def migrate(tenant_id: str, manual_ids: list[int]) -> None:
    cleanup, ok = load_tenant_env_sandbox(tenant_id)
    if not ok:
        raise RuntimeError(f"Ambiente do tenant {tenant_id} indisponível")

    try:
        schema = identifier(os.environ["DB_DW_NAME"])
        table = identifier(os.environ.get("ETL_EXECUTION_LOG_TABLE", "tbInfra_LogCargaExecucao"))
        db_url = os.environ["DB_URL"]
        if "{db}" in db_url:
            db_url = db_url.format(db=schema)
        engine = create_engine(db_url)
        try:
            with engine.connect() as conn:
                columns = conn.execute(text("""
                    SELECT COLUMN_NAME FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = :schema AND TABLE_NAME = :table
                """), {"schema": schema, "table": table}).scalars().all()
            if not columns:
                raise RuntimeError(f"Tabela {schema}.{table} não encontrada")
            if "OrigemExecucao" not in columns:
                with engine.begin() as conn:
                    conn.execute(text(
                        f"ALTER TABLE `{schema}`.`{table}` ADD COLUMN OrigemExecucao "
                        "VARCHAR(20) NOT NULL DEFAULT 'AUTOMATICA' AFTER StatusExecucao"
                    ))
                print("Coluna OrigemExecucao criada; histórico anterior marcado como AUTOMATICA")
            else:
                print("Coluna OrigemExecucao já existe")

            with engine.begin() as conn:
                for execution_id in manual_ids:
                    result = conn.execute(text(f"""
                        UPDATE `{schema}`.`{table}` SET OrigemExecucao = 'MANUAL'
                        WHERE IdLogExecucao = :id AND IdCliente = :tenant
                    """), {"id": execution_id, "tenant": tenant_id})
                    if result.rowcount != 1:
                        raise RuntimeError(f"Execução manual {execution_id} não encontrada para {tenant_id}")
                    print(f"Execução {execution_id} marcada como MANUAL")
        finally:
            engine.dispose()
    finally:
        cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tenant_id")
    parser.add_argument("--manual-id", type=int, action="append", default=[])
    args = parser.parse_args()
    migrate(args.tenant_id, args.manual_id)
