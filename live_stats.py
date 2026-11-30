#!/usr/bin/env python3
"""
live_stats.py — Live-Statistik (xG, Schüsse aufs Tor, Ecken) aus API-Football für genau die Live-Spiele,
die der Geldradar zeigt oder pusht (Lucas 19.10.2026: „Secret ist drin").

Läuft im Seitenbau NACH build.py und VOR push.py: liest site/data.json, holt für die wichtigsten
Live-Spiele die Statistik und schreibt sie als "liveStats" {Betfair-ID: {...}} zurück. push.py und die
Seite lesen von dort.

Kontingent: der Schlüssel ist derselbe wie im alten Projekt (HZ-Finder). /status kostet nichts und sagt,
wie viel heute schon verbraucht ist. Je Lauf gönnen wir uns höchstens 60 % dessen, was bis Mitternacht
(UTC) pro Lauf übrig ist, und nie mehr als 40 Abrufe (25.10.: vorher 20, solange der HZ-Finder des alten Projekts mitlief).

Zuordnung Betfair → API-Football bewusst ENG (betfair_name_bridge, Anpfiff ±20 Min, bei zwei Kandidaten
nichts): eine falsche Statistik wäre schlimmer als keine. Fällt hier etwas aus, läuft alles andere weiter.
"""
from __future__ import annotations

import json
import math
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASIS = Path(__file__).resolve().parent
DATEN = BASIS / "site" / "data.json"
CACHE = BASIS / ".bf" / "live_stats.json"
BASE_URL = "https://v3.football.api-sports.io"
OHNE_PAUSE_KURZ, OHNE_VERSUCHE = 6, 3    # 22.11.: leere Statistik am Spielanfang — erst 3× nach 6 Min nachfragen
MAX_JE_LAUF = 40         # 25.10.: HZ-Finder im alten Projekt abgedreht → 40 × 288 ≈ 11.500 von 75.000/Tag (60-%-Regel bremst weiter)
ANTEIL = 0.6
FRISCH_MIN = 4          # jünger als das → nicht neu abrufen (30.10.: 9 → 4, jeder Lauf; Lucas: „2:0 sehen wir noch nicht")
GUELTIG_MIN = 25        # älter als das → nicht mehr zeigen
ANPFIFF_TOLERANZ_MIN = 20
STAT_FELDER = {"Shots on Goal": "aufsTor", "Total Shots": "schuesse", "Corner Kicks": "ecken",
               "Ball Possession": "ballbesitz", "expected_goals": "xg", "Dangerous Attacks": "gefAngriffe",
               # 30.10. (Lucas: „Schüsse im Strafraum — schau, ob die geliefert werden"): erst messen, wie oft sie da sind
               "Shots insidebox": "strafraum", "Shots outsidebox": "draussen",
               # 30.10. (Lucas: „alle relevanten Daten"): Rote Karten (Überzahl ändert alles), geblockte Schüsse,
               # Paraden des Gegner-Torwarts (= Schüsse, die wirklich gefährlich waren)
               "Red Cards": "rot", "Blocked Shots": "geblockt", "Goalkeeper Saves": "paraden"}
JETZT = datetime.now(timezone.utc)
TICKER = BASIS / ".bf" / "druck_ticker.json"


# ── Druck-Radar (Lucas 25.10.: „Spiele, wo es wirklich zur Sache geht — hoher xG-Wert und wenig Tore, auch wenn
#    ein Team schon 1:0 führt und das andere viel xG hat") ─────────────────────────────────────────────────────
# Je Team: xG minus eigene Tore (Druck ohne Ertrag) + was in den letzten ~15 Min dazukam (xG, Schüsse aufs Tor,
# Ecken). Index 0–100 = 100 · (1 − e^(−Wert/1,2)): 1,0 Überhang + 0,4 xG in 15 Min ≈ 70. Das Spiel bekommt den
# höheren Team-Wert. Ohne xG (nicht jede Liga hat es) ein Ersatz aus Schüssen: 0,06 je Schuss + 0,22 je Schuss
# aufs Tor — so gekennzeichnet („geschätzt").
def _xg(w):
    if isinstance(w.get("xg"), (int, float)):
        return float(w["xg"]), True
    s, a = w.get("schuesse"), w.get("aufsTor")
    if isinstance(s, (int, float)) or isinstance(a, (int, float)):
        return round(0.06 * float(s or 0) + 0.22 * float(a or 0), 2), False
    return None, False


def _punkt(e):
    st = e.get("statistik") or {}
    h, g = st.get("heim") or {}, st.get("gast") or {}
    xh, echt_h = _xg(h)
    xa, echt_a = _xg(g)
    return {"m": e.get("min"), "st": e.get("stand"), "xg": [xh, xa], "echt": bool(echt_h and echt_a),
            "at": [h.get("aufsTor"), g.get("aufsTor")], "eck": [h.get("ecken"), g.get("ecken")],
            "sch": [h.get("schuesse"), g.get("schuesse")]}


def _zahl(v):
    return float(v) if isinstance(v, (int, float)) else 0.0


def _proxy(q, i):
    s, a = (q.get("sch") or [None, None])[i], (q.get("at") or [None, None])[i]
    if not isinstance(s, (int, float)) and not isinstance(a, (int, float)):
        return None
    return round(0.06 * _zahl(s) + 0.22 * _zahl(a), 2)


def einheitlich(vl):
    """Lucas 30.10. (Druck-Check): liefert API-Football xG nicht in jedem Abruf, mischte die Reihe echte xG mit dem
    Schuss-Schätzer (CSKA: 0,28 → 0,06 → 0,40). Ein Sprung zwischen den beiden Maßstäben ist kein Druck. Ist auch nur ein
    Punkt geschätzt, rechnet die ganze Reihe mit dem Schätzer. REIN.
    Druck-Regel 5 (Lucas 01.11., Viborg „xG geschätzt", im Detail stehen echte xG): API-Football liefert xG meist erst
    ab der 2.–4. Minute. Dieser EINE Anlauf-Punkt kippte fast jede Reihe auf den Schätzer (CSKA-Fall war ein Ausfall
    MITTEN im Spiel). Geschätzte Punkte ganz am Anfang (bis Minute 10, vor dem ersten echten) fallen deshalb weg."""
    i0 = 0
    while i0 < len(vl) and not vl[i0].get("echt") and isinstance(vl[i0].get("m"), (int, float)) and vl[i0]["m"] <= 10:
        i0 += 1
    if 0 < i0 < len(vl):
        vl = vl[i0:]
    if all(q.get("echt") for q in vl):
        return vl, True
    aus = []
    for q in vl:
        x = [_proxy(q, 0), _proxy(q, 1)]
        aus.append({**q, "xg": [x[0] if x[0] is not None else q["xg"][0], x[1] if x[1] is not None else q["xg"][1]], "echt": False})
    return aus, False


