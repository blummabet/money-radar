#!/usr/bin/env python3
"""
apif_pinn.py — Pinnacle-Quoten aus API-Football für Ligen, die die Odds API nicht führt. 28.11.2026.

Lucas 28.11.: „Wieso finden wir die bolivianische erste Liga nicht? Riesendrop auf Nacional Potosí seit ein paar Tagen —
das müsste doch im Früh-Drop drin sein … sowas ist schon mächtig." Befund: Pinnacle kommt über die Odds API, und die
führt in Südamerika nur Argentinien, Brasilien, Chile. Betfair holen wir außerhalb der Top-Ligen erst 26 h vorher.

API-Football führt Pinnacle (bookmaker=4) für viel mehr Ligen. Test 26./27.10. (pin_vergleich.py): Stand im Median
~3 h alt — für schnelle Drops zu träge, für die FRÜHE Bewegung über Tage genau richtig.

Ablauf (läuft im Ordner .pin, jeder Bau einige Ligen, siehe LIGEN_JE_LAUF):
  1. Ligen je Land einmal pro Woche nachschlagen (/leagues?country=…&current=true, type League, Quoten-Abdeckung).
  2. Je Liga /odds?league=…&season=…&bookmaker=4 (alle Seiten) → 1X2 + Über/Unter 2,5 je Spiel.
  3. Teamnamen und Anpfiff über /fixtures?ids=… (bis 20 je Abruf), nur Spiele in den nächsten 7 Tagen.
  4. Weiter wie die Odds API: pinnacle_scan.fortschreiben → pinnacle_alle.json (Schlüssel „apif_<land>_<Liga-Id>").
     Damit landen sie ohne Sonderweg in der Pinnacle-Seite und im Früh-Drop.
Kosten: ~2–3 Abrufe je Liga und Lauf, 8 Läufe am Tag (≈ 300–500 Abrufe; Kontingent 75.000).

08.12.2026 (Lucas: Odds API gekündigt, endet 22.12.): einzige Pinnacle-Quelle. Dazu kommen die 43 Ligen, die bisher die
Odds API lieferte (FESTE_LIGEN, API-Football-Ids, auch Pokale). Jeder Bau holt die 10 am längsten nicht abgerufenen\nLigen nacheinander (Minutenlimit), damit ist jede Liga etwa alle 40 Min frisch.
≈ 10 Ligen × 3 Abrufe × 288 Läufe ≈ 9.000 Abrufe am Tag (Kontingent 75.000).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

URL = "https://v3.football.api-sports.io"
STAND = Path("apif_pinn_stand.json")         # im Ordner .pin
LIGEN_TAKT = timedelta(days=7)
HORIZONT = timedelta(days=7)
JE_LAND = 3
PINNACLE = 4
# Länder ohne Odds-API-Abdeckung, in denen Betfair/Polymarket Geld zeigen (API-Football-Schreibweise)
LAENDER = ["Bolivia", "Peru", "Colombia", "Ecuador", "Paraguay", "Uruguay", "Venezuela",
           "Costa-Rica", "Honduras", "Guatemala", "El-Salvador"]
# 08.12.: was bisher die Odds API lieferte — je Land die gewünschten API-Football-Liga-Ids (auch Pokale)
FESTE_LIGEN = {"England": [39, 40, 41, 42, 48], "Spain": [140, 141], "Italy": [135, 136, 137], "Germany": [78, 79, 80, 82],
               "France": [61, 62], "Netherlands": [88], "Portugal": [94], "Belgium": [144], "Austria": [218],
               "Switzerland": [207], "Denmark": [119], "Norway": [103], "Sweden": [113, 114], "Finland": [244],
               "Poland": [106], "Greece": [197], "Turkey": [203], "Scotland": [179], "Ireland": [357], "Brazil": [71, 72],
               "Argentina": [128], "Chile": [265], "Mexico": [262], "USA": [253], "Japan": [98], "South-Korea": [292],
               "China": [169], "Saudi-Arabia": [307], "World": [13, 11]}
# 08.12.: jeder Bau (alle 5 Min) holt die LIGEN_JE_LAUF am längsten nicht abgerufenen Ligen, nacheinander mit Abstand —
# parallel lief es ins Minutenlimit (mit der Live-Statistik geteilt). ~75 Ligen → jede etwa alle 40 Min frisch.
LIGEN_JE_LAUF = 10
LAENDER_JE_LAUF = 6
ABSTAND_S = 0.4
LIMIT_WARTEN_S = 6
VERSION = 3


def _zeit(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def get(pfad):
    key = os.environ.get("APISPORTS_KEY", "")
    if not key:
        return None
    try:
        req = urllib.request.Request(URL + pfad, headers={"x-apisports-key": key})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except Exception as exc:  # noqa: BLE001
        print("apif_pinn:", pfad[:60], type(exc).__name__)
        return None


def _devig(qs):
    if not qs or any(not isinstance(q, (int, float)) or q <= 1 for q in qs):
        return None
    inv = [1 / q for q in qs]
    s = sum(inv)
    return [x / s for x in inv]


def ligen_waehlen(antwort, je_land=JE_LAND, wunsch=None):
    """/leagues-Antwort → [(id, saison, name)] — Typ League, aktuelle Saison mit Quoten, niedrigste Ids zuerst.
    wunsch (Liste von Ids): genau diese, egal ob Liga oder Pokal, mit Quoten in der laufenden Saison. REIN."""
    if wunsch:
        out = []
        for x in (antwort or {}).get("response") or []:
            lg = x.get("league") or {}
            if lg.get("id") not in wunsch:
                continue
            akt = next((s for s in x.get("seasons") or [] if s.get("current")), None)
            if akt and (akt.get("coverage") or {}).get("odds"):
                out.append((lg.get("id"), akt.get("year"), f"{(x.get('country') or {}).get('name')}: {lg.get('name')}"))
        return sorted(out, key=lambda t: wunsch.index(t[0]))      # nichts gefunden (z. B. Pokal außer Saison) → keine
    out = []
    for x in (antwort or {}).get("response") or []:
        lg = x.get("league") or {}
        if str(lg.get("type") or "").lower() != "league":
            continue
        akt = next((s for s in x.get("seasons") or [] if s.get("current")), None)
        if not akt or not ((akt.get("coverage") or {}).get("odds")):
            continue
        out.append((lg.get("id"), akt.get("year"), f"{(x.get('country') or {}).get('name')}: {lg.get('name')}"))
    return sorted(out, key=lambda t: t[0] or 0)[:je_land]


def quoten_lesen(odds_resp):
    """/odds-Antwort → {fixture_id: {"x": [h, d, a], "ou": [2.5, über, unter] | None}} nur Pinnacle. REIN."""
    out = {}
    for r in odds_resp or []:
        fid = (r.get("fixture") or {}).get("id")
        for bk in r.get("bookmakers") or []:
            if bk.get("id") != PINNACLE:
                continue
            x, ou = None, None
            for bet in bk.get("bets") or []:
                vals = {str(v.get("value")): v.get("odd") for v in bet.get("values") or []}
                try:
                    if bet.get("id") == 1 and all(k in vals for k in ("Home", "Draw", "Away")):
                        x = [float(vals["Home"]), float(vals["Draw"]), float(vals["Away"])]
                    elif bet.get("id") == 5 and "Over 2.5" in vals and "Under 2.5" in vals:
                        ou = [2.5, float(vals["Over 2.5"]), float(vals["Under 2.5"])]
                except (TypeError, ValueError):
                    continue
            if fid and x:
                out[fid] = {"x": x, "ou": ou}
    return out


def events_bauen(quoten, fixtures, jetzt):
    """Quoten + /fixtures-Antwort → Events im Format von pinnacle_konsens.parse_event (nur was fortschreiben braucht). REIN."""
    evs = []
    for f in fixtures or []:
        fx, t = f.get("fixture") or {}, f.get("teams") or {}
        q = quoten.get(fx.get("id"))
        ko = _zeit(fx.get("date"))
        if not q or not ko or ko <= jetzt or ko - jetzt > HORIZONT or ((fx.get("status") or {}).get("short") not in (None, "NS", "TBD")):
            continue
        p = _devig(q["x"])
        if not p:
            continue
        ev = {"home": (t.get("home") or {}).get("name"), "away": (t.get("away") or {}).get("name"),
              "commence": ko.isoformat(), "eid": f"apif{fx.get('id')}", "pinn": p, "pinnOdds": q["x"], "quelle": "API-Football"}
        if q.get("ou"):
            ev["ln"] = {"ah": [None, None, None], "ou": q["ou"]}
        evs.append(ev)
    return evs


def faellig(st, ligen, jetzt, n):
    """Die n Ligen, deren letzter Abruf am längsten her ist (nie abgerufen zuerst). REIN."""
    lz = st.get("ligaTs") or {}
    alle = [(land, lid, saison, name) for land, l_ in ligen.items() for lid, saison, name in l_.get("ligen") or []]
    return sorted(alle, key=lambda a: _zeit(lz.get(str(a[1]))) or datetime.min.replace(tzinfo=timezone.utc))[:n]


def lauf(jetzt=None, schlafen=time.sleep):
    jetzt = jetzt or datetime.now(timezone.utc)
    if not os.environ.get("APISPORTS_KEY"):
        print("apif_pinn: kein APISPORTS_KEY")
        return
    try:
        st = json.loads(STAND.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        st = {}
    zaehler = {"abrufe": 0}

    def holen(pfad):
        # 08.12.: Minutenlimit (mit Live-Statistik geteilt) — Abstand zwischen Abrufen, bei rateLimit einmal warten
        for versuch in (1, 2):
            schlafen(ABSTAND_S)
            zaehler["abrufe"] += 1
            r = get(pfad)
            if r and "rateLimit" in str(r.get("errors") or ""):
                print("apif_pinn: Minutenlimit erreicht", pfad[:40])
                if versuch == 1:
                    schlafen(LIMIT_WARTEN_S)
                    continue
                return None
            return r
        return None

    ligen = (st.get("ligen") or {}) if st.get("version") == VERSION else {}   # neue Version → Ligen neu nachschlagen
    nachschlagen = [land for land in [*LAENDER, *FESTE_LIGEN]
                    if jetzt - (_zeit((ligen.get(land) or {}).get("ts")) or jetzt - LIGEN_TAKT * 2) >= LIGEN_TAKT
                    or (ligen.get(land) or {}).get("wunsch") != FESTE_LIGEN.get(land)]
    for land in nachschlagen[:LAENDER_JE_LAUF]:
        r = holen(f"/leagues?country={land}&current=true")
        if r is not None:
            ligen[land] = {"ts": jetzt.isoformat(), "ligen": ligen_waehlen(r, wunsch=FESTE_LIGEN.get(land)),
                           "wunsch": FESTE_LIGEN.get(land)}
    lz = st.get("ligaTs") or {}
    events_by_key, sports, diag, zaehl = {}, [], {}, {}
    for land, lid, saison, name in faellig(st, ligen, jetzt, LIGEN_JE_LAUF):
        quoten, seite, seiten, roh = {}, 1, 1, 0
        while seite <= min(seiten, 5):
            r = holen(f"/odds?league={lid}&season={saison}&bookmaker={PINNACLE}&page={seite}")
            if not r:
                break
            roh += len(r.get("response") or [])
            quoten.update(quoten_lesen(r.get("response")))
            seiten = int(((r.get("paging") or {}).get("total")) or 1)
            seite += 1
        ids, fixtures = list(quoten), []
        for i in range(0, len(ids), 20):
            r = holen("/fixtures?ids=" + "-".join(str(x) for x in ids[i:i + 20]))
            fixtures += (r or {}).get("response") or []
        evs = events_bauen(quoten, fixtures, jetzt)
        key = f"apif_{land.lower()}_{lid}"
        lz[str(lid)] = jetzt.isoformat()
        diag[name], zaehl[name] = len(evs), [roh, len(quoten), len(fixtures)]
        if evs:
            events_by_key[key] = evs
            sports.append({"key": key, "title": name})
    st.update({"ts": jetzt.isoformat(), "ligen": ligen, "ligaTs": lz, "diag": {**(st.get("diag") or {}), **diag},
               "abrufe": zaehler["abrufe"], "version": VERSION})
    STAND.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    print(f"apif_pinn: {sum(diag.values())} Spiele aus {len(diag)} Ligen · {zaehler['abrufe']} Abrufe · "
          f"[Quoten, mit Pinnacle, Fixtures] {zaehl}")
    if not events_by_key:
        return
    try:
        bf = json.loads(Path("betfair_prices.json").read_text(encoding="utf-8")).get("matches") or []
    except Exception:  # noqa: BLE001
        bf = []
    import pinnacle_scan
    from pinnacle_konsens import _name_score
    pinnacle_scan.fortschreiben(events_by_key, sports, jetzt, bf_matches=bf, namen=_name_score)


if __name__ == "__main__":
    lauf()
