#!/usr/bin/env python3
"""
potenzial.py — Potenzial-Scan über die ganze Statistik. 30.11.2026.

Lucas 30.11.: „Wichtig ist, wir müssen immer wissen, was Potenzial hat. Das Polymarket-außerhalb-der-Top-5-Ding haben
wir wieder nur mit Nachfragen gefunden — das müssen wir am Schirm haben, im Montagscheck."

Sucht jede Art (auch stille Messungen) und jede Kombination aus bis zu zwei Merkmalen ab:
Sportart · vor Anpfiff/live · Top-5/sonst · Markt · Quotenband. Fenster: letzte 60 Tage.

POTENZIAL  (nicht im Public): ≥ 40 Tipps, Rendite > +5 %, Untergrenze (z = 1,645) > 0, Treffer über dem, was die Quote
           sagt, und BEIDE zeitlichen Hälften im Plus — eine Strähne allein reicht nicht.
WACKELT    (Public-Kanal): ≥ 20 Public-Tipps in einem Merkmal, Rendite < −10 %, beide Hälften im Minus.
Von mehreren Treffern derselben Art bleibt der allgemeinste (weniger Merkmale); ein engerer nur, wenn er jeden
allgemeineren um mindestens ein Neuntel schlägt — dann zeigt er die eigentliche Ecke (so wie PS1: Polymarket live ohne
Top-5). Arten, die aus einer Strähne zur Regel wurden, zählen erst ab ihrer Regel (SEIT).

Aufruf: python3 potenzial.py <statistik.json bzw. d/<zeit>-s.json> [--json]
REIN bis auf main().
"""
from __future__ import annotations

import itertools
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone

TAGE = 60
MIN_N, MIN_ROI = 40, 5.0
PUB_MIN_N, PUB_MAX_ROI = 20, -10.0
# Nicht abspielbar oder kein eigener Tipp: Wal-Ergebnis zur Wal-Quote, Wiederholungen, echte Käufe, beendete Versuche
AUS = {"stakeWal", "polyEcht", "ki", "kiTop3", "publicNein", "publicPoly", "publicPolyNein", "publicGegenwind",
       "publicQuote", "publicNL", "publicErg"}
ES = re.compile(r"^(CS2|DOTA ?2?|LOL|VALORANT|ESPORTS?|OVERWATCH|R6|COD|MLBB|HOK|RL)$|counter-strike|dota|league of legends|valorant", re.I)
SEIT = {"stakeTeam": "2026-11-16T14:00", "profiEin": "2026-11-24T17:30", "serieLang": "2026-11-24T12:55"}
TEN = re.compile(r"\b(ATP|WTA|ITF|Challenger|Tennis|WTT)\b", re.I)


def sport(z):
    l, t = str(z[6] or ""), str(z[9] or "")
    if ES.search(l) or ES.search(t.split(":")[0]):
        return "E-Sport"
    if TEN.search(l):
        return "Tennis"
    return "Fußball"


def markt(z):
    a = str(z[10] or "").strip()
    if re.match(r"(?i)^(over|über|ueber)\b", a):
        return "Über"
    if re.match(r"(?i)^(under|unter)\b", a):
        return "Unter"
    if re.match(r"(?i)^(the draw|draw|remis|unentschieden|x)$", a):
        return "Remis"
    if re.search(r"(?i)handicap|[+-]\d|both|beide|ja|nein|yes|no\b|ecken|corner", a):
        return "Andere"
    return "Sieg"


def band(z):
    q = z[4] or 0
    return "Quote < 1,50" if q < 1.5 else "Quote 1,50–2,19" if q < 2.2 else "Quote 2,20–2,99" if q < 3 else "Quote ≥ 3,00"


MERKMALE = {"Sport": sport, "Phase": lambda z: "live" if z[8] else "vor Anpfiff",
            "Liga": lambda z: "Top-5" if z[7] else "ohne Top-5", "Markt": markt, "Quote": band}


def kennz(Z):
    ab = [z for z in Z if z[2] is not None and not (z[2] == 0 and z[3] != 1)]
    n = len(ab)
    if n < 2:
        return None
    m = sum(z[2] for z in ab) / n
    sd = math.sqrt(sum((z[2] - m) ** 2 for z in ab) / (n - 1))
    mq = [z for z in ab if (z[4] or 0) > 1]
    return {"n": n, "roi": 100 * m, "ug": 100 * (m - 1.645 * sd / math.sqrt(n)), "se": 100 * sd / math.sqrt(n),
            "treffer": 100 * sum(1 for z in ab if z[3] == 1) / n,
            "erwartet": 100 * sum(1 / z[4] for z in mq) / len(mq) if mq else None, "einh": sum(z[2] for z in ab)}


