#!/usr/bin/env python3
"""Escaner de mediano plazo (swing de semanas a meses). Solo lectura, educativo.

Reutiliza las funciones de red y de calendario de trader-scanner/scan.py
(repo MIT Jakeschincariol/day-trader-skill) y aplica reglas de mediano plazo:

  stage2_trend       cierre > SMA50 > SMA150 > SMA200, SMA200 subiendo (vs hace
                     20 sesiones), >= 30% sobre el minimo de 52 semanas, a <= 25%
                     del maximo de 52 semanas y rendimiento 6m mejor que SPY.
  base_breakout_52w  stage2 + cierre en nuevo maximo de cierre de 52 semanas con
                     volumen >= 1.5x el promedio de 50 sesiones.
  pullback_sma50     stage2 + estuvo >= 10% sobre la SMA50 en las ultimas 20
                     sesiones y ahora esta entre 0% y 3% sobre ella, RSI 40-55.
  vcp_contraction    stage2 + tres ventanas de 20 sesiones con rango (max-min)/max
                     decreciente, la ultima < 10%, y cierre a <= 5% del maximo de
                     esas 60 sesiones (aproximacion simple de VCP).

Invalidacion: se reportan dos niveles, el minimo de la base reciente (15
sesiones; 10 en un pullback) y cierre - 2 x ATR(14) diario.

Pasos:
  1. Etapa 1: spark de Yahoo (20 simbolos por peticion, 2 anos de cierres) para
     todo el universo -> filtro de liquidez y plantilla stage2.
  2. Etapa 2: grafico v8 (OHLCV, 2 anos) solo para los que pasan stage2 ->
     volumen, ATR, VCP, invalidacion.

Uso (desde la carpeta de trabajo donde vive trader/universe.txt):
  python3 swing_scan.py --scan-py <ruta>/trader-scanner/scan.py
  python3 swing_scan.py --scan-py ... --symbols META,MSFT,NVDA   # prueba rapida
Escribe trader/swing_watchlist.json. Nunca coloca ordenes.
"""
import argparse
import datetime
import importlib.util
import json
import os
import sys

NOTE = "Un escaneo es una lista de graficos que coinciden con una regla, no una lista de compras."


