#!/usr/bin/env python3
"""ki_picks.py — AI-Picks (TEST, Lucas 10.11.2026 09:26).

Lucas: „schau dir zuerst nur die Live-Statistik an, mach daraus einen Tipp — daraus kann man ja Quoten berechnen — und
schau erst dann, ob das Geld übereinstimmt. Dann ist es ein Pick." Dazu: „nimm die Startquoten auf jeden Fall mit".
„Nur ein Test — nichts verschlechtern, langsamer machen oder kaputt machen." → eigener Schritt nach live_stats.py,
Fehler werden geschluckt, nichts wird gesendet, kein Public.

REGEL A1 (vorab festgelegt, 10.11.2026 ~10:00 Wien):
  Modell (blind fürs Geld):
    • Vorwissen = Startquote: letzte Betfair-Quote vor Anpfiff (Sieg + Über/Unter 2,5) → erwartete Tore je Team (Poisson).
    • Live: Rest-Erwartung = Mischung aus Vorwissen (anteilig Restzeit) und Live-xG-Rate; Gewicht der Live-Daten
      w = Minute/(Minute+45), bei geschätztem xG (aus Schüssen) ×0,6.
    • Spielstand: wer hinten liegt ×1,12 / Gegner ×0,95; wer führt ×0,92 / Gegner ×1,05. Rote Karte: ×0,75 / Gegner ×1,2.
    • Daraus faire Quoten für Sieg/Remis/Niederlage (Match Odds) und alle offenen Über/Unter-Linien.
  Pick (art „ki"): 15.–80. Minute, Live-Statistik ≤ 15 Min alt, Startquote vorhanden, Spiel nicht entschieden,
    Marktquote 1,25–8,0, Wert = Modell-Wahrscheinlichkeit × Quote − 1 ≥ 8 % und ≥ 3 Prozentpunkte über der Quote,
    UND das Geld geht mit: im letzten Fenster ≥ €500 neues Geld auf genau diese Auswahl und ≥ 50 % des neuen Geldes
    im Markt. Je Spiel höchstens ein Pick (der erste zählt), der mit dem größten Wert.
  Mitgemessen (still, art „kiModell"): jeder Modell-Pick, egal ob Geld mitgeht — zeigt, ob das Geld etwas dazugibt.
  Gebucht zur Marktquote beim Pick, Abrechnung wie die Betfair-Pushes (bilanz.py). Ziel 100 abgerechnete „ki".
  „Nächstes Tor" gibt es bei Betfair in unseren Daten nicht → als „noch ein Tor" = Über (Tore + 0,5).

REGEL A2 (10.11.2026 19:40 Wien, Lucas: „was sind das für wilde Picks?" — Remis @ 5,40 bei 0:0 in der 42., Unter 1,5
  @ 7,80 bei 0:0 in der 29., Chelsea führt 1:0 und steht @ 1,25 über der Startquote 1,15): in dünnen Live-Märkten
  bleibt die Betwatch-Quote oft auf dem Stand vor Anpfiff stehen — der „Wert" ist dann ein Datenfehler. Alles wie A1, dazu:
    • Wert über 40 % gilt als unplausibel (so falsch bepreist ist ein Live-Markt nicht) → weder Pick noch „Im Blick".
    • Sieg-Markt: liegt die Lage für die Auswahl (Team führt / Remis bei Gleichstand ab der 20. Minute), muss ihre Quote
      UNTER der Startquote liegen; steht sie gleich oder darüber, ist sie veraltet → raus.
    • Unter 2,5 bei weniger als 3 Toren ab der 20. Minute: dasselbe gegen die Start-Unter-2,5-Quote.

REGEL A7 (10.12.2026 ~19:10 Wien, Lucas: drei A5-Pushes in der 15. direkt nach dem 0:1 mit Über-2,5-Quoten von vor dem
  Tor — „was mache ich mit der Info?"): 10 Min nach einem Tor kein Pick, und Über 2,5 gilt bei Toren > 0 als veraltet,
  solange sie nicht unter der Startquote liegt (ab Minute 0, nicht erst ab der 20.).
REGEL A3 (10.11.2026 20:00 Wien, Lucas „ja" — Häcken – Chelsea W: Pick in der 28. bei 0:1, in der 42. stand 0:0):
  alles wie A2, dazu: verschwindet in den Live-Daten ein Tor (Spielstand geht zurück — aberkannt oder Datenfehler),
  gilt der Spielstand dieses Spiels als unsicher → für den Rest der Partie keine AI-Picks mehr, offene AI-Picks des
  Spiels werden „nicht abrechenbar" (void).

REGEL A5 (07.12.2026 11:33 Wien, Lucas „als Test-Push in Money" — Montags-Check 07.12.: Modell-Picks auf Über ohne
  Top-5, gerechnet zur Quote 5 Min später und nur ohne Tor dazwischen, 112 Tipps, 50 % Treffer bei 40 % erwartet,
  +31 % ± 17, beide Hälften im Plus; der Rest des Modells zur Nachquote ±0 — nachträglich gefunden): genau diese Picks
  gehen als Test-Push in den Money-Kanal (push.ki_ueber), gebucht als „kiUeber" zur Quote beim Pick, nie Public, nie X.
  kiModell läuft unverändert. Prüfung A5: ab 100 „kiUeber" Rendite über null mit Untergrenze (− 1 Standardfehler) über
  null und zur 5-Min-Nachquote nicht schlechter → bleibt; sonst Push wieder aus.

REGEL A6 (07.12.2026 22:27 Wien, Lucas: spielt bei A5 „oft ne line darunter mit 2er Quote"): zu jedem Über-Pick wird
  die Linie eine Stufe tiefer mit Modell-Wahrscheinlichkeit und Betfair-Quote zur selben Zeit mitgeschrieben (darunter).
  push.ki_ueber zeigt sie im A5-Push und bucht sie still als „kiUeberU". Prüfung A6 ab 60: besser als der A5-Tipp und
  Untergrenze über null → tiefere Linie wird der Tipp; sonst bleibt A5 wie es ist.

REGEL A4 (16.11.2026 14:40 Wien, Lucas: abdrehen, wenn da kein Potenzial drin ist):
  Stand 16.11.: AI-Pick mit Geld 141 abgerechnet, 57 % bei 54 % erwartet, +1,9 % ±8 → durchgefallen (Ziel war 100).
  Bei gleicher Auswahl wie das Modell +22 % (63), bei ANDERER Auswahl −13 % (77): das Geld-Kriterium lenkt auf schlechtere
  Wetten. Modell allein 191, +19 % ±11 — aber der Vorsprung wächst mit dem Wert (ab 25 %: +35 %), genau das Muster
  veralteter Live-Quoten. Darum:
    • ki (mit Geld) wird nicht mehr gebucht, kein Test-Push AI + Top 3 mehr, nichts mehr auf der Übersicht.
    • kiModell läuft still weiter und bekommt die Quote derselben Auswahl 5 und 10 Min nach dem Pick (Feld nach:
      {"5": [Quote, Stand, Minuten], "10": [...]}). Prüfung nach 60 Modell-Picks mit Nachquote: Rendite zur 5-Min-Quote,
      nur Picks ohne Tor dazwischen. Liegt sie nicht deutlich über null (mehr als 1 Standardfehler), wird ki_picks.py
      abgeschaltet.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bilanz

BASIS = Path(__file__).resolve().parent
DATEN = BASIS / "site" / "data.json"
PREISE = BASIS / ".bf" / "betfair_prices.json"
START = BASIS / ".push_state" / "ki_start.json"
TOR_RUHE_MIN = 10   # A7 (10.12.): so lange nach einem Tor keine Picks
STANDMAX = BASIS / ".push_state" / "ki_standmax.json"     # A3: höchster gesehener Stand je Spiel
JETZT = datetime.now(timezone.utc)

REGEL = "A4"
MIN_VON, MIN_BIS = 15, 80
WERT_MIN, PP_MIN = 0.08, 0.03
Q_MIN, Q_MAX = 1.25, 8.0
WERT_MAX = 0.40                     # A2: darüber ist es ein Datenfehler, kein Wert
GELD_MIN, GELD_ANTEIL = 500, 0.50
STATS_MAX_MIN = 15
SPIELZEIT = 94                      # inkl. Nachspielzeit


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _laden(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


# ── Poisson ──────────────────────────────────────────────────────────────────────
def _pois(lam, n=12):
    lam = max(lam, 1e-6)
    p, out = math.exp(-lam), []
    for k in range(n):
        out.append(p)
        p = p * lam / (k + 1)
    return out


def verteilung(lh, la):
    """Wahrscheinlichkeiten für (weitere Heimtore, weitere Gasttore). REIN."""
    ph, pa = _pois(lh), _pois(la)
    return [[ph[i] * pa[j] for j in range(len(pa))] for i in range(len(ph))]


def lam_aus_ou25(p_over):
    """Erwartete Tore gesamt, sodass P(≥3 Tore) = p_over. REIN."""
    lo, hi = 0.2, 6.0
    for _ in range(50):
        m = (lo + hi) / 2
        pz = _pois(m, 3)
        if 1 - sum(pz) < p_over:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def split_aus_sieg(lam, p_heim, p_gast):
    """Anteil Heim an den erwarteten Toren, sodass P(Heim) − P(Gast) wie am Markt. REIN."""
    ziel = p_heim - p_gast
    lo, hi = 0.05, 0.95
    for _ in range(40):
        s = (lo + hi) / 2
        v = verteilung(lam * s, lam * (1 - s))
        ph = sum(v[i][j] for i in range(len(v)) for j in range(len(v)) if i > j)
        pg = sum(v[i][j] for i in range(len(v)) for j in range(len(v)) if j > i)
        if ph - pg < ziel:
            lo = s
        else:
            hi = s
    return (lo + hi) / 2


def _fair(quoten):
    inv = {k: 1 / q for k, q in quoten.items() if isinstance(q, (int, float)) and q > 1}
    s = sum(inv.values())
    return {k: v / s for k, v in inv.items()} if s else {}


def vorwissen(st):
    """Startquoten → (λ Heim, λ Gast) fürs ganze Spiel. REIN."""
    mo = _fair({"h": st.get("hw"), "x": st.get("dr"), "a": st.get("aw")})
    ou = _fair({"o": st.get("o25"), "u": st.get("u25")})
    if len(mo) != 3:
        return None
    lam = lam_aus_ou25(ou["o"]) if len(ou) == 2 else 2.6
    s = split_aus_sieg(lam, mo["h"], mo["a"])
    return lam * s, lam * (1 - s)


def modell(st, minute, stand, xg, xg_echt, rot):
    """Restliche erwartete Tore je Team. REIN."""
    pr = vorwissen(st)
    if not pr:
        return None
    rest = max(2.0, SPIELZEIT - minute) / 90.0
    lam = [pr[0] * rest, pr[1] * rest]
    if xg and all(isinstance(x, (int, float)) for x in xg) and minute >= 10:
        w = minute / (minute + 45.0) * (1.0 if xg_echt else 0.6)
        restmin = max(2.0, SPIELZEIT - minute)
        live = [xg[0] / minute * restmin, xg[1] / minute * restmin]
        lam = [(1 - w) * lam[i] + w * live[i] for i in (0, 1)]
    d = (stand[0] or 0) - (stand[1] or 0)
    if d > 0:
        lam = [lam[0] * 0.92, lam[1] * 1.12]
    elif d < 0:
        lam = [lam[0] * 1.12, lam[1] * 0.92]
    if rot and all(isinstance(r, (int, float)) for r in rot) and rot[0] != rot[1]:
        if rot[0] > rot[1]:
            lam = [lam[0] * 0.75, lam[1] * 1.2]
        else:
            lam = [lam[0] * 1.2, lam[1] * 0.75]
    return lam


def wahrscheinlichkeiten(lam, stand):
    """{('Match Odds','heim'|'remis'|'gast'): p, ('OU', linie, 'over'|'under'): p}. REIN."""
    v = verteilung(*lam)
    h0, a0 = stand[0] or 0, stand[1] or 0
    out = {("mo", "heim"): 0.0, ("mo", "remis"): 0.0, ("mo", "gast"): 0.0}
    tore = {}
    for i in range(len(v)):
        for j in range(len(v)):
            p = v[i][j]
            H, A = h0 + i, a0 + j
            out[("mo", "heim" if H > A else "gast" if A > H else "remis")] += p
            tore[H + A] = tore.get(H + A, 0.0) + p
    for linie in [x + 0.5 for x in range(0, 9)]:
        if linie < h0 + a0:
            continue
        po = sum(p for t, p in tore.items() if t > linie)
        out[("ou", linie, "over")] = po
        out[("ou", linie, "under")] = 1 - po
    return out


# ── Daten ────────────────────────────────────────────────────────────────────────
def startquoten_fortschreiben(preise, start):
    """Vor Anpfiff: letzte Sieg- und Über/Unter-2,5-Quote je Spiel merken (wird überschrieben bis zum Anpfiff)."""
    for m in preise.get("matches") or []:
        ko = _ts(m.get("kickoff"))
        li = m.get("liveInfo") or {}
        if not ko or JETZT >= ko or li.get("time") or li.get("goal_v1") is not None:
            continue
        mo = m.get("mo") or {}
        ou = {r.get("name"): r.get("odd") for r in ((m.get("markets") or {}).get("Over/Under 2.5 Goals") or {}).get("runners") or []}
        if not all(isinstance(mo.get(k), (int, float)) for k in ("hw", "dr", "aw")):
            continue
        start[str(m.get("matchId"))] = {"hw": mo["hw"], "dr": mo["dr"], "aw": mo["aw"], "o25": ou.get("Over 2.5 Goals"),
                                        "u25": ou.get("Under 2.5 Goals"), "ko": m.get("kickoff"), "t": JETZT.isoformat()}
    grenze = JETZT - timedelta(days=2)
    return {k: v for k, v in start.items() if (_ts(v.get("ko")) or JETZT) >= grenze}


def _quoten(m, heim, gast):
    """Marktquoten {schlüssel: (Markt, Auswahl, Quote)} aus dem Betfair-Abruf."""
    out = {}
    mk = m.get("markets") or {}
    for r in (mk.get("Match Odds") or {}).get("runners") or []:
        n, q = r.get("name"), r.get("odd")
        k = "heim" if n == heim else "gast" if n == gast else "remis" if n == "The Draw" else None
        if k and isinstance(q, (int, float)):
            out[("mo", k)] = ("Match Odds", n, q)
    for name, v in mk.items():
        if not name.startswith("Over/Under ") or not name.endswith(" Goals"):
            continue
        try:
            linie = float(name.split()[1])
        except (IndexError, ValueError):
            continue
        for r in v.get("runners") or []:
            n, q = str(r.get("name") or ""), r.get("odd")
            if isinstance(q, (int, float)) and n.lower().startswith(("over", "under")):
                out[("ou", linie, "over" if n.lower().startswith("over") else "under")] = (name, n, q)
    return out


def _geld(sp, markt, auswahl):
    """Neues Geld (letztes Fenster) auf genau diese Auswahl und ihr Anteil am neuen Geld im Markt."""
    for m in sp.get("maerkteDetail") or []:
        if m.get("name") != markt:
            continue
        aa = [a for a in m.get("auswahl") or [] if a.get("name") != "Rest"]
        ges = sum(max(0, a.get("neu") or 0) for a in aa)
        a = next((x for x in aa if x.get("name") == auswahl), None)
        if a:
            neu = max(0, a.get("neu") or 0)
            return neu, (neu / ges if ges else 0.0)
    return 0.0, 0.0


AUSW_DE = {"heim": None, "gast": None, "remis": "Remis"}


def _text(sp, k, auswahl):
    if k[0] == "mo":
        return f"{sp.get('heim') if k[1] == 'heim' else sp.get('gast') if k[1] == 'gast' else 'Remis'} gewinnt" if k[1] != "remis" else "Remis"
    return f"{'Über' if k[2] == 'over' else 'Unter'} {str(k[1]).replace('.', ',')} Tore"


def veraltet(k, q, st, minute, stand):
    """A2: Quote steht noch auf dem Stand vor Anpfiff, obwohl die Lage sie längst gedrückt haben müsste."""
    if not st:
        return False
    h, g = stand
    # A7 (Lucas 10.12. 19:03, drei A5-Pushes um 19:02 in der 15. bei 0:1 — Jagiellonia Über 2,5 @ 2,42, Rennes @ 1,67,
    # KuPS @ 2,14: „die Over 2,5 hatten niemals diese Quote"): nach einem Tor MUSS Über billiger sein als vor Anpfiff.
    # Steht Über X,5 bei Toren > 0 noch auf oder über der Startquote, ist der Preis von vor dem Tor → raus. Ab Minute 0.
    if k[0] == "ou" and k[2] == "over" and h + g > 0 and k[1] == 2.5:
        s_q = st.get("o25")
        if isinstance(s_q, (int, float)) and q >= s_q * 0.98:
            return True
    if minute < 20:
        return False
    if k[0] == "mo":
        s_q = {"heim": st.get("hw"), "gast": st.get("aw"), "remis": st.get("dr")}.get(k[1])
        fuer = (k[1] == "heim" and h > g) or (k[1] == "gast" and g > h) or (k[1] == "remis" and h == g)
        return bool(fuer and isinstance(s_q, (int, float)) and q >= s_q * 0.98)
    if k[0] == "ou" and k[1] == 2.5 and k[2] == "under" and h + g < 3:
        s_q = st.get("u25")
        return bool(isinstance(s_q, (int, float)) and q >= s_q * 0.98)
    return False


def stand_pruefen(d, mx):
    """A3: höchsten Stand je Live-Spiel merken; geht er zurück, ist das Spiel „unsicher". Gibt die unsicheren Ids zurück."""
    for sp in (d.get("radar") or {}).get("spiele") or []:
        st = (sp.get("live") or {}).get("stand")
        if not st or None in st:
            continue
        sid = str(sp.get("id"))
        alt = mx.get(sid) or {"h": 0, "g": 0, "unsicher": False}
        if st[0] < alt["h"] or st[1] < alt["g"]:
            alt["unsicher"] = True
        alt["h"], alt["g"], alt["t"] = max(alt["h"], st[0]), max(alt["g"], st[1]), JETZT.isoformat()
        mx[sid] = alt
    grenze = JETZT - timedelta(hours=12)
    for k in [k for k, v in mx.items() if (_ts(v.get("t")) or JETZT) < grenze]:
        del mx[k]
    return {k for k, v in mx.items() if v.get("unsicher")}


