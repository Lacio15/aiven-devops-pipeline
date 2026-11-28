"""
Repositório de dados de combustíveis.

Responsável por criar a tabela fuel_prices
e persistir os registros da ANP no PostgreSQL.
"""

import hashlib
import json

from psycopg2.extras import execute_values

from bcb_client import get_connection


# ============================================================
# CRIAÇÃO DA TABELA
# ============================================================

def init_fuel_db():
    """Cria a tabela e os índices necessários."""

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                CREATE TABLE IF NOT EXISTS fuel_prices (
                    id BIGSERIAL PRIMARY KEY,
                    record_key CHAR(64) NOT NULL UNIQUE,
                    region VARCHAR(10),
                    state VARCHAR(2) NOT NULL,
                    city TEXT NOT NULL,
                    station TEXT,
                    cnpj VARCHAR(30),
                    product TEXT NOT NULL,
                    original_product TEXT NOT NULL,
                    collection_date DATE NOT NULL,
                    sale_price NUMERIC(10,3) NOT NULL
                        CHECK (sale_price > 0),
                    unit TEXT NOT NULL,
                    brand TEXT,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                );
            """)

            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_fuel_state_city
                ON fuel_prices (state, city);
            """)

            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_fuel_product_date
                ON fuel_prices (product, collection_date);
            """)

        conn.commit()


# ============================================================
# IDENTIFICAÇÃO ÚNICA DOS REGISTROS
# ============================================================

def generate_record_key(record: dict) -> str:
    """
    Gera uma identificação estável para cada pesquisa.

    Prioriza o CNPJ. Quando ele não está disponível,
    utiliza nome do posto, município e estado.
    """

    station_identity = record.get("cnpj") or (
        f"{record.get('station', '')}|"
        f"{record['city']}|{record['state']}"
    )

    identity = [
        station_identity,
        record["state"],
        record["city"],
        record["original_product"],
        record["collection_date"].isoformat(),
        record["unit"],
    ]

    raw = json.dumps(
        identity,
        ensure_ascii=False,
        separators=(",", ":")
    )

    return hashlib.sha256(
        raw.encode("utf-8")
    ).hexdigest()


# ============================================================
# INSERÇÃO E ATUALIZAÇÃO DOS REGISTROS
# ============================================================

def upsert_fuel_prices(records: list[dict]) -> int:
    """
    Insere os registros da ANP ou atualiza os já existentes.

    A identificação única impede que uma nova importação
    duplique os mesmos registros.
    """

    if not records:
        raise ValueError("Nenhum registro recebido para importar.")

    init_fuel_db()

    values = []

    for record in records:

        record_key = generate_record_key(record)

        values.append((
            record_key,
            record.get("region"),
            record["state"],
            record["city"],
            record.get("station"),
            record.get("cnpj"),
            record["product"],
            record["original_product"],
            record["collection_date"],
            record["sale_price"],
            record["unit"],
            record.get("brand"),
        ))

    sql = """
        INSERT INTO fuel_prices (
            record_key,
            region,
            state,
            city,
            station,
            cnpj,
            product,
            original_product,
            collection_date,
            sale_price,
            unit,
            brand
        )
        VALUES %s

        ON CONFLICT (record_key)
        DO UPDATE SET
            sale_price = EXCLUDED.sale_price,
            station = EXCLUDED.station,
            brand = EXCLUDED.brand,
            updated_at = now();
    """

    with get_connection() as conn:

        with conn.cursor() as cur:

            execute_values(
                cur,
                sql,
                values,
                page_size=1000
            )

        conn.commit()

    return len(values)


# ============================================================
# CONSULTAS
# ============================================================

def get_fuel_count() -> int:
    """Retorna a quantidade total de registros armazenados."""

    with get_connection() as conn:

        with conn.cursor() as cur:

            cur.execute("""
                SELECT COUNT(*) AS total
                FROM fuel_prices;
            """)

            result = cur.fetchone()

    return result["total"]


def get_available_products() -> list[str]:
    """Retorna os combustíveis disponíveis no banco."""

    with get_connection() as conn:

        with conn.cursor() as cur:

            cur.execute("""
                SELECT DISTINCT product
                FROM fuel_prices
                ORDER BY product;
            """)

            rows = cur.fetchall()

    return [row["product"] for row in rows]


def get_available_states() -> list[str]:
    """Retorna as UFs disponíveis no banco."""

    with get_connection() as conn:

        with conn.cursor() as cur:

            cur.execute("""
                SELECT DISTINCT state
                FROM fuel_prices
                ORDER BY state;
            """)

            rows = cur.fetchall()

    return [row["state"] for row in rows]
