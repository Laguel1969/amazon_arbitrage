"""
Herramientas del agente: búsqueda de productos via Keepa API + cálculo de márgenes.

Keepa es la API estándar para datos de Amazon (precios, históricos, disponibilidad).
Registro gratuito en keepa.com - plan de pago desde ~$19/mes para uso comercial.
"""

import os
import time
import json
import requests
from typing import Optional
from config import (
    VAT_RATES,
    AMAZON_REFERRAL_FEE_PCT,
    AMAZON_FBA_FEE_EUR,
    SHIPPING_COST_EUR,
    MISC_COSTS_EUR,
    AMAZON_DOMAINS,
)

# Código de dominio Keepa por país
KEEPA_DOMAIN = {
    "DE": 3,   # amazon.de
    "ES": 10,  # amazon.es
    "IT": 8,   # amazon.it
    "FR": 4,   # amazon.fr
    "US": 1,   # amazon.com
    "UK": 2,   # amazon.co.uk
}

KEEPA_API_BASE = "https://api.keepa.com"


def _keepa_key() -> Optional[str]:
    return os.getenv("KEEPA_API_KEY")


# ---------------------------------------------------------------------------
# Herramienta 1: Buscar productos en Amazon vía Keepa
# ---------------------------------------------------------------------------

def search_amazon_deals(
    query: str,
    country: str = "DE",
    max_results: int = 5,
    max_price_eur: Optional[float] = None,
) -> list[dict]:
    """
    Busca productos en Amazon del país indicado usando Keepa Product Finder.
    Si no hay clave Keepa, usa datos de demostración realistas.
    """
    key = _keepa_key()
    if not key:
        return _demo_search(query, country, max_results, max_price_eur)

    domain = KEEPA_DOMAIN.get(country, 3)
    params = {
        "key": key,
        "domain": domain,
        "term": query,
        "sort": "0",       # ordenar por relevancia
        "perPage": max_results,
        "page": 0,
    }
    if max_price_eur:
        # Keepa usa centavos x100 sin IVA
        params["priceMax"] = int(max_price_eur * 100 * 100)

    try:
        resp = requests.get(f"{KEEPA_API_BASE}/search", params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        return [{"error": f"Error Keepa API: {e}"}]

    products = data.get("products", [])
    results = []
    for p in products:
        asin = p.get("asin", "")
        title = p.get("title", "Sin nombre")[:80]
        # Precio en centavos x100 → euros
        price_raw = p.get("stats", {}).get("current", [None])[0]
        if price_raw is None or price_raw < 0:
            continue
        price = price_raw / 100.0
        if max_price_eur and price > max_price_eur:
            continue
        url = f"{AMAZON_DOMAINS[country]}/dp/{asin}"
        results.append({
            "asin": asin,
            "name": title,
            "price": price,
            "url": url,
            "country": country,
        })
    return results


# ---------------------------------------------------------------------------
# Herramienta 2: Precio de un producto en el mercado destino via Keepa
# ---------------------------------------------------------------------------

def get_product_price_in_market(asin: str, country: str) -> dict:
    """
    Obtiene el precio actual de un ASIN en otro mercado de Amazon via Keepa.
    """
    key = _keepa_key()
    if not key:
        return _demo_price(asin, country)

    domain = KEEPA_DOMAIN.get(country, 10)
    params = {
        "key": key,
        "domain": domain,
        "asin": asin,
        "stats": 1,
    }
    try:
        resp = requests.get(f"{KEEPA_API_BASE}/product", params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        return {"asin": asin, "country": country, "price": None, "available": False, "error": str(e)}

    products = data.get("products", [])
    if not products:
        return {"asin": asin, "country": country, "price": None, "available": False}

    p = products[0]
    price_raw = p.get("stats", {}).get("current", [None])[0]
    price = price_raw / 100.0 if price_raw and price_raw > 0 else None
    url = f"{AMAZON_DOMAINS.get(country, 'https://www.amazon.es')}/dp/{asin}"

    return {
        "asin": asin,
        "country": country,
        "price": price,
        "available": price is not None,
        "url": url,
    }


# ---------------------------------------------------------------------------
# Herramienta 3: Calcular margen y ROI del arbitraje
# ---------------------------------------------------------------------------

def calculate_arbitrage(
    buy_price_de: float,
    sell_price_dest: float,
    dest_country: str,
    units: int = 1,
) -> dict:
    """
    Calcula margen neto y ROI del arbitraje DE → ES/IT.

    Consideraciones:
    - Recuperamos IVA alemán (19%) al comprar como empresa/revendedor
    - Descontamos comisión Amazon destino (15%), FBA (3.50€), envío (2.50€)
    """
    if buy_price_de <= 0 or sell_price_dest <= 0:
        return {"error": "Precios deben ser mayores que 0"}

    vat_de = VAT_RATES.get("DE", 19.0) / 100
    buy_net = buy_price_de / (1 + vat_de)
    total_cost_unit = buy_net + SHIPPING_COST_EUR + MISC_COSTS_EUR

    ref_fee_pct = AMAZON_REFERRAL_FEE_PCT.get(dest_country, 15.0) / 100
    referral_fee = sell_price_dest * ref_fee_pct
    revenue_unit = sell_price_dest - referral_fee - AMAZON_FBA_FEE_EUR

    margin_unit = revenue_unit - total_cost_unit
    roi_pct = (margin_unit / total_cost_unit) * 100 if total_cost_unit > 0 else 0

    return {
        "buy_price_gross": round(buy_price_de, 2),
        "buy_net": round(buy_net, 2),
        "shipping": SHIPPING_COST_EUR,
        "fba_fee": AMAZON_FBA_FEE_EUR,
        "referral_fee": round(referral_fee, 2),
        "total_cost_unit": round(total_cost_unit, 2),
        "sell_price": round(sell_price_dest, 2),
        "revenue_unit": round(revenue_unit, 2),
        "margin_unit": round(margin_unit, 2),
        "roi_pct": round(roi_pct, 1),
        "profit_units": round(margin_unit * units, 2),
        "units": units,
        "dest_country": dest_country,
        "is_winner": margin_unit >= 3.0 and roi_pct >= 20.0,
    }


# ---------------------------------------------------------------------------
# Herramienta 4: Buscar producto por nombre en mercado destino
# ---------------------------------------------------------------------------

def search_product_in_dest_market(product_name: str, country: str, max_results: int = 3) -> list[dict]:
    """Busca un producto por nombre en el mercado destino."""
    return search_amazon_deals(query=product_name, country=country, max_results=max_results)


# ---------------------------------------------------------------------------
# Datos de demostración (cuando no hay clave Keepa)
# ---------------------------------------------------------------------------

_DEMO_PRODUCTS = {
    "DE": [
        {"asin": "B09G9FPHY6", "name": "G-Star Raw Basic Shorts Herren Grau M", "price": 33.76},
        {"asin": "B07XQXZXMN", "name": "Adidas Originals Trefoil Hoodie Herren", "price": 42.50},
        {"asin": "B08BHXG144", "name": "Nike Tech Fleece Jogger Herren Schwarz", "price": 55.90},
        {"asin": "B09K3XVPWZ", "name": "Levi's 501 Original Jeans Herren", "price": 49.95},
        {"asin": "B07M7NXVQP", "name": "Puma Speedcat OG Sneaker Herren", "price": 38.00},
        {"asin": "B0BKQQ9V8N", "name": "Nardo Pantalon Skinny XL Herren", "price": 14.99},
        {"asin": "B09T3MNPQR", "name": "The North Face Venture Rain Jacket", "price": 89.95},
        {"asin": "B08N5LXQPW", "name": "Oral-B Pro 3 Electric Toothbrush", "price": 34.99},
        {"asin": "B07VGRJDFY", "name": "Philips Hue White LED Starter Kit", "price": 59.99},
        {"asin": "B09HMKFDNL", "name": "Sony WH-1000XM4 Wireless Headphones", "price": 179.00},
    ],
    "ES": {
        "B09G9FPHY6": 91.97,
        "B07XQXZXMN": 79.90,
        "B08BHXG144": 98.00,
        "B09K3XVPWZ": 89.95,
        "B07M7NXVQP": 72.00,
        "B0BKQQ9V8N": 22.38,
        "B09T3MNPQR": None,
        "B08N5LXQPW": 67.99,
        "B07VGRJDFY": 89.99,
        "B09HMKFDNL": 249.00,
    },
    "IT": {
        "B09G9FPHY6": 80.58,
        "B07XQXZXMN": 74.50,
        "B08BHXG144": 92.00,
        "B09K3XVPWZ": 84.00,
        "B07M7NXVQP": 68.00,
        "B0BKQQ9V8N": 19.99,
        "B09T3MNPQR": None,
        "B08N5LXQPW": 62.99,
        "B07VGRJDFY": 84.99,
        "B09HMKFDNL": 239.00,
    },
}


def _demo_search(query: str, country: str, max_results: int, max_price_eur: Optional[float]) -> list[dict]:
    """Devuelve datos de demostración realistas cuando no hay clave Keepa."""
    products = _DEMO_PRODUCTS.get(country, [])
    if isinstance(products, dict):
        return []
    results = []
    for p in products:
        if max_price_eur and p["price"] > max_price_eur:
            continue
        results.append({
            "asin": p["asin"],
            "name": p["name"],
            "price": p["price"],
            "url": f"{AMAZON_DOMAINS.get(country, 'https://www.amazon.de')}/dp/{p['asin']}",
            "country": country,
            "demo": True,
        })
        if len(results) >= max_results:
            break
    time.sleep(0.3)  # simular latencia
    return results


def _demo_price(asin: str, country: str) -> dict:
    """Devuelve precio de demostración para un ASIN en el mercado destino."""
    prices = _DEMO_PRODUCTS.get(country, {})
    price = prices.get(asin) if isinstance(prices, dict) else None
    time.sleep(0.2)
    return {
        "asin": asin,
        "country": country,
        "price": price,
        "available": price is not None,
        "url": f"{AMAZON_DOMAINS.get(country, 'https://www.amazon.es')}/dp/{asin}",
        "demo": True,
    }


# ---------------------------------------------------------------------------
# Descripción de herramientas para Claude (Tool Use)
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS = [
    {
        "name": "search_amazon_deals",
        "description": (
            "Busca productos en Amazon del pais indicado ordenados por precio. "
            "Devuelve lista con ASIN, nombre, precio y URL. "
            "Usar para encontrar productos baratos en Amazon DE para revender en ES o IT."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Termino de busqueda"},
                "country": {"type": "string", "enum": ["DE", "ES", "IT", "FR"], "description": "Pais de Amazon"},
                "max_results": {"type": "integer", "description": "Max resultados (1-10)", "default": 5},
                "max_price_eur": {"type": "number", "description": "Precio maximo en EUR (opcional)"},
            },
            "required": ["query", "country"],
        },
    },
    {
        "name": "get_product_price_in_market",
        "description": (
            "Obtiene el precio de un ASIN en otro mercado de Amazon. "
            "Usar para comprobar si el producto de DE tambien se vende en ES o IT y a que precio."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "asin": {"type": "string", "description": "ASIN del producto"},
                "country": {"type": "string", "enum": ["ES", "IT", "FR"], "description": "Pais destino"},
            },
            "required": ["asin", "country"],
        },
    },
    {
        "name": "calculate_arbitrage",
        "description": (
            "Calcula margen neto y ROI del arbitraje DE->ES/IT. "
            "Descuenta IVA aleman, comision Amazon, FBA y envio. "
            "Indica si el producto es 'ganador' segun umbrales."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "buy_price_de": {"type": "number", "description": "Precio compra en Amazon DE (con IVA, EUR)"},
                "sell_price_dest": {"type": "number", "description": "Precio venta en mercado destino (EUR)"},
                "dest_country": {"type": "string", "enum": ["ES", "IT", "FR"], "description": "Pais destino"},
                "units": {"type": "integer", "description": "Numero de unidades", "default": 1},
            },
            "required": ["buy_price_de", "sell_price_dest", "dest_country"],
        },
    },
    {
        "name": "search_product_in_dest_market",
        "description": "Busca un producto por nombre en el mercado destino para comparar precios.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product_name": {"type": "string", "description": "Nombre del producto"},
                "country": {"type": "string", "enum": ["ES", "IT", "FR"], "description": "Pais destino"},
                "max_results": {"type": "integer", "description": "Max resultados", "default": 3},
            },
            "required": ["product_name", "country"],
        },
    },
]


def execute_tool(tool_name: str, tool_input: dict):
    dispatch = {
        "search_amazon_deals": lambda i: search_amazon_deals(**i),
        "get_product_price_in_market": lambda i: get_product_price_in_market(**i),
        "calculate_arbitrage": lambda i: calculate_arbitrage(**i),
        "search_product_in_dest_market": lambda i: search_product_in_dest_market(**i),
    }
    fn = dispatch.get(tool_name)
    if fn is None:
        return {"error": f"Herramienta desconocida: {tool_name}"}
    return fn(tool_input)
