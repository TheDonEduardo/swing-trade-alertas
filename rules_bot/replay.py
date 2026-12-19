"""Repite el backtest con el código de strategy.py, para comprobar que el bot aplica las mismas reglas.

Uso: python rules_bot/replay.py candles.json   (candles.json de claudefi_paper/backtest_fetch.py)
"""

from __future__ import annotations

import bisect
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as S  # noqa: E402


def main() -> None:
    C = json.load(open(sys.argv[1]))
    b4 = C["BTC_4h"]
    bc = [x[1] for x in b4]
    e20, e50 = S.ema_series(bc, 20), S.ema_series(bc, 50)
    reg = {x[0] + 4 * 3600e3: S.regime_label(S.classify(bc[i], e20[i], e50[i])) for i, x in enumerate(b4) if e50[i]}
    regt = sorted(reg)

    def regime_at(t: float) -> str | None:
        j = bisect.bisect_right(regt, t) - 1
        return reg[regt[j]] if j >= 0 else None

    rets = []
    for sym in S.SYMBOLS:
        c = C[f"{sym}_1h"]
        ts = [x[0] for x in c]
        cl = [x[1] for x in c]
        hi = [x[2] for x in c]
        lo = [x[3] for x in c]
        E20, E50, R = S.ema_series(cl, 20), S.ema_series(cl, 50), S.rsi_series(cl)
        pos = None
        for i in range(60, len(c)):
            tr = S.classify(cl[i], E20[i], E50[i])
            if pos:
                side, entry = pos
                stp = S.stop_price(side, entry)
                hit = None
                if (side == 1 and lo[i] <= stp) or (side == -1 and hi[i] >= stp):
                    hit = stp
                elif i % S.DECISION_HOURS == 0 and S.exit_on_flip(side, tr):
                    hit = cl[i]
                if hit is not None:
                    rets.append(S.LEVERAGE * (side * (hit - entry) / entry - 2 * S.FEE) * 100)
                    pos = None
                continue
            if i % S.DECISION_HOURS:
                continue
            sig = S.entry_signal(regime_at(ts[i] + 3600e3), tr, R[i])
            if sig:
                pos = (sig, cl[i])
    w = [r for r in rets if r > 0]
    lo_ = [r for r in rets if r <= 0]
    print(
        f"ops {len(rets)} aciertos {len(w) / len(rets) * 100:.0f}% PF {sum(w) / -sum(lo_):.2f} "
        f"P&L {sum(rets) * 5 / 100:+.2f}€ (5 € de margen por operación)"
    )


if __name__ == "__main__":
    main()
