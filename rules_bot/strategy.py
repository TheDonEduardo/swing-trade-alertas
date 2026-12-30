"""Reglas del bot sin IA, versión 5 (backtest de 2022 a 2026 en replay.py; motivos en README.md).

- Régimen: última vela de 4h cerrada de BTC. Bajista si precio < EMA20 < EMA50, alcista si precio > EMA20 > EMA50,
  neutral en otro caso.
- Tendencia de cada símbolo: la misma regla, también con velas de 4h cerradas.
- Entrada larga: régimen alcista + tendencia alcista + RSI de 1h < 75. Entrada corta: régimen bajista + tendencia
  bajista + RSI de 1h > 25. En régimen neutral no se abre nada.
- Filtro de volatilidad: no se abre en monedas con volatilidad diaria (7 días) superior al 5 %. Las posiciones ya
  abiertas no se tocan.
- Salida: cuando la tendencia del símbolo o el régimen de BTC se ponen en contra, o stop-loss al perder el 66,7 %
  del margen (13,33 % del precio con 5x).
- Take-profit: al ir ganando un 3 % en el precio (15 % del margen con 5x) se cierra la posición entera. Solo se
  vuelve a entrar en la siguiente decisión de 4h.
- Margen: 5 % del capital inicial, más pequeño en las monedas que más se mueven y mayor en las tranquilas.
"""

from __future__ import annotations

import math

SYMBOLS = ["BTC", "ETH", "SOL", "HYPE", "XRP", "DOGE", "AAVE", "ENA", "SUI", "LINK", "AVAX", "BNB"]
LEVERAGE = 5
STOP_LOSS_PCT = 200 / 3  # % del margen
TAKE_PROFIT_PCT = 3.0  # % de movimiento del precio a favor con el que se cierra la posición entera
MARGIN_FRACTION = 0.05  # margen base por operación, como fracción del capital inicial
TARGET_VOL = 0.04  # volatilidad diaria con la que se usa justo el margen base
MARGIN_SCALE = (0.4, 1.6)  # límites del ajuste por volatilidad
VOL_HOURS = 168  # la volatilidad se mide con 7 días de velas de 1h
MAX_VOL = 0.05  # volatilidad diaria por encima de la cual no se abren posiciones nuevas
FEE = 0.00065  # por lado sobre el nocional: comisión taker 0,045 % + 0,02 % de deslizamiento
DECISION_HOURS = 4  # se decide al cerrar cada vela de 4h
VERSION = 5  # se guarda en cada operación para separar resultados


def ema_series(xs: list[float], p: int) -> list[float | None]:
    k = 2 / (p + 1)
    out: list[float | None] = []
    e = None
    for i, x in enumerate(xs):
        if i < p - 1:
            out.append(None)
            continue
        e = sum(xs[i - p + 1 : i + 1]) / p if e is None else (x - e) * k + e
        out.append(e)
    return out


def rsi_series(xs: list[float], p: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(xs)
    g = l = 0.0
    for i in range(1, len(xs)):
        d = xs[i] - xs[i - 1]
        if i <= p:
            g += max(d, 0)
            l += max(-d, 0)
            if i == p:
                g /= p
                l /= p
                out[i] = 100 - 100 / (1 + g / l) if l else 100
        else:
            g = (g * (p - 1) + max(d, 0)) / p
            l = (l * (p - 1) + max(-d, 0)) / p
            out[i] = 100 - 100 / (1 + g / l) if l else 100
    return out


def classify(close: float, e20: float | None, e50: float | None) -> str:
    if e20 is None or e50 is None:
        return "range"
    if close > e20 > e50:
        return "up"
    if close < e20 < e50:
        return "down"
    return "range"


def regime_label(trend: str) -> str:
    return {"up": "bull", "down": "bear"}.get(trend, "neutral")


def entry_signal(regime: str, trend: str, rsi: float | None, vol: float | None) -> int:
    """+1 largo, -1 corto, 0 nada."""
    if rsi is None or vol is None or vol > MAX_VOL:
        return 0
    if regime == "bull" and trend == "up" and rsi < 75:
        return 1
    if regime == "bear" and trend == "down" and rsi > 25:
        return -1
    return 0


def exit_reason(side: int, trend: str, regime: str) -> str | None:
    against = {1: ("down", "bear"), -1: ("up", "bull")}[side]
    if trend == against[0]:
        return "cambio_tendencia"
    if regime == against[1]:
        return "cambio_regimen"
    return None


def daily_vol(closes: list[float]) -> float | None:
    """Volatilidad diaria a partir de los cierres de 1h de los últimos 7 días."""
    xs = closes[-VOL_HOURS - 1 :]
    if len(xs) <= VOL_HOURS:
        return None
    return math.sqrt(sum(math.log(b / a) ** 2 for a, b in zip(xs, xs[1:])) / VOL_HOURS * 24)


def margin_for(start: float, vol: float) -> float:
    lo, hi = MARGIN_SCALE
    return round(start * MARGIN_FRACTION * min(hi, max(lo, TARGET_VOL / vol if vol else hi)), 2)


def stop_price(side: int, entry: float) -> float:
    return entry * (1 - side * STOP_LOSS_PCT / 100 / LEVERAGE)


def take_profit_price(side: int, entry: float) -> float:
    return entry * (1 + side * TAKE_PROFIT_PCT / 100)


def position_value(side: int, entry: float, margin: float, price: float, lev: float = LEVERAGE) -> float:
    """Valor de la posición (margen + P&L), sin comisión de salida."""
    return max(0.0, margin + side * margin * lev * (price - entry) / entry)
