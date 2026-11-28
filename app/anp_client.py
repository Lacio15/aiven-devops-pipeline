"""
Cliente de dados abertos da ANP.

Lê os arquivos CSV oficiais das últimas quatro semanas
armazenados localmente em app/data/, normaliza os campos
e valida os preços coletados.
"""

import csv
import io
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


# ============================================================
# CONFIGURAÇÕES
# ============================================================

DATA_DIR = Path(__file__).resolve().parent / "data"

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
    "DIESEL": "Diesel",
    "DIESEL S10": "Diesel S10",
    "DIESEL S500": "Diesel S-500",
    "DIESEL S-500": "Diesel S-500",
    "DIESEL S-10": "Diesel S10",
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
# LEITURA DOS ARQUIVOS LOCAIS
# ============================================================

def read_csv_file(filename: str) -> str:
    """Lê um CSV armazenado em app/data/."""

    path = DATA_DIR / filename

    if not path.is_file():
        raise FileNotFoundError(
            f"Arquivo não encontrado: {path}. "
            "Verifique se o CSV está em app/data/."
        )

    content = path.read_text(encoding="utf-8-sig")

    if not content.strip():
        raise ValueError(f"O arquivo está vazio: {filename}")

    return content


# ============================================================
# TRATAMENTO DOS DADOS
# ============================================================

def parse_price(value: str) -> Decimal:
    """Converte preço brasileiro, como 5,89, em Decimal('5.89')."""

    value = (value or "").strip()

    if not value:
        raise ValueError("Preço de venda vazio")

    # Formato brasileiro: ponto para milhar e vírgula decimal.
    if "," in value:
        value = value.replace(".", "").replace(",", ".")

    try:
        price = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Preço inválido: {value}") from exc

    if not price.is_finite() or price <= 0:
        raise ValueError(f"Preço inválido: {value}")

    return price


def parse_date(value: str):
    """Converte datas no padrão ANP dd/mm/aaaa."""

    try:
        return datetime.strptime(
            value.strip(), "%d/%m/%Y"
        ).date()
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"Data inválida: {value}") from exc


# ============================================================
# LEITURA E NORMALIZAÇÃO DOS CSVs
# ============================================================

def parse_csv(content: str) -> list[dict]:
    """Lê o CSV e normaliza os registros válidos."""

    reader = csv.DictReader(
        io.StringIO(content),
        delimiter=";"
    )

    if not reader.fieldnames:
        raise ValueError("CSV sem cabeçalho")

    reader.fieldnames = [
        name.strip() if name else ""
        for name in reader.fieldnames
    ]

    missing = REQUIRED_COLUMNS - set(reader.fieldnames)

    if missing:
        raise ValueError(
            f"Colunas ausentes no CSV: {sorted(missing)}"
        )

    records = []
    skipped_rows = 0
    first_errors = []

    for line_number, row in enumerate(reader, start=2):

        row = {
            (key or "").strip(): (value or "").strip()
            for key, value in row.items()
            if key is not None
        }

        try:
            raw_product = row["Produto"].upper()

            product = PRODUCT_LABELS.get(
                raw_product,
                raw_product.title()
            )

            if not product:
                raise ValueError("Produto vazio")

            price = parse_price(row["Valor de Venda"])
            collection_date = parse_date(
                row["Data da Coleta"]
            )

            state = row["Estado - Sigla"].upper()
            city = row["Municipio"].upper()
            unit = row["Unidade de Medida"]

            if not state or not city or not unit:
                raise ValueError(
                    "Estado, município ou unidade ausente"
                )

            records.append({
                "region": row.get("Regiao - Sigla", ""),
                "state": state,
                "city": city,
                "station": row.get("Revenda", ""),
                "cnpj": row.get("CNPJ da Revenda", ""),
                "product": product,
                "original_product": raw_product,
                "collection_date": collection_date,
                "sale_price": price,
                "unit": unit,
                "brand": row.get("Bandeira", ""),
            })

        except (ValueError, KeyError) as exc:
            skipped_rows += 1

            if len(first_errors) < 5:
                first_errors.append(
                    f"Linha {line_number}: {exc}"
                )

    if skipped_rows:
        print(f"Linhas ignoradas: {skipped_rows}")

        for error in first_errors:
            print(f"  - {error}")

    return records


# ============================================================
# CARREGAMENTO DOS DADOS
# ============================================================

def fetch_latest_prices() -> list[dict]:
    """
    Lê e combina os dois CSVs locais da ANP.

    Mantém o nome da função para facilitar a futura integração
    com o restante da aplicação.
    """

    all_records = []

    for source, filename in CSV_FILES.items():

        print(f"\nLendo {filename}...")

        content = read_csv_file(filename)
        records = parse_csv(content)

        if not records:
            raise RuntimeError(
                f"Nenhum registro válido em {filename}."
            )

        print(
            f"{source}: {len(records)} registros válidos"
        )

        all_records.extend(records)

    if not all_records:
        raise RuntimeError(
            "Nenhum registro válido foi encontrado."
        )

    return all_records


# ============================================================
# VALIDAÇÃO E ESTATÍSTICAS
# ============================================================

def validate_prices(records: list[dict]) -> dict:
    """Gera resumo dos dados sem misturar unidades de medida."""

    if not records:
        raise ValueError(
            "Não existem registros para validar."
        )

    products = Counter()
    states = set()
    cities = set()
    dates = []
    prices_by_product = defaultdict(list)

    for record in records:

        products[record["product"]] += 1
        states.add(record["state"])
        cities.add((record["state"], record["city"]))
        dates.append(record["collection_date"])

        # Não mistura R$/litro com R$/m³.
        key = (record["product"], record["unit"])
        prices_by_product[key].append(
            record["sale_price"]
        )

    price_stats = {}

    for (product, unit), prices in sorted(
        prices_by_product.items()
    ):

        price_stats[f"{product} ({unit})"] = {
            "count": len(prices),
            "minimum": min(prices),
            "maximum": max(prices),
            "average": sum(prices) / len(prices),
        }

    return {
        "total_records": len(records),
        "products": dict(products),
        "states": len(states),
        "cities": len(cities),
        "first_date": min(dates),
        "last_date": max(dates),
        "price_stats": price_stats,
    }


# ============================================================
# EXECUÇÃO PARA TESTES
# ============================================================

if __name__ == "__main__":

    records = fetch_latest_prices()
    summary = validate_prices(records)

    print("\n========== VALIDAÇÃO ANP ==========")

    print(
        f"Total de registros: "
        f"{summary['total_records']}"
    )

    print(
        f"Estados encontrados: "
        f"{summary['states']}"
    )

    print(
        f"Municípios encontrados: "
        f"{summary['cities']}"
    )

    print(f"Primeira coleta: {summary['first_date']}")
    print(f"Última coleta: {summary['last_date']}")

    print("\nRegistros por combustível:")

    for product, total in sorted(
        summary["products"].items()
    ):
        print(f"{product}: {total}")

    print("\nEstatísticas por combustível e unidade:")

    for label, stats in summary["price_stats"].items():

        average = stats["average"].quantize(
            Decimal("0.01")
        )

        print(
            f"{label}: "
            f"{stats['count']} registros | "
            f"Mínimo: R$ {stats['minimum']} | "
            f"Máximo: R$ {stats['maximum']} | "
            f"Média: R$ {average}"
        )

    print("\nValidação concluída com sucesso!")
