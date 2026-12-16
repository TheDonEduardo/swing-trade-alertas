"""Resumen del paper trading de claudefi (mercado perps) a partir de su base SQLite.

Uso: python claudefi_paper/report.py <ruta/claudefi.db> [ruta_log]
Imprime el resumen en Markdown, lo añade al resumen del job de GitHub Actions
(GITHUB_STEP_SUMMARY) y lo envía a Telegram si hay TELEGRAM_TOKEN y CHAT_ID.
"""
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

import requests

DOMAIN = os.environ.get("CLAUDEFI_DOMAIN", "perps")
START = float(os.environ.get("START_BALANCE", "50"))


def fmt(x):
    return f"{x:+.2f}" if x is not None else "n/d"


def ts(v):
    """Prisma guarda DateTime en SQLite como milisegundos epoch."""
    if v is None:
        return "-"
    try:
        return datetime.fromtimestamp(int(v) / 1000, tz=timezone.utc).strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return str(v)[:16]


def exit_tag(p):
    try:
        how = json.loads(p["metadata"] or "{}").get("closedBy")
    except (ValueError, TypeError):
        how = None
    return {"stop_loss": " (stop)", "take_profit": " (take-profit)"}.get(how, "")


def stats(con, closed, equity):
    """Estadísticas de las operaciones cerradas y caída máxima de la cuenta."""
    pnls = [p["realizedPnl"] or 0 for p in closed]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x < 0]
    lines = ["\n*Estadísticas*"]
    if pnls:
        n = len(pnls)
        avg_win = sum(wins) / len(wins) if wins else 0
        avg_loss = sum(losses) / len(losses) if losses else 0
        lines.append(f"Aciertos: {len(wins)}/{n} ({len(wins) / n * 100:.0f}%)")
        lines.append(f"Ganancia media: {fmt(avg_win)} € · Pérdida media: {fmt(avg_loss)} €")
        if losses:
            lines.append(f"Profit factor: {sum(wins) / abs(sum(losses)):.2f} (>1 gana más de lo que pierde)")
        else:
            lines.append("Profit factor: sin pérdidas todavía")
        lines.append(f"Esperanza por operación: {fmt(sum(pnls) / n)} €")
        lines.append(f"Mejor: {fmt(max(pnls))} € · Peor: {fmt(min(pnls))} €")
        durations = [
            (int(p["closedAt"]) - int(p["openedAt"])) / 3_600_000
            for p in closed
            if p["closedAt"] and p["openedAt"]
        ]
        if durations:
            lines.append(f"Duración media: {sum(durations) / len(durations):.1f} h")
    else:
        lines.append("Aún no hay operaciones cerradas.")

    # Caída máxima sobre la curva de valor (fotos de cada ciclo + valor actual)
    curve = [START] + [
        r[0] for r in con.execute(
            "SELECT totalValueUsd FROM PerformanceSnapshot WHERE domain=? ORDER BY timestamp", (DOMAIN,)
        )
    ] + [equity]
    peak, max_dd = curve[0], 0.0
    for v in curve:
        peak = max(peak, v)
        if peak > 0:
            max_dd = max(max_dd, (peak - v) / peak)
    lines.append(f"Caída máxima: -{max_dd * 100:.1f}% · Máximo de la cuenta: {max(curve):.2f} €")
    if len(pnls) < 30:
        lines.append(f"_Con {len(pnls)} operaciones cerradas aún no es significativo (mínimo ~30)._")
    return lines


