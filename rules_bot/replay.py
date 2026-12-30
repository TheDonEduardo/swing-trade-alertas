"""Backtest de cartera con el código de strategy.py: 50 €, liquidez real, comisiones y financiación (funding).

  python rules_bot/replay.py fetch datos.json   # velas de 1h y funding de Binance desde 2022 (~1 min)
  python rules_bot/replay.py run datos.json     # resultado por año y arranques de 12 meses
"""

from __future__ import annotations

import io
import json
import os
import sys
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as S  # noqa: E402

BASE = "https://data.binance.vision/data/futures/um"
HOUR = 3_600_000
START = 50.0


def get(url: str) -> list[str]:
    for attempt in range(4):
        try:
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url, timeout=40).read()))
            return z.read(z.namelist()[0]).decode().splitlines()
        except urllib.error.HTTPError as e:
            if e.code == 404:  # el símbolo aún no cotizaba o el archivo no está publicado
                return []
            if attempt == 3:
                raise
        except OSError:
            if attempt == 3:
                raise
    return []


def fetch(path: str) -> None:
    now = datetime.now(timezone.utc)
    months = [f"{y}-{m:02d}" for y in range(2022, now.year + 1) for m in range(1, 13) if (y, m) <= (now.year, now.month)]
    days = [(now - timedelta(days=d)).strftime("%Y-%m-%d") for d in range(1, 40)]
    jobs = []
    for s in S.SYMBOLS:
        p = f"{s}USDT"
        jobs += [(s, "k", f"{BASE}/monthly/klines/{p}/1h/{p}-1h-{m}.zip") for m in months]
        jobs += [(s, "k", f"{BASE}/daily/klines/{p}/1h/{p}-1h-{d}.zip") for d in days]
        jobs += [(s, "f", f"{BASE}/monthly/fundingRate/{p}/{p}-fundingRate-{m}.zip") for m in months]
    with ThreadPoolExecutor(24) as ex:
        files = list(ex.map(lambda j: get(j[2]), jobs))
    k: dict = {s: {} for s in S.SYMBOLS}
    f: dict = {s: {} for s in S.SYMBOLS}
    for (s, kind, _), rows in zip(jobs, files):
        for row in rows:
            c = row.split(",")
            if not c[0].isdigit():
                continue
            t = int(c[0]) // HOUR
            if kind == "k":
                k[s][t] = [float(c[4]), float(c[2]), float(c[3])]  # cierre, máximo, mínimo
            else:
                f[s][t] = float(c[-1])
    with open(path, "w") as out:
        json.dump({"k": k, "f": f}, out)


def prepare(data: dict):
    """Por hora y símbolo: (cierre, máximo, mínimo, funding, tendencia 4h, RSI 1h, volatilidad)."""
    table: dict[int, dict] = {}
    for s in S.SYMBOLS:
        k = {int(t): v for t, v in data["k"][s].items()}
        funding = {int(t): v for t, v in data["f"][s].items()}
        hours = sorted(k)
        closes = [k[t][0] for t in hours]
        rsi = S.rsi_series(closes)
        ends = [t for t in hours if (t + 1) % 4 == 0]
        c4 = [k[t][0] for t in ends]
        e20, e50 = S.ema_series(c4, 20), S.ema_series(c4, 50)
        trend = {t: S.classify(c, a, b) for t, c, a, b in zip(ends, c4, e20, e50)}
        for i, t in enumerate(hours):
            tr = trend.get(t)
            vol = S.daily_vol(closes[i - S.VOL_HOURS : i + 1]) if tr and i >= S.VOL_HOURS else None
            table.setdefault(t, {})[s] = (*k[t], funding.get(t, 0.0), tr, rsi[i], vol)
    return table


def simulate(table: dict, first: int, last: int):
    cash, pos, closed, curve = START, {}, [], []
    price: dict[str, float] = {}
    for t in range(first, last + 1):
        row = table.get(t, {})
        decide = (t + 1) % S.DECISION_HOURS == 0 and "BTC" in row
        regime = S.regime_label(row["BTC"][4]) if decide else None
        for s, (c, hi, lo, fund, tr, _, _) in row.items():
            price[s] = c
            if s not in pos:
                continue
            side, entry, margin, stop, banked = pos[s]
            cash -= side * fund * margin * S.LEVERAGE * c / entry
            out = stop if (side == 1 and lo <= stop) or (side == -1 and hi >= stop) else None
            target = S.partial_price(side, entry)
            if out is None and banked is None and (hi >= target if side == 1 else lo <= target):
                part = margin * S.PARTIAL_SIZE
                fee = part * S.LEVERAGE * S.FEE
                value = S.position_value(side, entry, part, target) - fee
                cash += value
                margin, banked = margin - part, value - part - fee
                pos[s] = (side, entry, margin, stop, banked)
            if out is None and decide and S.exit_reason(side, tr, regime):
                out = c
            if out is not None:
                fee = margin * S.LEVERAGE * S.FEE
                value = S.position_value(side, entry, margin, out) - fee
                cash += value
                closed.append((t, value - margin - fee + (banked or 0)))
                del pos[s]
        if decide:
            for s in S.SYMBOLS:
                if s in pos or s not in row or row[s][6] is None:
                    continue
                c, _, _, _, tr, rsi, vol = row[s]
                side = S.entry_signal(regime, tr, rsi)
                margin = S.margin_for(START, vol)
                cost = margin * (1 + S.LEVERAGE * S.FEE)
                if side and cash >= cost:
                    cash -= cost
                    pos[s] = (side, c, margin, S.stop_price(side, c), None)
        curve.append(cash + sum(S.position_value(sd, e, m, price[s]) for s, (sd, e, m, _, _) in pos.items()))
    return closed, curve


def drawdown(curve: list[float]) -> float:
    peak, worst = START, 0.0
    for v in curve:
        peak = max(peak, v)
        worst = max(worst, 1 - v / peak)
    return worst


def run(path: str) -> None:
    with open(path) as f:
        table = prepare(json.load(f))
    first, last = min(table) + 300, max(table)
    closed, _ = simulate(table, first, last)
    wins, losses = [p for _, p in closed if p > 0], [p for _, p in closed if p <= 0]
    print(f"ops {len(closed)} · aciertos {len(wins) / len(closed):.0%} · profit factor {sum(wins) / -sum(losses):.2f}")
    years: dict[int, float] = {}
    for t, p in closed:
        y = datetime.fromtimestamp(t * 3600, timezone.utc).year
        years[y] = years.get(y, 0) + p
    print("P&L por año: " + " · ".join(f"{y}: {p:+.1f} €" for y, p in years.items()))
    runs = [simulate(table, a, a + 8760)[1] for a in range(first, last - 8760, 730)]
    finals = sorted(c[-1] for c in runs)
    dds = sorted(drawdown(c) for c in runs)
    print(
        f"{len(runs)} arranques de 12 meses con {START:.0f} €: final mediano {finals[len(finals) // 2]:.1f} €, "
        f"peor {finals[0]:.1f} €, ganan {sum(x > START for x in finals) / len(finals):.0%}, "
        f"caída mediana {dds[len(dds) // 2]:.0%}, peor caída {dds[-1]:.0%}"
    )


if __name__ == "__main__":
    {"fetch": fetch, "run": run}[sys.argv[1]](sys.argv[2])
