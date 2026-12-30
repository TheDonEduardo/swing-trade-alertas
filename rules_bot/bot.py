"""Bot de paper trading sin IA para perps de Hyperliquid (reglas de strategy.py).

  python rules_bot/bot.py loop   --state state.json --minutes 340   # opera durante N minutos
  python rules_bot/bot.py report --state state.json [--log bot.log] # informe (Telegram + resumen del job)

- Cada 2 minutos revisa los stop-loss y los cobros parciales con el precio medio de Hyperliquid.
- Al cerrar cada vela de 4 horas (UTC) decide: primero cierres por cambio de tendencia o de régimen
  y luego entradas nuevas, si hay liquidez para el margen.
- El estado (liquidez, posiciones, operaciones cerradas, curva de capital) se guarda en un JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as S  # noqa: E402

API = "https://api.hyperliquid.xyz/info"
START_BALANCE = float(os.environ.get("START_BALANCE", "50"))
HOUR_MS = 3_600_000


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def post(body: dict, tries: int = 5):
    for i in range(tries):
        try:
            r = requests.post(API, json=body, timeout=20)
            if r.status_code == 429:
                raise RuntimeError("429 de Hyperliquid")
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            log(f"   reintento Hyperliquid ({e})")
            time.sleep(5 * (i + 1))


def mids() -> dict[str, float]:
    return {k: float(v) for k, v in post({"type": "allMids"}).items()}


def closed_candles(sym: str, interval: str, count: int) -> list[float]:
    ms = HOUR_MS * (4 if interval == "4h" else 1)
    now = int(time.time() * 1000)
    data = post({"type": "candleSnapshot", "req": {"coin": sym, "interval": interval, "startTime": now - count * ms}})
    return [float(c["c"]) for c in data if int(c["t"]) + ms <= now]


# --------------------------------------------------------------------------- estado


def load(path: str) -> dict:
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {"start": START_BALANCE, "cash": START_BALANCE, "positions": {}, "closed": [], "equity": [], "slot": None}


def save(state: dict, path: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def equity(state: dict, prices: dict[str, float]) -> float:
    total = state["cash"]
    for sym, p in state["positions"].items():
        price = prices.get(sym, p["entry"])
        total += S.position_value(p["side"], p["entry"], p["margin"], price)
    return total


def close(state: dict, sym: str, price: float, reason: str) -> None:
    p = state["positions"].pop(sym)
    notional = p["margin"] * S.LEVERAGE
    value = S.position_value(p["side"], p["entry"], p["margin"], price) - notional * S.FEE
    pnl = value - p["margin"] - notional * S.FEE + p.get("banked", 0)  # con comisión de entrada y cobro parcial
    state["cash"] += value
    state["closed"].append(
        {
            "symbol": sym,
            "side": "LONG" if p["side"] == 1 else "SHORT",
            "entry": p["entry"],
            "exit": price,
            "margin": p.get("margin0", p["margin"]),
            "pnl": round(pnl, 4),
            "reason": reason,
            "opened": p["opened"],
            "closed": int(time.time()),
            "v": p.get("v", 1),
        }
    )
    log(f"   CIERRE {sym} {'LONG' if p['side'] == 1 else 'SHORT'} @ {price} ({reason}) P&L {pnl:+.2f} €")


def open_pos(state: dict, sym: str, side: int, price: float, margin: float) -> None:
    notional = margin * S.LEVERAGE
    state["cash"] -= margin + notional * S.FEE
    state["positions"][sym] = {
        "side": side,
        "entry": price,
        "margin": margin,
        "stop": S.stop_price(side, price),
        "opened": int(time.time()),
        "v": S.VERSION,
    }
    log(f"   APERTURA {'LONG' if side == 1 else 'SHORT'} {sym} x{S.LEVERAGE} @ {price} (margen {margin} €, stop {S.stop_price(side, price):.6g})")


def take_partial(state: dict, sym: str, price: float) -> None:
    """Cobra PARTIAL_SIZE de la posición. El resultado se suma a la operación cuando se cierra del todo."""
    p = state["positions"][sym]
    part = p["margin"] * S.PARTIAL_SIZE
    fee = part * S.LEVERAGE * S.FEE
    value = S.position_value(p["side"], p["entry"], part, price) - fee
    state["cash"] += value
    p["margin0"] = p["margin"]
    p["margin"] -= part
    p["banked"] = round(value - part - fee, 4)
    log(f"   COBRO PARCIAL {sym} {'LONG' if p['side'] == 1 else 'SHORT'} @ {price} P&L {p['banked']:+.2f} €")


def check_stops(state: dict) -> bool:
    if not state["positions"]:
        return False
    prices = mids()
    changed = False
    for sym in list(state["positions"]):
        p = state["positions"][sym]
        price = prices.get(sym)
        if price and ((p["side"] == 1 and price <= p["stop"]) or (p["side"] == -1 and price >= p["stop"])):
            close(state, sym, price, "stop_loss")
            changed = True
        elif price and "banked" not in p and p["side"] * (price - S.partial_price(p["side"], p["entry"])) >= 0:
            take_partial(state, sym, price)
            changed = True
    return changed


def decide(state: dict) -> None:
    btc4 = closed_candles("BTC", "4h", 300)
    e20, e50 = S.ema_series(btc4, 20)[-1], S.ema_series(btc4, 50)[-1]
    regime = S.regime_label(S.classify(btc4[-1], e20, e50))
    log(f"Decisión: régimen {regime.upper()} (BTC 4h {btc4[-1]} · EMA20 {e20:.1f} · EMA50 {e50:.1f})")
    prices = mids()
    signals = []
    for sym in S.SYMBOLS:
        try:
            c4 = btc4 if sym == "BTC" else closed_candles(sym, "4h", 300)
            c1 = closed_candles(sym, "1h", 300)
        except Exception as e:  # noqa: BLE001
            log(f"   {sym}: sin velas ({e})")
            continue
        vol = S.daily_vol(c1)
        if len(c4) < 60 or vol is None:
            continue
        tr = S.classify(c4[-1], S.ema_series(c4, 20)[-1], S.ema_series(c4, 50)[-1])
        rsi = S.rsi_series(c1)[-1]
        price = prices.get(sym, c1[-1])
        p = state["positions"].get(sym)
        reason = S.exit_reason(p["side"], tr, regime) if p else None
        if reason:
            close(state, sym, price, reason)
        if sym not in state["positions"]:
            sig = S.entry_signal(regime, tr, rsi)
            if sig:
                signals.append((sym, sig, price, S.margin_for(state["start"], vol)))
        log(f"   {sym:5s} tendencia {tr:5s} RSI {rsi:5.1f}{'  [posición]' if sym in state['positions'] else ''}")
        time.sleep(1)
    for sym, sig, price, margin in signals:
        if state["cash"] < margin * (1 + S.LEVERAGE * S.FEE):
            log(f"   {sym}: señal {'LONG' if sig == 1 else 'SHORT'} sin liquidez suficiente")
            continue
        open_pos(state, sym, sig, price, margin)
    eq = equity(state, prices)
    state["equity"].append([int(time.time()), round(eq, 4)])
    state["equity"] = state["equity"][-5000:]
    log(f"Capital {eq:.2f} € · liquidez {state['cash']:.2f} € · posiciones {len(state['positions'])}")


def loop(path: str, minutes: float) -> None:
    deadline = time.time() + minutes * 60
    state = load(path)
    save(state, path)
    log(f"Bot de reglas: {minutes:.0f} min · capital inicial {state['start']} € · liquidez {state['cash']:.2f} €")
    while time.time() < deadline:
        try:
            changed = check_stops(state)
            slot = int(time.time() // (S.DECISION_HOURS * 3600))
            if slot != state.get("slot"):
                time.sleep(20)  # que Hyperliquid haya cerrado la vela de la hora
                decide(state)
                state["slot"] = slot
                changed = True
            if changed:
                save(state, path)
        except Exception as e:  # noqa: BLE001
            log(f"Error (se reintenta en el siguiente paso): {e}")
        time.sleep(max(0, min(120, deadline - time.time())))
    save(state, path)
    log("Fin del bloque")


# --------------------------------------------------------------------------- informe


def fmt(x: float) -> str:
    return f"{x:+.2f}"


def report(path: str, log_path: str | None) -> str:
    state = load(path)
    try:
        prices = mids()
    except Exception:  # noqa: BLE001
        prices = {}
    eq = equity(state, prices)
    start = state["start"]
    closed = state["closed"]
    pnls = [c["pnl"] for c in closed]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    lines = [
        "*Bot de reglas sin IA (perps)*",
        f"Capital inicial: {start:.2f} €",
        f"Valor actual: *{eq:.2f} €* ({fmt(eq - start)} € / {fmt((eq / start - 1) * 100)}%)",
        f"Liquidez: {state['cash']:.2f} € · Posiciones abiertas: {len(state['positions'])}",
        f"Cerradas: {len(closed)} ({len(wins)} ganadoras) · P&L realizado: {fmt(sum(pnls))} €",
    ]
    if closed:
        longs = sum(1 for c in closed if c["side"] == "LONG")
        pf = sum(wins) / -sum(losses) if losses and sum(losses) else 0
        lines += [
            f"Lado: {longs} long · {len(closed) - longs} short",
            f"Aciertos: {len(wins) / len(closed):.0%} · Profit factor: {pf:.2f} · Esperanza: {fmt(sum(pnls) / len(closed))} €",
        ]
        new = [c["pnl"] for c in closed if c.get("v", 1) == S.VERSION]
        if new:
            gain, loss = sum(x for x in new if x > 0), -sum(x for x in new if x <= 0)
            lines.append(
                f"Reglas nuevas (v{S.VERSION}): {len(new)} cerradas · P&L {fmt(sum(new))} € · "
                f"Profit factor: {f'{gain / loss:.2f}' if loss else 'n/d'}"
            )
        lines.append("Backtest de las reglas nuevas (2022-2026): aciertos 48 %, profit factor 1,59")
        if len(new) < 30:
            lines.append(f"_Con {len(new)} operaciones de las reglas nuevas aún no es significativo (mínimo ~30)._")
    if state["positions"]:
        lines.append("\n*Posiciones abiertas*")
        for sym, p in state["positions"].items():
            price = prices.get(sym, p["entry"])
            v = S.position_value(p["side"], p["entry"], p["margin"], price)
            lines.append(
                f"• {sym} {'LONG' if p['side'] == 1 else 'SHORT'} {p['entry']:.6g} → {price:.6g} "
                f"({fmt(v - p['margin'])} €, stop {p['stop']:.6g}"
                + (f", ya cobrados {fmt(p['banked'])} €)" if "banked" in p else ")")
            )
    if closed:
        lines.append("\n*Últimas cerradas*")
        for c in closed[-5:]:
            when = datetime.fromtimestamp(c["closed"], timezone.utc).strftime("%d/%m %H:%M")
            why = {"stop_loss": "stop", "cambio_tendencia": "cambio de tendencia", "cambio_regimen": "giro de BTC"}.get(c["reason"], c["reason"])
            lines.append(f"• {when} {c['symbol']} {c['side']} {fmt(c['pnl'])} € ({why})")
    if log_path and os.path.exists(log_path):
        with open(log_path, errors="replace") as f:
            regimes = [line.split("régimen ")[1].split(" ")[0] for line in f if "Decisión: régimen" in line]
        if regimes:
            lines.append(f"\nRégimen en la última decisión: {regimes[-1]}")
    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(text.replace("*", "**") + "\n")
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("CHAT_ID")
    if token and chat:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        r = requests.post(url, json={"chat_id": chat, "text": text[:4000], "parse_mode": "Markdown"}, timeout=20)
        if not r.ok:
            requests.post(url, json={"chat_id": chat, "text": text.replace("*", "")[:4000]}, timeout=20)
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["loop", "report"])
    ap.add_argument("--state", default="state.json")
    ap.add_argument("--minutes", type=float, default=340)
    ap.add_argument("--log")
    a = ap.parse_args()
    if a.cmd == "loop":
        loop(a.state, a.minutes)
    else:
        report(a.state, a.log)


if __name__ == "__main__":
    main()