def druck_von(e):
    """Index je Team und fürs Spiel aus dem jüngsten Punkt + dem Punkt ~15 Min davor. REIN."""
    vl, echt = einheitlich(e.get("verlauf") or [])
    if not vl:
        return None
    p = vl[-1]
    m = p.get("m")
    if not isinstance(m, (int, float)) or p["xg"][0] is None or p["xg"][1] is None:
        return None
    vor = [q for q in vl[:-1] if isinstance(q.get("m"), (int, float)) and 8 <= m - q["m"] <= 25]
    q = min(vor, key=lambda q: abs(m - 15 - q["m"])) if vor else None
    f = 15 / (m - q["m"]) if q else 0
    stand = p.get("st") or [0, 0]
    teams = {}
    for i, seite in enumerate(("heim", "gast")):
        xg = p["xg"][i]
        ueber = max(0.0, xg - _zahl(stand[i]))
        # Druck-Regel 6 (Lucas 07.11. 19:24, Parma – Bologna: „wenn das Tor gefallen ist, auf Cooldown — wenn danach weiter
        # Druck ist, kann es wieder rein"): hat das Team schon getroffen, zählt als „unbezahlter" Druck nur das xG SEIT
        # seinem letzten Tor (erster Punkt mit dem jetzigen Torstand). Direkt nach dem Tor ist das fast 0 = Abkühlen;
        # baut das Team weiter Druck auf, steigt der Index von selbst wieder.
        # D8 (26.11., Lucas, Union SG – Lech 1:2: 6 Ecken in 16 Min, Index 31): liegt das Team nach seinem Tor weiter mit
        # GENAU einem Tor hinten, kühlt es nicht ab — es rennt weiter an, das unverwertete xG zählt ganz.
        hinten_eins = _zahl(stand[1 - i]) - _zahl(stand[i]) == 1
        if _zahl(stand[i]) > 0 and not hinten_eins:
            seit = next((r for r in vl if isinstance(r.get("m"), (int, float)) and _zahl((r.get("st") or [0, 0])[i]) >= _zahl(stand[i])
                         and r["xg"][i] is not None), None)
            if seit is not None:
                ueber = max(0.0, xg - _zahl(seit["xg"][i]))
        # Lucas 25.10. (Porto B 1:0, Index 75 mit xG 0,9): das Tor selbst steckte im xG und im Schuss aufs Tor der
        # letzten 15 Min — Druck, der schon „bezahlt" ist. Tore im Fenster ziehen deshalb je 1 xG und 1 Schuss aufs Tor ab.
        tore_fenster = max(0.0, _zahl(stand[i]) - _zahl((q.get("st") or [0, 0])[i])) if q else 0.0
        dxg = max(0.0, xg - _zahl(q["xg"][i]) - tore_fenster) * f if q and q["xg"][i] is not None else 0.0
        # D9 (26.11., Jablonec – Lugano: Index 62 aus einem xG-Sprung 0,27 → 0,66 ohne neuen Schuss): xG-Zuwachs ohne einen
        # einzigen neuen Schuss im Fenster zählt nur halb (geblockte Chance oder nachgereichtes xG der API).
        if q and dxg > 0:
            paare = [((p.get(f) or [None, None])[i], (q.get(f) or [None, None])[i]) for f in ("sch", "at")]
            bekannt = [b_ - a_ for b_, a_ in paare if isinstance(b_, (int, float)) and isinstance(a_, (int, float))]
            if bekannt and max(bekannt) <= 0:          # nur wenn Schussdaten da sind — fehlende Daten halbieren nicht
                dxg *= 0.5
        dat = max(0.0, _zahl(p["at"][i]) - _zahl(q["at"][i]) - tore_fenster) * f if q else 0.0
        deck = max(0.0, _zahl(p["eck"][i]) - _zahl(q["eck"][i])) * f if q else 0.0
        wert = ueber + 1.2 * dxg + 0.12 * dat + 0.04 * deck
        teams[seite] = {"xg": round(xg, 2), "tore": stand[i], "aufsTor": p["at"][i], "ecken": p["eck"][i],
                        "dxg15": round(dxg, 2), "dat15": round(dat, 1), "deck15": round(deck, 1),
                        "index": round(100 * (1 - math.exp(-wert / 1.2)))}
    seite = max(teams, key=lambda k: teams[k]["index"])
    return {"index": teams[seite]["index"], "seite": seite, "teams": teams, "min": m, "stand": stand,
            "quelle": "xG" if echt else "geschätzt", "frisch15": bool(q)}


WELLE = BASIS / ".push_state" / "ecken_welle.json"


def welle_von(verlauf):
    """Lucas 01.11. („3, 4, 5 Ecken hintereinander, vor allem in der 2. HZ, Team hinten"): Ecken-Welle = ein Team holt
    ≥ 3 Ecken in den letzten ~15 Min (Vergleichspunkt 8–20 Min zurück), 46.–85. Minute, und liegt hinten oder gleich.
    Gibt die stärkere Seite zurück oder None. REIN."""
    if not verlauf:
        return None
    p = verlauf[-1]
    m = p.get("m")
    if not isinstance(m, (int, float)) or m < 46 or m > 85:
        return None
    vor = [q for q in verlauf[:-1] if isinstance(q.get("m"), (int, float)) and 8 <= m - q["m"] <= 20]
    if not vor:
        return None
    q = min(vor, key=lambda q: abs(m - 15 - q["m"]))
    st = p.get("st") or [0, 0]
    beste = None
    for i, seite in enumerate(("heim", "gast")):
        e_p, e_q = (p.get("eck") or [None, None])[i], (q.get("eck") or [None, None])[i]
        if not isinstance(e_p, (int, float)) or not isinstance(e_q, (int, float)):
            continue
        n = int(e_p - e_q)
        if n >= 3 and _zahl(st[i]) <= _zahl(st[1 - i]) and (not beste or n > beste["n"]):
            beste = {"seite": seite, "n": n, "in": int(m - q["m"]), "min": m, "stand": st,
                     "lage": "hinten" if _zahl(st[i]) < _zahl(st[1 - i]) else "gleich", "eck": list(p.get("eck") or [None, None])}
    return beste