def kandidaten(d, preise, start, unsicher=frozenset()):
    """Alle Live-Spiele bewerten. Gibt (Kandidaten, Info) zurück — Kandidaten mit Feld 'geldOk'."""
    pm = {str(m.get("matchId")): m for m in preise.get("matches") or []}
    ls = d.get("liveStats") or {}
    info = {"live": 0, "mitStatistik": 0, "mitStartquote": 0, "imFenster": 0, "bewertet": 0}
    aus, blick = [], []
    for sp in (d.get("radar") or {}).get("spiele") or []:
        lv = sp.get("live") or {}
        if not lv or sp.get("quotenAlt"):          # 18.12.: Quoten von vor dem Tor (build.quoten_tor_pruefen)
            continue
        info["live"] += 1
        sid = str(sp.get("id"))
        e = ls.get(sid) or {}
        st = start.get(sid)
        if st:
            info["mitStartquote"] += 1
        if e:
            info["mitStatistik"] += 1
        minute, stand = lv.get("min"), lv.get("stand")
        if lv.get("ht"):
            minute = 45
        if not isinstance(minute, (int, float)) or not stand or None in stand:
            continue
        kopf = {"id": sid, "heim": sp.get("heim"), "gast": sp.get("gast"), "liga": sp.get("liga"), "land": sp.get("land"),
                "minute": int(minute), "stand": list(stand)}
        if sp.get("entschieden") or minute > MIN_BIS:
            continue
        if sid in unsicher:
            blick.append({**kopf, "fehlt": ["sicheren Spielstand (ein Tor verschwand aus den Live-Daten)"]})
            continue
        stats_ok = bool(e and _ts(e.get("ts")) and JETZT - _ts(e["ts"]) <= timedelta(minutes=STATS_MAX_MIN))
        if minute < MIN_VON or not st or not stats_ok:
            # 10.11. (Lucas: „mitfiebern, bevor er eingetütet wird"): auch zeigen, was noch fehlt
            blick.append({**kopf, "fehlt": [x for x, ok in (("ab der 15. Minute", minute >= MIN_VON),
                                                           ("Startquote (Spiel lief schon vor dem Test)", bool(st)),
                                                           ("frische Live-Statistik", stats_ok)) if not ok]})
            continue
        # A7: in den ersten 10 Min nach einem Tor sind die Live-Quoten oft noch vom Stand davor (Markt gesperrt, Abruf
        # zu früh) — kein Pick. Tor-Zeit = wann unser Abruf das Tor zuerst sah (radar.saeulen.tore[].t).
        tz = [_ts(t.get("t")) for t in ((sp.get("saeulen") or {}).get("tore") or []) if isinstance(t, dict)]
        tz = [t for t in tz if t]
        if tz and JETZT - max(tz) < timedelta(minutes=TOR_RUHE_MIN):
            blick.append({**kopf, "fehlt": [f"{TOR_RUHE_MIN} Min Ruhe nach dem Tor (Quoten noch von davor)"]})
            continue
        info["imFenster"] += 1
        dr = e.get("druck") or {}
        tm = dr.get("teams") or {}
        xg = [(tm.get("heim") or {}).get("xg"), (tm.get("gast") or {}).get("xg")]
        stat = e.get("statistik") or {}
        rot = [(stat.get("heim") or {}).get("rot"), (stat.get("gast") or {}).get("rot")]
        lam = modell(st, float(minute), stand, xg, dr.get("quelle") == "xG", rot)
        m = pm.get(sid)
        if not lam or not m:
            continue
        info["bewertet"] += 1
        ps = wahrscheinlichkeiten(lam, stand)
        qs = _quoten(m, sp.get("heim"), sp.get("gast"))
        best = None
        naechster = None                               # bester Wert, auch unter der Schwelle — für „Im Blick"
        for k, p in ps.items():
            if k not in qs:
                continue
            markt, auswahl, q = qs[k]
            if not (Q_MIN <= q <= Q_MAX) or p <= 0:
                continue
            wert = p * q - 1
            if wert > WERT_MAX or veraltet(k, q, st, minute, stand):
                info["veraltet"] = info.get("veraltet", 0) + 1
                continue
            if not naechster or wert > naechster[0]:
                naechster = (wert, k, markt, auswahl, q, p)
            if wert < WERT_MIN or p - 1 / q < PP_MIN:
                continue
            if not best or wert > best["wert"]:
                neu, anteil = _geld(sp, markt, auswahl)
                best = {"id": sid, "heim": sp.get("heim"), "gast": sp.get("gast"), "liga": sp.get("liga"), "land": sp.get("land"),
                        "anpfiff": sp.get("anpfiff"), "top5": bool(sp.get("top5")), "live": True,
                        "markt": markt, "auswahl": auswahl, "tipp": _text(sp, k, auswahl), "quote": q,
                        "p": round(p, 4), "fair": round(1 / p, 2), "mindest": round(1.05 / p, 2), "wert": round(wert, 4),
                        "minute": int(minute), "stand": list(stand), "xg": xg, "xgQuelle": dr.get("quelle"), "rot": rot,
                        "lamRest": [round(lam[0], 2), round(lam[1], 2)],
                        "startTore": round(sum(vorwissen(st)), 2), "geldEur": round(neu), "geldAnteil": round(100 * anteil),
                        "geldOk": neu >= GELD_MIN and anteil >= GELD_ANTEIL}
                if k[0] == "ou" and k[2] == "over":    # A6: Linie darunter mitschreiben (Lucas spielt oft die)
                    best["darunter"] = darunter(ps, qs, k[1])
        if best:
            aus.append(best)
        if naechster:
            wert, k, markt, auswahl, q, p = naechster
            neu, anteil = _geld(sp, markt, auswahl)
            blick.append({**kopf, "tipp": _text(sp, k, auswahl), "quote": q, "fair": round(1 / p, 2), "wert": round(wert, 4),
                          "pp": round(100 * (p - 1 / q), 1), "geldEur": round(neu), "geldAnteil": round(100 * anteil),
                          "wertOk": wert >= WERT_MIN and p - 1 / q >= PP_MIN,
                          "geldOk": neu >= GELD_MIN and anteil >= GELD_ANTEIL,
                          "xg": xg, "xgQuelle": dr.get("quelle"), "lamRest": [round(lam[0], 2), round(lam[1], 2)]})
    blick.sort(key=lambda x: (x.get("wert") is None, -(x.get("wert") or 0)))
    info["blick"] = blick[:10]
    return aus, info


