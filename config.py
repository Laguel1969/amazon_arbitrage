"""
Configuración del agente de arbitraje Amazon DE → ES/IT
"""

# Dominios de Amazon por país
AMAZON_DOMAINS = {
    "DE": "https://www.amazon.de",
    "ES": "https://www.amazon.es",
    "IT": "https://www.amazon.it",
    "FR": "https://www.amazon.fr",
}

# IVA por país (%)
VAT_RATES = {
    "DE": 19.0,
    "ES": 21.0,
    "IT": 22.0,
    "FR": 20.0,
}

# Comisión de referido Amazon por país (% sobre precio de venta)
AMAZON_REFERRAL_FEE_PCT = {
    "ES": 15.0,
    "IT": 15.0,
    "FR": 15.0,
}

# Gastos fijos estimados por unidad vendida en el mercado destino (€)
AMAZON_FBA_FEE_EUR = 3.50          # Fee de fulfillment FBA aproximado
SHIPPING_COST_EUR = 2.50           # Envío DE → ES/IT por unidad
MISC_COSTS_EUR = 0.50              # Embalaje, etiquetado, etc.

# Umbral mínimo para considerar un producto "ganador"
MIN_MARGIN_EUR = 3.0               # Margen mínimo en €
MIN_ROI_PCT = 20.0                 # ROI mínimo en %

# Categorías de búsqueda por defecto en Amazon DE
DEFAULT_SEARCH_CATEGORIES = [
    "Ropa hombre",
    "Ropa mujer",
    "Electrónica",
    "Juguetes",
    "Deportes",
    "Hogar y cocina",
    "Belleza",
]

# Headers HTTP para scraping
HTTP_HEADERS = {
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}
