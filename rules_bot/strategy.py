"""Reglas del bot sin IA: las mismas que la variante H del backtest (claudefi_paper/backtest.py).

- Régimen: última vela de 4h cerrada de BTC. Bajista si precio < EMA20 < EMA50, alcista si precio > EMA20 > EMA50,
  neutral en otro caso.
- Tendencia de cada símbolo con velas de 1h cerradas: uptrend / downtrend / range (misma regla).
- Entrada larga: régimen alcista + uptrend + RSI < 75. Entrada corta: régimen bajista + downtrend + RSI > 25.
  En régimen neutral no se abre nada.
- Salida: cuando la tendencia del símbolo se da la vuelta (largo en downtrend, corto en uptrend), o stop-loss
  automático al perder el 25 % del margen. Sin take-profit.
"""

from __future__ import annotations

SYMBOLS = ["BTC", "ETH", "SOL", "HYPE", "XRP", "DOGE", "AAVE", "ENA", "SUI", "LINK", "AVAX", "BNB"]
LEVERAGE = 3
STOP_LOSS_PCT = 25.0  # % del margen
MARGIN_FRACTION = 0.10  # margen por operación, como fracción del capital inicial
FEE = 0.00065  # por lado sobre el nocional: comisión taker 0,045 % + 0,02 % de deslizamiento
DECISION_HOURS = 2  # se decide cada 2 horas, como en el backtest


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


def entry_signal(regime: str, trend: str, rsi: float | None) -> int:
    """+1 largo, -1 corto, 0 nada."""
    if rsi is None:
        return 0
    if regime == "bull" and trend == "up" and rsi < 75:
        return 1
    if regime == "bear" and trend == "down" and rsi > 25:
        return -1
    return 0


def exit_on_flip(side: int, trend: str) -> bool:
    return (side == 1 and trend == "down") or (side == -1 and trend == "up")


def stop_price(side: int, entry: float) -> float:
    return entry * (1 - side * STOP_LOSS_PCT / 100 / LEVERAGE)


def position_value(side: int, entry: float, margin: float, price: float) -> float:
    """Valor de la posición (margen + P&L), sin comisión de salida."""
    return max(0.0, margin + side * margin * LEVERAGE * (price - entry) / entry)