def darunter(ps, qs, linie):
    """A6 (Lucas 07.12. 22:26 „oft ne line darunter mit 2er Quote"): Über eine Linie tiefer — Modell-Wahrscheinlichkeit
    und Marktquote zur selben Zeit. None, wenn die Linie schon durch ist oder Betfair sie nicht anbietet. REIN."""
    k = ("ou", linie - 1, "over")
    if k not in ps or k not in qs or ps[k] <= 0:
        return None
    markt, auswahl, q = qs[k]
    p = ps[k]
    return {"linie": linie - 1, "markt": markt, "auswahl": auswahl, "quote": q, "p": round(p, 4),
            "fair": round(1 / p, 2), "wert": round(p * q - 1, 4)}


def ueber_a5(b) -> bool:
    """A5: Modell-Pick (kiModell) auf Über, Spiel nicht in den Top-5-Ligen."""
    return (b.get("art") == "kiModell" and not b.get("top5") and str(b.get("markt") or "").startswith("Over/Under")
            and str(b.get("auswahl") or "").startswith("Over"))


def buchen(buch, kands):
    """Je Spiel nur der erste Pick je Art. Gibt die neu gebuchten zurück."""
    da = {(b.get("art"), str(b.get("id"))) for b in buch if b.get("art") in ("ki", "kiModell")}
    neu = []
    for k in kands:
        felder = {x: v for x, v in k.items() if x != "geldOk"}
        for art in ["kiModell"]:                    # A4: ki (mit Geld) beendet
            if (art, k["id"]) in da:
                continue
            b = {**felder, "art": art, "regel": REGEL}
            bilanz.eintragen(buch, b, JETZT)
            da.add((art, k["id"]))
            if art == "ki":
                neu.append(b)
    return neu


