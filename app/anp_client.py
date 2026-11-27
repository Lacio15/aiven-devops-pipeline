
"""
Cliente de dados abertos da ANP.

Baixa os levantamentos das últimas quatro semanas,
normaliza os campos e valida os preços coletados.
"""

import csv
import io
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation

import requests


BASE_URL = (
    "https://www.gov.br/anp/pt-br/centrais-de-conteudo/"
    "dados-abertos/arquivos/shpc/qus/"
)

CSV_FILES = {
    "diesel_gnv": "ultimas-4-semanas-diesel-gnv.csv",
    "gasolina_etanol": "ultimas-4-semanas-gasolina-etanol.csv",
}

PRODUCT_LABELS = {
    "GASOLINA": "Gasolina Comum",
    "GASOLINA C": "Gasolina Comum",
    "GASOLINA ADITIVADA": "Gasolina Aditivada",
    "ETANOL": "Etanol Hidratado",
    "ETANOL HIDRATADO": "Etanol Hidratado",
    "DIESEL": "Diesel S-500",
    "DIESEL S500": "Diesel S-500",
    "DIESEL S10": "Diesel S10",
    "GNV": "GNV",
}

REQUIRED_COLUMNS = {
    "Produto",
    "Data da Coleta",
    "Valor de Venda",
    "Estado - Sigla",
    "Municipio",
    "Unidade de Medida",
}


def parse_price(value: str) -> Decimal:
    """Converte preço brasileiro, como 5,89, em Decimal('5.89')."""
    value = (value or "").strip()

    if not value:
        raise ValueError("Preço vazio")

    # Formato brasileiro: ponto para milhar e vírgula decimal.
    if "," in value:
        value = value.replace(".", "").replace(",", ".")

    try:
        price = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Preço inválido: {value}") from exc

    if not price.is_finite() or price <= 0:
        raise ValueError(f"Preço fora do intervalo permitido: {value}")

    return price


def parse_date(value: str):
    """Converte datas no padrão ANP dd/mm/aaaa."""
    try:
        return datetime.strptime(value.strip(), "%d/%m/%Y").date()
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"Data inválida: {value}") from exc


def download_csv(filename: str) -> str:
    """Baixa um CSV diretamente da página oficial da ANP."""
    url = BASE_URL + filename

    response = requests.get(
        url,
        timeout=60,
        headers={"User-Agent": "MonitorCombustiveis-AV2/1.0"},
    )

    response.raise_for_status()
    return response.content.decode("utf-8-sig")


def parse_csv(content: str) -> list[dict]:
    """Lê o CSV e normaliza os registros válidos."""
    reader = csv.DictReader(io.StringIO(content), delimiter=";")

    if not reader.fieldnames:
        raise ValueError("CSV sem cabeçalho")

    reader.fieldnames = [
        name.strip() if name else "" for name in reader.fieldnames
    ]

    missing = REQUIRED_COLUMNS - set(reader.fieldnames)

    if missing:
        raise ValueError(
            f"Colunas ausentes no CSV: {sorted(missing)}"
        )

    records = []

    for line_number, row in enumerate(reader, start=2):
        row = {
            (key or "").strip(): (value or "").strip()
            for key, value in row.items()
            if key is not None
        }

        try:
            raw_product = row["Produto"].upper()
            product = PRODUCT_LABELS.get(
                raw_product, raw_product.title()
            )

            if not product:
                continue

            price = parse_price(row["Valor de Venda"])
            collection_date = parse_date(row["Data da Coleta"])

            records.append({
                "region": row.get("Regiao - Sigla", ""),
                "state": row["Estado - Sigla"].upper(),
                "city": row["Municipio"].upper(),
                "station": row.get("Revenda", ""),
                "cnpj": row.get("CNPJ da Revenda", ""),
                "product": product,
                "original_product": raw_product,
                "collection_date": collection_date,
                "sale_price": price,
                "unit": row["Unidade de Medida"],
                "brand": row.get("Bandeira", ""),
            })

        except (ValueError, KeyError) as exc:
            print(f"Linha {line_number} ignorada: {exc}")

    return records


def fetch_latest_prices() -> list[dict]:
    """Baixa e combina os dois arquivos de combustíveis."""
    all_records = []

    for source, filename in CSV_FILES.items():
        print(f"Baixando {filename}...")

        content = download_csv(filename)
        records = parse_csv(content)

        print(f"{source}: {len(records)} registros válidos")

        all_records.extend(records)

    if not all_records:
        raise RuntimeError("Nenhum registro válido foi encontrado.")

    return all_records


def validate_prices(records: list[dict]) -> dict:
    """Gera um resumo para conferir a qualidade dos dados."""
    products = Counter()
    states = set()
    cities = set()
    dates = []
    prices = []

    for record in records:
        products[record["product"]] += 1
        states.add(record["state"])
        cities.add((record["state"], record["city"]))
        dates.append(record["collection_date"])
        prices.append(record["sale_price"])

    return {
        "total_records": len(records),
        "products": dict(products),
        "states": len(states),
        "cities": len(cities),
        "first_date": min(dates),
        "last_date": max(dates),
        "minimum_price": min(prices),
        "maximum_price": max(prices),
    }


if __name__ == "__main__":
    records = fetch_latest_prices()
    summary = validate_prices(records)

    print("\n========== VALIDAÇÃO ANP ==========")
    print(f"Total de registros: {summary['total_records']}")
    print(f"Estados encontrados: {summary['states']}")
    print(f"Municípios encontrados: {summary['cities']}")
    print(f"Primeira coleta: {summary['first_date']}")
    print(f"Última coleta: {summary['last_date']}")
    print(f"Menor preço: R$ {summary['minimum_price']}")
    print(f"Maior preço: R$ {summary['maximum_price']}")

    print("\nRegistros por combustível:")

    for product, total in summary["products"].items():
        print(f"{product}: {total}")
