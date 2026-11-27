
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
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# ============================================================
# CONFIGURAÇÕES
# ============================================================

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


# ============================================================
# SESSÃO HTTP E TENTATIVAS AUTOMÁTICAS
# ============================================================

retry_strategy = Retry(
    total=5,
    connect=5,
    read=4,
    status=5,
    backoff_factor=2,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=frozenset(["GET"]),
    respect_retry_after_header=True,
)

ANP_SESSION = requests.Session()

ANP_SESSION.mount(
    "https://",
    HTTPAdapter(max_retries=retry_strategy),
)

ANP_SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    ),
    "Accept": "text/csv,application/octet-stream,*/*",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
})


# ============================================================
# TRATAMENTO DOS DADOS
# ============================================================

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


# ============================================================
# DOWNLOAD DOS CSVs
# ============================================================

def download_csv(filename: str) -> str:
    """Baixa um CSV da ANP com tolerância a falhas temporárias."""
    url = BASE_URL + filename

    try:
        print(f"Solicitando arquivo: {url}")

        response = ANP_SESSION.get(
            url,
            timeout=(30, 180),
        )

        response.raise_for_status()

        content = response.content.decode("utf-8-sig")

        if not content.strip():
            raise ValueError("A ANP retornou um arquivo vazio.")

        if content.lstrip().lower().startswith(
            ("<!doctype html", "<html")
        ):
            raise ValueError(
                "A ANP retornou uma página HTML em vez de CSV."
            )

        print(
            f"Download concluído: {filename} "
            f"({len(response.content):,} bytes)"
        )

        return content

    except requests.RequestException as exc:
        raise RuntimeError(
            f"Não foi possível baixar {filename} da ANP: {exc}"
        ) from exc


# ============================================================
# LEITURA E NORMALIZAÇÃO DOS CSVs
# ============================================================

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


# ============================================================
# BUSCA DOS DADOS
# ============================================================

def fetch_latest_prices() -> list[dict]:
    """Baixa e combina os dois arquivos de combustíveis."""

    all_records = []

    for source, filename in CSV_FILES.items():
        print(f"\nBaixando {filename}...")

        content = download_csv(filename)
        records = parse_csv(content)

        print(f"{source}: {len(records)} registros válidos")

        all_records.extend(records)

    if not all_records:
        raise RuntimeError(
            "Nenhum registro válido foi encontrado."
        )

    return all_records


# ============================================================
# VALIDAÇÃO E RESUMO
# ============================================================

def validate_prices(records: list[dict]) -> dict:
    """Gera um resumo para conferir a qualidade dos dados."""

    if not records:
        raise ValueError("Não existem registros para validar.")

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


# ============================================================
# EXECUÇÃO PARA TESTES
# ============================================================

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