def nachquoten(buch, d, preise):
    """A4: Quote derselben Auswahl 5 und 10 Min nach dem Modell-Pick (und der Stand dann) — echter Preis oder veraltet?"""
    pm = {str(m.get("matchId")): m for m in preise.get("matches") or []}
    sp_ = {str(s.get("id")): s for s in (d.get("radar") or {}).get("spiele") or []}
    for b in buch:
        if b.get("art") != "kiModell" or not _ts(b.get("ts")):
            continue
        alter = (JETZT - _ts(b["ts"])).total_seconds() / 60
        if alter < 4 or alter > 30:
            continue
        nach = b.setdefault("nach", {})
        stufe = "10" if alter >= 9 else "5"
        if stufe in nach:
            continue
        sid = str(b.get("id"))
        m, sp = pm.get(sid), sp_.get(sid) or {}
        if not m:
            continue
        q = next((v[2] for v in _quoten(m, b.get("heim"), b.get("gast")).values()
                  if v[0] == b.get("markt") and v[1] == b.get("auswahl")), None)
        if isinstance(q, (int, float)):
            nach[stufe] = [q, (sp.get("live") or {}).get("stand"), round(alter, 1)]


def _bilanz(buch, art):
    ab = [b for b in buch if b.get("art") == art and b.get("status") == "abgerechnet" and isinstance(b.get("r"), (int, float))]
    n = len(ab)
    return {"n": sum(1 for b in buch if b.get("art") == art), "abgerechnet": n,
            "offen": sum(1 for b in buch if b.get("art") == art and b.get("status") == "offen"),
            "roi": round(100 * sum(b["r"] for b in ab) / n, 1) if n else None,
            "treffer": round(100 * sum(1 for b in ab if b.get("win")) / n) if n else None,
            "erwartet": round(100 * sum(1 / b["quote"] for b in ab if b.get("quote")) / n) if n else None}