def welle_buch(d, cache, live_ids, neue_ticks):
    """Ticker-Zeile je Welle (neu, oder wenn sie wächst, sonst höchstens alle 15 Min) + stilles Buch: holt dasselbe Team
    danach noch ≥ 2 Ecken bis zum Ende, und wer bekommt die nächste Ecke? Keine Quoten, nur Häufigkeit."""
    try:
        w = json.loads(WELLE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        w = {"liste": [], "zuletzt": {}}
    spiele = {s["id"]: s for s in (d.get("radar") or {}).get("spiele") or []}
    for i, e in cache.items():
        if i.startswith("_") or i not in live_ids or JETZT - (_zeit(e.get("ts")) or JETZT) > timedelta(minutes=GUELTIG_MIN):
            continue
        sp = spiele.get(i) or {}
        x = welle_von(e.get("verlauf") or [])
        if not x:
            continue
        k = f"{i}|{x['seite']}"
        alt = w["zuletzt"].get(k)
        if not alt or x["n"] > alt[1] or JETZT - (_zeit(alt[0]) or JETZT) > timedelta(minutes=15):
            team = sp.get(x["seite"]) or x["seite"]
            ek = x["eck"]
            tk = _tick(x["min"], {"id": i, "heim": sp.get("heim"), "gast": sp.get("gast")}, "welle",
                       f"{team} {x['n']} Ecken in {x['in']} Min · {'liegt ' + str(x['stand'][0]) + ':' + str(x['stand'][1]) + ' hinten' if x['lage'] == 'hinten' else 'bei ' + str(x['stand'][0]) + ':' + str(x['stand'][1])}"
                       f" · gesamt {ek[0]}:{ek[1]}", x["seite"])
            tk["key"] = k
            neue_ticks.append(tk)
            w["zuletzt"][k] = [JETZT.isoformat(), x["n"]]
        if not any(b["id"] == i and b["seite"] == x["seite"] for b in w["liste"]):
            j = 0 if x["seite"] == "heim" else 1
            w["liste"].append({"id": i, "heim": sp.get("heim"), "gast": sp.get("gast"), "liga": sp.get("liga"), "seite": x["seite"],
                               "min": x["min"], "stand": x["stand"], "lage": x["lage"], "n": x["n"], "eckAn": x["eck"],
                               "eckLetzt": x["eck"], "mLetzt": x["min"], "naechste": None, "ts": JETZT.isoformat(),
                               "tsLetzt": JETZT.isoformat(), "status": "offen", "win": None, "regel": 1})
    # nachführen + abrechnen
    for b in w["liste"]:
        if b["status"] != "offen":
            continue
        e = cache.get(b["id"]) or {}
        p = (e.get("verlauf") or [None])[-1]
        if p and isinstance(p.get("m"), (int, float)) and p["m"] >= b["mLetzt"] and all(isinstance(v, (int, float)) for v in p.get("eck") or [None, None]):
            j = 0 if b["seite"] == "heim" else 1
            if b["naechste"] is None and p["eck"] != b["eckLetzt"]:
                dh, dg = p["eck"][0] - (b["eckLetzt"][0] or 0), p["eck"][1] - (b["eckLetzt"][1] or 0)
                if (dh > 0) != (dg > 0):
                    b["naechste"] = "eigen" if (dh > 0) == (j == 0) else "gegner"
                elif dh > 0 and dg > 0:
                    b["naechste"] = "unklar"
            # 26.11. (Lucas, Union SG – Lech: Welle bei 1:2, kurz danach 2:2): wer macht das nächste Tor nach der Welle?
            st_alt, st = b.get("stLetzt") or b.get("stand") or [0, 0], p.get("st")
            if b.get("tor") is None and isinstance(st, list) and len(st) == 2 and st != st_alt:
                th, tg = _zahl(st[0]) - _zahl(st_alt[0]), _zahl(st[1]) - _zahl(st_alt[1])
                if (th > 0) != (tg > 0):
                    b["tor"] = "eigen" if (th > 0) == (j == 0) else "gegner"
                    b["torMin"] = p["m"]
                elif th > 0 and tg > 0:
                    b["tor"] = "unklar"
            if isinstance(st, list) and len(st) == 2:
                b["stLetzt"] = st
            b["eckLetzt"], b["mLetzt"], b["tsLetzt"] = p["eck"], p["m"], e.get("ts") or b["tsLetzt"]
        alt_min = (JETZT - (_zeit(b["tsLetzt"]) or JETZT)).total_seconds() / 60
        if b["mLetzt"] >= 88 or (b["id"] not in live_ids and alt_min > 20) or alt_min > 180:
            j = 0 if b["seite"] == "heim" else 1
            b["weitere"] = (b["eckLetzt"][j] or 0) - (b["eckAn"][j] or 0)
            b["win"] = b["weitere"] >= 2
            b["status"] = "abgerechnet"
            if b["naechste"] is None:
                b["naechste"] = "keine"
            if b.get("tor") is None and "stLetzt" in b:      # nur Wellen, die seit 26.11. mitgeführt wurden
                b["tor"] = "keins"
    w["liste"] = w["liste"][-2000:]
    w["zuletzt"] = {k: v for k, v in w["zuletzt"].items() if JETZT - (_zeit(v[0]) or JETZT) < timedelta(hours=3)}
    WELLE.parent.mkdir(exist_ok=True)
    WELLE.write_text(json.dumps(w, ensure_ascii=False), encoding="utf-8")
    ab = [b for b in w["liste"] if b["status"] == "abgerechnet"]
    def gr(z):
        n = len(z)
        nx = [b for b in z if b.get("naechste") in ("eigen", "gegner")]
        return {"n": n, "weitere2": round(100 * sum(1 for b in z if b["win"]) / n) if n else None,
                "naechsteEigen": round(100 * sum(1 for b in nx if b["naechste"] == "eigen") / len(nx)) if nx else None,
                "schnitt": round(sum(b.get("weitere") or 0 for b in z) / n, 1) if n else None,
                # nächstes Tor (seit 26.11.): nT = Wellen mit Tor-Messung, torEigen/torGegner/torKeins in %
                **({"nT": len(t), "torEigen": round(100 * sum(1 for b in t if b["tor"] == "eigen") / len(t)),
                    "torGegner": round(100 * sum(1 for b in t if b["tor"] == "gegner") / len(t)),
                    "torKeins": round(100 * sum(1 for b in t if b["tor"] == "keins") / len(t))}
                   if (t := [b for b in z if b.get("tor") in ("eigen", "gegner", "keins")]) else {"nT": 0})}
    return {"gesamt": len(w["liste"]), "offen": sum(1 for b in w["liste"] if b["status"] == "offen"),
            "alle": gr(ab), "hinten": gr([b for b in ab if b["lage"] == "hinten"]), "gleich": gr([b for b in ab if b["lage"] == "gleich"])}


def _tick(t, sp, art, text, seite=None):
    return {"t": JETZT.isoformat(), "m": t, "id": sp["id"], "art": art, "seite": seite, "text": text,
            "spiel": f"{sp.get('heim')} – {sp.get('gast')}"}


def ereignisse(sp, alt, neu, idx_alt, idx_neu, verlauf=None):
    """Ticker-Zeilen aus zwei aufeinanderfolgenden Punkten desselben Spiels. REIN.
    30.10. (El Gounah „xG +0,8 in 8 Min" — direkt nach dem eigenen 0:1): API-Football trägt das xG eines Tors oft erst
    im nächsten Abruf nach. Tore der letzten ~15 Min ziehen deshalb je 1 xG ab, wie im Index."""
    aus = []
    vor15 = [q for q in (verlauf or []) if isinstance(q.get("m"), (int, float)) and isinstance(neu.get("m"), (int, float))
             and 0 < neu["m"] - q["m"] <= 25]
    basis_st = (min(vor15, key=lambda q: q["m"]).get("st") if vor15 else None) or (alt or {}).get("st") or [0, 0]
    if not alt or not isinstance(neu.get("m"), (int, float)) or not isinstance(alt.get("m"), (int, float)):
        return aus
    dm = neu["m"] - alt["m"]
    if dm < 3 or dm > 30:
        return aus
    for i, seite in enumerate(("heim", "gast")):
        team = sp.get(seite)
        dat = _zahl(neu["at"][i]) - _zahl(alt["at"][i])
        tore15 = max(0.0, _zahl((neu.get("st") or [0, 0])[i]) - _zahl(basis_st[i]))
        dxg = (neu["xg"][i] or 0) - (alt["xg"][i] or 0) - tore15 if neu.get("echt") and alt.get("echt") else 0
        deck = _zahl(neu["eck"][i]) - _zahl(alt["eck"][i])
        if (neu.get("st") or [0, 0])[i] is not None and (alt.get("st") or [0, 0])[i] is not None \
                and _zahl(neu["st"][i]) > _zahl(alt["st"][i]):
            aus.append(_tick(neu["m"], sp, "tor", f"Tor {team} · {neu['st'][0]}:{neu['st'][1]}", seite))
        teile = ([f"{int(dat)} Schüsse aufs Tor"] if dat >= 3 else []) \
            + ([f"xG +{dxg:.1f}".replace(".", ",")] if dxg >= 0.5 else []) + ([f"{int(deck)} Ecken"] if deck >= 3 else [])
        if teile:
            aus.append(_tick(neu["m"], sp, "druck", f"{team}: {' · '.join(teile)} in {int(dm)} Min", seite))
    if idx_neu and idx_neu["index"] >= 70 and (not idx_alt or idx_alt.get("index", 0) < 70):
        s = idx_neu["seite"]
        t = idx_neu["teams"][s]
        aus.append(_tick(neu["m"], sp, "index", f"Druck-Index {idx_neu['index']} · {sp.get(s)} xG {t['xg']:.1f} bei "
                         f"{idx_neu['stand'][0]}:{idx_neu['stand'][1]}".replace(".", ","), s))
    return aus


def get(pfad, timeout=12):
    key = os.environ.get("APISPORTS_KEY", "")
    if not key:
        return None
    try:
        req = urllib.request.Request(BASE_URL + pfad, headers={"x-apisports-key": key})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read())
        if isinstance(d, dict) and d.get("errors") and not d.get("response"):
            print("live_stats: API-Fehler", str(d.get("errors"))[:160])
            return None
        return d
    except Exception as exc:  # noqa: BLE001
        print("live_stats: Abruf fehlgeschlagen", pfad[:50], type(exc).__name__)
        return None


