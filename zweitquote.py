#!/usr/bin/env python3
"""zweitquote.py — zweite, von Betfair unabhängige Live-Quote (API-Football /odds/live) für die KI-Über-Tipps.

22.12.2026 (Lucas: „wo wir vielleicht mit deinem KI-Modell was verbessern können und testweise mal probieren"):
KI-Über liegt auch zur Betfair-Quote 5 Min später im Plus, aber im Markt sind im Mittel nur ein paar hundert Euro.
Offen ist, ob man den Preis wirklich bekommt. Darum der Preis eines Buchmachers für dieselbe Linie.

REGEL ZQ1 (22.12.2026, vorab festgelegt, still — kein Push, kein Public, A5 bleibt wie es ist):
  Zu jedem KI-Über-Pick (kiModell, Über, ohne Top-5) wird die Buchmacher-Quote derselben Linie beim Pick, nach 5 und nach
  10 Min mitgeschrieben (Feld zweit: {"0"|"5"|"10": [Quote, Unter-Quote, Stand, gesperrt, Minuten]}). Gebucht wird EIN
  Tipp je Spiel als „kiUeberZ" zur Buchmacher-Quote 5 Min nach dem Pick (4–9 Min), egal ob inzwischen ein Tor fiel, sofern
  der Markt offen und die Quote ≥ 1,25 ist. Prüfung ab 100: Rendite über null mit Untergrenze (− 1 Standardfehler) über null?
  Ja → der Vorteil ist spielbar. Nein → er steckt nur in der dünnen Betfair-Quote, dann fällt A5.
  Dazu getrennt: Buchmacher-Quote beim Pick noch ≥ 8 % Wert laut Modell (wertZ) gegen darunter.

Prüfen, was der Endpunkt liefert: python3 zweitquote.py --probe (druckt nur Zahlen, nie den Schlüssel).
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

Q_MIN = 1.25
MAX_JE_LAUF = 4            # Abrufe je Lauf (6 s Grenze je Abruf, der Schritt hat 45 s)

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
    alle = []
    zu = any(status.get(k) for k in ("stopped", "blocked", "finished"))
    teams = eintrag.get("teams") or {}
    stand = [(teams.get(s) or {}).get("goals") for s in ("home", "away")]
    for name in MAERKTE:
        for m in eintrag.get("odds") or []:
            if (m or {}).get("name") != name:
                continue
            w = {str(v.get("value") or "").strip().lower(): v for v in m.get("values") or []
                 if _zahl(v.get("handicap")) == float(linie)}
            q = _zahl((w.get("over") or {}).get("odd"))
            if q and q > 1:
                alle.append({"q": q, "u": _zahl((w.get("under") or {}).get("odd")), "stand": stand,
                             "gesperrt": bool(zu or w["over"].get("suspended")), "markt": name})
    return next((x for x in alle if not x["gesperrt"]), alle[0] if alle else None)   # offener Markt vor gesperrtem


def holen(fixture, linie, get):
    r = (get(f"/odds/live?fixture={int(fixture)}", timeout=6) or {}).get("response") or []
    return aus_antwort(r[0], linie) if r else None


def _ts(x):
    try:
        t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def mitschreiben(buch, stats, jetzt, get, ist_ueber):
    """ZQ1: zweite Quote zu frischen KI-Über-Picks holen, nach 5 Min still als „kiUeberZ" buchen. stats = .bf/live_stats.json
    (Betfair-Id → API-Football-Spiel). → (Abrufe, neu gebucht)"""
    da = {str(b.get("id")) for b in buch if b.get("art") == "kiUeberZ"}
    abrufe, neu = 0, []
    for b in reversed(list(buch)):                       # die jüngsten zuerst
        t = _ts(b.get("ts"))
        if not ist_ueber(b) or not t:
            continue
        alter = (jetzt - t).total_seconds() / 60
        if alter < 0 or alter > 14 or b.get("void"):
            continue
        stufe = "0" if alter < 4 else "5" if alter < 9 else "10"
        zweit = b.get("zweit") or {}
        fid = (stats.get(str(b.get("id"))) or {}).get("fixture")
        if stufe in zweit or not fid or abrufe >= MAX_JE_LAUF:
            continue
        linie = _zahl(str(b.get("auswahl")).split()[1])
        if linie is None:
            continue
        x = holen(fid, linie, get)
        abrufe += 1
        if not x:
            continue
        b["zweit"] = {**zweit, stufe: [x["q"], x["u"], x["stand"], x["gesperrt"], round(alter, 1)]}
        if stufe == "0" and b.get("p") and not x["gesperrt"]:
            b["wertZ"] = round(b["p"] * x["q"] - 1, 4)
        if stufe == "5" and not x["gesperrt"] and x["q"] >= Q_MIN and str(b.get("id")) not in da:
            neu.append({**{k: b.get(k) for k in ("id", "heim", "gast", "liga", "land", "markt", "auswahl", "tipp", "anpfiff",
                                                 "fair", "minute", "wertZ")},
                        "art": "kiUeberZ", "regel": "ZQ1", "quote": x["q"], "stand": x["stand"], "bfQuote": b.get("quote"),
                        "live": True, "top5": False})
            da.add(str(b.get("id")))
    return abrufe, neu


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