def main() -> int:
    d = _laden(DATEN, None)
    if not d:
        print("ki_picks: keine data.json")
        return 0
    preise = _laden(PREISE, {})
    start = startquoten_fortschreiben(preise, _laden(START, {}))
    START.parent.mkdir(parents=True, exist_ok=True)
    START.write_text(json.dumps(start, separators=(",", ":")), encoding="utf-8")
    mx = _laden(STANDMAX, {})
    unsicher = stand_pruefen(d, mx)
    STANDMAX.write_text(json.dumps(mx, separators=(",", ":")), encoding="utf-8")
    kands, info = kandidaten(d, preise, start, unsicher)
    buch = bilanz.laden()
    for b in buch:                                   # A3: offene AI-Picks eines Spiels mit verschwundenem Tor → void
        if b.get("art") in ("ki", "kiModell", "kiTop3") and b.get("status") == "offen" and str(b.get("id")) in unsicher:
            b["status"], b["void"], b["voidGrund"] = "nicht abrechenbar", True, "Spielstand unsicher (Tor verschwand)"
    neu = buchen(buch, kands)
    try:
        nachquoten(buch, d, preise)
    except Exception as exc:  # noqa: BLE001
        print(f"ki_picks: Nachquote {exc}")
    try:                                             # ZQ1 (22.12.): Buchmacher-Quote dazu, still
        import zweitquote
        from live_stats import get as apif
        ab, nz = zweitquote.mitschreiben(buch, _laden(BASIS / ".bf" / "live_stats.json", {}), JETZT, apif, ueber_a5)
        for b in nz:
            bilanz.eintragen(buch, b, JETZT)
        if ab:
            print(f"ki_picks: Zweitquote {ab} Abrufe, {len(nz)} gebucht")
    except Exception as exc:  # noqa: BLE001
        print(f"ki_picks: Zweitquote {type(exc).__name__}")
    bilanz.schreiben(buch, JETZT)
    grenze = JETZT - timedelta(hours=24)
    heute = [{k: b.get(k) for k in ("id", "heim", "gast", "liga", "land", "markt", "auswahl", "tipp", "quote", "fair", "mindest", "wert",
                                     "minute", "stand", "xg", "xgQuelle", "startTore", "lamRest", "geldEur", "geldAnteil", "ts",
                                     "status", "win", "ft")}
             for b in reversed(buch) if b.get("art") == "ki" and _ts(b.get("ts")) and _ts(b["ts"]) >= grenze][:12]
    blick = info.pop("blick", [])
    # A5 (Lucas 07.12. 11:33 „als Test-Push in Money"): frische Modell-Picks auf Über ohne Top-5 für push.py (ki_ueber).
    ab5 = JETZT - timedelta(minutes=10)
    ueber = [{k: b.get(k) for k in ("id", "heim", "gast", "liga", "land", "markt", "auswahl", "tipp", "quote", "fair", "mindest", "wert",
                                     "minute", "stand", "xg", "xgQuelle", "anpfiff", "ts", "darunter")}
             for b in buch if ueber_a5(b) and b.get("status") == "offen" and _ts(b.get("ts")) and _ts(b["ts"]) >= ab5]
    d["kiPicks"] = {"stand": JETZT.isoformat(), "regel": REGEL, "info": info, "heute": heute, "blick": blick,
                    "schwelle": {"wert": WERT_MIN, "geld": GELD_MIN, "anteil": GELD_ANTEIL},
                    "kandidaten": [{k: v for k, v in x.items()} for x in kands][:8],
                    "ueber": ueber,
                    "bilanz": {"ki": _bilanz(buch, "ki"), "kiModell": _bilanz(buch, "kiModell")}}
    DATEN.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ki_picks: {info} · Kandidaten {len(kands)} · neu gebucht {len(neu)} · Startquoten {len(start)}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001  — Test: darf nie etwas anderes aufhalten
        print(f"ki_picks: Fehler {exc}")
        raise SystemExit(0)
