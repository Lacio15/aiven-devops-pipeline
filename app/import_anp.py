
"""
Importador dos dados abertos da ANP para o PostgreSQL.

Executado pelo GitHub Actions através de workflow manual.
"""

from anp_client import fetch_latest_prices, validate_prices
from fuel_repository import (
    generate_record_key,
    init_fuel_db,
    get_fuel_count,
    upsert_fuel_prices,
)


def main():
    print("Iniciando importação dos dados da ANP...")

    # 1. Ler e validar os CSVs.
    records = fetch_latest_prices()
    summary = validate_prices(records)

    print(f"\nRegistros lidos: {summary['total_records']}")

    # 2. Remover duplicações dentro dos próprios arquivos.
    unique_records = {}

    for record in records:
        key = generate_record_key(record)
        unique_records[key] = record

    records = list(unique_records.values())

    duplicates = summary["total_records"] - len(records)

    print(f"Registros únicos: {len(records)}")
    print(f"Duplicações identificadas: {duplicates}")

    # 3. Preparar o banco.
    init_fuel_db()

    previous_count = get_fuel_count()

    # 4. Importar os registros.
    processed = upsert_fuel_prices(records)

    # 5. Conferir o resultado.
    current_count = get_fuel_count()

    print("\n========== IMPORTAÇÃO CONCLUÍDA ==========")
    print(f"Registros processados: {processed}")
    print(f"Registros anteriormente no banco: {previous_count}")
    print(f"Registros atualmente no banco: {current_count}")
    print(f"Novos registros adicionados: {current_count - previous_count}")

    print("\nCombustíveis processados:")

    for product, total in sorted(summary["products"].items()):
        print(f"{product}: {total}")

    print("\nImportação finalizada com sucesso!")


if __name__ == "__main__":
    main()