def _zeit(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def budget():
    """Wie viele Abrufe dieser Lauf machen darf (inkl. live=all)."""
    st = (get("/status") or {}).get("response") or {}
    req = st.get("requests") or {}
    limit, akt = req.get("limit_day"), req.get("current")
    if not isinstance(limit, int) or not isinstance(akt, int):
        return 3, None
    rest = max(0, limit - akt)
    mitternacht = (JETZT + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    laeufe = max(1, int((mitternacht - JETZT).total_seconds() // 300))
    return max(0, min(MAX_JE_LAUF, int(rest * ANTEIL / laeufe))), {"limit": limit, "verbraucht": akt}


def _naechster(sp, fixtures) -> str:
    """„ ≈ API-Heim – API-Gast (HH:MM, Status)" für den ähnlichsten Live-Kandidaten, sonst „"."""
    from difflib import SequenceMatcher
    from betfair_name_bridge import _skelett
    def r(x, y):
        return SequenceMatcher(None, _skelett(x), _skelett(y)).ratio()
    best, wert = None, 0.0
    for fx in fixtures or []:
        t = fx.get("teams") or {}
        h, a = (t.get("home") or {}).get("name"), (t.get("away") or {}).get("name")
        w = max(r(sp.get("heim"), h), r(sp.get("gast"), a), r(sp.get("heim"), a), r(sp.get("gast"), h))
        if w > wert:
            best, wert = (h, a, (fx.get("fixture") or {}).get("date"), ((fx.get("fixture") or {}).get("status") or {}).get("short")), w
    if not best or wert < 0.5:
        return " (kein ähnlicher Live-Kandidat bei API-Football)"
    z = _zeit(best[2])
    return f" ≈ {best[0]} – {best[1]} ({z.strftime('%H:%M') if z else '?'} UTC, {best[3]})"


def zuordnen(sp, fixtures):
    from betfair_name_bridge import pair_matches, compatible, paar_aehnlich
    ko = _zeit(sp.get("anpfiff"))
    streng, locker, aehnlich = [], [], []
    for fx in fixtures:
        t = fx.get("teams") or {}
        h, a = (t.get("home") or {}).get("name"), (t.get("away") or {}).get("name")
        fko = _zeit((fx.get("fixture") or {}).get("date"))
        if not (h and a and ko and fko) or abs((fko - ko).total_seconds()) > ANPFIFF_TOLERANZ_MIN * 60:
            continue
        if pair_matches(sp.get("heim"), sp.get("gast"), h, a):
            streng.append(fx)
        elif any(compatible(x, y) for x in (sp.get("heim"), sp.get("gast")) for y in (h, a)):
            locker.append(fx)
        elif paar_aehnlich(sp.get("heim"), sp.get("gast"), h, a):
            aehnlich.append(fx)
    if streng:
        return streng[0] if len(streng) == 1 else None
    if locker:
        return locker[0] if len(locker) == 1 else None
    return aehnlich[0] if len(aehnlich) == 1 else None      # 27.11.: Umschrift (Al-Quadisiya/Al-Qadisiyah)


def statistik(resp, heim_id):
    aus = {}
    for block in resp or []:
        seite = "heim" if ((block or {}).get("team") or {}).get("id") == heim_id else "gast"
        werte = {}
        for s in block.get("statistics") or []:
            feld, v = STAT_FELDER.get(s.get("type")), s.get("value")
            if not feld or v in (None, ""):
                continue
            if isinstance(v, str):
                try:
                    v = float(v.replace("%", "").strip())
                except ValueError:
                    continue
            werte[feld] = v
        if werte:
            aus[seite] = werte
    return aus if len(aus) == 2 else None


def kandidaten(d):
    """Live-Spiele in der Reihenfolge, in der eine Statistik am meisten hilft."""
    # 07.11. (Lucas, Parma – Bologna 55' 0:1, Parma mit Rot, Bologna @ 1,09: „Top-Statistik, auch 2. HZ viel Druck — nicht
    # mal im Druck-Radar"): „entschieden" heißt nur, der SIEG ist durch — für Tore/Druck zählt das Spiel weiter. Diese Spiele
    # kommen jetzt auch dran, aber erst NACH allen anderen (Budget reicht: 40 Abrufe je Lauf, meist ~26 genutzt).
    alle = [s for s in (d.get("radar") or {}).get("spiele") or [] if s.get("live")]
    spiele = {s["id"]: s for s in alle if not s.get("entschieden")}
    rang = []
    for quelle in (d.get("serien") or [], d.get("liveZufluss") or [], d.get("halbzeit") or []):
        for x in quelle:
            i = str(x.get("id") or "")
            if i in spiele and i not in rang:
                rang.append(i)
    for t in sorted((d.get("toepfe") or []), key=lambda t: -(t.get("gesamt") or 0)):
        i = str(t.get("id") or "")
        if t.get("laeuft") and i in spiele and i not in rang:
            rang.append(i)
    for s in sorted(spiele.values(), key=lambda s: -(s.get("d30") or 0)):
        if s["id"] not in rang:
            rang.append(s["id"])
    nach = [s for s in sorted(alle, key=lambda s: -(s.get("d30") or 0)) if s.get("entschieden") and s["id"] not in rang]
    return [spiele[i] for i in rang] + nach


PRUEF = BASIS / ".bf" / "apif_pruefung.json"


def apif_pruefung(fixtures):
    """Lucas 25.10.: „welche Ligen sind bei uns dabei, und bietet API-Football Pinnacle-Quoten an?" — alle 6 h:
    /leagues?current=true (Abdeckung je Liga), /odds/bookmakers, und für ein paar laufende/heutige Spiele /odds mit
    Pinnacle. Kostet ~5 Abrufe je 6 h."""
    try:
        alt = json.loads(PRUEF.read_text(encoding="utf-8"))
        if JETZT - (_zeit(alt.get("stand")) or JETZT - timedelta(days=1)) < timedelta(hours=6):
            return alt
    except Exception:  # noqa: BLE001
        pass
    ligen = (get("/leagues?current=true", timeout=30) or {}).get("response") or []
    zeilen = []
    for x in ligen:
        lg, land = x.get("league") or {}, (x.get("country") or {}).get("name")
        sz = next((s for s in x.get("seasons") or [] if s.get("current")), {}) or {}
        cv = sz.get("coverage") or {}
        fx = cv.get("fixtures") or {}
        if lg.get("type") != "League" and lg.get("type") != "Cup":
            continue
        zeilen.append({"id": lg.get("id"), "name": lg.get("name"), "land": land, "typ": lg.get("type"),
                       "statistik": bool(fx.get("statistics_fixtures")), "events": bool(fx.get("events")),
                       "aufstellung": bool(fx.get("lineups")), "quoten": bool(cv.get("odds"))})
    books = (get("/odds/bookmakers") or {}).get("response") or []
    pin = next((b for b in books if "pinnacle" in str(b.get("name") or "").lower()), None)
    probe = []
    if pin:
        for fx in (fixtures or [])[:3]:
            fid = (fx.get("fixture") or {}).get("id")
            r = (get(f"/odds?fixture={fid}&bookmaker={pin['id']}") or {}).get("response") or []
            probe.append({"spiel": f"{((fx.get('teams') or {}).get('home') or {}).get('name')} – {((fx.get('teams') or {}).get('away') or {}).get('name')}",
                          "liga": (fx.get("league") or {}).get("name"), "pinnacleQuoten": bool(r),
                          "maerkte": [b.get("name") for bk in (r[0].get("bookmakers") or []) for b in bk.get("bets") or []][:12] if r else []})
    aus = {"stand": JETZT.isoformat(), "ligen": len(zeilen), "mitStatistik": sum(1 for z in zeilen if z["statistik"]),
           "mitQuoten": sum(1 for z in zeilen if z["quoten"]), "ohneStatistik": [f"{z['land']}: {z['name']}" for z in zeilen if not z["statistik"]][:400],
           "buchmacher": [b.get("name") for b in books], "pinnacle": pin, "probe": probe}
    PRUEF.write_text(json.dumps(aus, ensure_ascii=False), encoding="utf-8")
    return aus


# Regel CPO1 „Cash · Pressure · Odds" (Lucas 22.11. 02:40 / 10:16: „wo Cash fließt, wo Druck da ist und wo die Quoten
# zumindest nicht steigen — alle drei"). Vorab festgelegt:
# * Cash: Live-Zufluss der letzten 15 Min (dieselben Schwellen wie der Live-Zufluss-Push) auf Sieg, HZ-Sieg, Über oder
#   HZ-Über — kein Remis, kein Unter.
# * Pressure: Druck-Index ≥ 55 des Teams, auf das das Geld geht (bei Über: Druck irgendeines Teams). Führt das Team,
#   auf das das Geld geht, zählt es nicht (wie Druck-Regel 7 in den Top 3).
# * Odds: die Quote der Auswahl liegt höchstens dort, wo die Uhr allein sie seit 12–20 Min hingebracht hätte (gleicher
#   Stand). Ohne Uhr-Erwartung (z. B. HZ-Sieg): Quote nicht gestiegen.
# * Je Spiel die stärkste Auswahl. Übersicht zeigt die besten drei; still gebucht (art „cpo") zur Quote beim Erkennen.
#   Urteil nach 100 Fällen: trägt, wenn die Rendite über der des Druck-Radars allein liegt (bisher ≈ +4 %).
CPO_INDEX = 55
_CPO_M = re.compile(r"^(Match Odds|Half Time|Over/Under \d+\.5 Goals|First Half Goals \d+\.5)$")


def cpo(d):
    druck = {str(x.get("id")): x for x in (d.get("druck") or {}).get("spiele") or []} if isinstance(d.get("druck"), dict) else \
        {str(x.get("id")): x for x in d.get("druck") or []}
    out = []
    for z in d.get("liveZufluss") or []:
        dr = druck.get(str(z.get("id")))
        if not dr or not dr.get("teams"):
            continue
        st = dr.get("stand") or (z.get("live") or {}).get("stand") or [0, 0]
        best = None
        for f in z.get("fluss") or []:
            mk, aw, q = f.get("markt"), str(f.get("auswahl") or ""), f.get("quote")
            if not _CPO_M.match(str(mk or "")) or not isinstance(q, (int, float)) or q <= 1:
                continue
            if aw.startswith("Under") or aw in ("The Draw", "Draw"):
                continue
            if aw.startswith("Over"):
                seite = max(("heim", "gast"), key=lambda k: dr["teams"][k].get("index") or 0)
            elif aw == z.get("heim"):
                seite = "heim"
            elif aw == z.get("gast"):
                seite = "gast"
            else:
                continue
            idx = dr["teams"][seite].get("index") or 0
            if idx < CPO_INDEX:
                continue
            i = 0 if seite == "heim" else 1
            if not aw.startswith("Over") and _zahl(st[i]) > _zahl(st[1 - i]):
                continue                                   # führt schon — der Druck ist „bezahlt"
            u = f.get("uhr") or {}
            if u.get("erwartet"):
                if q > u["erwartet"]:
                    continue
                halt = round(100 * (1 - q / u["erwartet"]), 1)     # so viel % unter der Uhr
            elif isinstance(u.get("q0"), (int, float)):
                if q > u["q0"]:
                    continue
                halt = round(100 * (1 - q / u["q0"]), 1)
            else:
                continue
            kand = {"id": str(z.get("id")), "heim": z.get("heim"), "gast": z.get("gast"), "liga": z.get("liga"), "land": z.get("land"),
                    "top5": z.get("top5"), "anpfiff": z.get("anpfiff"), "min": dr.get("min"), "stand": st, "markt": mk, "auswahl": aw, "quote": q,
                    "q0": u.get("q0"), "erwartet": u.get("erwartet"), "unterUhr": halt, "eur": f.get("eur"), "anteil": f.get("anteil"),
                    "faellt": bool(isinstance(u.get("q0"), (int, float)) and q < u["q0"]), "index": idx, "druckSeite": seite, "xg": dr["teams"][seite].get("xg"), "dxg15": dr["teams"][seite].get("dxg15"),
                    "dat15": dr["teams"][seite].get("dat15"), "regel": "CPO1"}
            if best is None or (idx, f.get("eur") or 0) > (best["index"], best["eur"] or 0):
                best = kand
        if best:
            out.append(best)
    for x in out:
        x.update(cpo_staerke(x))
    out.sort(key=lambda x: -x["temp"])
    return out


def cpo_staerke(x):
    """22.11. 15:24 (Lucas: „Temperatur-Anzeige … gewichtet: mehr Geld, mehr Druck, Quote sogar runter = Stärke").
    Je Teil 0–100, Temperatur = Mittel. Festgelegt:
    Cash: 50 × log10(€/1.000) (3k → 24, 10k → 50, 30k → 74, 100k → 100) × Einseitigkeit (65 % → 0,8 … 100 % → 1).
    Pressure: der Druck-Index selbst. Odds: 40 + 6 je % unter der Uhr; ist die Quote sogar gefallen, mindestens
    70 + 3 je % Fall. Nur Anzeige und Messung (Temperatur steht im Buch)."""
    e = max(1.0, float(x.get("eur") or 0))
    ant = min(100.0, max(65.0, float(x.get("anteil") or 65)))
    cash = max(0.0, min(100.0, 50 * math.log10(e / 1000))) * (0.8 + 0.2 * (ant - 65) / 35)
    druck = float(x.get("index") or 0)
    odds = 40 + 6 * float(x.get("unterUhr") or 0)
    q, q0 = x.get("quote"), x.get("q0")
    if x.get("faellt") and isinstance(q, (int, float)) and isinstance(q0, (int, float)) and q0 > 1:
        odds = max(odds, 70 + 3 * 100 * (1 - q / q0))
    odds = max(0.0, min(100.0, odds))
    t = {"cashW": round(cash), "druckW": round(min(100.0, druck)), "oddsW": round(odds)}
    t["temp"] = round((t["cashW"] + t["druckW"] + t["oddsW"]) / 3)
    return t


def druck_radar(d, cache, live_ids, neue_ticks):
    """Für die Seite: die Live-Spiele nach Druck-Index, mit Verlauf (Grafik), Geld je 5 Min und dem Ticker."""
    spiele = {s["id"]: s for s in (d.get("radar") or {}).get("spiele") or []}
    zufl = {str(z.get("id")): z for z in d.get("liveZufluss") or []}
    try:
        ticker = json.loads(TICKER.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        ticker = {"zeilen": [], "geld": []}
    aus = []
    for i, e in cache.items():
        sp = spiele.get(i)
        dr = e.get("druck")
        if i not in live_ids or not sp or not dr or JETZT - _zeit(e["ts"]) > timedelta(minutes=GUELTIG_MIN):
            continue
        z = zufl.get(i)
        wv = welle_von(e.get("verlauf") or [])
        aus.append({"id": i, "welle": wv, "heim": sp.get("heim"), "gast": sp.get("gast"), "liga": sp.get("liga"), "land": sp.get("land"),
                    "top5": sp.get("top5"), **dr,
                    "verlauf": [[q["m"], q["xg"][0], q["xg"][1], q.get("st"), q.get("sch"), q.get("at"), q.get("eck")] for q in einheitlich(e.get("verlauf") or [])[0]
                                if isinstance(q.get("m"), (int, float)) and q["xg"][0] is not None],
                    "geldMin": sp.get("geldMin"), "eur": sp.get("eur"), "xnorm": sp.get("xnorm"), "tore": e.get("tore"),
                    # Stand/Minute aus dem Betfair-Abruf (alle 5 Min), wenn der weiter ist als der Statistik-Abruf
                    **({"min": (sp.get("live") or {}).get("min"), "stand": (sp.get("live") or {}).get("stand")}
                       if isinstance((sp.get("live") or {}).get("min"), (int, float)) and (sp.get("live") or {}).get("stand")
                       and (sp["live"]["min"] >= (dr.get("min") or 0)) else {}),
                    "zufluss": ({"eur": z.get("zuflussEur"), "markt": (z.get("fluss") or [{}])[0].get("markt"),
                                 "auswahl": (z.get("fluss") or [{}])[0].get("auswahl"),
                                 "quote": (z.get("fluss") or [{}])[0].get("quote")} if z else None)})
        # Geld an einem Druck-Spiel → eigene Ticker-Zeile (je Spiel + Auswahl höchstens alle 15 Min)
        if z and dr["index"] >= 40:
            f0 = (z.get("fluss") or [{}])[0]
            k = f"{i}|{f0.get('auswahl')}"
            zuletzt = max((t for kk, t in ticker.get("geld") or [] if kk == k), default=None)
            if not zuletzt or JETZT - _zeit(zuletzt) > timedelta(minutes=15):
                # 30.10. („+€4,3k auf CSKA · Druck 79" — die 79 waren Spartaks Druck): der Index der Seite, auf die das Geld geht
                aw = str(f0.get("auswahl") or "")
                k_s = "heim" if aw == sp.get("heim") else "gast" if aw == sp.get("gast") else None
                if k_s:
                    i_s = dr["teams"][k_s]["index"]
                    zusatz = f"Druck {sp.get(k_s)} {i_s}" if i_s >= 40 else f"gegen den Druck ({sp.get(dr['seite'])} {dr['index']})"
                elif aw.lower().startswith("over"):
                    i_s, zusatz = dr["index"], f"Druck {dr['index']}"
                else:
                    i_s, zusatz = dr["index"], f"gegen den Druck ({sp.get(dr['seite'])} {dr['index']})"
                tk = _tick(dr["min"], sp, "geld", f"+€{round((z.get('zuflussEur') or 0) / 1000, 1):g}k auf "
                           f"{f0.get('auswahl')} @ {f0.get('quote')} · {zusatz}".replace(".", ","))
                tk.update({"eur": z.get("zuflussEur"), "auswahl": f0.get("auswahl"), "quote": f0.get("quote"), "index": i_s})
                neue_ticks.append(tk)
                ticker.setdefault("geld", []).append([k, JETZT.isoformat()])
    aus.sort(key=lambda x: -x["index"])
    grenze = JETZT - timedelta(minutes=120)
    neu_keys = {t.get("key") for t in neue_ticks if t.get("art") == "welle"}
    zeilen = [t for t in (ticker.get("zeilen") or []) if not (t.get("art") == "welle" and t.get("key") in neu_keys)] + neue_ticks
    zeilen = [t for t in zeilen if (_zeit(t.get("t")) or grenze) > grenze]
    ticker = {"zeilen": zeilen[-60:], "geld": [g for g in ticker.get("geld") or [] if (_zeit(g[1]) or grenze) > grenze]}
    TICKER.write_text(json.dumps(ticker, ensure_ascii=False), encoding="utf-8")
    return {"stand": JETZT.isoformat(), "spiele": aus[:12], "ticker": list(reversed(zeilen[-25:]))}


def main() -> int:
    try:
        d = json.loads(DATEN.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print("live_stats: keine data.json", exc)
        return 0
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    cache = {k: v for k, v in cache.items() if JETZT - (_zeit(v.get("ts")) or JETZT) < timedelta(hours=3)}
    kand = kandidaten(d)
    info = None
    neue_ticks = []
    live_fx, n = [], 0
    diag = {"kandidaten": len(kand), "faellig": 0, "ohneZuordnung": [], "ohneStatistik": [], "abgerufen": 0, "budget": None}
    ohne_alt = {}
    if kand and os.environ.get("APISPORTS_KEY"):
        n, info = budget()
        # 25.10.: Ligen ohne Statistik bei API-Football (z. B. 3. Ligen, Reserven, Hongkong-Pokal) nicht jeden Lauf neu
        # fragen — 30 Min Pause, dann noch einmal (manche liefern erst ab einer gewissen Minute)
        # 22.11. (Lucas: „wir haben wirklich keine Statistiken zur türkischen Super League?" — Kasimpasa 27', Konyaspor 26'):
        # API-Football liefert in den ersten Minuten oft noch leere Statistiken. Der erste leere Abruf beim Anpfiff sperrte
        # das Spiel dann 30 Min — bis zur ~31. Minute keine Statistik. Jetzt: die ersten 3 leeren Abrufe nur 6 Min Pause,
        # erst danach 30 Min.
        ohne_roh = (cache.get("_ohneStatistik") or {}).get("ids") or {}
        ohne = {}
        for k, t in ohne_roh.items():
            ts_, nv = (t[0], int(t[1])) if isinstance(t, list) else (t, 3)
            pause = OHNE_PAUSE_KURZ if nv < OHNE_VERSUCHE else 30
            if JETZT - (_zeit(ts_) or JETZT) < timedelta(minutes=pause):
                ohne[k] = [ts_, nv]
            elif nv < 50:
                ohne_alt[k] = nv
        offen = [s for s in kand if s["id"] not in ohne
                 and JETZT - (_zeit((cache.get(s["id"]) or {}).get("ts")) or JETZT - timedelta(days=1)) > timedelta(minutes=FRISCH_MIN)]
        diag["faellig"], diag["budget"] = len(offen), n
        if n >= 2 and offen:
            fixtures = (get("/fixtures?live=all") or {}).get("response") or []
            live_fx = fixtures
            n -= 1
            try:
                d["apifPruefung"] = apif_pruefung(fixtures)
            except Exception as exc:  # noqa: BLE001
                print("live_stats: Prüfung", exc)
            for sp in offen:
                if n <= 0:
                    break
                fx = zuordnen(sp, fixtures)
                if not fx:
                    # 27.11. (Lucas, MVV – Jong PSV ohne Statistik): den ähnlichsten API-Kandidaten mitschreiben, damit man
                    # sieht, ob es am Namen, am Anpfiff oder an fehlender Abdeckung liegt
                    diag["ohneZuordnung"].append(f"{sp.get('heim')} – {sp.get('gast')}{_naechster(sp, fixtures)}")
                    continue
                fid = (fx.get("fixture") or {}).get("id")
                hid = ((fx.get("teams") or {}).get("home") or {}).get("id")
                r = get("/fixtures/statistics?fixture=%s" % fid)
                n -= 1
                diag["abgerufen"] += 1
                if r is None:                 # 29.11.: Abruf-Fehler ist nicht „keine Statistik" — nicht 30 Min sperren
                    diag["fehler"] = diag.get("fehler", 0) + 1
                    continue
                st = statistik((r or {}).get("response"), hid)
                if not st:
                    diag["ohneStatistik"].append(f"{sp.get('heim')} – {sp.get('gast')}")
                    ohne[sp["id"]] = [JETZT.isoformat(), ohne_alt.get(sp["id"], 0) + 1]
                if st:
                    # Abdeckung: in wie vielen Abrufen gibt es echtes xG, Strafraum-Schüsse, beides (48 h)
                    ab = cache.get("_abdeckung") or {"z": []}
                    hat = lambda f: all(isinstance((st.get(k) or {}).get(f), (int, float)) for k in ("heim", "gast"))
                    ab["z"] = [z for z in ab.get("z") or [] if JETZT - (_zeit(z[0]) or JETZT) < timedelta(hours=48)] \
                        + [[JETZT.isoformat(), int(hat("xg")), int(hat("strafraum")), int(hat("gefAngriffe")), int(hat("rot") or hat("paraden"))]]
                    ab["ts"] = JETZT.isoformat()
                    cache["_abdeckung"] = ab
                    alt_e = cache.get(sp["id"]) or {}
                    e = {"ts": JETZT.isoformat(), "fixture": fid, "statistik": st,
                         "min": ((fx.get("fixture") or {}).get("status") or {}).get("elapsed"),
                         "stand": [(fx.get("goals") or {}).get("home"), (fx.get("goals") or {}).get("away")],
                         "verlauf": list(alt_e.get("verlauf") or [])[-30:]}
                    # 30.10. (Lucas: Shelbourne „1:0 ist schon länger her", Grafik zeigte es bei 14'): die echten Tor-Minuten
                    # aus den Ereignissen der Live-Liste — sonst landet ein Tor vor unserem ersten Abruf auf dessen Minute
                    ev = [x for x in fx.get("events") or [] if str(x.get("type") or "").lower() == "goal"
                          and str(x.get("detail") or "").lower() != "missed penalty"]
                    if ev:
                        e["tore"] = [[((x.get("time") or {}).get("elapsed") or 0) + ((x.get("time") or {}).get("extra") or 0),
                                      "heim" if ((x.get("team") or {}).get("id")) == hid else "gast"] for x in ev]
                    elif alt_e.get("tore"):
                        e["tore"] = alt_e["tore"]
                    p = _punkt(e)
                    vorher = e["verlauf"][-1] if e["verlauf"] else None
                    if not vorher or vorher.get("m") != p.get("m"):
                        e["verlauf"].append(p)
                    e["druck"] = druck_von(e)
                    tks = ereignisse(sp, vorher, p, alt_e.get("druck"), e["druck"], e["verlauf"][:-1])
                    for tk in tks:            # Tor-Zeile mit der echten Minute
                        if tk["art"] == "tor" and e.get("tore"):
                            mins = [t[0] for t in e["tore"] if t[1] == tk["seite"]]
                            if mins:
                                tk["m"] = mins[-1]
                    neue_ticks.extend(tks)
                    cache[sp["id"]] = e
                    # 29.11. (Wächter-Fehlalarm So-Vormittag: 10 Live-Spiele aus Indonesien, Usbekistan, Taiwan — Ligen
                    # ohne Statistik bei API-Football): merken, welche Ligen überhaupt Statistik liefern
                    lm = cache.get("_ligenMitStat") or {}
                    lm[str(sp.get("liga") or "")] = JETZT.isoformat()
                    cache["_ligenMitStat"] = lm
    if kand and os.environ.get("APISPORTS_KEY"):
        cache["_ohneStatistik"] = {"ts": JETZT.isoformat(), "ids": ohne}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    live_ids = {s["id"] for s in kand}
    d["liveStats"] = {k: v for k, v in cache.items() if k in live_ids and JETZT - _zeit(v["ts"]) < timedelta(minutes=GUELTIG_MIN)}
    abz = (cache.get("_abdeckung") or {}).get("z") or []
    lm = {k: v for k, v in (cache.get("_ligenMitStat") or {}).items() if k and JETZT - (_zeit(v) or JETZT) < timedelta(days=21)}
    cache["_ligenMitStat"] = lm
    d["liveStatsInfo"] = {"stand": JETZT.isoformat(), "kontingent": info, "n": len(d["liveStats"]), "diag": diag,
                          "ligenMitStat": sorted(lm),
                          "abdeckung48h": {"abrufe": len(abz), "xg": sum(z[1] for z in abz), "strafraum": sum(z[2] for z in abz),
                                           "strafraumOhneXg": sum(1 for z in abz if z[2] and not z[1]),
                                           "gefAngriffe": sum(z[3] for z in abz if len(z) > 3), "karten": sum(z[4] for z in abz if len(z) > 4)}}
    try:
        d["eckenWelle"] = welle_buch(d, cache, live_ids, neue_ticks)
    except Exception as exc:  # noqa: BLE001
        print("live_stats: Ecken-Welle", exc)
    d["druck"] = druck_radar(d, cache, live_ids, neue_ticks)
    try:
        d["cpo"] = cpo(d)                        # 22.11. Regel CPO1
    except Exception as exc:  # noqa: BLE001
        print("live_stats: CPO", exc)
    try:                                         # 22.11. Torprofil (Regel TP1) — Rest-Budget dieses Laufs
        import torprofil
        if os.environ.get("APISPORTS_KEY"):
            if n <= 0 and not kand:
                n = 4                            # kein Live-Spiel → kein Budget-Abruf; ein paar Abrufe für die nächsten Spiele
            ab = torprofil.lauf(d, live_fx, get, n, zuordnen)
            print(f"live_stats: Torprofil {len(d.get('torprofil') or {})} Spiele · {ab} Abrufe")
    except Exception as exc:  # noqa: BLE001
        print("live_stats: Torprofil", exc)
    try:                                         # 30.11. Verlängerung/Elfmeter: Endstand nach 90 Min (Boca – Gimnasia)
        if os.environ.get("APISPORTS_KEY"):
            import verlaengerung
            verlaengerung.lauf(get, zuordnen)
    except Exception as exc:  # noqa: BLE001
        print("live_stats: verlaengerung", exc)
    try:                                         # 27.11. abgesagte/verlegte Spiele (Polymarket ≥ 95 ¢ / API-Football-Status)
        import abgesagt
        ab_n = abgesagt.lauf(d, get if os.environ.get("APISPORTS_KEY") else None, zuordnen)
        print(f"live_stats: abgesagt {len(d.get('abgesagt') or {})} · {ab_n} Abrufe")
    except Exception as exc:  # noqa: BLE001
        print("live_stats: abgesagt", exc)
    DATEN.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"live_stats: {len(d['liveStats'])} Spiele mit Statistik, Kandidaten {len(kand)}, Kontingent {info}")
    print(f"live_stats: fällig {diag['faellig']} · Budget {diag['budget']} · abgerufen {diag['abgerufen']} · ohne Zuordnung "
          f"{len(diag['ohneZuordnung'])} {diag['ohneZuordnung'][:4]} · ohne Statistik {len(diag['ohneStatistik'])} {diag['ohneStatistik'][:4]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
