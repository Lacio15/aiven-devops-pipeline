
"""
Monitor de Combustíveis do Brasil.

Dashboard Flask integrado ao PostgreSQL da Aiven,
utilizando dados abertos de preços da ANP.
"""

import os
import time
from datetime import date, datetime
from decimal import Decimal

from flask import Flask, jsonify, render_template, request

import bcb_client as db
import fuel_repository as fuel


app = Flask(__name__)

START_TIME = time.time()
DEFAULT_PRODUCT = "Gasolina Comum"


# ============================================================
# INICIALIZAÇÃO DO BANCO
# ============================================================

# Mantém a tabela de visitas do projeto original.
db.init_db()

# Garante que a tabela de combustíveis exista.
fuel.init_fuel_db()


# ============================================================
# FUNÇÕES AUXILIARES
# ============================================================

def log_visit(path: str) -> None:
    """Registra os acessos ao dashboard."""

    with db.get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO visits (path) VALUES (%s);",
                (path,),
            )
        conn.commit()


def format_date(value):
    """Converte datas do PostgreSQL para texto."""

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    return value


def format_number(value):
    """Converte Decimal para número serializável em JSON."""

    if isinstance(value, Decimal):
        return float(value)

    return float(value) if value is not None else None


# ============================================================
# FILTROS
# ============================================================

def get_selected_filters():
    """Valida os filtros recebidos pela URL."""

    products = fuel.get_available_products()
    states = fuel.get_available_states()

    requested_product = request.args.get(
        "product",
        DEFAULT_PRODUCT,
    )

    if requested_product in products:
        product = requested_product
    elif DEFAULT_PRODUCT in products:
        product = DEFAULT_PRODUCT
    else:
        product = products[0] if products else None

    requested_state = request.args.get(
        "state",
        "",
    ).strip().upper()

    state = (
        requested_state
        if requested_state in states
        else None
    )

    cities = (
        fuel.get_available_cities(state)
        if state
        else []
    )

    requested_city = request.args.get(
        "city",
        "",
    ).strip().upper()

    city = (
        requested_city
        if requested_city in cities
        else None
    )

    return {
        "products": products,
        "states": states,
        "cities": cities,
        "product": product,
        "state": state or "",
        "city": city or "",
    }


# ============================================================
# DADOS DO DASHBOARD
# ============================================================

def get_dashboard_data():
    """Monta indicadores, histórico e ranking de preços."""

    filters = get_selected_filters()

    product = filters["product"]
    state = filters["state"] or None
    city = filters["city"] or None

    summary_rows = fuel.get_dashboard_summary(
        product,
        state,
        city,
    )

    history_rows = fuel.get_price_history(
        product,
        state,
        city,
    )

    lowest_rows = fuel.get_lowest_prices(
        product=product,
        state=state,
        city=city,
        limit=10,
    )

    # Indicadores principais.
    summary = None

    if summary_rows:
        row = summary_rows[0]

        summary = {
            "product": row["product"],
            "unit": row["unit"],
            "collection_date": format_date(
                row["collection_date"]
            ),
            "average_price": format_number(
                row["average_price"]
            ),
            "minimum_price": format_number(
                row["minimum_price"]
            ),
            "maximum_price": format_number(
                row["maximum_price"]
            ),
            "observations": int(row["observations"]),
            "stations": int(row["stations"]),
        }

    # Histórico para o gráfico.
    history = [
        {
            "date": format_date(row["collection_date"]),
            "label": row["collection_date"].strftime("%d/%m"),
            "average_price": format_number(
                row["average_price"]
            ),
            "observations": int(row["observations"]),
            "unit": row["unit"],
        }
        for row in history_rows
    ]

    # Ranking dos menores preços.
    lowest_prices = [
        {
            "product": row["product"],
            "state": row["state"],
            "city": row["city"],
            "station": (
                row["station"]
                or "Revenda não identificada"
            ),
            "price": format_number(row["sale_price"]),
            "unit": row["unit"],
            "date": format_date(row["collection_date"]),
            "brand": row["brand"] or "Não informada",
        }
        for row in lowest_rows
    ]

    # Total de visitas.
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS total FROM visits;"
            )

            total_visits = cur.fetchone()["total"]

    return {
        "filters": filters,
        "summary": summary,
        "history": history,
        "lowest_prices": lowest_prices,
        "filtered_records": fuel.get_filtered_count(
            product,
            state,
            city,
        ),
        "total_records": fuel.get_fuel_count(),
        "total_visits": int(total_visits),
        "uptime_seconds": int(time.time() - START_TIME),
        "source": "Agência Nacional do Petróleo (ANP)",
    }


# ============================================================
# ROTAS
# ============================================================

@app.route("/")
def dashboard():
    """Página principal do Monitor de Combustíveis."""

    log_visit("/")
    data = get_dashboard_data()

    return render_template(
        "dashboard.html",
        data=data,
    )


@app.route("/api/fuels")
def api_fuels():
    """Disponibiliza os indicadores em formato JSON."""

    log_visit("/api/fuels")

    return jsonify(get_dashboard_data())


@app.route("/api/indicators")
def api_indicators_legacy():
    """Mantém compatibilidade durante a transição."""

    log_visit("/api/indicators")

    return jsonify(get_dashboard_data())


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    """Informa como atualizar os arquivos da ANP."""

    return jsonify({
        "status": "manual_update_required",
        "message": (
            "Atualize os CSVs em app/data/ e execute "
            "o workflow Importar dados ANP para Aiven."
        ),
    }), 202


@app.route("/healthz")
def healthz():
    """Health check utilizado pelo Render e GitHub Actions."""

    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()

        return jsonify({"status": "ok"}), 200

    except Exception as exc:
        app.logger.exception(
            "Falha no health check do PostgreSQL"
        )

        return jsonify({
            "status": "error",
            "detail": str(exc),
        }), 503


# ============================================================
# EXECUÇÃO LOCAL
# ============================================================

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))

    app.run(
        host="0.0.0.0",
        port=port,
    )