def build(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cash = con.execute(f"SELECT {DOMAIN}Balance AS b FROM AgentConfig LIMIT 1").fetchone()["b"]

    open_pos = con.execute(
        "SELECT * FROM Position WHERE domain=? AND status='open' ORDER BY openedAt", (DOMAIN,)
    ).fetchall()
    closed = con.execute(
        "SELECT * FROM Position WHERE domain=? AND status!='open' ORDER BY closedAt", (DOMAIN,)
    ).fetchall()
    decisions = con.execute(
        "SELECT * FROM Decision WHERE domain=? ORDER BY decisionTimestamp DESC LIMIT 6", (DOMAIN,)
    ).fetchall()
    n_decisions = con.execute("SELECT COUNT(*) FROM Decision WHERE domain=?", (DOMAIN,)).fetchone()[0]

    invested = sum(p["currentValueUsd"] or 0 for p in open_pos)
    equity = cash + invested
    pnl = equity - START
    realized = sum(p["realizedPnl"] or 0 for p in closed)
    wins = sum(1 for p in closed if (p["realizedPnl"] or 0) > 0)

    lines = [
        f"*claudefi paper trading ({DOMAIN})*",
        f"Capital inicial: {START:.2f} €",
        f"Valor actual: *{equity:.2f} €* ({fmt(pnl)} € / {pnl / START * 100:+.1f}%)",
        f"Liquidez: {cash:.2f} € · En posiciones: {invested:.2f} €",
        f"Cerradas: {len(closed)} ({wins} ganadoras) · P&L realizado: {fmt(realized)} €",
        f"Decisiones tomadas: {n_decisions}",
    ]
    longs = sum(1 for p in closed if (p["side"] or "").upper() == "LONG")
    shorts = sum(1 for p in closed if (p["side"] or "").upper() == "SHORT")
    if closed:
        lines.append(f"Lado: {longs} long · {shorts} short")
    lines += stats(con, closed, equity)
    if open_pos:
        lines.append("\n*Posiciones abiertas*")
        for p in open_pos:
            upnl = (p["currentValueUsd"] or 0) - (p["entryValueUsd"] or 0)
            lines.append(
                f"• {p['targetName'] or p['target']} {(p['side'] or '').upper()} "
                f"entrada {p['entryPrice'] or 0:g} → {p['currentPrice'] or 0:g} | "
                f"{p['entryValueUsd']:.2f} → {p['currentValueUsd']:.2f} € ({fmt(upnl)})"
            )
    if closed:
        lines.append("\n*Últimas cerradas*")
        for p in closed[-5:]:
            lines.append(
                f"• {ts(p['closedAt'])} {p['targetName'] or p['target']} {(p['side'] or '').upper()} "
                f"P&L {fmt(p['realizedPnl'])} €{exit_tag(p)}"
            )
    if decisions:
        lines.append("\n*Últimas decisiones*")
        for d in decisions:
            reason = (d["reasoning"] or "").replace("\n", " ")[:140]
            conf = d["confidence"] or 0
            lines.append(
                f"• {ts(d['decisionTimestamp'])} {d['action']} {d['target'] or ''} "
                f"{(d['amountUsd'] or 0):.2f}€ conf {conf:.0%}: {reason}"
            )
    return "\n".join(lines)


def main():
    db_path = sys.argv[1]
    text = build(db_path)
    if len(sys.argv) > 2 and os.path.exists(sys.argv[2]):
        with open(sys.argv[2], errors="replace") as f:
            log = f.read()
        errors = log.count("API error") + log.count("Failed to analyze")
        if errors:
            text += f"\n\n⚠️ {errors} errores de la API del modelo en este bloque (ver log del job)."
            if "free-models-per-day" in log:
                text += " Causa: límite diario gratis de OpenRouter agotado (50/día; 1000/día con 10 $ de crédito)."
        stops = log.count("[stop_loss]")
        takes = log.count("[take_profit]")
        if stops or takes:
            text += f"\nCierres automáticos en este bloque: {stops} stop-loss · {takes} take-profit."
    print(text)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(text.replace("*", "**") + "\n")

    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("CHAT_ID")
    if token and chat:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": text[:4000], "parse_mode": "Markdown"},
            timeout=20,
        )
        if not r.ok:  # Markdown roto por caracteres raros en el razonamiento: reintento en texto plano
            requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat, "text": text.replace("*", "")[:4000]},
                timeout=20,
            )


if __name__ == "__main__":
    main()