def load_scan(path):
    if not path or not os.path.exists(path):
        sys.exit("swing_scan: no encuentro scan.py (--scan-py %r)" % path)
    spec = importlib.util.spec_from_file_location("dts_scan", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sma(xs, n, end=None):
    seg = xs[:end] if end else xs
    if len(seg) < n:
        return None
    return sum(seg[-n:]) / float(n)


def daily_bars(S, series, now_utc):
    """Barras diarias completas: [(fecha, o, h, l, c, v)] (h/l/v pueden ser None en spark)."""
    now = S.to_eastern(now_utc)
    today = now.date()
    ses = S.session(today)
    today_done = ses is None or now.time() >= ses[1]
    n = len(series["t"])

    def col(k):
        v = series.get(k)
        return v if isinstance(v, list) else [None] * n
    o, h, l, c, v = col("o"), col("h"), col("l"), col("c"), col("v")
    out = {}
    for i, ts in enumerate(series["t"]):
        if c[i] is None:
            continue
        d = S.ts_to_eastern(ts).date()
        if d > today or (d == today and not today_done):
            continue
        out[d] = (d, o[i], h[i], l[i], float(c[i]), v[i])
    return [out[d] for d in sorted(out)]


def stage2(c, spy_ret6m):
    """c = cierres (>= 260). -> (bool, numeros)."""
    last = c[-1]
    s50, s150, s200 = sma(c, 50), sma(c, 150), sma(c, 200)
    s200_prev = sma(c, 200, end=-20)
    hi52, lo52 = max(c[-252:]), min(c[-252:])
    ret6m = c[-1] / c[-127] - 1 if len(c) >= 127 else None
    rs = (ret6m - spy_ret6m) if (ret6m is not None and spy_ret6m is not None) else None
    ok = (s50 and s150 and s200 and s200_prev
          and last > s50 > s150 > s200 and s200 > s200_prev
          and last >= 1.30 * lo52 and last >= 0.75 * hi52
          and rs is not None and rs > 0)
    return bool(ok), {"sma50": s50, "sma150": s150, "sma200": s200, "hi52": hi52, "lo52": lo52,
                      "ret6m": ret6m, "rs6m_vs_spy": rs}


def atr(h, l, c, n=14):
    tr = []
    for i in range(1, len(c)):
        if h[i] is None or l[i] is None:
            continue
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    if len(tr) < n:
        return None
    a = sum(tr[:n]) / n
    for x in tr[n:]:
        a = (a * (n - 1) + x) / n
    return a


def detail_rules(S, bars, nums):
    """bars OHLCV completas (>= 260). -> (reglas extra, numeros)."""
    c = [b[4] for b in bars]
    h = [b[2] if b[2] is not None else b[4] for b in bars]
    l = [b[3] if b[3] is not None else b[4] for b in bars]
    v = [b[5] or 0 for b in bars]
    last = c[-1]
    tags = []
    vol50 = sum(v[-51:-1]) / 50.0 if len(v) > 51 else None
    volx = (v[-1] / vol50) if vol50 else None
    if last > max(c[-253:-1]) and volx is not None and volx >= 1.5:
        tags.append("base_breakout_52w")
    r = S.rsi(c)
    s50 = nums["sma50"]
    if s50 and max(c[-20:]) >= 1.10 * s50 and 0 <= last / s50 - 1 <= 0.03 and r is not None and 40 <= r <= 55:
        tags.append("pullback_sma50")
    depths = []
    for k in (3, 2, 1):
        hh, ll = h[-20 * k:len(h) - 20 * (k - 1) or None], l[-20 * k:len(l) - 20 * (k - 1) or None]
        depths.append((max(hh) - min(ll)) / max(hh))
    hi60 = max(h[-60:])
    if depths[0] > depths[1] > depths[2] and depths[2] < 0.10 and last >= 0.95 * hi60:
        tags.append("vcp_contraction")
    a = atr(h, l, c)
    base_n = 10 if tags == ["pullback_sma50"] else 15
    base_low = min(l[-base_n:])
    atr_stop = last - 2 * a if a else None
    return tags, {"rsi": r, "vol50": vol50, "volx": volx, "atr14": a, "vcp_depths": depths,
                  "base_low": base_low, "atr_stop": atr_stop, "hi60": hi60}


def r2(x, n=2):
    return None if x is None else round(x, n)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scan-py", required=True, help="ruta a trader-scanner/scan.py")
    ap.add_argument("--universe", default="trader/universe.txt")
    ap.add_argument("--symbols", help="lista separada por comas (en lugar del universo)")
    ap.add_argument("--min-price", type=float, default=10.0)
    ap.add_argument("--min-volume", type=float, default=500000, help="volumen de hoy (etapa 1)")
    ap.add_argument("--min-dollar-vol", type=float, default=20e6, help="promedio 50d precio x volumen (etapa 2)")
    ap.add_argument("--max-detail", type=int, default=400, help="maximo de graficos v8 en la etapa 2")
    ap.add_argument("--show", type=int, default=25)
    ap.add_argument("--out", default="trader/swing_watchlist.json")
    a = ap.parse_args()
    S = load_scan(a.scan_py)
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    if a.symbols:
        syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    else:
        if not os.path.exists(a.universe):
            sys.exit("swing_scan: falta %s: corre primero `scan.py universe`" % a.universe)
        syms = S.symbols_from_file(a.universe)
    syms = [s for s in dict.fromkeys(syms) if s != "SPY"]

    # SPY como referencia
    try:
        spy = daily_bars(S, S.parse_chart(S.yahoo_get(S.chart_path("SPY", "2y", "1d")), "SPY"), now)
    except Exception as e:
        sys.exit("swing_scan: no pude leer SPY de Yahoo: %s" % e)
    spy_c = [b[4] for b in spy]
    spy_ret6m = spy_c[-1] / spy_c[-127] - 1
    print("Etapa 1: %d simbolos, cierres de 2 anos (Yahoo spark)..." % len(syms), file=sys.stderr)
    data, failed = S.fetch_spark(syms, "2y", "1d", S.PAUSE)
    if syms and not data:
        sys.exit("swing_scan: Yahoo no devolvio datos (%s)" % (next(iter(failed.values()), "?")))

    counts = {"universe": len(syms), "fetched": len(data), "failed": len(failed), "illiquid": 0,
              "short": 0, "scanned": 0, "stage2": 0, "detailed": 0, "thin_dollar_vol": 0}
    cands = []
    for s in syms:
        ser = data.get(s)
        if not ser:
            continue
        meta = ser.get("meta") or {}
        bars = daily_bars(S, ser, now)
        price = meta.get("regularMarketPrice") or (bars[-1][4] if bars else None)
        vol = meta.get("regularMarketVolume")
        if price is None or price < a.min_price or vol is None or vol < a.min_volume:
            counts["illiquid"] += 1
            continue
        if len(bars) < 260:
            counts["short"] += 1
            continue
        counts["scanned"] += 1
        ok, nums = stage2([b[4] for b in bars], spy_ret6m)
        if ok:
            counts["stage2"] += 1
            cands.append((price * vol, s, nums))
    cands.sort(reverse=True)
    cands = cands[:a.max_detail]

    print("Etapa 2: %d graficos OHLCV (Yahoo v8)..." % len(cands), file=sys.stderr)
    hits = []
    for k, (_, s, nums) in enumerate(cands):
        if k:
            S.SLEEP(S.PAUSE)
        try:
            bars = daily_bars(S, S.parse_chart(S.yahoo_get(S.chart_path(s, "2y", "1d")), s), now)
        except Exception:
            continue
        if len(bars) < 260:
            continue
        counts["detailed"] += 1
        tags, d = detail_rules(S, bars, nums)
        last = bars[-1][4]
        dv = (d["vol50"] or 0) * last
        if dv < a.min_dollar_vol:
            counts["thin_dollar_vol"] += 1
            continue
        ret5 = last / bars[-6][4] - 1 if len(bars) > 6 else None
        hits.append({
            "symbol": s, "setups": ["stage2_trend"] + tags, "price": r2(last), "close_date": bars[-1][0].isoformat(),
            "rsi": r2(d["rsi"], 1), "sma50": r2(nums["sma50"]), "sma150": r2(nums["sma150"]), "sma200": r2(nums["sma200"]),
            "pct_from_52w_high": r2((last / nums["hi52"] - 1) * 100, 1),
            "rs6m_vs_spy_pts": r2(nums["rs6m_vs_spy"] * 100, 1), "ret_5d_pct": r2(ret5 * 100 if ret5 is not None else None, 1),
            "volume_x50": r2(d["volx"]), "avg_dollar_vol_50d_m": r2(dv / 1e6, 0), "atr14": r2(d["atr14"]),
            "invalidation_base_low": r2(d["base_low"]), "invalidation_2atr": r2(d["atr_stop"]),
            "risk_base_pct": r2((1 - d["base_low"] / last) * 100, 1),
            "risk_2atr_pct": r2((1 - d["atr_stop"] / last) * 100, 1) if d["atr_stop"] else None,
            "vcp_depths_pct": [r2(x * 100, 1) for x in d["vcp_depths"]],
        })
    hits.sort(key=lambda x: -(x["avg_dollar_vol_50d_m"] or 0))
    counts["hits"] = len(hits)
    counts["with_extra_setup"] = sum(1 for x in hits if len(x["setups"]) > 1)

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    doc = {"created_by": "swing_scan", "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "spy_ret6m_pct": r2(spy_ret6m * 100, 1),
           "counts": counts, "filters": {"min_price": a.min_price, "min_volume": a.min_volume, "min_dollar_vol": a.min_dollar_vol},
           "hits": hits, "note": NOTE}
    with open(a.out, "w") as fh:
        json.dump(doc, fh, indent=1)

    print("Universo %d | descargados %d | fallidos %d | iliquidos %d | historia corta %d | escaneados %d | stage2 %d | "
          "detallados %d | volumen $ insuficiente %d | coincidencias %d (con regla extra: %d). SPY 6m %+.1f%%." % (
              counts["universe"], counts["fetched"], counts["failed"], counts["illiquid"], counts["short"], counts["scanned"],
              counts["stage2"], counts["detailed"], counts["thin_dollar_vol"], counts["hits"], counts["with_extra_setup"], spy_ret6m * 100))
    extra = [x for x in hits if len(x["setups"]) > 1] + [x for x in hits if len(x["setups"]) == 1]
    for x in extra[:a.show]:
        print("  %-6s $%-9s %-48s RSI %5s  52w %6s%%  RS %+6s  inval base %s (-%s%%) / 2ATR %s (-%s%%)" % (
            x["symbol"], x["price"], ",".join(x["setups"]), x["rsi"], x["pct_from_52w_high"], x["rs6m_vs_spy_pts"],
            x["invalidation_base_low"], x["risk_base_pct"], x["invalidation_2atr"], x["risk_2atr_pct"]))
    print("Escribi %s. %s" % (a.out, NOTE))


if __name__ == "__main__":
    main()
