#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
"""
Agente de arbitraje Amazon DE -> ES/IT
======================================
Busca productos baratos en Amazon Alemania que se puedan revender con
margen en España o Italia.

Uso:
    python agent.py --destino ES --max-deals 5
    python agent.py --destino IT --max-deals 3 --categoria "ropa hombre"
    python agent.py --destino ES --max-deals 5 --max-precio 50 --min-roi 25
"""

import argparse
import json
import os
import sys
from typing import Optional

import anthropic
from tabulate import tabulate
from dotenv import load_dotenv

from config import DEFAULT_SEARCH_CATEGORIES, MIN_MARGIN_EUR, MIN_ROI_PCT
from tools import TOOL_DEFINITIONS, execute_tool

load_dotenv()


# ---------------------------------------------------------------------------
# Prompt del sistema: instrucciones para Claude
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """Eres un experto en arbitraje de Amazon entre mercados europeos.
Tu misión es encontrar productos GANADORES: artículos que se venden baratos en
Amazon Alemania (DE) y que se pueden revender con margen significativo en el
mercado destino (España o Italia).

ESTRATEGIA DE BÚSQUEDA:
1. Busca en Amazon DE productos en varias categorías usando search_amazon_deals
2. Para cada producto encontrado, consulta su precio en el mercado destino con
   get_product_price_in_market (usando el ASIN) o search_product_in_dest_market (por nombre)
3. Calcula el margen con calculate_arbitrage para cada par compra/venta
4. Solo reporta los productos GANADORES que superen los umbrales de rentabilidad

CRITERIOS DE PRODUCTO GANADOR:
- Margen mínimo por unidad: {min_margin}€
- ROI mínimo: {min_roi}%
- El producto debe estar disponible en ambos mercados
- Preferir productos con diferencial de precio claro (>30% más caro en destino)

CATEGORÍAS A EXPLORAR:
Ropa y moda (marca, tallas estándar), electrónica de consumo, juguetes,
deportes y fitness, hogar y cocina, salud y belleza.

FORMATO DE RESPUESTA FINAL:
Cuando hayas terminado de analizar, devuelve ÚNICAMENTE un JSON válido con
esta estructura exacta (sin texto adicional antes ni después):

{{
  "ganadores": [
    {{
      "pais_origen": "DE",
      "pais_destino": "ES",
      "producto": "Nombre del producto",
      "asin": "B0XXXXXXXX",
      "compra_de": 25.99,
      "venta_es": 52.99,
      "mgl": 42.15,
      "roi": 2.55,
      "margen": 6.02,
      "url_compra": "https://www.amazon.de/dp/...",
      "url_venta": "https://www.amazon.es/dp/..."
    }}
  ],
  "total_analizados": 15,
  "resumen": "Se encontraron X productos ganadores de Y analizados."
}}

MGL = precio de venta sin comisiones ni costes (margen bruto de la línea).
ROI = precio venta / precio compra (múltiplo).
Margen = beneficio neto en € por unidad.
"""


# ---------------------------------------------------------------------------
# Bucle del agente con tool use
# ---------------------------------------------------------------------------

