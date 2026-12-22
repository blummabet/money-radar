#!/usr/bin/env python3
"""zweitquote.py — zweite, von Betfair unabhängige Live-Quote (API-Football /odds/live) für die KI-Über-Tipps.

22.12.2026 (Lucas: „wo wir vielleicht mit deinem KI-Modell was verbessern können und testweise mal probieren"):
KI-Über liegt auch zur Betfair-Quote 5 Min später im Plus, aber im Markt sind im Mittel nur ein paar hundert Euro.
Offen ist, ob man den Preis wirklich bekommt. Darum der Preis eines Buchmachers für dieselbe Linie.

Prüfen, was der Endpunkt liefert: python3 zweitquote.py --probe (druckt nur Zahlen, nie den Schlüssel).
"""
from __future__ import annotations

import sys

MAERKTE = ("Over/Under Line", "Match Goals", "Over/Under")   # ganze Partie, in dieser Reihenfolge


def _zahl(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def aus_antwort(eintrag, linie):
    """Eintrag aus /odds/live + Linie (2.5) → {"q": Über-Quote, "stand": [h, a], "gesperrt": bool, "markt"} oder None. REIN."""
    if not isinstance(eintrag, dict):
        return None
    status = eintrag.get("status") or {}
    zu = any(status.get(k) for k in ("stopped", "blocked", "finished"))
    teams = eintrag.get("teams") or {}
    stand = [(teams.get(s) or {}).get("goals") for s in ("home", "away")]
    for name in MAERKTE:
        for m in eintrag.get("odds") or []:
            if (m or {}).get("name") != name:
                continue
            for v in m.get("values") or []:
                if str(v.get("value") or "").strip().lower() == "over" and _zahl(v.get("handicap")) == float(linie):
                    q = _zahl(v.get("odd"))
                    if q and q > 1:
                        return {"q": q, "stand": stand, "gesperrt": bool(zu or v.get("suspended")), "markt": name}
    return None


def holen(fixture, linie, get):
    r = (get(f"/odds/live?fixture={int(fixture)}", timeout=6) or {}).get("response") or []
    return aus_antwort(r[0], linie) if r else None


def probe():
    from collections import Counter
    from live_stats import get
    r = (get("/odds/live", timeout=25) or {}).get("response") or []
    print("Spiele mit Live-Quoten:", len(r))
    namen = Counter(m.get("name") for e in r for m in e.get("odds") or [])
    print("Märkte:", namen.most_common(40))
    for e in r[:6]:
        print((e.get("league") or {}).get("id"), e.get("fixture"), e.get("teams"), e.get("status"), e.get("update"))
        for m in e.get("odds") or []:
            if m.get("name") in MAERKTE:
                print("   ", m.get("name"), str(m.get("values"))[:500])
    live = (get("/fixtures?live=all") or {}).get("response") or []
    ids = {(e.get("fixture") or {}).get("id") for e in r}
    print("live:", len(live), "davon mit Quoten:", sum(1 for f in live if (f.get("fixture") or {}).get("id") in ids))


if __name__ == "__main__" and "--probe" in sys.argv:
    probe()