def haelften(Z):
    ab = sorted((z for z in Z if z[2] is not None and not (z[2] == 0 and z[3] != 1)), key=lambda z: z[0])
    h = len(ab) // 2
    return kennz(ab[:h]), kennz(ab[h:])


def segmente(zeilen, arten_filter=None):
    """→ {(art, ((merkmal, wert), …)): [zeilen]} für Art allein, Art × 1 Merkmal, Art × 2 Merkmale. REIN."""
    seg = {}
    for z in zeilen:
        art = z[1]
        if arten_filter and not arten_filter(art):
            continue
        w = {k: f(z) for k, f in MERKMALE.items()}
        for r in (0, 1, 2):
            for combo in itertools.combinations(sorted(w), r):
                seg.setdefault((art, tuple((k, w[k]) for k in combo)), []).append(z)
    return seg


def scan(zeilen, jetzt=None, tage=TAGE):
    jetzt = jetzt or datetime.now(timezone.utc)
    ab = (jetzt - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M")
    Z = [z for z in zeilen if z[0] >= ab and z[0] >= SEIT.get(z[1], "")]
    pot = []
    for (art, combo), L in segmente(Z, lambda a: a not in AUS and not a.startswith("public") and not a.endswith("Wdh")).items():
        k = kennz(L)
        if not k or k["n"] < MIN_N or k["roi"] <= MIN_ROI or k["ug"] <= 0 or k["erwartet"] is None or k["treffer"] <= k["erwartet"]:
            continue
        h1, h2 = haelften(L)
        if not h1 or not h2 or h1["roi"] <= 0 or h2["roi"] <= 0:
            continue
        pot.append({"art": art, "merkmale": dict(combo), "k": k, "h1": round(h1["roi"], 1), "h2": round(h2["roi"], 1)})
    # allgemeinster Treffer je Art, außer ein engerer ist deutlich besser
    pot.sort(key=lambda x: (x["art"], len(x["merkmale"])))
    behalten = []
    for x in pot:
        eltern = [y for y in behalten if y["art"] == x["art"] and all(x["merkmale"].get(k) == v for k, v in y["merkmale"].items())]
        # engere Ecke nur, wenn sie JEDEN allgemeineren Treffer deutlich schlägt und nicht dieselben Tipps sind
        if eltern and any(x["k"]["roi"] < y["k"]["roi"] / 0.9 or x["k"]["n"] == y["k"]["n"] for y in eltern):
            continue
        behalten.append(x)
    behalten.sort(key=lambda x: -x["k"]["ug"])
    wack = []
    for (art, combo), L in segmente(Z, lambda a: a == "public").items():
        if not combo:
            continue
        k = kennz(L)
        if not k or k["n"] < PUB_MIN_N or k["roi"] >= PUB_MAX_ROI:
            continue
        h1, h2 = haelften(L)
        if h1 and h2 and h1["roi"] < 0 and h2["roi"] < 0:
            wack.append({"art": art, "merkmale": dict(combo), "k": k, "h1": round(h1["roi"], 1), "h2": round(h2["roi"], 1)})
    wack.sort(key=lambda x: x["k"]["roi"])
    return {"tage": tage, "potenzial": behalten[:15], "wackelt": wack[:8]}


def _de(v, n=1):
    return ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):.{n}f}".replace(".", ",")


def text(erg):
    zeilen = [f"POTENZIAL-SCAN · letzte {erg['tage']} Tage · Untergrenze > 0 und beide Hälften im Plus"]
    if not erg["potenzial"]:
        zeilen.append("  (nichts)")
    for x in erg["potenzial"]:
        k = x["k"]
        zeilen.append(f"  {x['art']:12} {' · '.join(x['merkmale'].values()) or 'alle':45} {k['n']:4} Tipps  {_de(k['roi'])} % "
                      f"(≥ {_de(k['ug'])})  Treffer {k['treffer']:.0f} % / Quote {k['erwartet']:.0f} %  Hälften {_de(x['h1'],0)} / {_de(x['h2'],0)} %")
    zeilen.append("WACKELT im Public · beide Hälften im Minus")
    if not erg["wackelt"]:
        zeilen.append("  (nichts)")
    for x in erg["wackelt"]:
        k = x["k"]
        zeilen.append(f"  public       {' · '.join(x['merkmale'].values()):45} {k['n']:4} Tipps  {_de(k['roi'])} %  Hälften {_de(x['h1'],0)} / {_de(x['h2'],0)} %")
    return "\n".join(zeilen)


if __name__ == "__main__":
    d = json.loads(open(sys.argv[1], encoding="utf-8").read())
    e = scan(d["zeilen"])
    print(json.dumps(e, ensure_ascii=False, default=float) if "--json" in sys.argv else text(e))