def run_agent(
    destino: str,
    max_deals: int,
    categoria: Optional[str],
    max_precio: Optional[float],
    min_roi: float,
    min_margen: float,
) -> list[dict]:
    """
    Ejecuta el agente de arbitraje y devuelve los productos ganadores.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        print("ERROR: Variable de entorno ANTHROPIC_API_KEY no configurada.")
        print("Crea un archivo .env con: ANTHROPIC_API_KEY=tu_clave_aqui")
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)

    # Construir prompt inicial del usuario
    categorias_str = f'"{categoria}"' if categoria else ", ".join(f'"{c}"' for c in DEFAULT_SEARCH_CATEGORIES[:4])
    precio_str = f" con precio máximo de {max_precio}€" if max_precio else ""
    user_prompt = (
        f"Busca {max_deals} productos ganadores de arbitraje entre Amazon DE y Amazon {destino}.\n"
        f"Categorías a explorar: {categorias_str}{precio_str}.\n"
        f"Umbral mínimo: margen ≥ {min_margen}€ y ROI ≥ {min_roi}%.\n"
        f"Analiza varios productos hasta encontrar los mejores {max_deals} ganadores.\n"
        f"Al final, devuelve el JSON con los resultados según el formato indicado."
    )

    system = SYSTEM_PROMPT.format(min_margin=min_margen, min_roi=min_roi)

    messages = [{"role": "user", "content": user_prompt}]

    print(f"\n[Agente iniciado] Buscando productos DE -> {destino}")
    print(f"[Config] Max deals: {max_deals} | Min margen: {min_margen}EUR | Min ROI: {min_roi}%\n")

    iteration = 0
    final_text = ""

    # Bucle agentico: continúa hasta que Claude no use más herramientas
    while True:
        iteration += 1
        response = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=8192,
            thinking={"type": "adaptive"},
            system=system,
            tools=TOOL_DEFINITIONS,
            messages=messages,
        )

        # Mostrar progreso
        for block in response.content:
            if block.type == "text" and block.text.strip():
                # Solo mostramos texto si no parece JSON final
                preview = block.text.strip()[:120].replace("\n", " ")
                if not preview.startswith("{"):
                    print(f"  [Claude] {preview}...")
                else:
                    final_text = block.text  # guardar para parsear

        # ¿Terminó?
        if response.stop_reason == "end_turn":
            # Extraer el texto final completo
            for block in response.content:
                if block.type == "text":
                    final_text = block.text
            break

        # ¿Quiere usar herramientas?
        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    tool_name = block.name
                    tool_input = block.input
                    print(f"  [Tool] {tool_name}({json.dumps(tool_input, ensure_ascii=False)[:80]})")

                    result = execute_tool(tool_name, tool_input)

                    # Mostrar resumen del resultado
                    if isinstance(result, list):
                        found = [r for r in result if "error" not in r]
                        print(f"         → {len(found)} resultado(s) encontrado(s)")
                    elif isinstance(result, dict):
                        if "error" in result:
                            print(f"         → Error: {result['error']}")
                        elif "margin_unit" in result:
                            print(
                                f"         → Margen: {result['margin_unit']}€ | "
                                f"ROI: {result['roi_pct']}% | "
                                f"{'GANADOR' if result['is_winner'] else 'descartado'}"
                            )

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    })

            # Añadir turno del asistente + resultados de herramientas
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": tool_results})
        else:
            # Razón desconocida de stop
            break

    # Parsear JSON de resultados
    return _parse_results(final_text)


def _parse_results(text: str) -> list[dict]:
    """Extrae el JSON de la respuesta de Claude."""
    if not text:
        return []

    # Buscar el bloque JSON en el texto
    start = text.find("{")
    end = text.rfind("}") + 1
    if start == -1 or end == 0:
        return []

    json_str = text[start:end]
    try:
        data = json.loads(json_str)
        ganadores = data.get("ganadores", [])
        resumen = data.get("resumen", "")
        total = data.get("total_analizados", 0)
        if resumen:
            print(f"\n[Resumen] {resumen} (de {total} analizados)")
        return ganadores
    except json.JSONDecodeError:
        # Intentar extraer arrays si el JSON está malformado
        print("  [Aviso] No se pudo parsear el JSON completo, extrayendo manualmente...")
        return []


# ---------------------------------------------------------------------------
# Presentación de resultados en tabla
# ---------------------------------------------------------------------------

def print_results_table(ganadores: list[dict], destino: str) -> None:
    """Muestra los resultados en una tabla formateada."""
    if not ganadores:
        print("\n❌ No se encontraron productos ganadores con los criterios actuales.")
        print("   Prueba a reducir el ROI mínimo o ampliar las categorías de búsqueda.")
        return

    print(f"\n{'='*70}")
    print(f"  PRODUCTOS GANADORES -- Amazon DE -> {destino}")
    print(f"{'='*70}\n")

    headers = ["País", "Producto", f"Compra DE", f"Venta {destino}", "MGL", "ROI", "Margen"]
    rows = []

    for g in ganadores:
        # Truncar nombre del producto
        nombre = g.get("producto", "N/A")
        if len(nombre) > 28:
            nombre = nombre[:25] + "..."

        rows.append([
            f"{g.get('pais_origen','DE')} → {g.get('pais_destino', destino)}",
            nombre,
            f"{g.get('compra_de', 0):.2f}€",
            f"{g.get('venta_es', g.get('venta_it', 0)):.2f}€",
            f"{g.get('mgl', 0):.2f}",
            f"{g.get('roi', 0):.2f}",
            f"{g.get('margen', 0):.2f}€",
        ])

    print(tabulate(rows, headers=headers, tablefmt="rounded_outline", stralign="left"))

    # Mostrar URLs de los mejores
    print(f"\n{'─'*70}")
    print("  URLs de compra:")
    for i, g in enumerate(ganadores[:3], 1):
        nombre = g.get("producto", "N/A")[:40]
        url_compra = g.get("url_compra", "N/A")
        url_venta = g.get("url_venta", "N/A")
        print(f"\n  [{i}] {nombre}")
        print(f"      Compra (DE): {url_compra}")
        print(f"      Venta ({destino}): {url_venta}")

    print(f"\n{'='*70}\n")


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Agente de arbitraje Amazon DE → ES/IT",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  python agent.py --destino ES --max-deals 5
  python agent.py --destino IT --max-deals 3 --categoria "ropa hombre"
  python agent.py --destino ES --max-deals 5 --max-precio 50 --min-roi 25
        """,
    )
    parser.add_argument(
        "--destino",
        type=str,
        default="ES",
        choices=["ES", "IT", "FR"],
        help="País de destino para la reventa (default: ES)",
    )
    parser.add_argument(
        "--max-deals",
        type=int,
        default=5,
        metavar="N",
        help="Número de productos ganadores a encontrar (default: 5)",
    )
    parser.add_argument(
        "--categoria",
        type=str,
        default=None,
        metavar="CATEGORIA",
        help='Categoría específica a buscar (ej. "ropa hombre"). Por defecto explora varias.',
    )
    parser.add_argument(
        "--max-precio",
        type=float,
        default=None,
        metavar="EUR",
        help="Precio máximo de compra en Amazon DE (en €)",
    )
    parser.add_argument(
        "--min-roi",
        type=float,
        default=MIN_ROI_PCT,
        metavar="PCT",
        help=f"ROI mínimo requerido en %% (default: {MIN_ROI_PCT})",
    )
    parser.add_argument(
        "--min-margen",
        type=float,
        default=MIN_MARGIN_EUR,
        metavar="EUR",
        help=f"Margen mínimo por unidad en € (default: {MIN_MARGIN_EUR})",
    )
    # Alias de compatibilidad con el ejemplo del screenshot
    parser.add_argument("--origin", type=str, default="DE", help="País origen (siempre DE)")
    parser.add_argument("--hora-deals", type=int, default=None, help="(Ignorado) para compatibilidad")

    args = parser.parse_args()

    ganadores = run_agent(
        destino=args.destino,
        max_deals=args.max_deals,
        categoria=args.categoria,
        max_precio=args.max_precio,
        min_roi=args.min_roi,
        min_margen=args.min_margen,
    )

    print_results_table(ganadores, args.destino)


if __name__ == "__main__":
    main()
