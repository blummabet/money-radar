"""Selbstprüfung (24.11., Lucas: „die kleine Fassung, ja"). Prüft nur die Kernrechnungen, an denen Fehler teuer sind —
mit erfundenen Daten, ohne Netz, ohne Dateien aus dem Gedächtnis. Läuft nach jeder Code-Änderung (selbstpruefung.yml).
Regel: nur erweitern, wenn ein Fehler durchgerutscht ist, den ein Test hier gefunden hätte.

Aufruf: python3 tests/selbstpruefung.py   (Ausgang 1 = mindestens eine Prüfung fehlgeschlagen)
"""
from __future__ import annotations

import os
import json
import re
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))
FEHLER = []


def pruefe(name):
    def deko(f):
        try:
            f()
            print(f"  ✓ {name}")
        except Exception:  # noqa: BLE001
            FEHLER.append(name)
            print(f"  ✗ {name}\n" + "".join("      " + z for z in traceback.format_exc().splitlines(True)[-4:]))
        return f
    return deko


def gleich(a, b, text=""):
    assert a == b, f"{text} erwartet {b!r}, bekommen {a!r}"


def nah(a, b, tol=0.15, text=""):
    assert a is not None and abs(a - b) <= tol, f"{text} erwartet ≈{b}, bekommen {a}"


# ── 1. Abrechnung (bilanz.py) ────────────────────────────────────────────────────────────────────────────────────
@pruefe("Abrechnung: Sieg, Remis, Über/Unter, beide treffen, Halbzeit, Handicap")
def _():
    import bilanz as b
    g = lambda m, a, ft, ht=(0, 0): b.gewonnen(m, a, "Arsenal", "Chelsea", list(ft), list(ht))  # noqa: E731
    gleich(g("Match Odds", "Arsenal", (2, 1)), True)
    gleich(g("Match Odds", "Chelsea", (2, 1)), False)
    gleich(g("Match Odds", "The Draw", (1, 1)), True)
    gleich(g("Over/Under 2.5 Goals", "Over 2.5 Goals", (2, 1)), True)
    gleich(g("Over/Under 2.5 Goals", "Under 2.5 Goals", (2, 1)), False)
    gleich(g("Both teams to Score?", "Yes", (1, 1)), True)
    gleich(g("Both teams to Score?", "Yes", (2, 0)), False)
    gleich(g("Half Time", "Arsenal", (1, 3), (1, 0)), True)
    gleich(g("First Half Goals 0.5", "Over 0.5 Goals", (2, 0), (0, 0)), False)
    gleich(g("Asian Handicap", "Arsenal -1", (2, 1)), "void")


@pruefe("Polymarket-Ausgang: geschlossen, klarer Preis ohne „closed“, 50:50, „gegen X“")
def _():
    import bilanz as b
    ev = lambda closed, preise, titel="", outs=("Yes", "No"): {"markets": [{"outcomes": json.dumps(list(outs)), "outcomePrices": json.dumps([str(p) for p in preise]),  # noqa: E731
                                                                          "groupItemTitle": titel, "closed": closed, "slug": "x"}]}
    gleich(b._poly_ausgang(ev(True, [1, 0], "Arsenal"), "Arsenal"), True)
    gleich(b._poly_ausgang(ev(True, [1, 0], "Arsenal"), "gegen Arsenal"), False)
    gleich(b._poly_ausgang(ev(True, [0.5, 0.5], "Arsenal"), "Arsenal"), "void")
    ko = datetime.now(timezone.utc) - timedelta(hours=5)
    gleich(b._poly_ausgang(ev(False, [0.99, 0.01], "Arsenal"), "Arsenal", ko=ko), True)                     # ≥ 0,985 nach 4 h
    gleich(b._poly_ausgang(ev(False, [0.95, 0.05], "Arsenal"), "Arsenal", ko=ko), None)                     # noch offen
    gleich(b._poly_ausgang(ev(True, [0, 1], outs=("FaZe", "GOSH")), "GOSH", key="x"), True)                  # E-Sport, Hauptmarkt


# ── 2. Sport-Profis (poly_profis.py) ────────────────────────────────────────────────────────────────────────────
@pruefe("Profis: Einsatz = Stück × Ø Preis + Gebühr, Teilverkauf, Market-Maker, Sportarten")
def _():
    import poly_profis as P
    fuss = {p: "Fußball" for p in P.FUSS_FEST}
    z = lambda cid, slug, size, ap, pnl, fee=0, cost=None: {"condition_id": cid, "outcome_index": 0, "event_slug": slug, "total_size": size,  # noqa: E731
                                                             "avg_price": ap, "entry_fees_usdc": fee, "total_cost_usdc": cost, "total_pnl": pnl, "last_event_at": 2e9}
    # Verlust inkl. Gebühr = voller Einsatz (Log 24.11.: 641 × 0,56 + $7,90)
    w = P.wertung([z("a", "val-ur1-kbg", 641.22, 0.5599, -366.98, fee=7.8998)], fuss, 0)
    gleich(w["unplausibel"], 0, "Gebühr")
    nah(w["einsatz"], 366.98, 0.05, "Einsatz")
    w = P.wertung([z("a2", "val-ur1-kbg", 641.22, 0.5599, 274.1, fee=7.8998)], fuss, 0)       # gewonnen: Gebühr im Einsatz
    nah(w["einsatz"], 366.92, 0.02, "Einsatz mit Gebühr (Gewinn)")
    # Teilverkauf: total_cost_usdc ist nur noch die Rest-Basis — Einsatz muss aus Stück × Preis kommen
    w = P.wertung([z("b", "epl-ars-che", 1000, 0.5, 200, cost=10)], fuss, 0)
    nah(w["einsatz"], 500, 0.01, "Teilverkauf")
    # Market-Maker: Verlust größer als Kauf → Einsatz = Verlust, als unplausibel gezählt
    w = P.wertung([z("c", "lol-hle-t1", 13000, 0.03, -555.36)], fuss, 0)
    gleich(w["unplausibel"], 1)
    nah(w["einsatz"], 555.36, 0.01)
    # Sportarten: große Ligen ohne heutigen Markt, Krypto und ATP raus
    gleich(P.sportart("epl-ars-che-2026-11-01", fuss), "Fußball")
    gleich(P.sportart("conl-x-y", fuss), "Fußball")
    gleich(P.sportart("cs2-faze-gosh", fuss), "E-Sport")
    gleich(P.sportart("itf-a-b", fuss), "Tennis")
    for raus in ("btc-up-down", "atp-x-y", "nba-a-b", "esoccer-x"):
        gleich(P.sportart(raus, fuss), None, raus)


@pruefe("Profis: Urteil (gewichtete Untergrenze, ≥ 50 Wetten, ≥ 2 % Rendite)")
def _():
    import poly_profis as P
    fuss = {"epl": "Fußball"}
    def reihe(n, gewinn_je, verlust_je, quote_gewinn):
        return [{"condition_id": f"k{i}", "outcome_index": 0, "event_slug": "epl-a-b", "total_size": 100, "avg_price": 0.5,
                 "total_pnl": gewinn_je if i % 10 < quote_gewinn else verlust_je, "last_event_at": 2e9} for i in range(n)]
    gut = P.urteil(P.wertung(reihe(200, 50, -50, 7), fuss, 0))      # 70 % Treffer bei Quote 2 → +40 %
    gleich(gut[0], True, "klar gut")
    wenig = P.urteil(P.wertung(reihe(40, 50, -50, 7), fuss, 0))
    gleich(wenig[0], False, "unter 50 Wetten")
    knapp = P.urteil(P.wertung(reihe(1000, 50.5, -50, 5), fuss, 0))  # +0,5 % — unter W6
    gleich(knapp[0], False, "unter 2 % Rendite")


# ── 3. Push-Schwellen (push.py: W7, W8, W9) ──────────────────────────────────────────────────────────────────────
def _wal_daten(setzen, wale_im_topf=()):
    return {"poly": {"wallets": [], "setzen": setzen}, "pinnAlle": [],
            "toepfe": [{"id": "t1", "heim": "FaZe", "gast": "GOSH", "liga": "CS2", "q": {"poly": {"key": "cs2-faze-gosh-2026-11-24", "preise": {"heim": 0.58, "gast": 0.42}, "betrag": 60000}},
                        "wale": list(wale_im_topf)}]}


def _setzen(usd, seite="FaZe", wallet="0xaaaa", schnitt=2000, **extra):
    return {"wallet": wallet, "markt": "cs2-faze-gosh-2026-11-24", "seite": seite, "usd": usd, "preis": 0.58, "jetzt": 0.58, "einstieg": 0.58,
            "spiel": "FaZe vs GOSH", "sport": "E-Sport", "anpfiff": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
            "schnittUsd": schnitt, "n": 80, "clv": 1.2, "clvUg": 0.4, "rang": 1, "rangVon": 5, **extra}


def _arten(d):
    import push
    return [((x[3] or {}).get("art"), x[1] is not None) for x in push.wale(d)]


@pruefe("Wal-Push W7: unter $5k still, ab $5k Push, halbe Schwelle bei ≥ 3× Schnitt")
def _():
    gleich(_arten(_wal_daten([_setzen(1500)])), [("walUnter", False)], "$1,5k")
    gleich(_arten(_wal_daten([_setzen(6000)])), [("wal", True)], "$6k")
    gleich(_arten(_wal_daten([_setzen(3000, schnitt=900)])), [("wal", True)], "$3k bei 3,3× Schnitt")


@pruefe("Wal-Push W8: belegtes Gegen-Geld ≥ halber Einsatz → Streit")
def _():
    gegen = [{"wallet": "0xbbbb", "seite": "GOSH", "usd": 21000, "k": "gast"}]
    import push
    out = list(push.wale(_wal_daten([_setzen(26000)], gegen)))
    w8 = (out[0][3] or {}).get("w8") or {}
    gleich(w8.get("streit"), True, "Streit")
    gleich(out[0][4], None, "kein Public bei Streit")
    klein = list(push.wale(_wal_daten([_setzen(26000)], [{**gegen[0], "usd": 5000}])))
    gleich(((klein[0][3] or {}).get("w8") or {}).get("streit"), False, "kleines Gegen-Geld")


@pruefe("Wal-Push W9: Sport-Profi nur ab Untergrenze ≥ 3 % und ≥ 100 Wetten")
def _():
    schwach = _setzen(9000, profi=True, renditeUg=1.0, n=773, rendite=8.5, gewinn=116000, name="JabJabich")
    stark = _setzen(9000, profi=True, renditeUg=13.4, n=3964, rendite=20.9, gewinn=142000, name="testyeagles", flach=9.0, flachUg=4.1)
    gleich(_arten(_wal_daten([schwach])), [("walProfiB", False)], "schwacher Profi")
    gleich(_arten(_wal_daten([stark])), [("wal", True)], "Top-Profi")
    gleich(_arten(_wal_daten([{**stark, "flachUg": 1.0}])), [("walProfiB", False)], "W10: je Wette unter 3 %")
    w11 = _setzen(2000, schnitt=500, profi=True, renditeUg=13.4, n=3964, rendite=20.9, gewinn=142000, flach=9.0, flachUg=4.1)
    gleich(_arten(_wal_daten([w11])), [("wal", True)], "W11: Top-Profi 4× Schnitt, $2k")
    gleich(_arten(_wal_daten([{**w11, "usd": 900, "schnittUsd": 200}])), [("walUnter", False)], "W11: unter $1.000")
    gleich(_arten(_wal_daten([{**w11, "usd": 2000, "schnittUsd": 1000}])), [("walUnter", False)], "W11: nur 2× Schnitt")
    import push
    def typ(o):
        x = list(push.wale(_wal_daten([o])))[0]
        return (x[3] or {}).get("typ"), x[1].split("·")[0].strip(), x[4] is not None
    gleich(typ(w11), ("profiEin", "🎯 <b>Profi-Einstieg", False), "W12: Profi-Einstieg, kein Public")
    gleich(typ(stark), ("profiWal", "🐋🎯 <b>Profi-Wal", True), "W12: Profi-Wal")
    gleich(typ(_setzen(9000))[:2], (None, "🐋 <b>Wal-Einstieg"), "W12: normaler Wal")


@pruefe("W10: Rendite je Wette — Riesen-Glückstreffer (Artemiion) fällt durch")
def _():
    import build
    # 50 Kleinwetten à $50 mit −20 %, 2 Riesenwetten à $10k mit +150 % → aufs Geld stark, je Wette negativ
    u = [-0.2] * 50 + [1.5] * 2
    f = build._flach({"n": len(u), "uSum": sum(u), "uSq": sum(x * x for x in u)})
    assert f["flach"] < 2 and f["flachUg"] < 0, f
    u = [0.9, -1.0] * 200   # 400 Wetten, im Schnitt −5 % je Wette
    f = build._flach({"n": len(u), "uSum": sum(u), "uSq": sum(x * x for x in u)})
    nah(f["flach"], -5.0, 0.01)


@pruefe("Public-Ergebnis: Nachwuchsspiel zählt nie fürs Profispiel (Feyenoord – Porto 24.11.)")
def _():
    import build, bilanz
    t0 = datetime(2026, 11, 24, 18, 58, tzinfo=timezone.utc)
    jung = (bilanz._team("Feyenoord Youth"), bilanz._team("Porto U19"), datetime(2026, 11, 24, 15, tzinfo=timezone.utc), [0, 1], "Feyenoord Youth", "Porto U19")
    gleich(build._public_gewonnen({"spiel": "Feyenoord – Porto", "auswahl": "Porto"}, t0, [jung]), None, "U19-Ergebnis fürs Profispiel")
    profi = (bilanz._team("Feyenoord"), bilanz._team("Porto"), datetime(2026, 11, 24, 20, tzinfo=timezone.utc), [1, 2], "Feyenoord", "Porto")
    gleich(build._public_gewonnen({"spiel": "Feyenoord – Porto", "auswahl": "Porto"}, t0, [jung, profi]), True)


@pruefe("R40: Über-Quote steigt stärker als die Uhr (Legia U19 25.11.) — normaler Uhr-Anstieg nicht")
def _():
    import markout
    erw = markout.uhr_erwartung("Over/Under 3.5 Goals", "Over 3.5 Goals", 1.44, 0, 6, [0, 0])
    assert erw and 2.10 > erw * 1.15, erw              # Legia: 1,44 → 2,10 in 6 Min ist Lay-Verdacht
    erw = markout.uhr_erwartung("Over/Under 2.5 Goals", "Over 2.5 Goals", 1.90, 20, 35, [0, 0])
    assert erw and 2.25 < erw * 1.15, erw              # 15 Min ohne Tor, 1,90 → 2,25: das erklärt die Uhr


@pruefe("Seiten: U19 macht Heim und Gast nicht gleich (Club Brugge U19 – Liverpool U19, 25.11.)")
def _():
    import build
    gleich(build._seite("Liverpool U19", "Club Brugge U19", "Liverpool U19"), "gast")
    gleich(build._seite("Club Brugge U19", "Club Brugge U19", "Liverpool U19"), "heim")
    gleich(build._seite("Man Utd", "Manchester United", "Liverpool"), "heim")


@pruefe("R41: Quote seit Serienbeginn gestiegen (Machida 26.11.) — Uhr-Anstieg live bleibt erlaubt")
def _():
    import push
    mach = {"live": True, "dauerMin": 45, "auswahl": "FC Machida", "heim": "Svay Rieng FC", "gast": "FC Machida", "markt": "Match Odds",
            "marktVerteilung": [["Svay Rieng FC", 0, 4.7], ["The Draw", 0, 3.6], ["FC Machida", 0, 1.80]]}
    e = push.r41_erwartung(mach, 1.68, 1, [0, 0], True)
    assert e and 1.80 > e * 1.05, e                     # Serie vor Anpfiff ab 1,68, Push beim Anpfiff zu 1,80 → gesperrt
    ars = {"live": True, "dauerMin": 20, "auswahl": "Arsenal", "heim": "Arsenal", "gast": "Chelsea", "markt": "Match Odds",
           "marktVerteilung": [["Arsenal", 0, 2.3], ["The Draw", 0, 3.0], ["Chelsea", 0, 4.0]]}
    e = push.r41_erwartung(ars, 2.10, 50, [0, 0], True)
    assert e and 2.30 < e * 1.05, e                     # 30.–50. Min 0:0, 2,10 → 2,30: erklärt die Uhr
    gleich(push.r41_erwartung({"live": False}, 1.68, None, None, True), 1.68)


@pruefe("R34 Polymarket-Verteilung: Remis-Label mit beiden Teamnamen stört nicht (Celta – Bournemouth 26.11.)")
def _():
    import push
    push._VT_CACHE["pm"] = {"uel-cel1-bou-2026-11-26": {"labels": {"heim": "RC Celta de Vigo", "remis": "Draw (RC Celta de Vigo vs. AFC Bournemouth)",
                                                                   "gast": "AFC Bournemouth"}, "seiten": {"heim": 14947.0, "gast": 146469.0}}}
    try:
        gleich(push.verteilung({}, {"id": "uel-cel1-bou-2026-11-26", "art": "pserie", "auswahl": "AFC Bournemouth"}), (0.907, 161416))
        gleich(push.verteilung({}, {"id": "uel-cel1-bou-2026-11-26", "art": "pserie", "auswahl": "Draw", "anzeige": "Remis"}), (0.0, 161416))
    finally:
        push._VT_CACHE.pop("pm", None)


@pruefe("Top 3 T10: Bestätigung nötig, nicht kurz vor Anpfiff, live kein Sieg bei Gleichstand")
def _():
    import top3
    j = datetime(2026, 11, 24, 12, tzinfo=timezone.utc)
    gleich(top3.t10_gruende({"neu": 3, "quote": 1}, False, j + timedelta(hours=5), j), ["nur Geld, keine Bestätigung"])
    gleich(top3.t10_gruende({"neu": 3, "serie": 3}, False, j + timedelta(minutes=30), j), ["letzte Stunde vor Anpfiff"])
    gleich(top3.t10_gruende({"neu": 3, "druck": 2}, True, None, j, "Match Odds", "gleich"), ["live Sieg bei Gleichstand"])
    gleich(top3.t10_gruende({"neu": 3, "druck": 2}, True, None, j, "Over/Under 2.5 Goals", "gleich"), [])
    gleich(top3.t10_gruende({"neu": 3, "stake": 3}, False, j + timedelta(hours=3), j), [])
    # Regel 11 (02.12.): auch bei Führung nicht — folgt dem Spielstand
    gleich(top3.t10_gruende({"neu": 3, "druck": 2}, True, None, j, "Match Odds", "vorn"), ["live Sieg bei Führung (folgt dem Spielstand)"])
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert 'lage==="vorn"' in html and "function folgtStand(" in html and 'quelle==="betfair" || !folgtStand(x)' in html


@pruefe("Prüfungs-Register: zählt abgerechnete Fälle ab Start, Datum macht reif")
def _():
    import pruefungen
    j = datetime(2026, 12, 1, tzinfo=timezone.utc)
    z = [["2026-11-25T10:00", "top3", 0.5, 1, 1.8]] * 100 + [["2026-11-20T10:00", "top3", 0.5, 1, 1.8], ["2026-11-25T10:00", "top3", None, None, 1.8]]
    s = {x["id"]: x for x in pruefungen.stand(z, j)}
    gleich(s["T10"]["n"], 100)
    gleich(s["T10"]["reif"], True)
    gleich(s["W7"]["reif"], False)
    gleich(s["S7"]["reif"], True, "Datum 29.11. vorbei")
    gleich(len({x["id"] for x in pruefungen.REGISTER}), len(pruefungen.REGISTER), "doppelte Prüfungs-Ids")


@pruefe("Uhr-Modell: Führender fällt mit der Zeit, unplausibles Buch → keine Erwartung")
def _():
    import markout as m
    q = {"A": 1.47, "B": 12.0, "The Draw": 4.2}
    e = m.uhr_erwartung("Match Odds", "A", 1.47, 35, 45, [1, 0], q, "A", "B")
    assert e is not None and e < 1.47, f"Führender 1:0 sollte kürzer werden, bekommen {e}"
    gleich(m.uhr_erwartung("Match Odds", "A", 1.47, 35, 45, [1, 0], {"A": 1.47, "B": 6.0, "The Draw": 2.0}, "A", "B"), None, "Buch mit 38 % Marge")
    e2 = m.uhr_erwartung("Over/Under 2.5 Goals", "Over 2.5 Goals", 1.8, 50, 60, [1, 0])
    assert e2 is not None and e2 > 1.8, "Über steigt ohne Tor mit der Zeit"


@pruefe("LD7: nachhaltiger Drop erkannt, ein Ausreißer nach oben bricht die Reihe")
def _():
    import build
    J = build.JETZT
    ko = J - timedelta(minutes=40)
    def pt(vor, qa, qh, qd, mi):
        return {"ts": (J - timedelta(minutes=vor)).isoformat(), "sc": [0, 0], "min": mi,
                "sel": {"Match Odds": {"H": [30000, qh], "A": [15000, qa], "The Draw": [8000, qd]}}}
    pr = {"matches": [{"matchId": "1", "kickoff": ko.isoformat(), "home": "H", "away": "A", "league": "X", "liveInfo": {"time": 38}}]}
    gut = [pt(30, 5.4, 1.6, 3.9, 10), pt(22, 5.2, 1.6, 3.9, 18), pt(17, 4.6, 1.7, 3.8, 23), pt(12, 4.2, 1.8, 3.7, 28), pt(7, 3.8, 1.9, 3.6, 33), pt(2, 3.4, 2.05, 3.5, 38)]
    gleich(len(build.bf_nachhaltig(pr, {"1": gut})), 1, "Drop 4,6 → 3,4")
    zack = list(gut)
    zack[3] = pt(12, 5.0, 1.8, 3.7, 28)
    gleich(len(build.bf_nachhaltig(pr, {"1": zack})), 0, "Ausreißer nach oben")


# ── 4. Liga-Bilanz (build.py, Regel LW3) ─────────────────────────────────────────────────────────────────────────
@pruefe("Liga-Bilanz LW3: Quote vor Anpfiff (qs), Märkte je Spiel gebündelt")
def _():
    import build
    rr = [{"q": 3.0, "qs": 2.0, "w": True, "_mid": "1"}, {"q": 3.0, "qs": 2.0, "w": False, "_mid": "2"}]
    st = build._liga_stat(rr)
    nah(st["roi"], -1.0, 0.01, "ROI mit qs (nicht q)")
    # dieselbe Wette dreifach in einem Spiel darf die Unsicherheit nicht verkleinern
    einzeln = build._liga_stat([{"qs": 2.0, "w": i % 2 == 0, "_mid": str(i)} for i in range(40)])
    dreifach = build._liga_stat([{"qs": 2.0, "w": i % 2 == 0, "_mid": str(i)} for i in range(40) for _ in range(3)])
    assert (dreifach["og"] - dreifach["ug"]) >= 0.95 * (einzeln["og"] - einzeln["ug"]), "Cluster: Band schrumpft durch Dopplung"


# ── 5. Seite (site/index.html) ───────────────────────────────────────────────────────────────────────────────────
@pruefe("Seite: Skript fehlerfrei, Regel-Nummern eindeutig")
def _():
    s = (WURZEL / "site" / "index.html").read_text(encoding="utf-8")
    js = "\n".join(re.findall(r"<script>(.*?)</script>", s, re.S))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]
    ids = re.findall(r'\{id:"([^"]+)", t:"', s)
    doppelt = sorted({i for i in ids if ids.count(i) > 1})
    assert not doppelt, f"doppelte Regel-Nummern: {doppelt}"


@pruefe("Python: alle Dateien übersetzbar")
def _():
    import py_compile
    for p in list(WURZEL.glob("*.py")) + list((WURZEL / "stake").glob("*.py")) + list((WURZEL / "social").glob("*.py")):
        py_compile.compile(str(p), doraise=True)


@pruefe("Pinnacle aus API-Football: Ligen wählen, Quoten lesen, in pinnacle_alle.json fortschreiben")
def _():
    import apif_pinn as A
    import os
    from datetime import datetime, timezone
    lg = {"response": [
        {"league": {"id": 344, "name": "Primera División", "type": "League"}, "country": {"name": "Bolivia"},
         "seasons": [{"year": 2026, "current": True, "coverage": {"odds": True}}]},
        {"league": {"id": 345, "name": "Copa", "type": "Cup"}, "country": {"name": "Bolivia"}, "seasons": [{"year": 2026, "current": True, "coverage": {"odds": True}}]},
        {"league": {"id": 346, "name": "Nacional B", "type": "League"}, "country": {"name": "Bolivia"}, "seasons": [{"year": 2026, "current": True, "coverage": {"odds": False}}]}]}
    gleich(A.ligen_waehlen(lg), [(344, 2026, "Bolivia: Primera División")])
    odds = [{"fixture": {"id": 9}, "bookmakers": [
        {"id": 8, "bets": [{"id": 1, "values": [{"value": "Home", "odd": "9"}, {"value": "Draw", "odd": "9"}, {"value": "Away", "odd": "9"}]}]},
        {"id": 4, "bets": [{"id": 1, "values": [{"value": "Home", "odd": "1.80"}, {"value": "Draw", "odd": "3.60"}, {"value": "Away", "odd": "4.50"}]},
                           {"id": 5, "values": [{"value": "Over 2.5", "odd": "1.95"}, {"value": "Under 2.5", "odd": "1.90"}]}]}]}]
    q = A.quoten_lesen(odds)
    gleich(q[9]["x"], [1.8, 3.6, 4.5])
    jetzt = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    fx = [{"fixture": {"id": 9, "date": "2026-11-30T00:00:00+00:00", "status": {"short": "NS"}},
           "teams": {"home": {"name": "Nacional Potosi"}, "away": {"name": "Bolivar"}}}]
    evs = A.events_bauen(q, fx, jetzt)
    assert len(evs) == 1 and abs(sum(evs[0]["pinn"]) - 1) < 1e-9 and evs[0]["ln"]["ou"][0] == 2.5
    assert not A.events_bauen(q, [{**fx[0], "fixture": {**fx[0]["fixture"], "date": "2026-12-20T00:00:00+00:00"}}], jetzt), "über 7 Tage"
    import pinnacle_scan
    alt = os.getcwd()
    try:
        os.chdir(tempfile.mkdtemp())
        Path("pinnacle_alle.json").write_text(json.dumps({"spiele": {"soccer_epl|A|B|2026-11-29T15:00": {
            "key": "soccer_epl", "liga": "EPL", "heim": "A", "gast": "B", "anpfiff": "2026-11-29T15:00:00+00:00", "fein": [], "grob": []}}}))
        pinnacle_scan.fortschreiben({"apif_bolivia_344": evs}, [{"key": "apif_bolivia_344", "title": "Bolivia: Primera División"}], jetzt)
        sp = json.loads(Path("pinnacle_alle.json").read_text())["spiele"]
        assert any(k.startswith("apif_bolivia_344|Nacional Potosi") for k in sp), "API-Football-Spiel fehlt"
        assert "soccer_epl|A|B|2026-11-29T15:00" in sp, "Odds-API-Spiel darf nicht verschwinden"
    finally:
        os.chdir(alt)


@pruefe("Polymarket: Basketball-Präfixe (bk…) gelten als fremde Sportart, nicht als Lücke")
def _():
    import poly_profis as P
    assert P.sportart("bknbl-per-syd-2026-11-27", {}) is None
    assert P.sportart("bkcba-bj-sh-2026-11-27", {"bkcba": "Fußball"}) == "Fußball", "gelernte Fußball-Präfixe gewinnen"


@pruefe("Potenzial-Scan findet eine tragende Ecke und verwirft eine Strähne (Lucas 30.11.)")
def _():
    import potenzial
    from datetime import datetime, timezone
    jetzt = datetime(2026, 12, 20, tzinfo=timezone.utc)
    z = []
    for i in range(60):                       # live ohne Top-5: trägt in beiden Hälften
        t = f"2026-12-{1 + i // 4:02d}T{10 + i % 4}:00"
        z.append([t, "pserie", 1.0 if i % 5 != 0 else -1.0, 1 if i % 5 else 0, 2.0, None, "CS2", 0, 1, "A – B", "A"])
    for i in range(60):                       # Strähne: erste Hälfte gewinnt alles, zweite verliert
        t = f"2026-12-{1 + i // 4:02d}T{14 + i % 4}:00"
        z.append([t, "zufluss", 1.0 if i < 30 else -1.0, 1 if i < 30 else 0, 2.0, None, "X", 0, 0, "C – D", "C"])
    e = potenzial.scan(z, jetzt)
    arten = {x["art"] for x in e["potenzial"]}
    assert "pserie" in arten and "zufluss" not in arten, e["potenzial"]


@pruefe("Topf: Export liefert Punkte-Teile und Signale je Kandidat, Überblick zeigt den Topf (Lucas 30.11.)")
def _():
    import public
    from datetime import datetime, timezone, timedelta
    j = datetime(2026, 11, 30, 17, 30, tzinfo=timezone.utc)
    s = {"fenster": {}, "topf": {}, "liste": []}
    public.sammeln(s, {"art": "serie", "spiel": "Besiktas – Galatasaray", "auswahl": "Besiktas", "markt": "Sieg", "liga": "Turkish Super League",
                       "sport": "Fußball", "quote": 2.18, "live": False, "anpfiff": (j + timedelta(minutes=50)).isoformat(), "eur": 57000, "n": 5}, j)
    k = public.export(s, j)["kandidaten"][0]
    assert "geld" not in k["teile"] and k["ereignisse"][0]["art"] == "serie" and k["stake"] in (1, 2, 3), k   # R54: keine Geld-Punkte mehr
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "function topfKandDetail(" in html and "${topfPanel()}\n    ${pubGegenPushes(alle, mo)}" in html


@pruefe("Topf: auch die Tagesliste (heute) hat Teile und Signale und ist antippbar (Lucas 30.11.: Klicken geht nicht)")
def _():
    import public
    from datetime import datetime, timezone
    j = datetime(2026, 11, 30, 18, 15, tzinfo=timezone.utc)
    s = {"fenster": {}, "topf": {}, "liste": [{"zeit": "2026-11-30T17:15", "spiel": "Besiktas – Galatasaray", "auswahl": "Besiktas",
         "quote": 2.18, "regel": "R46", "gesendet": False, "punkte": 11.2, "sperre": "R34", "p": {"geld": 4.5},
         "ev": public._ev_kurz([{"art": "serie", "zeit": "2026-11-30T17:10", "eur": 7000, "n": 3}])}]}
    e = public.export(s, j)
    h = e["heute"][0]
    assert h["teile"] == {"geld": 4.5} and h["ereignisse"][0]["art"] == "serie" and h["sperre"] == "R34" and "faktoren" in e, h
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert '<div class="tp-h" ${klick(' in html and "heuteDetail(h)" in html


@pruefe("Dauerzufluss-Balken: neues Geld seit der letzten Meldung bzw. mit Bezugszeit (Lucas 30.11., Besiktas)")
def _():
    import push
    from datetime import datetime, timezone
    jetzt = datetime(2026, 11, 30, 17, 15, tzinfo=timezone.utc)
    buch = [{"art": "serie", "id": "9", "markt": "Match Odds", "auswahl": "Besiktas", "eur": 50000, "ts": "2026-11-30T17:10:00+00:00",
             "vt": {"Besiktas": 79000, "Galatasaray": 35000, "The Draw": 15000}}]
    vh = push.serie_vorher("9", "Match Odds", "Besiktas", jetzt, buch)
    assert vh and vh["zeit"] == "18:10" and vh["eur"] == 50000
    fl = {"markt": "Match Odds", "auswahl": "Besiktas", "marktVerteilung": [["Besiktas", 86000, 2.18, 57000], ["Galatasaray", 36000, 3.4, 1000], ["The Draw", 15000, 3.9, 0]]}
    t = push._geld_block(fl, 0, vorher=vh)
    assert "(+€7,0k seit 18:10)" in t and "davon" not in t, t
    t2 = push._geld_block(fl, 0, seit="17:53")
    assert "(+€57k seit 17:53)" in t2, t2
    assert push.serie_vorher("9", "Match Odds", "Besiktas", datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc), buch) is None


@pruefe("GD1: Live-Push schreibt Druck beider Teams mit, Prüfung zählt nur Sieg mit Druck ≥ 70 (Lucas 30.11.)")
def _():
    import push
    import pruefungen
    d = {"druck": {"spiele": [{"id": "77", "teams": {"heim": {"index": 82}, "gast": {"index": 15}}}]}}
    b = {"art": "serie", "id": "77", "live": True, "markt": "Match Odds", "auswahl": "Legia", "heim": "Legia", "gast": "Lech"}
    push.druck_merken(d, b)
    assert (b["druckAus"], b["druckGeg"], b["druckH"], b["druckG"]) == (82, 15, 82, 15)
    u = {"art": "live", "id": "77", "live": True, "markt": "Over/Under 2.5 Goals", "auswahl": "Over 2.5 Goals", "heim": "Legia", "gast": "Lech"}
    push.druck_merken(d, u)
    assert u["druckAus"] == 82 and "druckGeg" not in u
    v = {"art": "serie", "id": "77", "live": False, "markt": "Match Odds", "auswahl": "Legia", "heim": "Legia", "gast": "Lech"}
    push.druck_merken(d, v)
    assert "druckAus" not in v, "vor Anpfiff nicht"
    basis = ["2026-12-01T12:00", "serie", 1.0, 1, 2.0, None, "X", 0, 1, "A – B", "A"] + [None] * 10
    zs = [basis + [82, 15], basis + [20, 60], basis + [90, None]]
    gd = next(x for x in pruefungen.stand(zs) if x["id"] == "GD1")
    assert gd["n"] == 1, gd
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "function gdHinweis(" in html and "gd: live ? gdHinweis(" in html and 'id:"GD1"' in html


@pruefe("LV1/SP1: Public-Zeilen tragen den Weg (Index 20), Prüfungen filtern danach (Lucas 30.11.)")
def _():
    import build
    import pruefungen
    z = ["2026-12-01T10:00", "public", 1.0, 1, 2.0, None, "X", 0, 1, "A – B", "A", None]
    build._weg_anhaengen(z, "live")
    assert len(z) == 21 and z[20] == "live"
    zs = [z, ["2026-12-01T10:00", "public", 1.0, 1, 2.0, None, "X", 0, 0, "C – D", "C"] + [None] * 9 + ["Termin"],
          ["2026-12-01T10:00", "publicNL", -1.0, 0, 2.0, None, "X", 0, 0, "E – F", "E"] + [None] * 9 + ["R34"]]
    st = {x["id"]: x for x in pruefungen.stand(zs)}
    assert st["LV1"]["n"] == 1 and st["LV1"]["vergleichN"] == 2 and st["SP1"]["n"] == 1


@pruefe("T3P: Top 3 · Polymarket live markiert und als Prüfung registriert (Lucas 30.11.)")
def _():
    import pruefungen
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert 'x.key.startsWith("pm|") && x.live' in html and 'id:"T3P"' in html
    p = next(x for x in pruefungen.REGISTER if x["id"] == "T3P")
    assert p["filter"] == {"live": True} and p["ziel"] == 100


@pruefe("R54 (vorher R46): Polymarket-Wal wieder im Topf, wenn R3 (≥ 2× üblich) und R36 (≥ $10k) passen (Lucas 21.12.)")
def _():
    import public
    w = {"art": "wal", "liga": "CS2", "quote": 1.9, "usd": 50000, "faktor": 5, "auswahl": "A", "spiel": "A – B"}
    assert public.passt(w) is True
    assert public.passt({**w, "usd": 5000}) is False and public.passt({**w, "faktor": 1.5}) is False


@pruefe("R54 (vorher R45): Betfair vor Anpfiff auf Über wieder im Topf, Unter weiter nie (R48) (Lucas 21.12.)")
def _():
    import public
    m = {"art": "zufluss", "liga": "Turkish Super Lig", "quote": 1.9, "auswahl": "Over 2.5 Goals", "spiel": "A – B"}
    assert public.passt({**m, "live": False}) is True
    assert public.passt({**m, "art": "serie", "live": False}) is True
    assert public.passt({**m, "auswahl": "Under 2.5 Goals", "live": False}) is False
    assert public.passt({**m, "auswahl": "Galatasaray", "live": False}) is True


@pruefe("Klopft an: auf Stand R54, nach Public-Erlaubnis getrennt, muss auch zuletzt tragen, Regel-Arten erst ab Regel (30.11.)")
def _():
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    for teil in ('if(art==="pserie" && z[7]) return false;', '// R54 (21.12., Inventur)',
                 'if(m==="Unter") return false;', "const haelt = x => x.k2.n >= 10", 'stakeTeam:"2026-11-16T14:00"', "drin: x.ok}"):
        assert teil in html, teil


@pruefe("Statistik: Zeitraum-Filter wird nicht vom Ladezeitpunkt überschrieben, Überblick zuerst (Lucas 30.11.)")
def _():
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "ST.zeit = Date.now()" not in html and "ST.geladenUm = Date.now()" in html, "ST.zeit ist der Zeitraum-Filter"
    assert "function statUeberblick(alle)" in html and 'if(ST.ansicht!=="detail") return statUeberblick(alle);' in html
    assert "new Set(katsDa.filter(k=>ST_PUSH.includes(k)))" in html, "Detail vorgewählt nur gepushte Arten"


@pruefe("R54 (vorher R49): Stake wieder im Topf — vor Anpfiff ab 2× Norm, live nur mit Burst (R37/R44) (Lucas 21.12.)")
def _():
    import public
    m = {"art": "stake", "liga": "Turkish Super Lig", "quote": 1.9, "faktor": 3.0, "auswahl": "Galatasaray", "spiel": "Galatasaray – Trabzonspor"}
    assert public.passt({**m, "live": True}) is False
    assert public.passt({**m, "live": True, "burst": True}) is True
    assert public.passt({**m, "live": False}) is True
    assert public.passt({**m, "live": False, "faktor": 1.5}) is False
    assert public.REGEL >= "R54"


@pruefe("R54: Inventur — R35, R15-Einschränkung, R23/R26, R14 weg; Punkte ohne Geld/Liga/Kette/Signale; Termin ab 2 (Lucas 21.12.)")
def _():
    import public
    from datetime import datetime, timezone, timedelta
    p = {"art": "pserie", "liga": "Argentinian Primera Division", "quote": 1.9, "auswahl": "gegen Boca", "spiel": "Boca – River", "live": False}
    assert public.passt(p) is True, "Polymarket vor Anpfiff und „gegen X“ erlaubt"
    assert public.passt({**p, "top5": True}) is False, "R43 bleibt"
    assert public.passt({"art": "serie", "liga": "Friendlies International", "quote": 1.9, "auswahl": "A", "spiel": "A – B"}) is True
    assert public.passt({"art": "fix", "liga": "Qatari Stars Cup", "quote": 1.9, "auswahl": "A", "spiel": "A – B"}) is True
    assert public.passt({"art": "serie", "liga": "English Premier League", "quote": 1.9, "auswahl": "A", "spiel": "A – B"}) is False, "R11 bleibt"
    c = {"vt": 0.65, "ereignisse": [{"art": "serie"}]}
    assert public.vt_sperre(c) is None, "R35 weg: 65 % ohne zweite Bestätigung ok"
    assert public.vt_sperre({**c, "vt": 0.55}).startswith("R34"), "R34 bleibt"
    j = datetime(2026, 12, 21, 17, 0, tzinfo=timezone.utc)
    k = {"m": {"art": "serie", "live": False, "anpfiff": (j + timedelta(hours=2)).isoformat()}, "letzt": j.isoformat(),
         "ereignisse": [{"art": "serie", "eur": 400000, "n": 8}, {"art": "serie", "eur": 500000, "n": 9}, {"art": "serie", "eur": 600000, "n": 10}]}
    gleich(public._punkte_roh(k, j), -1.0)                                                    # seit R55: −3 vor Anpfiff ohne Bestätigung
    kl = {**k, "m": {**k["m"], "live": True, "minute": 30}}
    gleich(public._punkte_roh(kl, j), 2.0)                                                    # live: R55 greift nicht
    assert k["stillPunkte"]["geld"] > 0 and "geld" not in k["teile"]
    assert public.MIN_PUNKTE == 2.0 and public.EXPRESS == 9.0


@pruefe("R55: Betfair-Zufluss vor Anpfiff ohne Bestätigung −3, mit Pinnacle oder zweiter Quelle wieder Termin (Lucas 28.12.)")
def _():
    import public
    from datetime import datetime, timezone, timedelta
    j = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    m = {"art": "zufluss", "live": False, "anpfiff": (j + timedelta(hours=2)).isoformat()}
    k = {"m": m, "letzt": j.isoformat(), "ereignisse": [{"art": "zufluss", "eur": 20000}]}
    gleich(public._punkte_roh(k, j), -1.0)
    assert k["teile"]["r55"] == -3.0
    assert public._punkte_roh(k, j) < public.MIN_PUNKTE, "allein geht er nicht mehr raus"
    gleich(public._punkte_roh({**k, "pinn": True}, j), 2.0)                                   # Pinnacle auf derselben Seite
    gleich(public._punkte_roh({**k, "ereignisse": k["ereignisse"] + [{"art": "pserie", "eur": 5000}]}, j), 6.0)   # zweite Quelle, R55 aus
    gleich(public._punkte_roh({**k, "m": {**m, "art": "pserie"}, "ereignisse": [{"art": "pserie", "eur": 5000}]}, j), 2.0)  # Polymarket nicht betroffen
    gleich(public._punkte_roh({**k, "m": {**m, "art": "fix"}, "ereignisse": [{"art": "fix", "eur": 5000}]}, j), 2.0)       # Fix nicht betroffen


@pruefe("PS2/A5: Prüfungen zählen nur ihre Ecke (Quotenband vor Anpfiff, KI-Über) (Lucas 07.12.)")
def _():
    import pruefungen
    z = [["2026-12-08T10:00", "pserie", 1.5, 1, 2.5, None, "X", 0, 0, "A – B", "A"],
         ["2026-12-08T10:00", "pserie", 1.5, 1, 2.5, None, "X", 0, 1, "A – B", "A"],
         ["2026-12-08T10:00", "pserie", 0.8, 1, 1.8, None, "X", 0, 0, "A – B", "A"],
         ["2026-12-08T10:00", "kiUeber", 0.9, 1, 1.9, None, "X", 0, 1, "A – B", "Over 2.5 Goals"]]
    st = {x["id"]: x for x in pruefungen.stand(z)}
    gleich(st["PS2"]["n"], 1)
    gleich(st["A5"]["n"], 1)
    assert "ST1" not in st


@pruefe("A5: KI-Modell auf Über ohne Top-5 → Test-Push, gebucht als kiUeber (Lucas 07.12.)")
def _():
    import push
    import ki_picks
    b = {"art": "kiModell", "top5": False, "markt": "Over/Under 2.5 Goals", "auswahl": "Over 2.5 Goals"}
    assert ki_picks.ueber_a5(b)
    assert not ki_picks.ueber_a5({**b, "top5": True})
    assert not ki_picks.ueber_a5({**b, "auswahl": "Under 2.5 Goals"})
    assert not ki_picks.ueber_a5({**b, "markt": "Match Odds", "auswahl": "A"})
    d = {"kiPicks": {"ueber": [{"id": "9", "heim": "A", "gast": "B", "liga": "L", "markt": "Over/Under 2.5 Goals",
                                "auswahl": "Over 2.5 Goals", "tipp": "Über 2,5 Tore", "quote": 2.4, "fair": 1.9, "mindest": 2.0,
                                "wert": 0.26, "minute": 34, "stand": [0, 1], "xg": 1.1}]}}
    aus = list(push.ki_ueber(d))
    gleich(len(aus), 1)
    k, text, _, beleg = aus[0]
    gleich(k, "ku|9")
    gleich(beleg["art"], "kiUeber")
    assert "Über 2,5" in text and "A5" in text and "nicht public" in text
    assert push.ki_ueber in push.ARTEN
    assert "Linie darunter" not in text, "ohne darunter-Daten keine Zeile"


@pruefe("LN1: Liga-Norm zählt nur Geld ab Quote 1,30, „meist …“ ebenso, geschätzte Norm nicht in der Liste (Lucas 08.12.)")
def _():
    import build
    from datetime import timedelta
    run = lambda n, o, v: {"name": n, "odd": o, "vol": v}
    m = {"matchId": "1", "league": "L", "kickoff": (build.JETZT + timedelta(hours=1)).isoformat(), "totalVol": 9500,
         "home": "A", "away": "B", "liveInfo": {},
         "markets": {"Over/Under 5.5 Goals": {"runners": [run("Under 5.5 Goals", 1.05, 5000)]},
                     "Over/Under 4.5 Goals": {"runners": [run("Under 4.5 Goals", 1.17, 3000)]},
                     "Match Odds": {"runners": [run("A", 2.0, 1000), run("B", 3.5, 500)]}}}
    r = build.betfair_radar({"matches": [m]}, {}, {"byLeagueStage": {"L|p1": {"med": 1000, "n": 10}}})
    s = r["spiele"][0]
    gleich((s["totEur"], s["xnorm"]), (8000, 1.5))                  # 1,05 und 1,17 zählen nicht, €1.500 / €1.000
    gleich((s["geldAuf"]["auswahl"], s["geldAuf"]["quote"]), ("A", 2.0))
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "s.xnorm>=1.5&&!s.normGeschaetzt&&!s.entschieden" in html and 'id:"LN1"' in html
    assert "Geld zu Quoten unter 1,30 zählt nicht mit" in html and "unter 1,15 zählt nicht mit" not in html


@pruefe("R50: Odds API gekündigt — kein Odds-API-Schritt, keine Cards, Pinnacle aus API-Football für alle Ligen (Lucas 08.12.)")
def _():
    import apif_pinn as A
    import public
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "ODDS_API_KEY" not in wf and "pinnacle_konsens.py" not in wf and "cards.py" not in wf, "Odds API/Cards noch im Bau"
    assert "apif_pinn.py" in wf and "betfair_prices.json" in wf.split("apif_pinn.py")[0].rsplit("- name:", 1)[1]
    assert public.REGEL >= "R50"
    saison = lambda: [{"current": True, "year": 2026, "coverage": {"odds": True}}]
    antwort = {"response": [{"league": {"id": 39, "type": "League", "name": "Premier League"}, "country": {"name": "England"}, "seasons": saison()},
                            {"league": {"id": 48, "type": "Cup", "name": "League Cup"}, "country": {"name": "England"}, "seasons": saison()},
                            {"league": {"id": 1, "type": "League", "name": "X"}, "country": {"name": "England"}, "seasons": saison()}]}
    gleich([t[0] for t in A.ligen_waehlen(antwort, wunsch=[39, 48])], [39, 48])     # Pokal gewünscht → dabei, Id 1 nicht
    gleich(A.ligen_waehlen(antwort, wunsch=[999]), [])                               # nicht gefunden → keine (kein Rückfall)
    assert len(sum(A.FESTE_LIGEN.values(), [])) == 43
    # je Lauf die am längsten nicht abgerufenen Ligen, nie abgerufene zuerst
    ligen = {"England": {"ligen": [(39, 2026, "PL"), (40, 2026, "Ch")]}, "Spain": {"ligen": [(140, 2026, "LL")]}}
    st = {"ligaTs": {"39": "2026-12-08T10:00:00+00:00", "140": "2026-12-08T09:00:00+00:00"}}
    gleich([a[1] for a in A.faellig(st, ligen, None, 2)], [40, 140])
    # Minutenlimit: jeder Abruf wartet einmal und versucht es noch einmal, dann weiter — kein Absturz, Stand geschrieben
    import os, tempfile
    alt_get, alt_stand, alt_key = A.get, A.STAND, os.environ.get("APISPORTS_KEY")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.environ["APISPORTS_KEY"] = "x"
            A.STAND = Path(tmp) / "st.json"
            aufrufe = []
            A.get = lambda pfad: aufrufe.append(pfad) or {"errors": {"rateLimit": "Too many requests"}, "response": []}
            A.lauf(schlafen=lambda s: None)
            st = json.loads(A.STAND.read_text())
            gleich(st["abrufe"], len(aufrufe)); gleich(len(aufrufe), 2 * A.LAENDER_JE_LAUF)
        finally:
            A.get, A.STAND = alt_get, alt_stand
            if alt_key is None:
                os.environ.pop("APISPORTS_KEY", None)
            else:
                os.environ["APISPORTS_KEY"] = alt_key
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert '["cards","Cards"' not in html and 'id:"R50"' in html
    # Pinnacle-Seite ohne tote Teile; Pinnacle-Abruf NACH Live-Statistik und Pushes (Minutenlimit, Live-Statistik zuerst)
    assert "<h3>Wohin Pinnacle zieht</h3>" not in html and "${pinZug(D)}" not in html and '["🔴 Live-Drops"' not in html \
        and "pinKarten(lf(D.sharp))" not in html and '["Größte Bewegung"' not in html
    assert wf.index("live_stats.py") < wf.index("apif_pinn.py") and wf.index("name: Pushes") < wf.index("apif_pinn.py")


@pruefe("LU1: Quote steigt gegen die Uhr — erkannt auch beim führenden Team, dünner Markt ab €3k, still gebucht (Lucas 09.12. Garhwal)")
def _():
    import build
    import push
    from datetime import timedelta
    J = build.JETZT
    sel = lambda h, x, a: {"Match Odds": {"Garhwal FC": [1500, h], "The Draw": [80, x], "Hindustan FC": [3000, a]}}
    pt = lambda vor, minute, h, x, a: {"ts": (J - timedelta(minutes=vor)).isoformat(), "sc": [0, 1], "min": minute, "sel": sel(h, x, a)}
    # 0:1 seit der 13., Hindustan 1,40 (19.) → 1,50 (29.) → 1,56 (34.), kein Tor
    hist = {"1": [pt(25, 14, 5.0, 4.4, 1.45), pt(21, 17, 5.2, 4.5, 1.42), pt(16, 19, 5.3, 4.5, 1.40), pt(6, 29, 4.4, 4.2, 1.50),
                  pt(1, 34, 4.2, 4.0, 1.56)]}
    prices = {"matches": [{"matchId": "1", "kickoff": (J - timedelta(minutes=35)).isoformat(), "home": "Garhwal FC", "away": "Hindustan FC",
                           "league": "Indian Delhi Premier League", "liveInfo": {"time": 34}}]}
    hoch = []
    build.bf_uhr(prices, hist, hoch=hoch)
    gleich(len(hoch), 1)
    h = hoch[0]
    gleich((h["auswahl"], h["quote"], h["q0"], h["regel"], h["marktEur"]), ("Hindustan FC", 1.56, 1.40, "LU1", 4580))
    assert 14 <= h["ueber"] <= 16 and 1.34 <= h["erwartet"] <= 1.38, h          # Uhr ~1,36, echte Quote 1,56 → +15 %
    # ohne Abweichung (Quote fällt wie die Uhr) → nichts
    hist2 = {"1": [pt(25, 14, 5.0, 4.4, 1.45), pt(21, 17, 5.2, 4.5, 1.42), pt(16, 19, 5.3, 4.5, 1.40), pt(6, 29, 6.0, 4.6, 1.33),
                   pt(1, 34, 6.5, 4.7, 1.30)]}
    hoch2 = []
    build.bf_uhr(prices, hist2, hoch=hoch2)
    gleich(hoch2, [])
    b = list(push.lu1_still({"bfUhrHoch": hoch}))
    gleich((b[0][0], b[0][1], b[0][3]["art"], b[0][3]["regel"]), ("lh|1|Match Odds|Hindustan FC|0:1", None, "bfUhrHoch", "LU1"))
    assert push.lu1_still in push.ARTEN


@pruefe("Stake-Push live: Stand BEI der Wette aus dem Betfair-Torverlauf, Warnung wenn seitdem ein Tor fiel (Lucas 09.12. Garhwal)")
def _():
    import push
    from datetime import timedelta
    alt = push.JETZT
    try:
        push.JETZT = alt.replace(hour=7, minute=14, second=0, microsecond=0)
        t0 = push.JETZT - timedelta(minutes=11)
        iso = lambda t: t.isoformat()
        d = {"stake": {"heute": [{"art": "Kleine Liga", "spiel": "Garhwal Diamond FC - Hindustan FC", "liga": "Delhi Senior Division",
                                  "auswahl": "Over 2.5", "markt": "Asian Total", "usd": 3921.57, "wetten": 1, "quote": 1.6, "phase": "live",
                                  "minute": 30, "faktor": 2.84, "anpfiff": iso(t0 - timedelta(minutes=33)), "kat": "Fußball", "zeit": iso(t0)}]},
             "radar": {"spiele": [{"id": "1", "heim": "Garhwal FC", "gast": "Hindustan FC", "live": {"min": 42, "stand": [1, 1]},
                                   "saeulen": {"tore": [{"i": 32, "stand": [0, 1], "vor": [0, 0], "t": iso(t0 - timedelta(minutes=20)),
                                                         "tVor": iso(t0 - timedelta(minutes=25))},
                                                        {"i": 35, "stand": [1, 1], "vor": [0, 1], "t": iso(t0 + timedelta(minutes=10)),
                                                         "tVor": iso(t0 + timedelta(minutes=5))}]}}]}}
        texte = [x[1] for x in push.stake(d) if x[1]]
        assert texte, "kein Stake-Push"
        t = texte[0]
        assert "Stand bei der Wette 0:1" in t and "⏱ jetzt 42' · Stand 1:1" in t and "seit der Wette ist ein Tor gefallen" in t, t
        # Tor zwischen zwei Betfair-Ständen um die Wette herum → als unsicher markiert, keine Warnung
        d["radar"]["spiele"][0]["saeulen"]["tore"][1]["tVor"] = iso(t0 - timedelta(minutes=1))
        t = [x[1] for x in push.stake(d) if x[1]][0]
        assert "Stand bei der Wette 0:1 (Tor um diese Zeit)" in t and "seit der Wette" not in t, t
    finally:
        push.JETZT = alt


@pruefe("Polymarket-Dauerzufluss: Zeile „davon $X von 1 Wallet“ (Lucas 13.12. Lorient – Lille)")
def _():
    import push
    x = {"id": "fl1-lor-lil", "auswahl": "FC Lorient", "usd": 245287, "dauerMin": 40}
    d = {"polyFluss": {"maerkte": [{"key": "fl1-lor-lil", "gross": [
        {"auf": "FC Lorient", "usd": 97765, "vor": 12, "wallet": "0xb9ddf9b1b2298558759c23baa1d7f98562ac5dab"},
        {"auf": "FC Lorient", "usd": 53048, "vor": 18, "wallet": "0xb9ddf9b1b2298558759c23baa1d7f98562ac5dab"},
        {"auf": "FC Lorient", "usd": 34244, "vor": 5, "wallet": "0xb9ddf9b1b2298558759c23baa1d7f98562ac5dab"},
        {"auf": "FC Lorient", "usd": 22707, "vor": 11, "wallet": "0xb9ddf9b1b2298558759c23baa1d7f98562ac5dab"},
        {"auf": "FC Lorient", "usd": 9984, "vor": 12, "wallet": "0xf880add3ab145ec40627abe09217bc7b51bd89c0"}]}]}}
    z = push._poly_ein_wallet(d, x)
    assert "$208k von 1 Wallet" in z.replace("207,8k", "208k").replace("$207.8k", "$208k") or "1 Wallet" in z, z
    assert "4 Käufe" in z and "fast alles ein Käufer" in z, z
    gleich(push._poly_ein_wallet(d, {**x, "usd": 600000}), "")     # unter 40 % → keine Zeile


@pruefe("Public-CLV: Betfair-Schlussquote wird bis Anpfiff mitgeschrieben (Lucas 13.12.)")
def _():
    import public
    from datetime import datetime, timezone, timedelta
    j = datetime(2026, 12, 12, 13, 50, tzinfo=timezone.utc)
    st = {"liste": [{"zeit": "2026-12-12T13:17", "spiel": "Hertha Berlin – SV Darmstadt", "auswahl": "Hertha Berlin", "gesendet": True,
                     "live": False, "quote": 1.64},
                    {"zeit": "2026-12-12T13:20", "spiel": "Hertha Berlin – SV Darmstadt", "auswahl": "Hertha Berlin", "gesendet": False}]}
    g = {"heim": "Hertha Berlin", "gast": "SV Darmstadt", "anpfiff": "2026-12-12T14:00:00Z",
         "maerkteDetail": [{"name": "Match Odds", "auswahl": [{"name": "Hertha Berlin", "quote": 1.58}]}]}
    gleich(public.schluss_mitschreiben(st, [g], j), 1)
    gleich((st["liste"][0]["schlussB"], st["liste"][0]["anpfiff"]), (1.58, "2026-12-12T14:00:00Z"))
    assert "schlussB" not in st["liste"][1]
    gleich(public.schluss_mitschreiben(st, [g], j + timedelta(minutes=15)), 0)
    gleich(st["liste"][0]["schlussB"], 1.58)


@pruefe("Quoten von vor dem Tor: gerissene Torlinie mit Über > 1,15 → Spiel für Live-Signale gesperrt (Lucas 18.12. Lecce – Inter)")
def _():
    import build
    from datetime import timedelta
    ko = (build.JETZT - timedelta(minutes=16)).isoformat()
    def spiel(ueber05):
        return {"matchId": 1, "kickoff": ko, "liveInfo": {"time": 14, "goal_v1": 0, "goal_v2": 1},
                "markets": {"First Half Goals 0.5": {"runners": [{"name": "Over 0.5 Goals", "odd": ueber05}]},
                            "Over/Under 1.5 Goals": {"runners": [{"name": "Over 1.5 Goals", "odd": 1.9}]}}}
    p = {"matches": [spiel(1.46), spiel(1.01)]}
    gleich(build.quoten_tor_pruefen(p), 1)
    assert p["matches"][0].get("quotenAlt") and not p["matches"][1].get("quotenAlt")
    gleich(build.bf_ht_pushes({"matches": [p["matches"][0]]}), [])


@pruefe("Namen: türkisches ı und Co. fallen nicht weg (Lucas 18.12. Kasımpaşa – Fenerbahçe nicht gefunden)")
def _():
    import namen, build, push
    gleich(namen.ascii_flach("Kasımpaşa SK").lower(), "kasimpasa sk")
    gleich(namen.ascii_flach("Bodø/Glimt Æ ß Łódź"), "Bodo/Glimt AE ss Lodz")
    assert build._gleich("Kasımpaşa SK", "Kasimpasa") and build._gleich("Fenerbahçe SK", "Fenerbahce")
    assert push._team_gleich("Kasımpaşa SK", "Kasimpasa")


@pruefe("Favorit live: Siegquoten vor Anpfiff für Live-Public-Tipps aus der Spielreihe (Lucas 13.12. Viking)")
def _():
    import public
    from datetime import datetime, timezone
    j = datetime(2026, 12, 13, 17, 5, tzinfo=timezone.utc)
    ko = int(datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc).timestamp() // 60)
    st = {"liste": [{"zeit": "2026-12-13T17:04", "spiel": "Viking – Ham-Kam", "auswahl": "Viking", "gesendet": True, "live": True},
                    {"zeit": "2026-12-13T17:04", "spiel": "Viking – Ham-Kam", "auswahl": "Over 1.5 Goals", "gesendet": True, "live": True},
                    {"zeit": "2026-12-13T15:00", "spiel": "Viking – Ham-Kam", "auswahl": "Viking", "gesendet": True, "live": False}]}
    g = {"heim": "Viking", "gast": "Ham-Kam", "anpfiff": "2026-12-13T16:00:00Z",
         "reihe": [["15:40", 26404, 1.17, 11.0, 16.5, ko - 20], ["16:00", 47050, 1.21, 10.0, 14.5, ko],
                   ["16:55", 143862, 1.44, 5.1, 9.8, ko + 55]]}
    gleich(public.start_mitschreiben(st, [g], j), 2)
    gleich((st["liste"][0]["startB"], st["liste"][0]["startFav"]), (1.17, 1.17))
    assert st["liste"][1]["startFav"] == 1.17 and "startB" not in st["liste"][1]
    assert "startFav" not in st["liste"][2], "vor Anpfiff gesendet: nichts"
    gleich(public.start_mitschreiben(st, [g], j), 0)       # nur einmal
    import pruefungen
    z = ["2026-12-13T17:04", "public", 0.44, 1, 1.44] + [None] * 18 + [1.17, 1.17]
    z[8] = 1
    fv = lambda zs: next(x for x in pruefungen.stand(zs) if x["id"] == "FV1")["n"]  # noqa: E731
    gleich((fv([z]), fv([z[:4] + [1.9] + z[5:]]), fv([z[:4] + [1.6] + z[5:24] + [1.5]])), (0, 1, 0))


@pruefe("Polymarket-Suche: København = Copenhagen, München = Munich, Akzente egal (Lucas 10.12. Kopenhagen nicht gekauft)")
def _():
    import push
    assert push._paar_gleich("FC Copenhagen", "Lugano", "FC København", "FC Lugano")
    assert push._paar_gleich("Bayern Munich", "Inter", "FC Bayern München", "Inter Milan")
    assert push._paar_gleich("Malmo FF", "Sevilla", "Malmö FF", "Sevilla FC")
    assert not push._paar_gleich("FC Copenhagen", "Lugano", "Brondby", "FC Lugano")


@pruefe("A7: KI-Modell — 10 Min nach einem Tor kein Pick, Über 2,5 nach Tor über Startquote veraltet (Lucas 10.12.)")
def _():
    import ki_picks
    st = {"o25": 1.71, "u25": 2.2, "hw": 4.3, "dr": 4.0, "aw": 1.9}
    assert ki_picks.veraltet(("ou", 2.5, "over"), 2.42, st, 15, [0, 1])          # Preis von vor dem Tor
    assert not ki_picks.veraltet(("ou", 2.5, "over"), 1.45, st, 15, [0, 1])      # nach dem Tor gefallen: ok
    assert not ki_picks.veraltet(("ou", 2.5, "over"), 2.42, st, 15, [0, 0])      # ohne Tor: Uhr lässt sie steigen
    assert ki_picks.TOR_RUHE_MIN == 10


@pruefe("Live-Karte: BF-Chip nur mit echtem Betfair-Geld, nie die Summe aller Quellen (Lucas 22.12. Tennis)")
def _():
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert 'eur(x.sp.eur||t.gesamt||0)' not in html and 'bfEur>0 ? ["BF"' in html


@pruefe("LM1: Spielminute beim Live-Push im Stat-Feld 25, Prüfung zählt nur Minute 45–59 (Lucas 21.12.)")
def _():
    import pruefungen
    z = ["2026-12-21T18:00", "live", 0.8, 1, 1.8] + [None] * 20 + [52]
    z[8] = 1
    lm = lambda zs: next(x for x in pruefungen.stand(zs) if x["id"] == "LM1")["n"]  # noqa: E731
    gleich((lm([z]), lm([z[:25] + [60]]), lm([z[:25] + [44]]), lm([z[:25]])), (1, 0, 0, 0))


@pruefe("R53: vor Anpfiff gesperrt, wenn die Quote seit €1k Geld schon ≥ 3 % tiefer stand — ohne Zeitfenster (Lucas 21.12. Al-Ittihad)")
def _():
    import public
    from datetime import timedelta
    ko = public._ts("2026-12-21T17:00:00Z")
    km = int(ko.timestamp() // 60)
    g = {"heim": "Al-Ittihad", "gast": "Al-Shabab (KSA)", "anpfiff": "2026-12-21T17:00:00Z",
         "maerkteDetail": [{"name": "Match Odds", "auswahl": [{"name": "Al-Ittihad", "quote": 2.32, "q60": 2.34}]}],
         "reihe": [["09:54", 519, 2.05, None, 3.45, km - 426], ["11:10", 1413, 2.12, 4.2, 3.45, km - 350],
                   ["15:48", 9273, 2.32, 4.1, 3.15, km - 72], ["16:13", 30333, 2.32, 4.1, 3.1, km - 47]]}
    m = {"spiel": "Al-Ittihad – Al-Shabab (KSA)", "auswahlRoh": "Al-Ittihad", "live": False}
    grund, _p = public.quote_lage(m, [g], [])
    assert grund and grund.startswith("R53") and "2.12" in grund, grund          # 2,05 zählt nicht: erst €519 im Spiel
    g["reihe"][1][2] = 2.27                                                       # Tief 2,27 → 2,32 nur +2,2 %
    grund, _p = public.quote_lage(m, [g], [])
    assert not (grund or "").startswith("R53"), grund
    g["saeulen"] = {"w": [600, 600, 5000], "teile": [{"markt": "Match Odds", "auswahl": "Al-Ittihad", "q": [2.0, 2.15, 2.3]}]}
    grund, _p = public.quote_lage(m, [g], [])
    assert grund and "2.15" in grund, grund                                       # 10-Min-Reihe, erst ab €1k: 2,15


@pruefe("R52: vor Anpfiff gesperrt, wenn die Quote gegen die Ø Geld-Quote ODER die Quote vor 60 Min um ≥ 3 % stieg (Lucas 10.12. Palace)")
def _():
    import public
    g = {"heim": "Jagiellonia Bialystock", "gast": "Crystal Palace", "maerkteDetail": [{"name": "Match Odds", "auswahl": [
        {"name": "Crystal Palace", "quote": 1.92, "q60": 1.74, "qGeld": [1.881, 281121]}]}]}
    m = {"spiel": "Jagiellonia Bialystock – Crystal Palace", "auswahl": "Crystal Palace", "live": False}
    grund, _b = public.quote_lage(m, [g], [])
    assert grund and grund.startswith("R52"), grund
    g["maerkteDetail"][0]["auswahl"][0].update(q60=1.90)          # vor 60 Min schon 1,90 → nur 1 %, Ø Geld 1,88 → 2 %: frei
    gleich(public.quote_lage(m, [g], [])[0], None)
    g["maerkteDetail"][0]["auswahl"][0].update(q60=2.05, qGeld=[2.02, 50000])   # fällt → Bonus wie bisher
    gleich(public.quote_lage(m, [g], []), (None, 2))
    assert public.REGEL >= "R52"


@pruefe("UL1: live ≥ 80 % neues Geld auf Unter X,5 → still Über (X−1),5 und Über X,5 (Lucas 10.12. Shashemene)")
def _():
    import push, bilanz, build
    def m(x, u, o, uq, oq):
        return {"name": f"Over/Under {x}.5 Goals", "eur": 10000, "auswahl": [
            {"name": f"Under {x}.5 Goals", "quote": uq, "eur": 8000, "neu": u}, {"name": f"Over {x}.5 Goals", "quote": oq, "eur": 2000, "neu": o}]}
    sp = {"id": "1", "heim": "Shashemene Kenema", "gast": "NIB FC", "liga": "Ethiopian Higher League", "live": {"min": 61, "stand": [1, 0]},
          "maerkteDetail": [m(2, 10748, 163, 1.27, 4.5), m(1, 132, 1537, 2.68, 1.59)], "maerkteAbs": [m(3, 5983, 17, 1.05, 21.0)]}
    aus = {k: b for k, _, _, b in push.ul1_still({"radar": {"spiele": [sp]}})}
    gleich(sorted(aus), ["ul|1|2|d", "ul|1|2|g"])   # 3,5: Über bei 21,00 = fast entschieden → nichts
    gleich((aus["ul|1|2|d"]["art"], aus["ul|1|2|d"]["auswahl"], aus["ul|1|2|d"]["quote"]), ("ulDarunter", "Over 1.5 Goals", 1.59))
    gleich((aus["ul|1|2|g"]["art"], aus["ul|1|2|g"]["auswahl"], aus["ul|1|2|g"]["quote"]), ("ulGleich", "Over 2.5 Goals", 4.5))
    # unter €3k neu, unter 80 % oder nach der 80. → nichts
    for sp2 in ({**sp, "maerkteDetail": [m(2, 2000, 100, 1.27, 4.5)], "maerkteAbs": []},
                {**sp, "maerkteDetail": [m(2, 7000, 3000, 1.27, 4.5)], "maerkteAbs": []},
                {**sp, "live": {"min": 85, "stand": [1, 0]}}, {**sp, "live": None}):
        gleich(list(push.ul1_still({"radar": {"spiele": [sp2]}})), [])
    assert "ulDarunter" in bilanz.ARTEN and "ulGleich" in build.STAT_ARTEN and push.ul1_still in push.ARTEN


@pruefe("KS1: Stake-Großwette im kleinen Spiel — Größe = Betfair-Geld auf dem Spiel, nicht die Spielklasse (Lucas 09.12. Kuching)")
def _():
    import push, build
    from datetime import timedelta
    alt_p, alt_b = push.JETZT, build.JETZT
    try:
        jetzt = alt_p.replace(hour=12, minute=0, second=0, microsecond=0)
        push.JETZT = build.JETZT = jetzt
        iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
        w = {"id": "sport:1", "ts": iso(jetzt - timedelta(minutes=8)), "einsatzUsd": 19584.48, "quote": 1.85, "beinQuote": 1.85,
             "kombi": False, "nBeine": 1, "sport": "soccer", "kat": "Fußball", "liga": "ASEAN Club Championship",
             "event": "Kuching City FC - Borneo Samarinda", "eventId": "e1", "markt": "1st Half - Asian Total", "auswahl": "Over 1.5",
             "auswahlId": "a1", "anpfiff": iso(jetzt - timedelta(minutes=30)), "phase": "live", "spielminute": 23}
        gross = {**w, "id": "sport:2", "event": "Chelsea FC - Liverpool FC", "eventId": "e2", "auswahlId": "a2", "markt": "1x2",
                 "auswahl": "Chelsea FC", "liga": "Premier League", "quote": 2.1, "beinQuote": 2.1}
        raus = [{**w, "id": "sport:3", "einsatzUsd": 9000}, {**w, "id": "sport:4", "beinQuote": 1.3, "quote": 1.3},
                {**w, "id": "sport:5", "spielminute": 80}, {**w, "id": "sport:6", "ts": iso(jetzt - timedelta(minutes=40))},
                {**w, "id": "sport:7", "kombi": True}, {**w, "id": "sport:8", "phase": "vor", "anpfiff": iso(jetzt + timedelta(hours=5))}]
        ks = build.stake_ks1({"wetten": [w, gross] + raus})
        gleich([x["betId"] for x in ks], ["sport:1", "sport:2"])
        d = {"stakeKS": ks, "stake": {"heute": []},
             "radar": {"spiele": [{"id": "7", "heim": "Kuching FA", "gast": "Pusamania Borneo FC", "eur": 20913, "liga": "Other",
                                   "anpfiff": iso(jetzt - timedelta(minutes=30)), "live": {"min": 30, "stand": [1, 0]}},
                                  {"id": "8", "heim": "Chelsea", "gast": "Liverpool", "eur": 882121, "top5": True}]}}
        aus = list(push.stake(d))
        gleich(sorted(x[0] for x in aus), ["ks|e1|a1", "ks|e2|a2|aus"])
        k = next(x for x in aus if x[0] == "ks|e1|a1")
        assert "Großwette im kleinen Spiel" in k[1] and "Over 1.5" in k[1] and "Stand 1:0" in k[1], k[1]
        gleich((k[3]["art"], k[3]["markt"], k[3]["auswahl"], k[3]["id"]), ("stakeKS", "First Half Goals 1.5", "Over 1.5 Goals", "7"))
        g = next(x for x in aus if x[0].endswith("|aus"))
        gleich((g[1], g[3]["art"], g[3]["markt"], g[3]["auswahl"]), (None, "stakeKSaus", "Match Odds", "Chelsea"))
        # ohne Betfair-Spiel: nichts
        gleich(list(push.stake({**d, "radar": {"spiele": []}})), [])
        # KS2 (Lucas 09.12. 13:37 Ratchaburi): live älter als 12 Min → nichts; Tor seit der Wette → weder Push noch Buchung
        alt19 = {**ks[0], "zeit": iso(jetzt - timedelta(minutes=19))}
        gleich([x[0] for x in push.stake({**d, "stakeKS": [alt19]})], [])
        mit_tor = {**d, "stakeKS": [ks[0]]}
        mit_tor["radar"] = {"spiele": [{**d["radar"]["spiele"][0], "saeulen": {"tore": [
            {"stand": [1, 0], "vor": [0, 0], "t": iso(jetzt - timedelta(minutes=3)), "tVor": iso(jetzt - timedelta(minutes=5))}]}}]}
        gleich([x[0] for x in push.stake(mit_tor)], [])
        mit_tor["radar"]["spiele"][0]["saeulen"]["tore"][0].update(t=iso(jetzt - timedelta(minutes=20)), tVor=iso(jetzt - timedelta(minutes=22)))
        gleich([x[0] for x in push.stake(mit_tor)], ["ks|e1|a1"])
        assert "KS2" in k[1] and k[3]["regel"] == "KS2"
        # Abrechnung: First Half Goals 1.5 über den Halbzeitstand
        import bilanz
        gleich((bilanz.gewonnen("First Half Goals 1.5", "Over 1.5 Goals", "A", "B", [2, 1], [1, 1]),
                bilanz.gewonnen("First Half Pinnacle Total", "Over 1.25", "A", "B", [2, 1], [1, 0])), (True, "halbverlust"))
        assert "stakeKS" in bilanz.ARTEN and "stakeKSaus" in build.STAT_ARTEN
    finally:
        push.JETZT, build.JETZT = alt_p, alt_b


@pruefe("R51: Betfair vor Anpfiff Top-5/Europacup nur ab ×2 Liga-Norm und Seite ≥ 85 % (Lucas 08.12. Barcelona – Man City)")
def _():
    import public
    assert public.REGEL >= "R51"   # R51 bleibt gültig, auch wenn später eine neue Regel-Nummer gilt
    c = lambda **k: {"m": {"art": "zufluss", "top5": True, "live": False}, "vt": 0.9, "xnorm": 2.5, **k}
    gleich(public.r51_sperre(c()), None)
    assert "×0.8" in public.r51_sperre(c(xnorm=0.8))                              # Barcelona – Man City
    assert "81 %" in public.r51_sperre(c(vt=0.81))
    assert "unbekannt" in public.r51_sperre(c(normGeschaetzt=True))
    assert "unbekannt" in public.r51_sperre({"m": {"art": "serie", "top5": True}, "vt": 0.9})
    gleich(public.r51_sperre(c(m={"art": "zufluss", "top5": True, "live": True}, xnorm=0.5)), None)    # live unberührt
    gleich(public.r51_sperre(c(m={"art": "zufluss", "top5": False}, xnorm=0.5)), None)                 # andere Ligen unberührt
    gleich(public.r51_sperre(c(m={"art": "pserie", "top5": True}, xnorm=0.5)), None)                   # nur Betfair
    s = {}
    from datetime import datetime, timezone
    public.sammeln(s, {"art": "zufluss", "spiel": "Barcelona – Man City", "auswahl": "Barcelona", "quote": 2.1, "liga": "UEFA Champions League",
                       "top5": True, "live": False, "verteilung": 0.81, "xnorm": 0.8, "normGeschaetzt": False}, datetime(2026, 12, 8, 17, tzinfo=timezone.utc))
    k = next(iter(s.get("topf") or {}), None)
    if k:                                    # passt() kann den Kandidaten aus anderen Gründen schon vorher ablehnen
        gleich((s["topf"][k]["xnorm"], s["topf"][k]["vt"]), (0.8, 0.81))
        assert public.r51_sperre(s["topf"][k])


@pruefe("T12: Top 3 neu nur aus KI-Über und Polymarket live ohne Top-5, Druck nur als Zusatz, erster Einzug gebucht (Lucas 08.12.)")
def _():
    import t12
    import pruefungen
    from datetime import datetime, timedelta, timezone
    jetzt = datetime(2026, 12, 8, 19, 0, tzinfo=timezone.utc)
    ki = lambda i, wert, vor, stand, **k: {"art": "kiModell", "id": i, "heim": "A", "gast": "B", "liga": "L", "top5": False,
                                          "markt": "Over/Under 2.5 Goals", "auswahl": "Over 2.5 Goals", "quote": 2.4,
                                          "wert": wert, "status": "offen", "stand": stand,
                                          "ts": (jetzt - timedelta(minutes=vor)).isoformat(), **k}
    buch = [ki("1", 0.12, 5, [0, 0]), ki("2", 0.30, 5, [0, 0]), ki("3", 0.20, 30, [0, 0]),     # 3: zu alt
            ki("4", 0.20, 5, [0, 0]), ki("5", 0.20, 5, [0, 0], top5=True),                      # 4: Tor seitdem · 5: Top-5
            {**ki("6", 0.2, 5, [0, 0]), "auswahl": "Under 2.5 Goals"}]                             # 6: Unter zählt nicht
    d = {"radar": {"spiele": [{"id": "1", "live": {"min": 50, "stand": [0, 0]}}, {"id": "2", "live": {"min": 60, "stand": [0, 0]}},
                              {"id": "4", "live": {"min": 60, "stand": [1, 0]}}]},
         "druck": {"spiele": [{"id": "1", "index": 75, "seite": "gast", "heim": "A", "gast": "B"},
                              {"id": "9", "index": 50, "seite": "heim", "heim": "Racing Club", "gast": "Boca Juniors", "stand": [0, 1]}]},
         "polySerien": [{"id": "pm1", "titel": "Racing Club vs Boca Juniors", "auswahl": "Racing Club", "live": True, "top5": False,
                         "quote": 2.1, "preis": 0.48, "usd": 20000, "n": 5, "anpfiff": "2026-12-08T18:00:00+00:00"},
                        {"id": "pm2", "titel": "X vs Y", "auswahl": "X", "live": True, "top5": True, "quote": 2.0, "preis": 0.5, "usd": 9e4, "n": 9},
                        {"id": "pm3", "titel": "P vs Q", "auswahl": "P", "live": False, "top5": False, "quote": 2.0, "preis": 0.5, "usd": 9e4, "n": 9}]}
    alle = t12.kandidaten(d, buch, jetzt)
    gleich(sorted(str(x["id"]) for x in alle), ["1", "2", "pm1"])
    k1 = next(x for x in alle if x["id"] == "1")
    gleich(k1["p"], {"ki": 3.2, "druck": 2})                     # Über: jeder starke Druck im Spiel zählt
    p1 = next(x for x in alle if x["id"] == "pm1")
    gleich((p1["p"]["poly"], p1["p"]["druck"], p1["art"]), (3.5, 1, "t12p"))   # Racing drückt und liegt hinten → +1
    gleich(t12.druck_punkte({"index": 80, "seite": "heim", "stand": [2, 0]}, "heim"), 0)    # führt → kein Druck-Punkt
    gleich(t12.druck_punkte({"index": 80, "seite": "gast"}, "heim"), 0)                    # Druck vom anderen Team
    gleich(t12.druck_punkte({"index": 30}), 0)
    neu = t12.eintragen(buch, alle[:3], jetzt)
    gleich(neu, 3); gleich(t12.eintragen(buch, alle[:3], jetzt), 0)                   # nur der erste Einzug
    b = next(x for x in buch if x.get("art") == "t12" and x["id"] == "1")
    gleich((b["auswahl"], b["quote"], b["druck"], b["regel"], b["status"]), ("Over 2.5 Goals", 2.4, True, "T12", "offen"))
    import bilanz
    assert "t12p" in bilanz.POLY_ARTEN and "t12" not in bilanz.POLY_ARTEN
    assert any(r["id"] == "T12" and r["arten"] == ["t12", "t12p"] for r in pruefungen.REGISTER)
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert wf.index("ki_picks.py") < wf.index("t12.py") < wf.index("name: Pushes")
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "${(()=>{ try{ return topDreiNeu(D);" in html and 'id:"T12"' in html


@pruefe("A6: zum A5-Push die Über-Linie darunter zeigen und still als kiUeberU buchen (Lucas 07.12. 22:26)")
def _():
    import push
    import ki_picks as K
    import pruefungen
    ps = {("ou", 3.5, "over"): 0.25, ("ou", 2.5, "over"): 0.55}
    qs = {("ou", 3.5, "over"): ("Over/Under 3.5 Goals", "Over 3.5 Goals", 4.7),
          ("ou", 2.5, "over"): ("Over/Under 2.5 Goals", "Over 2.5 Goals", 2.0)}
    u = K.darunter(ps, qs, 3.5)
    gleich((u["linie"], u["auswahl"], u["quote"], u["fair"]), (2.5, "Over 2.5 Goals", 2.0, 1.82))
    assert abs(u["wert"] - 0.1) < 1e-9
    gleich(K.darunter(ps, qs, 2.5), None)              # Über 1,5 gibt es nicht (Linie durch / nicht angeboten)
    x = {"id": "9", "heim": "Hibernian", "gast": "Rangers", "liga": "Scottish Premiership", "markt": "Over/Under 3.5 Goals",
         "auswahl": "Over 3.5 Goals", "tipp": "Über 3,5 Tore", "quote": 4.7, "fair": 3.88, "mindest": 4.07, "wert": 0.21,
         "minute": 45, "stand": [0, 1], "xg": [0.4, 1.37], "darunter": u}
    aus = list(push.ki_ueber({"kiPicks": {"ueber": [x]}}))
    gleich(len(aus), 2)
    assert "Linie darunter: Über 2,5 @ 2,00 · fair 1,82 (Wert laut Modell)" in aus[0][1], aus[0][1]
    k, text, _, b = aus[1]
    gleich((k, text, b["art"], b["auswahl"], b["quote"], b["regel"]), ("kuu|9", None, "kiUeberU", "Over 2.5 Goals", 2.0, "A6"))
    gleich(b["markt"], "Over/Under 2.5 Goals")
    gleich(aus[0][3]["auswahl"], "Over 3.5 Goals")       # A5 bleibt unverändert
    assert any(r["id"] == "A6" and r["arten"] == ["kiUeberU"] for r in pruefungen.REGISTER)


@pruefe("ZQ1: KI-Über zur Buchmacher-Quote nach 5 Min still buchen (22.12.)")
def _():
    import zweitquote as Z
    import ki_picks as K
    import bilanz, build, pruefungen
    from datetime import datetime, timedelta, timezone
    jetzt = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    v = lambda q, zu=False, l="2.5": [{"value": "Over", "odd": q, "handicap": l, "suspended": zu},  # noqa: E731
                                     {"value": "Under", "odd": "1.8", "handicap": l, "suspended": zu}]
    e = {"status": {"stopped": False}, "teams": {"home": {"goals": 1}, "away": {"goals": 0}},
         "odds": [{"name": "Over/Under (1st Half)", "values": v("9")}, {"name": "Over/Under Line", "values": v("2.1", True)},
                  {"name": "Match Goals", "values": v("2.05")}]}
    x = Z.aus_antwort(e, 2.5)
    gleich((x["q"], x["u"], x["stand"], x["gesperrt"], x["markt"]), (2.05, 1.8, [1, 0], False, "Match Goals"))
    gleich(Z.aus_antwort(e, 3.5), None)
    assert Z.aus_antwort({**e, "status": {"blocked": True}}, 2.5)["gesperrt"]
    pick = lambda i, vor, **k: {"art": "kiModell", "id": i, "top5": False, "markt": "Over/Under 2.5 Goals", "p": 0.55,  # noqa: E731
                                "auswahl": "Over 2.5 Goals", "quote": 2.3, "ts": (jetzt - timedelta(minutes=vor)).isoformat(), **k}
    buch = [pick("1", 0), pick("2", 5), pick("3", 5, top5=True), pick("4", 30), pick("5", 5)]
    rufe = []
    def get(pfad, timeout=0):
        rufe.append(pfad)
        return {"response": [e]}
    n, neu = Z.mitschreiben(buch, {"1": {"fixture": 11}, "2": {"fixture": 12}, "3": {"fixture": 13}, "4": {"fixture": 14}}, jetzt, get, K.ueber_a5)
    gleich((n, sorted(rufe)), (2, ["/odds/live?fixture=11", "/odds/live?fixture=12"]))     # 3 Top-5 · 4 zu alt · 5 ohne Zuordnung
    gleich([(b["id"], b["art"], b["quote"], b["bfQuote"]) for b in neu], [("2", "kiUeberZ", 2.05, 2.3)])
    gleich((buch[0]["zweit"]["0"][0], buch[0]["wertZ"]), (2.05, 0.1275))
    buch += neu
    gleich(Z.mitschreiben(buch, {"2": {"fixture": 12}}, jetzt, get, K.ueber_a5), (0, []))    # je Stufe nur einmal
    assert "kiUeberZ" in bilanz.ARTEN and "kiUeberZ" in build.STAT_ARTEN
    assert any(r["id"] == "ZQ1" and r["arten"] == ["kiUeberZ"] for r in pruefungen.REGISTER)


@pruefe("Druck-Radar bucht nicht mit Quoten von vor dem Tor; Sicherung nimmt die Push-Bücher immer mit (22.12.)")
def _():
    import druck, json, tempfile
    from datetime import datetime, timezone
    alt = druck.PREISE
    with tempfile.TemporaryDirectory() as t:
        druck.PREISE = Path(t) / "p.json"
        druck.PREISE.write_text(json.dumps({"matches": [{"matchId": 1, "markets": {"Over/Under 1.5 Goals": {
            "runners": [{"name": "Over 1.5 Goals", "odd": 1.9}]}}}]}))
        sp = {"id": 1, "index": 80, "min": 30, "stand": [0, 1], "seite": "heim", "teams": {"heim": {"xg": 1}, "gast": {"xg": 0}}}
        try:
            for veraltet, n in ((True, 0), (False, 1)):
                d = {"radar": {"spiele": [{"id": 1, "quotenAlt": veraltet}]}, "druck": {"spiele": [sp]}}
                gleich(druck.eintragen(d, [], datetime.now(timezone.utc)), n)
        finally:
            druck.PREISE = alt
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "find .push_state -type f 2>/dev/null > /tmp/liste" in wf


@pruefe("Polymarket-Kauf: ältere Ergebnisse kommen aus dem Alt-Buch (22.12.)")
def _():
    import build, json, tempfile
    alt = build.BASIS
    with tempfile.TemporaryDirectory() as t:
        build.BASIS = Path(t)
        (Path(t) / ".push_state").mkdir()
        (Path(t) / "handel.json").write_text('{"an": false}')
        (Path(t) / ".push_state" / "poly_handel.json").write_text(json.dumps([{"status": "gekauft", "key": "k", "label": "A", "usd": 5}]))
        (Path(t) / ".push_state" / "buch_alt.json").write_text(json.dumps([{"art": "polyEcht", "id": "k", "auswahl": "A",
                                                                             "status": "abgerechnet", "win": False, "r": -1}]))
        try:
            d = build.handel_daten()
        finally:
            build.BASIS = alt
    gleich((d["an"], d["kaeufe"][0]["ergebnis"], d["kaeufe"][0]["gewinn"]), (False, "verloren", -5.0))


@pruefe("FX1: Fix-Verdacht erst ab €5k auf dem Halbzeit-Markt (23.12.)")
def _():
    import build
    from datetime import timedelta
    def pr(hz):
        return {"matches": [{"matchId": 1, "home": "A", "away": "B", "league": "Thai U21 League", "country": "TH",
                             "kickoff": (build.JETZT - timedelta(minutes=27)).isoformat(), "liveInfo": {"time": 27, "goal_v1": 0, "goal_v2": 0},
                             "markets": {"First Half Goals 0.5": {"runners": [{"name": "Over 0.5 Goals", "odd": 1.88, "vol": hz * .76},
                                                                              {"name": "Under 0.5 Goals", "odd": 2.1, "vol": hz * .24}]},
                                         "Match Odds": {"runners": [{"name": "A", "odd": 2, "vol": 757}]}}}]}
    gleich([len(build.bf_ht_pushes(pr(x))) for x in (3300, 4900, 5100)], [0, 0, 1])


@pruefe("Polymarket live: Quote direkt vor dem Push frisch holen (26.12., LUNTIKI – Young27)")
def _():
    import push, json
    ev = {"markets": [{"question": "LUNTIKI vs Young27", "outcomes": json.dumps(["LUNTIKI", "Young27"]), "outcomePrices": json.dumps(["0.4", "0.6"]),
                       "clobTokenIds": json.dumps(["1", "2"]), "conditionId": "c", "groupItemTitle": "Match Winner", "volume": "10"}]}
    gleich(push._poly_token(ev, "Young27"), "2")
    nein = {"markets": [{"groupItemTitle": "Cruzeiro", "outcomes": json.dumps(["Yes", "No"]), "clobTokenIds": json.dumps(["7", "8"])}]}
    gleich(push._poly_token(nein, "gegen Cruzeiro"), "8")
    x = {"id": "cs2-a-b-2026-12-26", "auswahl": "Young27", "live": True, "preis": 0.64, "quote": 1.56}
    f = lambda asks: push.poly_frisch(x, lambda s: ev, lambda t: {"asks": [{"price": p, "size": "5"} for p in asks]} if t == "2" else None)  # noqa: E731
    gleich((f(["0.9", "0.885"])["quote"], f(["0.885"])["preisAlt"]), (1.13, 0.64))
    assert f(["0.885"])["quote"] < push.SERIE_PUSH_MIN_QUOTE and f([])["quote"] == 1.0 and f(["0.66"])["quote"] == 1.515
    gleich(push.poly_frisch(x, lambda s: None, lambda t: None), x)                      # Abruf klappt nicht → alter Preis
    gleich(push.poly_frisch({**x, "live": False}, None, None), {**x, "live": False})


@pruefe("Von Hand berichtigte Quote: Young27 zählt mit 1,13 statt 1,56 (Lucas 26.12.)")
def _():
    import bilanz, public, json, tempfile
    from datetime import datetime, timezone
    k = "cs2-lun-young2-2026-12-26"
    b = [{"art": "publicErg", "id": k, "ts": "2026-12-26T14:00:35+00:00", "quote": 1.56, "win": True, "r": 0.56, "status": "abgerechnet"},
         {"art": "walUnter", "id": k, "ts": "2026-12-26T01:44:00+00:00", "quote": 3.39}, {"art": "pserie", "id": k, "ts": "2026-12-26T14:00:35+00:00", "quote": 1.56, "win": None}]
    bilanz.manuell_void(b)
    bilanz.manuell_void(b)
    gleich([(x["quote"], x.get("r"), x.get("quoteGesendet")) for x in b], [(1.13, 0.13, 1.56), (3.39, None, None), (1.13, None, 1.56)])
    alt = public.STAND
    with tempfile.TemporaryDirectory() as t:
        public.STAND = Path(t) / "public.json"
        public.STAND.write_text(json.dumps({"liste": [{"zeit": "2026-12-26T14:00", "quote": 1.56, "gesendet": True, "poly": {"key": k, "quote": 1.562, "ask": 0.64}}]}))
        try:
            x = public.laden(datetime(2026, 12, 26, 15, 30, tzinfo=timezone.utc))["liste"][0]
        finally:
            public.STAND = alt
    gleich((x["quote"], x["poly"]["quote"], x["quoteGesendet"]), (1.13, 1.13, 1.56))


@pruefe("Public-Statistik: Über 2,5 eines anderen Spiels zählt nicht (Lucas 26.12., Bradford → Maccabi U19)")
def _():
    import build
    import re as _re
    nz = lambda x: _re.sub(r"[^a-z0-9]", "", str(x or "").lower())  # noqa: E731
    z = lambda zeit, r, w, sp, aus, li="L": [zeit, "zufluss", r, w, 1.93, None, li, 0, 0, sp, aus, None]  # noqa: E731
    def zeile(p, zeilen):
        n = len(zeilen)
        build._pub_zeile({"regel": "R54", "gesendet": True, "live": False, **p}, zeilen, [], [], {}, nz)
        return next(x for x in zeilen[n:] if x[1] == "public")
    mac = z("2026-12-26T11:59", 0.87, 1, "Maccabi Tel Aviv U19 – Maccabi Haifa U19", "Over 2.5 Goals", "Israeli U19")
    brad = z("2026-12-26T10:59", None, None, "Bradford – Stockport", "Over 2.5 Goals", "League 1")
    p = {"zeit": "2026-12-26T12:04", "art": "zufluss", "spiel": "Bradford – Stockport", "auswahl": "Over 2.5 Goals", "quote": 1.93, "liga": "League 1"}
    for zz in ([mac, brad], [mac]):
        x = zeile(p, [list(y) for y in zz])
        gleich((x[2], x[3], x[9], x[6]), (None, None, "Bradford – Stockport", "League 1"))
    cs = {"zeit": "2026-12-26T14:00", "art": "pserie", "spiel": "Counter-Strike: A1 – Team Falcons (BO3)", "auswahl": "Team Falcons", "quote": 1.5, "liga": "CS2"}
    x = zeile(cs, [z("2026-12-26T13:00", 0.5, 1, "Team Falcons", "Team Falcons"), z("2026-12-26T14:00", -1.0, 0, "Counter-Strike: X – Y (BO3)", "X")])
    gleich((x[3], x[9]), (1, "Counter-Strike: A1 – Team Falcons (BO3)"))      # Teamname ohne Spieltitel (Stake) zählt weiter


@pruefe("X-Post: Stand und Minute, Englisch, richtige Hashtags, dasselbe Spiel nur einmal (31.12.)")
def _():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "social"))
    import x_post as X, push, public, tempfile
    from datetime import datetime, timezone, timedelta
    gleich(X._en("gegen AC Milan"), "against AC Milan")
    gleich(X._en("gegen Draw (A FC vs. B FC)"), "against the draw")
    gleich(X._en("Unter 2,5"), "Under 2.5 goals")
    gleich(X._mit_markt("Man City", "1st Half - 1x2, Asian Handicap"), "Man City (several markets)")
    gleich(X._mit_markt("Man City", "1st Half - 1x2, 1st Half - Asian Total"), "1st half Man City")
    tag = lambda l: X._tags({"liga": l, "spiel": "A – B"}, "Betfair")
    for l, t in (("English Premier League", "#PremierLeague"), ("Premier League", "#PremierLeague"), ("Jamaican Premier League", ""),
                 ("AFC Champions League", ""), ("UEFA Champions League", "#UCL"), ("UEFA Conference League", "#UECL"), ("Scottish Championship", ""),
                 ("English Sky Bet Championship", "#EFLChampionship"), ("Saudi 1st Division", ""), ("Saudi Professional League", "#SPL"),
                 ("La Liga 2", ""), ("Spanish La Liga", "#LaLiga"), ("German Bundesliga 2", ""), ("German Bundesliga", "#Bundesliga"), ("Italian Serie A", "#SerieA")):
        gleich(tag(l), t)
    d = {"radar": {"spiele": [{"heim": "Newcastle", "gast": "Man City", "live": {"min": 57, "stand": [0, 1], "ht": False}}]},
         "druck": {"spiele": [{"heim": "Newcastle", "gast": "Man City", "min": 59, "stand": [1, 1]}]}}
    gleich(push._x_live(d, "Newcastle United – Manchester City"), {"minute": 59, "stand": [1, 1]})
    gleich(push._x_live(d, "Leeds – Hull"), {})
    alt, jetzt, raus = (X.QUEUE, X.STAND), datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc), []
    with tempfile.TemporaryDirectory() as t:
        X.QUEUE, X.STAND = Path(t) / "q.json", Path(t) / "s.json"
        try:
            X._speichern(X.STAND, {"gepostet": [], "werbung": jetzt.isoformat()})
            for i, s_ in enumerate(("Newcastle – Man City", "Newcastle United – Manchester City", "Leeds – Hull")):
                X.merken("live", {"spiel": s_, "auswahl": "Over 2.5 Goals", "quote": 1.8, "eur": 30000 - i, "live": True, "minute": 50, "stand": [1, 0]}, f"k{i}", jetzt)
            gleich(X.lauf({}, jetzt, lambda x: raus.append(x) or True, public._norm, public._spiel_keys), 2)
            assert all("50\' · 1-0" in x or "50&#x27; · 1-0" in x for x in raus), raus
            gleich(X.lauf({}, jetzt + timedelta(minutes=5), lambda x: True, public._norm, public._spiel_keys), 0)
        finally:
            X.QUEUE, X.STAND = alt


@pruefe("X-Buch: Posts ab 2027 mit Ergebnis in der Statistik, Wochen-Report passt in 280 Zeichen (31.12.)")
def _():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "social"))
    import x_post as X, report_grafik as R, build, push, inspect, tempfile
    from datetime import datetime, timezone
    alt = X.XBUCH
    with tempfile.TemporaryDirectory() as t:
        X.XBUCH = Path(t) / "x.json"
        try:
            X._x_buchen("a", "123", datetime(2026, 12, 31, 22, 59, tzinfo=timezone.utc))
            X._x_buchen("b", "124", datetime(2026, 12, 31, 23, 1, tzinfo=timezone.utc))
            posts = X._laden(X.XBUCH, {})
        finally:
            X.XBUCH = alt
    gleich({k: v[1] for k, v in posts.items()}, {"b": "124"})
    z = ["2026-12-31T22:58", "live", 0.8, 1, 1.8, None, "L", 0, 1, "A – B", "A", None]
    x = build.x_zeile(z, "live", posts, "b")
    gleich((x[0], x[1], x[2], x[9], x[20], len(x)), ("2026-12-31T23:01", "xPost", 0.8, "A – B", "live", 21))
    assert build.x_zeile(z, "live", posts, "a") is None and build.x_zeile(z, "live", posts, None) is None and z[1] == "live"
    assert '"xKey": key' in inspect.getsource(push.main)
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "xPost:[" in html and "${xPanel(im)}" in html
    w = {"stake": {"einsatz": 32.4e6, "pnl": -691000, "roi": -0.029, "kat": {"Fußball": {"pnl": -586000}}},
         "betfair": {"moV": 19.2e6, "moN": 505, "favQuote": 0.54}, "poly": {"gewinn": -648000, "einsatz": 7.1e6}, "von": "2026-12-21", "bis": "2026-12-27"}
    p1, p2 = R.zeitraum_en, R.mit_poly
    R.zeitraum_en, R.mit_poly = (lambda z: "21–27 Dec"), (lambda z: True)
    try:
        tx = R.x_text(w)
    finally:
        R.zeitraum_en, R.mit_poly = p1, p2
    assert X._gewicht(tx) <= 280 and "whales" in tx and "won 54%" in tx, (X._gewicht(tx), tx)


@pruefe("Wal des Tages auf X mit Auflösung, Instagram aus (Lucas 31.12.)")
def _():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "social"))
    import posten as P, wal, x_grafik as G, x_post as X, inspect
    w = {"usd": 723057, "seite": "Liverpool", "k": "gast", "spiel": "Hull – Liverpool", "liga": "English Premier League",
         "anpfiff": "2026-12-26T17:30:00+00:00", "preis": 0.615, "preise": {"Hull": 0.175, "Remis": 0.215, "Liverpool": 0.615}, "bfId": "1"}
    a, g, v = G.wal_tag_text(w), G.wal_tag_text(w, "gewonnen", "1:2"), G.wal_tag_text(w, "verloren", "2:1")
    assert "$723k on Liverpool @ 1.63" in a and "18:30 CET" in a and "#PremierLeague #Polymarket" in a, a
    assert "✅ Won: Hull 1-2 Liverpool" in g and "+$453k" in g and "❌ Lost" in v and "$723k gone" in v, (g, v)
    assert all(X._gewicht(t) <= 280 for t in (a, g, v)) and "Draw" in G.wal_tag(w) and "WON" in G.wal_tag(w, "gewonnen", "1:2")
    alt = (P.IG_AN, P.daten, P._wal_x, P.bilder_sichern, wal.auswahl, P.grafik.rendern)
    raus, gest = [], (P.W - P.timedelta(days=1)).strftime("%Y-%m-%d")
    try:
        P.daten = lambda: {"endstaende": {"1": {"ft": [1, 2]}}}
        P._wal_x = lambda *x: raus.append(x[1:]) or True
        P.bilder_sichern = lambda g_: None
        wal.auswahl = lambda d, j: w
        assert P.IG_AN is False
        ge = {}
        P.wal_abend(ge)
        eintrag = ge[f"wal|{P.W:%Y-%m-%d}"]
        assert eintrag["aufX"] and eintrag["wal"] is w and len(raus) == 1
        P.wal_aufloesung({f"wal|{gest}": {"wal": w}})             # stand nur auf Instagram → keine Auflösung auf X
        assert len(raus) == 1
        ge = {f"wal|{gest}": eintrag}
        P.wal_aufloesung(ge); P.wal_aufloesung(ge)
        assert raus[1:] == [("gewonnen", "1:2")], raus
        ge = {}
        P._veroeffentlichen(ge, "abend|x", "", "")
        assert ge["abend|x"]["igAus"]
    finally:
        P.IG_AN, P.daten, P._wal_x, P.bilder_sichern, wal.auswahl, P.grafik.rendern = alt


@pruefe("RM1: kein Push auf Remis, weder Halbzeit noch Spiel (Lucas 28.12.)")
def _():
    import public, inspect, push
    for a in ("The Draw", "Draw", "Remis", "Unentschieden", "X", "Draw (Celta vs. Bournemouth)"):
        assert public.ist_remis(a), a
    for a in ("gegen Remis", "Draw No Bet", "Xipto Esports", "Over 2.5 Goals", "Arsenal", None, "1 - 1"):
        assert not public.ist_remis(a), a
    m = {"art": "serie", "live": False, "quote": 2.0, "auswahl": "Remis", "auswahlRoh": "The Draw", "liga": "L", "spiel": "A – B"}
    assert not public.passt(m)
    q = inspect.getsource(push.main)
    assert q.index("public.ist_remis") < q.index("if text is None:") < q.index("ok = senden(token, chat, text, link=not aw_auf")


@pruefe("WF1: bewährten Wallets still zum echten Ask folgen (22.12.)")
def _():
    import wallet_folgen as F
    j = 1_798_000_000
    k = lambda tok, vor, usd, n, **x: {"side": "BUY", "timestamp": j - vor, "usdc_size": usd, "size": n, "token_id": tok,  # noqa: E731
                                       "slug": "epl-ars-che-2026-12-22", "event_slug": "epl-ars-che-2026-12-22", "outcome": "Yes", **x}
    z = [k("1", 60, 60, 100), k("1", 1200, 60, 120), k("2", 60, 90, 100), k("3", 900, 500, 900), k("4", 60, 500, 900, side="SELL"),
         k("5", 60, 500, 900, event_slug="nba-ind-lal-2026-12-21"), k("1", 4000, 900, 1000)]
    e = F.einstiege(z, {"epl": "Fußball"}, j)
    gleich([(x["tok"], x["usd"], x["preis"]) for x in e], [("1", 120, round(120 / 220, 4))])   # 2 zu klein · 3 zu alt · 4 Verkauf · 5 NBA
    gleich(F.bester_ask({"asks": [{"price": "0.6", "size": "10"}, {"price": "0.5", "size": "100"}, {"price": "0.52", "size": "50"}]}), (0.5, 76))
    gleich(F.bester_ask({"asks": []}), None)
    gleich((F.rendite(0.5, True), F.rendite(0.5, False)), (0.9512, -1.0))
    x = {"ask": 0.5, "spiel": "s"}
    assert not F.stand_setzen(x, 0.99, j) and not F.stand_setzen(x, 0.5, j + 60) and "fest" not in x      # Preis kam zurück
    assert not F.stand_setzen(x, 0.999, j) and not F.stand_setzen(x, 0.999, j + 3600) and F.stand_setzen(x, 0.999, j + 7300)
    gleich((x["win"], x["r"]), (True, 0.9512))
    gleich(F.bilanz([x])["n"], 1)
    import json
    assert len(json.loads((Path(__file__).resolve().parent.parent / "wallet_liste.json").read_text(encoding="utf-8"))["wallets"]) >= 50


@pruefe("PS1: Polymarket-Dauerzufluss live ohne Top-5 als „Spielbar“, Prüfung zählt nur diese Ecke (Lucas 30.11.)")
def _():
    import push
    import pruefungen
    basis = {"id": "cs2-a-b-2026-11-30", "titel": "A vs B", "auswahl": "A", "n": 4, "usd": 9000, "dauerMin": 40, "anteil": 80,
             "preis": 0.5, "quote": 2.0, "sport": "E-Sport", "liga": "CS2", "saeulen": [1, 2, 3], "anpfiff": "2026-11-30T10:00:00+00:00"}
    for live, top5, erwart in ((True, False, True), (False, False, False), (True, True, False)):
        d = {"polySerien": [{**basis, "live": live, "top5": top5}], "poly": {}}
        r = [x for x in push.serie(d) if len(x) > 3 and x[3] and x[3].get("art") == "pserie"]
        assert r and r[0][3]["ps1"] is erwart and (("✅ <b>Spielbar</b>" in r[0][1]) is erwart), (live, top5)
    z = [["2026-12-01T10:00", "pserie", 1.0, 1, 2.0, None, "CS2", 0, 1, "A – B", "A"],
         ["2026-12-01T10:00", "pserie", 1.0, 1, 2.0, None, "CS2", 0, 0, "A – B", "A"],
         ["2026-12-01T10:00", "pserie", 1.0, 1, 2.0, None, "SEA", 1, 1, "A – B", "A"]]
    ps1 = next(x for x in pruefungen.stand(z) if x["id"] == "PS1")
    assert ps1["n"] == 1 and ps1["vergleichN"] == 3, ps1
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "${spielbarJetzt(D)}" in html and 'id:"PS1"' in html and "(m.top5==null" in html


@pruefe("Profi-Einsätze ab $25 auf der Seite, Wal-Pushes sehen weiter erst ab $500 (Lucas 30.11.)")
def _():
    import build
    import push
    assert build.PROFI_SETZEN_USD <= 25 and build.SETZEN_USD == 500
    klein = {"markt": "rou1-ucc-din-2026-11-30", "seite": "Universitatea Craiova CS", "usd": 108, "preis": 0.51, "einstieg": 0.51,
             "anpfiff": "2026-11-30T18:00:00+00:00", "wallet": "0xabc", "profi": True, "name": "testyeagles", "n": 300,
             "renditeUg": 9, "flachUg": 9, "rendite": 13.7, "schnittUsd": 20, "sport": "Fußball", "spiel": "A vs B"}
    assert list(push.wale({"poly": {"setzen": [klein], "wallets": [], "maerkte": []}})) == [], "kleiner Profi-Einsatz darf nichts buchen"
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "function profiJetzt(D)" in html and "${profiJetzt(D)}" in html and 'k:"profi"' in html


@pruefe("Polymarket: nur Spiel-Slugs (mit Datum) zählen als unbekannte Liga, mit Beispiel (Wächter pro/spain/next 30.11.)")
def _():
    import poly_profis as P
    zeilen = [{"condition_id": f"c{i}", "outcome_index": 0, "event_slug": sl, "total_size": 10, "avg_price": 0.5}
              for i, sl in enumerate(["next-prime-minister-of-spain", "spain-la-liga-winner-2027", "pro-bowl-mvp",
                                      "kab-xyz-abc-2026-11-29"])]
    wt = P.wertung(zeilen, {}, 0)
    assert wt["unbekannt"] == {"kab": 1}, wt["unbekannt"]
    assert wt["unbekanntBsp"] == {"kab": "kab-xyz-abc-2026-11-29"}
    assert P.spiel_slug("ned2-ven-waa-2026-11-27-draw") and not P.spiel_slug("next-pm-2026")


@pruefe("Abgesagt: Polymarket ≥ 95 ¢ vor Anpfiff oder API-Football PST → markiert, Pushes lassen es aus")
def _():
    import abgesagt as A
    import live_stats as L
    from datetime import datetime, timezone
    jetzt = datetime(2026, 11, 27, 15, 30, tzinfo=timezone.utc)
    t = {"id": "36355210", "heim": "VVV Venlo", "gast": "RKC Waalwijk", "anpfiff": "2026-11-27T19:00:00Z", "live": None,
         "q": {"poly": {"key": "ned2-ven-waa-2026-11-27", "preise": {"heim": 0.0145, "remis": 0.985, "gast": 0.0065}}}}
    assert "36355210" in A.aus_poly([t], jetzt)
    assert not A.aus_poly([{**t, "q": {"poly": {"preise": {"heim": 0.6, "remis": 0.25, "gast": 0.15}}}}], jetzt)
    assert not A.aus_poly([{**t, "anpfiff": "2026-11-27T15:40:00Z"}], jetzt), "kurz vor Anpfiff nicht (Favorit kann hoch stehen)"
    sp = {"id": "1", "heim": "Jong FC Utrecht", "gast": "Almere City", "anpfiff": "2026-11-27T19:00:00Z"}
    fx = {"teams": {"home": {"name": "Jong Utrecht"}, "away": {"name": "Almere City FC"}}, "fixture": {"date": "2026-11-27T19:00:00+00:00", "status": {"short": "PST"}}}
    gleich(A.aus_apif([sp], [fx], L.zuordnen)["1"]["status"], "PST")
    d = {"abgesagt": {"36355210": {}}, "toepfe": [t]}
    assert A.betroffen(d, {"id": "ned2-ven-waa-2026-11-27-draw"}) and A.betroffen(d, {"id": "36355210"})
    assert not A.betroffen(d, {"id": "ned2-vvv-ajx-2026-11-28"})
    # gemerkt über den Anpfiff hinaus, außer das Spiel läuft doch
    alt = A.CACHE
    try:
        A.CACHE = Path(tempfile.mkdtemp()) / "a.json"
        d1 = {"toepfe": [t], "radar": {"spiele": []}}
        A.lauf(d1, None, L.zuordnen, jetzt)
        d2 = {"toepfe": [{**t, "q": {}}], "radar": {"spiele": []}}
        A.lauf(d2, None, L.zuordnen, jetzt + timedelta(hours=4))
        assert "36355210" in d2["abgesagt"] and d2["toepfe"][0].get("abgesagt"), "nach Anpfiff vergessen"
        d3 = {"toepfe": [{**t, "q": {}, "live": {"min": 12}}], "radar": {"spiele": []}}
        A.lauf(d3, None, L.zuordnen, jetzt + timedelta(hours=4))
        assert "36355210" not in d3["abgesagt"], "läuft doch → nicht mehr abgesagt"
    finally:
        A.CACHE = alt


@pruefe("Live-Statistik: Umschrift-Namen werden zugeordnet (Al-Quadisiya/Al-Qadisiyah), fremde Vereine nicht")
def _():
    import live_stats as L
    from betfair_name_bridge import paar_aehnlich
    sp = {"heim": "Al-Quadisiya (KSA)", "gast": "Al-Feiha", "anpfiff": "2026-11-27T14:20:00+00:00"}
    fx = lambda h, a, d="2026-11-27T14:20:00+00:00": {"teams": {"home": {"name": h}, "away": {"name": a}}, "fixture": {"date": d}}
    gleich(L.zuordnen(sp, [fx("Al-Qadisiyah FC", "Al-Fayha"), fx("Al-Nassr", "Al-Hilal")])["teams"]["home"]["name"], "Al-Qadisiyah FC")
    assert L.zuordnen(sp, [fx("Al-Qadisiyah FC", "Al-Fayha"), fx("Al-Qadisiyah", "Al Fayha FC")]) is None, "zwei Kandidaten = nicht raten"
    assert not paar_aehnlich("Al Nassr", "Al Hilal", "Al Nasr", "Al Ain"), "eine Seite allein reicht nicht"
    assert not paar_aehnlich("Real Madrid", "Getafe", "Real Sociedad", "Girona")


@pruefe("Wal/CM1: Pinnacle läuft dagegen wird angezeigt und gemessen (Espanyol – Getafe 30.11.)")
def _():
    import push
    d = {"pinnAlle": [{"id": "1", "heim": "Espanyol", "gast": "Getafe", "live": False, "ausgaenge": [
        {"name": "Espanyol", "quote": 2.19, "vorher": 2.03, "pp": -3.5}, {"name": "Remis", "quote": 3.29, "vorher": 3.35, "pp": 0.6},
        {"name": "Getafe", "quote": 4.18, "vorher": 4.76, "pp": 2.9}]}]}
    pg = push.pin_gegen(d, "RCD Espanyol de Barcelona vs. Getafe CF", "RCD Espanyol de Barcelona")
    gleich(pg[0], -3.5)
    assert "läuft dagegen" in push._pin_zeile(pg)
    assert push._pin_zeile(push.pin_gegen(d, "Espanyol – Getafe", "Getafe CF")) is None, "Getafe läuft mit, keine Warnung"
    gleich(push.pin_gegen(d, "Espanyol – Getafe", "Draw (Espanyol vs. Getafe)")[0], 0.6)


@pruefe("Polymarket echt: Seite verbindet Kauf, Kontostand und Ergebnis aus dem Push-Buch")
def _():
    import build
    alt = build.BASIS
    try:
        tmp = Path(tempfile.mkdtemp()); (tmp / ".push_state").mkdir()
        (tmp / "handel.json").write_text(json.dumps({"an": True, "einsatz": 5}))
        (tmp / ".push_state" / "poly_handel.json").write_text(json.dumps([
            {"ts": "2026-12-01T10:00:00+00:00", "key": "k1", "label": "Boca Juniors", "spiel": "Boca – Gimnasia", "status": "gekauft",
             "usd": 5.0, "quote": 1.61, "askSignal": 0.61},
            {"ts": "2026-12-01T11:00:00+00:00", "key": "k2", "label": "Hearts", "status": "ausgelassen", "fehler": "zum Grenzpreis nichts zu haben"}]))
        (tmp / ".push_state" / "poly_konto.json").write_text(json.dumps({"ts": "2026-12-01T11:00:00+00:00", "konto": 208.05, "verlauf": [["x", 210.0]]}))
        (tmp / ".push_state" / "buch.json").write_text(json.dumps([{"art": "polyEcht", "id": "k1", "auswahl": "Boca Juniors", "status": "abgerechnet", "win": True, "r": 0.61}]))
        build.BASIS = tmp
        h = build.handel_daten()
        gleich(h["konto"], 208.05); gleich(h["kaeufe"][1]["ergebnis"], "gewonnen"); gleich(h["kaeufe"][1]["gewinn"], 3.05)
        gleich(h["kaeufe"][0]["status"], "ausgelassen"); assert abs(h["kaeufe"][1]["quoteSignal"] - 1.639) < 0.01
    finally:
        build.BASIS = alt


@pruefe("Polymarket-Test: Preisgrenze, Schalter, Doppelkauf-Schutz, Stopp, Kauf/Auslassen")
def _():
    import poly_handel as H
    from datetime import datetime, timezone
    gleich(H.preisgrenze(0.50, 0.02), 0.51); gleich(H.preisgrenze(0.66, 0.02), 0.67); gleich(H.preisgrenze(0.62, 0.02), 0.63)
    gleich(H.preisgrenze(0.995, 0.02), 0.99 if 0.99 >= 0.995 else 0.995)
    ev = {"markets": [{"groupItemTitle": "Boca Juniors", "outcomes": '["Yes","No"]', "outcomePrices": '["0.6","0.4"]', "clobTokenIds": '["t1","t2"]'},
                      {"groupItemTitle": "Draw (Boca vs. Gimnasia)", "outcomes": '["Yes","No"]', "outcomePrices": '["0.25","0.75"]', "clobTokenIds": '["t3","t4"]'}]}
    gleich(H.token_fuer(ev, "Boca Juniors"), "t1")
    alt = (H.SCHALTER, H.BUCH, H._client, H._gamma, H.kontostand, os.environ.get("POLY_PRIVATE_KEY"))
    tmp = Path(tempfile.mkdtemp())
    gesendet, kaeufe = [], []

    class C:
        def get_tick_size(self, t): return "0.01"
    antwort = [{"success": True, "orderID": "o1", "status": "matched", "makingAmount": "5", "takingAmount": "8.0645"}]

    def order(c, tok, betrag, grenze, v2=False):  # ohne py-clob-client (CI): nur die Übergabe prüfen
        kaeufe.append((tok, betrag, grenze, "FAK", v2))
        return antwort[0]
    alt_order = H._order_senden
    try:
        H._order_senden = order
        H.SCHALTER, H.BUCH = tmp / "h.json", tmp / "b.json"
        H._client, H._gamma = (lambda: C()), (lambda slug: ev)
        konto = [150.0]
        H.kontostand = lambda c: konto[0]
        os.environ["POLY_PRIVATE_KEY"] = "test"
        jetzt = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        pp = {"key": "arg-boc-gim-2026-12-01", "seite": "heim", "label": "Boca Juniors", "ask": 0.61, "anpfiff": "2026-12-01T23:30:00Z"}
        m = {"spiel": "Boca – Gimnasia", "auswahl": "Boca", "quote": 1.66, "live": False}
        assert H.kaufen(pp, m, jetzt) is None, "ohne handel.json aus"
        H.SCHALTER.write_text(json.dumps({"an": True, "ab": "2026-12-02T00:00:00+00:00"}))
        assert H.kaufen(pp, m, jetzt) is None, "vor Startdatum"
        H.SCHALTER.write_text(json.dumps({"an": True}))
        e = H.kaufen(pp, m, jetzt, melden=gesendet.append, buch_eintragen=gesendet.append)
        gleich(e["status"], "gekauft"); gleich(kaeufe[0][:3], ("t1", 5.0, 0.62)); assert "FAK" in kaeufe[0][3]
        assert kaeufe[0][4] is False and not e.get("v2"), "alter Markt bleibt Token-Order"
        assert abs(e["quote"] - 1.613) < 0.01 and any(isinstance(x, dict) and x.get("art") == "polyEcht" for x in gesendet)
        assert H.kaufen(pp, m, jetzt) is None and len(kaeufe) == 1, "derselbe Tipp zweimal gekauft"
        konto[0] = 102.0
        e2 = H.kaufen({**pp, "key": "x-2026-12-01"}, m, jetzt, melden=gesendet.append)
        gleich(e2["status"], "stopp"); gleich(len(kaeufe), 1)
        konto[0] = 150.0
        antwort[0] = {"success": True, "orderID": "o2", "makingAmount": "0", "takingAmount": "0"}
        gleich(H.kaufen({**pp, "key": "y-2026-12-01"}, m, jetzt)["status"], "ausgelassen")
        # 01.12.: Live-Sport antwortet „delayed" (makingAmount 0) — Order wird nachgeschlagen statt als ausgelassen gewertet
        antwort[0] = {"success": True, "orderID": "o3", "status": "delayed", "makingAmount": "0", "takingAmount": "0"}
        C.get_order = lambda self, oid: {"status": "MATCHED", "size_matched": "8", "price": "0.62", "associate_trades": ["t9"]}
        C.get_trades = lambda self, p=None, only_first_page=False: [{"id": "t9", "size": "8.2", "price": "0.61"}]
        e3 = H.kaufen({**pp, "key": "d-2026-12-01"}, m, jetzt)
        gleich(e3["status"], "gekauft"); assert abs(e3["usd"] - 5.002) < 0.01 and abs(e3["quote"] - 1.639) < 0.01, e3
        # alter Eintrag „ausgelassen/delayed" wird nachgetragen
        b = json.loads(H.BUCH.read_text())
        b.append({"ts": "2026-12-01T12:35:59+00:00", "key": "alt-2026-12-01", "label": "Beijing", "spiel": "B – R", "askSignal": 0.61,
                  "orderId": "o0", "antwort": "delayed", "status": "ausgelassen", "fehler": "zum Grenzpreis nichts zu haben"})
        H.BUCH.write_text(json.dumps(b))
        nach = []
        gleich(H.nachholen(C(), buch_eintragen=nach.append), 1)
        x = [e for e in json.loads(H.BUCH.read_text()) if e.get("key") == "alt-2026-12-01"][0]
        assert x["status"] == "gekauft" and x["nachgeholt"] and nach and nach[0]["art"] == "polyEcht", x
        gleich(H.nachholen(C(), buch_eintragen=nach.append), 0)
        # 07.12.: V2-Markt → Kauf über die position_id, im Buch markiert
        ev["markets"][0].update({"version": "v2", "positionIds": '["p1","p2"]'})
        antwort[0] = {"success": True, "orderID": "o4", "status": "matched", "makingAmount": "5", "takingAmount": "8.0645"}
        e4 = H.kaufen({**pp, "key": "v2-2026-12-07"}, m, jetzt)
        gleich(e4["status"], "gekauft"); gleich(kaeufe[-1][0], "p1"); assert kaeufe[-1][4] is True and e4["v2"], kaeufe[-1]
        os.environ["POLY_HANDEL"] = "aus"
        assert H.kaufen({**pp, "key": "z-2026-12-01"}, m, jetzt) is None, "Notaus über Umgebung"
    finally:
        H.SCHALTER, H.BUCH, H._client, H._gamma, H.kontostand = alt[:5]
        H._order_senden = alt_order
        os.environ.pop("POLY_HANDEL", None)
        if alt[5] is None:
            os.environ.pop("POLY_PRIVATE_KEY", None)


@pruefe("Verlängerung: Endstand nach 90 Min (Boca – Gimnasia 0:0 n. 90, 1:0 n. V.) und Nachkorrektur im Buch")
def _():
    import verlaengerung as V
    import live_stats as L
    import bilanz
    from datetime import datetime, timezone
    jetzt = datetime(2026, 11, 30, 7, 0, tzinfo=timezone.utc)
    erg = {"36365852": {"h": "Boca Juniors", "a": "Gimnasia La Plata", "ko": "2026-11-29T23:30:00Z", "ht": [0, 0], "htSicher": True,
                        "zuletzt": [90, [0, 0]], "ft": [1, 0], "q": "results"},
           "1": {"h": "River Plate", "a": "Racing Club", "ko": "2026-11-29T21:00:00Z", "ft": [2, 1], "q": "results"}}
    fx = [{"teams": {"home": {"name": "Boca Juniors"}, "away": {"name": "Gimnasia L.P."}},
           "fixture": {"date": "2026-11-29T23:30:00+00:00", "status": {"short": "AET"}},
           "score": {"fulltime": {"home": 0, "away": 0}, "extratime": {"home": 1, "away": 0}}}]
    gleich(V.korrigieren(erg, fx, L.zuordnen, jetzt), ["36365852"])
    gleich(erg["36365852"]["ft"], [0, 0]); gleich(erg["1"]["ft"], [2, 1])
    alt = bilanz.ERGEBNISSE
    try:
        bilanz.ERGEBNISSE = Path(tempfile.mkdtemp()) / "e.json"
        bilanz.ERGEBNISSE.write_text(json.dumps(erg))
        b = {"id": "36365852", "art": "serie", "markt": "Match Odds", "auswahl": "Boca Juniors", "heim": "Boca Juniors",
             "gast": "Gimnasia La Plata", "anpfiff": "2026-11-29T23:30:00Z", "quote": 1.51, "status": "abgerechnet",
             "win": True, "r": 0.5, "ft": [1, 0], "ht": [0, 0]}
        bilanz.aktualisieren([b], jetzt)
        assert b["win"] is False and b["r"] == -1.0 and b.get("korrigiert"), "Boca nicht nachkorrigiert"
    finally:
        bilanz.ERGEBNISSE = alt


@pruefe("Wal/Profi: Remis vor Anpfiff ab 74 ¢ (Quote < 1,35) = vermutlich abgesagt → kein Push")
def _():
    import abgesagt as A
    from datetime import datetime, timezone
    assert _arten(_wal_daten([_setzen(26000, seite="Draw (FaZe vs. GOSH)", preis=0.62, jetzt=0.62, einstieg=0.62)])), "normales Remis bleibt"
    gleich(_arten(_wal_daten([_setzen(26000, seite="Draw (FaZe vs. GOSH)", preis=0.86, jetzt=0.86, einstieg=0.86)])), [], "Harrogate-Fall")
    assert _arten(_wal_daten([_setzen(26000, preis=0.80, jetzt=0.80, einstieg=0.80)])), "Favorit bei 80 ¢ ist kein Absage-Zeichen"
    jetzt = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    t = {"id": "h1", "heim": "Harrogate", "gast": "Yeovil", "anpfiff": "2026-11-28T15:00:00Z",
         "q": {"poly": {"preise": {"heim": 0.08, "remis": 0.86, "gast": 0.06}}}}
    assert "h1" in A.aus_poly([t], jetzt)


@pruefe("R48: Unter aus keiner Quelle ins Public (Lucas 05.12.)")
def _():
    import public
    for art, live in (("zufluss", False), ("serie", False), ("stake", False), ("stake", True), ("serie", True)):
        m = {"art": art, "live": live, "auswahl": "Under 2.5 Goals", "quote": 2.0, "liga": "French Ligue 2", "spiel": "Annecy – Laval"}
        assert not public.passt(m), (art, live)
    assert public.REGEL >= "R48"


@pruefe("Polymarket V2-Märkte: position_id statt Token, ExchangeV3-Signatur (Lucas 07.12.: Córdoba, Wisla Plock)")
def _():
    import sys, types
    import poly_handel as H
    # Gamma: version „v2" → positionIds am selben Index wie clobTokenIds; „v1"/fehlend → None
    ev = {"markets": [{"version": "v2", "clobTokenIds": '["a1", "a2"]', "positionIds": ["p1", "p2"]},
                      {"version": "v1", "clobTokenIds": '["b1", "b2"]'}]}
    gleich(H.v2_position(ev, "a2"), "p2"); gleich(H.v2_position(ev, "p1"), "p1")
    gleich(H.v2_position(ev, "b1"), None); gleich(H.v2_position({}, "a1"), None)
    gleich(H.v2_position({"markets": [{"clobTokenIds": '["a1"]', "positionIds": '["p1"]'}]}, "a1"), None)
    mods = {}
    if "py_clob_client_v2" not in sys.modules:
        m = types.ModuleType("py_clob_client_v2")
        m.MarketOrderArgs = lambda **k: k
        m.OrderType = types.SimpleNamespace(FAK="FAK")
        m.Side = types.SimpleNamespace(BUY="BUY")
        mods = {"py_clob_client_v2": m}
        sys.modules.update(mods)

    def feld(o, k):
        return o.get(k) if isinstance(o, dict) else getattr(o, k, None)
    try:
        class C:
            def __init__(self, fehler):
                self.aufrufe, self.fehler = [], fehler
            def create_and_post_market_order(self, order_args=None, options=None, order_type=None):
                self.aufrufe.append(order_args)
                if len(self.aufrufe) == 1 and self.fehler:
                    raise Exception(self.fehler)
                return {"status": "matched"}
        c = C(None)
        gleich(H._order_senden(c, "p2", 5.0, 0.55, v2=True), {"status": "matched"})
        assert feld(c.aufrufe[0], "position_id") == "p2" and not feld(c.aufrufe[0], "token_id"), c.aufrufe
        # Rückfall, falls Gamma das Feld nicht liefert: abgelehnte Signatur → einmal als V3-Order
        c = C("PolyApiException[status_code=400, error_message={'error': 'invalid POLY_PROXY signature'}]")
        gleich(H._order_senden(c, "t", 5.0, 0.55), {"status": "matched"})
        assert len(c.aufrufe) == 2 and feld(c.aufrufe[0], "token_id") == "t" and feld(c.aufrufe[1], "position_id") == "t"
        c = C("not enough balance")
        try:
            H._order_senden(c, "t", 5.0, 0.55)
            assert False, "anderer Fehler darf nicht wiederholt werden"
        except Exception as ex:
            assert "balance" in str(ex) and len(c.aufrufe) == 1
    finally:
        for k in mods:
            sys.modules.pop(k, None)


@pruefe("MM3: Angriffs-Bild nennt und bucht Über 2,5 bzw. 1,5 aufs ganze Spiel (Lucas 05.12.)")
def _():
    import push
    def bild(beine):
        return {"mmAngriff": [{"id": "x1", "heim": "Western Sydney", "gast": "Perth Glory", "liga": "A-League", "anpfiff": "2026-12-05T08:00:00Z",
                               "live": None, "team": "Western Sydney", "n": len(beine), "beine": beine}]}
    team = {"art": "team", "markt": "Match Odds", "auswahl": "Western Sydney", "quote": 1.68, "eur": 20000, "anteil": 87}
    u25 = {"art": "ueber", "markt": "Over/Under 2.5 Goals", "auswahl": "Over 2.5 Goals", "quote": 2.16, "eur": 5800, "anteil": 76}
    u15 = {"art": "ueber", "markt": "Over/Under 1.5 Goals", "auswahl": "Over 1.5 Goals", "quote": 1.41, "eur": 2100, "anteil": 83}
    hz = {"art": "ueber", "markt": "First Half Goals 1.5", "auswahl": "Over 1.5 Goals", "quote": 3.1, "eur": 2000, "anteil": 70}
    aus = list(push.mm2_push(bild([team, u15, u25])))
    au = [x for x in aus if x[3]["art"] == "mmAU"]
    assert len(au) == 1 and au[0][3]["auswahl"] == "Over 2.5 Goals" and au[0][3]["quote"] == 2.16, au
    assert "Tipp:" in aus[0][1] and "MM3" in aus[0][1]
    assert [x[3]["art"] for x in aus].count("mmA") == 1
    au = [x for x in push.mm2_push(bild([team, hz, u15])) if x[3]["art"] == "mmAU"]
    assert len(au) == 1 and au[0][3]["markt"] == "Over/Under 1.5 Goals", au
    aus = list(push.mm2_push(bild([team, hz, {**team, "markt": "Half Time"}])))
    assert not [x for x in aus if x[3]["art"] == "mmAU"] and "Tipp:" not in aus[0][1]


@pruefe("Statistik: ausführlicher Public-Block (Bilanz, Wochen, Aufteilung, letzte Tipps — Lucas 05.12.)")
def _():
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "function pubDetails(P)" in html and "const pubDetail = pubDetails(P);" in html and "getroffen – daneben" in html
    assert "Letzte 15 Tipps" in html and "Größter Rückgang" in html and "Verlauf der Public-Tipps" in html


@pruefe("Polymarket Über/Unter: Linie im More-Markets-Ereignis, Abrechnung über Endstand (Lucas 04.12.)")
def _():
    import poly_handel as H
    import bilanz
    ev = {"markets": [
        {"groupItemTitle": "1st Half O/U 2.5", "outcomes": json.dumps(["Over", "Under"]), "clobTokenIds": json.dumps(["h1", "h2"])},
        {"groupItemTitle": "Annecy O/U 2.5", "outcomes": json.dumps(["Over", "Under"]), "clobTokenIds": json.dumps(["t1", "t2"])},
        {"groupItemTitle": "O/U 2.5", "outcomes": json.dumps(["Over", "Under"]), "clobTokenIds": json.dumps(["o", "u"])},
        {"groupItemTitle": "O/U 3.5", "outcomes": json.dumps(["Over", "Under"]), "clobTokenIds": json.dumps(["o3", "u3"])}]}
    gleich(H.ou_token(ev, 2.5, "under"), "u"); gleich(H.ou_token(ev, 3.5, "over"), "o3"); gleich(H.ou_token(ev, 4.5, "over"), None)
    class B:
        def get_order_book(self, t):
            return {"asks": [{"price": "0.52", "size": "10"}, {"price": "0.49", "size": "5"}]}
    gleich(H.bester_ask(B(), "u"), 0.49)
    from datetime import datetime, timezone
    j = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    b = [{"art": "polyEcht", "id": "fl2-ann-lav-2026-12-04", "status": "offen", "quote": 2.0, "anpfiff": "2026-12-04T19:45:00Z",
          "ouLinie": 2.5, "ouSeite": "under", "heim": "Annecy", "gast": "Laval"}]
    bilanz.ou_abrechnen(b, j, erg={"1": {"h": "Annecy", "a": "Laval", "ko": "2026-12-04T19:45:00Z", "ft": [1, 1]}})
    assert b[0]["status"] == "abgerechnet" and b[0]["win"] and b[0]["r"] == 1.0, b
    src = (Path(__file__).resolve().parent.parent / "push.py").read_text(encoding="utf-8")
    assert '"ou": linie' in src and "not pp_.get(\"ou\")" in src


@pruefe("Telegram: Zeitüberschreitung nach dem Absenden gilt als gesendet (Bielefeld doppelt im Public, 04.12.)")
def _():
    import push
    import urllib.request
    alt = urllib.request.urlopen
    try:
        def zeit(*a, **k):
            raise TimeoutError("The read operation timed out")
        urllib.request.urlopen = zeit
        gleich(push.senden("t", "c", "x", link=False), -1)
        def kaputt(*a, **k):
            raise OSError("Connection refused")
        urllib.request.urlopen = kaputt
        gleich(push.senden("t", "c", "x", link=False), False)
    finally:
        urllib.request.urlopen = alt


@pruefe("Polymarket-Suche: Schreibweisen-tolerant, aber nie zwei nur ähnliche Teams (Al-Quadisiya 04.12.)")
def _():
    import push
    assert push._paar_gleich("Al Nassr", "Al-Quadisiya (KSA)", "Al Nassr Saudi Club", "Al Qadisiyah Saudi Club")
    assert not push._paar_gleich("Al Ahli", "Al Ain", "Al Ahli", "Al Ittihad")
    assert not push._paar_gleich("Al Hilal", "Al Fateh", "Al Hilal", "Al Fayha")
    assert not push._paar_gleich("Real Madrid", "Getafe", "Real Sociedad", "Getafe")
    assert push._team_aehnlich("Al-Quadisiya (KSA)", "Al Qadisiyah Saudi Club") and not push._team_aehnlich("Al Nassr", "Al Qadisiyah Saudi Club")
    src = (Path(__file__).resolve().parent.parent / "push.py").read_text(encoding="utf-8")
    assert "Polymarket nicht gekauft" in src


@pruefe("R47: E-Sport mit Tier-1-Team zählt als Top-5, Nachwuchs und Fußball unverändert (Lucas 02.12.)")
def _():
    import build
    assert build.poly_top5("cs2-vit-g2-2026-12-02", "Counter-Strike: Vitality vs G2 (BO3) - IEM")
    assert build.poly_top5("cs2-mglz-navi-2026-12-01", "TheMongolz", "Natus Vincere")
    assert not build.poly_top5("cs2-leo-spa-2026-12-01", "Leo Team vs Spirit Academy")
    assert not build.poly_top5("cs2-withou-mars-2026-11-30", "Without a Roof vs Marsborne")
    assert not build.poly_top5("el2-bar-rot-2026-12-01", "Liquid FC vs Barnet")           # Fußball: nur Liga zählt
    assert build.poly_top5("epl-ars-che-2026-12-02") and not build.poly_top5("isr-mac-hap-2026-12-02")
    html = (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text(encoding="utf-8")
    assert "D.esTier1Rx" in html and "POLY_TOP5_JS(o.markt)" not in html


@pruefe("X-Post: Halbzeit-Markt wird gekennzeichnet (Lucas 02.12.: Over 1.5 sah aus wie FT)")
def _():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "social"))
    import x_post as X
    gleich(X._mit_markt(X._en("Over 1.5 Goals"), "First Half Goals 1.5"), "1st half Over 1.5 goals")
    gleich(X._mit_markt(X._en("Over 2.5 Goals"), "Over/Under 2.5 Goals"), "Over 2.5 goals")
    gleich(X._mit_markt("Barcelona", "Half Time"), "1st half Barcelona")
    gleich(X._mit_markt("Draw/Barcelona", "Half Time/Full Time"), "Draw/Barcelona (Half Time/Full Time)")
    gleich(X._mit_markt("Barcelona", "Match Odds"), "Barcelona")


@pruefe("Public live: Druck-Stand mit mehr Toren schlägt veralteten Betfair-Stand (Beijing Guoan 01.12. void)")
def _():
    import bilanz
    b = [{"art": "public", "heim": "Beijing Guoan", "gast": "Ratchaburi", "ts": "2026-12-01T12:35:59+00:00", "status": "offen", "r": None}]
    b.append({"art": "polyEcht", "id": "acle-bjg-rat-2026-12-01", "spiel": "Beijing Guoan – Ratchaburi", "heim": "Beijing Guoan",
              "gast": "Ratchaburi", "ts": "2026-12-01T12:35:59+00:00", "status": "offen", "r": None})
    bilanz.manuell_void(b)
    assert b[0].get("void") and b[0]["status"] == "nicht abrechenbar", b
    assert not b[1].get("void"), "echter Kauf darf nicht void werden"
    b[1].update({"status": "nicht abrechenbar", "void": True, "voidManuell": True, "voidGrund": "Tor fiel vor dem Push (Betfair-Stand veraltet)"})
    bilanz.manuell_void(b)
    assert b[1]["status"] == "offen" and not b[1]["void"], "schon gesetztes Void beim echten Kauf nicht zurückgenommen"
    src = (Path(__file__).resolve().parent.parent / "push.py").read_text(encoding="utf-8")
    assert 'for _x in (d.get("druck") or {}).get("spiele") or []:' in src and "sum(_st) > sum(_bf)" in src


@pruefe("Linien-Call ohne Lay-Quoten (Lucas 01.12. Kürzen: Spanne ausgewertet, spart ~13k Credits pro Tag)")
def _():
    src = (Path(__file__).resolve().parent.parent / "pinnacle_konsens.py").read_text(encoding="utf-8")
    url = src.split("def fetch_linien", 1)[1].split("url = (", 1)[1].split("try:", 1)[0]
    assert "h2h_lay" not in url and "smarkets" not in url and "bookmakers=pinnacle&" in url, "Lay-Abruf wieder drin"


@pruefe("Monatsrückblick: Summe, Yield, Höchste Quoten ohne Über 0,5 (Lucas 01.12.)")
def _():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "social"))
    import grafik
    sig = [{"zeit": "2026-11-03T18:00", "spiel": "A – B", "auswahl": "A", "quote": 2.5, "r": 1.5, "w": 1, "live": True},
           {"zeit": "2026-11-04T18:00", "spiel": "C – D", "auswahl": "Over 0.5 Goals", "quote": 2.9, "r": 1.9, "w": 1, "live": True},
           {"zeit": "2026-11-05T18:00", "spiel": "E – F", "auswahl": "E", "quote": 1.8, "r": -1, "w": 0},
           {"zeit": "2026-11-06T18:00", "spiel": "G – H", "auswahl": "G", "quote": 1.8, "r": None, "w": None}]
    h = grafik.monat(2026, 11, sig)
    assert "Der November im Kanal" in h and "+2,4" in h and "bei 3 Signalen" in h and "2,50" in h and "2,90" not in h, "Monatsgrafik falsch"


@pruefe("Wächter Wallet-Wertung: ruhige Nacht ohne Auflösungen ist kein Alarm (Fehlalarm 01.12.)")
def _():
    import push
    j = push.JETZT
    g = lambda e: [{"ts": (j - timedelta(minutes=5 * i)).isoformat(), "entschieden": e if i % 10 == 0 else 0, "gewertet": 0} for i in range(80)]  # noqa: E731
    assert "pmWertung" not in push.inhalt_pruefen({"polyGesund": g(0) + []}), "Nacht ohne Auflösungen darf nicht alarmieren"
    assert "pmWertung" not in push.inhalt_pruefen({"polyGesund": g(1)})
    assert "pmWertung" in push.inhalt_pruefen({"polyGesund": g(2)}), "16 Auflösungen ohne Wertung muss alarmieren"


@pruefe("Wächter Live-Statistik: Ligen ohne API-Statistik lösen keinen Alarm aus")
def _():
    import push
    live = [{"id": str(i), "liga": "Indonesian Super League", "live": {"min": 50}} for i in range(10)]
    d = {"radar": {"spiele": live}, "liveStats": {}, "liveStatsInfo": {"ligenMitStat": ["Austrian Erste Liga", "German Bundesliga 2"]}}
    assert "lsLeer" not in push.inhalt_pruefen(d)
    d["radar"]["spiele"] = live + [{"id": f"a{i}", "liga": "German Bundesliga 2", "live": {"min": 30}} for i in range(3)]
    assert "lsLeer" in push.inhalt_pruefen(d)


@pruefe("Public: ein Spiel über Mitternacht kommt nicht zweimal (Philadelphia 23:08 / 00:13)")
def _():
    import public
    from datetime import datetime, timezone
    alt = public.STAND
    try:
        public.STAND = Path(tempfile.mkdtemp()) / "p.json"
        abend = datetime(2026, 11, 28, 22, 8, tzinfo=timezone.utc)          # 23:08 Wien
        s = public.laden(abend)
        public._merken(s, "Philadelphia – New England Revolution", abend)
        public.speichern(s)
        nacht = datetime(2026, 11, 28, 23, 13, tzinfo=timezone.utc)         # 00:13 Wien, neuer Tag
        s2 = public.laden(nacht)
        assert public._schon(s2, "Philadelphia – New England Revolution"), "nach Mitternacht vergessen"
        assert not public._schon(public.laden(datetime(2026, 11, 29, 23, 0, tzinfo=timezone.utc)), "Philadelphia – New England Revolution"), "nach 24 h wieder frei"
    finally:
        public.STAND = alt


@pruefe("Public R43: Polymarket-Dauerzufluss Top-5 nicht in den Kanal")
def _():
    import public
    m = {"art": "pserie", "quote": 2.08, "liga": "Serie A", "live": True, "spiel": "Torino – SS Lazio",
         "auswahl": "SS Lazio", "auswahlRoh": "SS Lazio", "stand": [0, 0], "minute": 30}
    assert public.passt(m), "kleine/andere Liga bleibt erlaubt"
    assert not public.passt({**m, "top5": True}), "R43"


@pruefe("Public R42: live Geld auf das führende Team geht nicht in den Kanal")
def _():
    import public
    m = {"art": "serie", "quote": 1.9, "liga": "UEFA Champions League", "live": True, "spiel": "Olympiakos – AC Milan",
         "auswahl": "Olympiakos", "stand": [1, 1], "minute": 60}
    assert public.passt(m), "gleich-Stand muss erlaubt bleiben"
    assert not public.passt({**m, "stand": [2, 1]}), "R42: Olympiakos führt 2:1"
    assert public.passt({**m, "stand": [1, 2]}), "hinten bleibt erlaubt"
    assert public.passt({**m, "live": False, "stand": None}), "vor Anpfiff unberührt"


@pruefe("Ecken-Welle: nächstes Tor wird mitgeschrieben")
def _():
    import live_stats as L
    alt = L.WELLE
    try:
        L.WELLE = Path(tempfile.mkdtemp()) / "w.json"
        b = {"id": "1", "heim": "A", "gast": "B", "liga": "x", "seite": "heim", "min": 59, "stand": [1, 2], "lage": "hinten", "n": 6,
             "eckAn": [8, 0], "eckLetzt": [8, 0], "mLetzt": 59, "naechste": None, "ts": L.JETZT.isoformat(),
             "tsLetzt": L.JETZT.isoformat(), "status": "offen", "win": None, "regel": 1}
        L.WELLE.write_text(json.dumps({"liste": [b], "zuletzt": {}}))
        cache = {"1": {"ts": L.JETZT.isoformat(), "verlauf": [{"m": 66, "st": [2, 2], "eck": [9, 0], "xg": [1.8, 1.2], "at": [8, 2], "echt": True}]}}
        L.welle_buch({"radar": {"spiele": []}}, cache, {"1"}, [])
        gleich(json.loads(L.WELLE.read_text())["liste"][0].get("tor"), "eigen", "Ausgleich nach Welle = eigenes Tor")
    finally:
        L.WELLE = alt


@pruefe("Druck D8/D9: hinten mit einem Tor kühlt nicht ab, xG ohne Schuss halb")
def _():
    import live_stats as L
    def v(m, st, xg, at, eck, sch):
        return {"m": m, "st": st, "xg": xg, "at": at, "eck": eck, "sch": sch, "echt": True}
    # Union SG – Lech 26.11.: Anschlusstor 54', danach weiter Druck
    union = {"verlauf": [v(43, [0, 2], [1.34, 0.96], [5, 2], [2, 0], [9, 5]), v(49, [0, 2], [1.36, 1.16], [5, 2], [4, 0], [10, 5]),
                         v(54, [1, 2], [1.45, 1.16], [7, 2], [6, 0], [12, 5]), v(59, [1, 2], [1.56, 1.16], [7, 2], [8, 0], [12, 5])]}
    r = L.druck_von(union)
    assert r["seite"] == "heim" and r["index"] >= 50, f"D8: Union nur {r['index']}"
    # 1:3 hinten → D6 gilt weiter (Abkühlen)
    union3 = {"verlauf": [{**x, "st": [x["st"][0], 3]} for x in union["verlauf"]]}
    assert L.druck_von(union3)["teams"]["heim"]["index"] < r["teams"]["heim"]["index"]
    # Jablonec – Lugano: xG-Sprung ohne Schuss
    jab = {"verlauf": [v(45, [0, 0], [0.27, 0.27], [0, 0], [2, 0], [7, 5]), v(50, [0, 0], [0.66, 0.31], [0, 1], [2, 0], [7, 6]),
                       v(60, [0, 0], [0.66, 0.39], [0, 1], [3, 1], [7, 7])]}
    j = L.druck_von(jab)["teams"]["heim"]
    mit_schuss = L.druck_von({"verlauf": [{**x, "sch": [x["sch"][0] + (1 if x["m"] >= 50 else 0), x["sch"][1]]} for x in jab["verlauf"]]})["teams"]["heim"]
    assert j["index"] < mit_schuss["index"], "D9: xG ohne Schuss nicht gedämpft"
    # fehlende Schussdaten dämpfen nicht
    ohne = L.druck_von({"verlauf": [{**x, "sch": [None, None], "at": [None, None]} for x in jab["verlauf"]]})["teams"]["heim"]
    assert ohne["index"] == mit_schuss["index"]


@pruefe("Python: kein Code im Kommentar verschluckt (24.11.: Poly-Märkte fehlten zwei Tage)")
def _():
    import io, tokenize
    muster = re.compile(r'"\w+":\s*[a-z_][\w\.]*(\[|\(|,|$)')
    for p in list(WURZEL.glob("*.py")) + list((WURZEL / "stake").glob("*.py")) + list((WURZEL / "social").glob("*.py")):
        for t in tokenize.generate_tokens(io.StringIO(p.read_text(encoding="utf-8")).readline):
            if t.type == tokenize.COMMENT and len(muster.findall(t.string)) >= 2:
                raise AssertionError(f"{p.name}:{t.start[0]} Code im Kommentar: {t.string[:80]}")
    import ast
    baum = ast.parse((WURZEL / "build.py").read_text(encoding="utf-8"))
    fn = next(n for n in baum.body if isinstance(n, ast.FunctionDef) and n.name == "poly")
    ret = [n for n in ast.walk(fn) if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict)][-1]
    keys = {k.value for k in ret.value.keys if isinstance(k, ast.Constant)}
    fehlt = {"maerkte", "profiStand", "liveWallets", "gewinnListen", "walPushes", "setzen", "profis"} - keys
    assert not fehlt, f"build.poly liefert nicht: {sorted(fehlt)}"
    import push
    assert "pmFelder" in push.inhalt_pruefen({"poly": {"wallets": [{"wallet": "0x1"}]}}), "Wächter merkt fehlende Poly-Felder nicht"
    assert "pmFelder" not in push.inhalt_pruefen({"poly": {"wallets": [{"wallet": "0x1"}], "setzen": [], "maerkte": [], "walPushes": []}})


if __name__ == "__main__":
    print(f"Selbstprüfung: {len(FEHLER)} Fehler" if FEHLER else "Selbstprüfung: alles in Ordnung")
    sys.exit(1 if FEHLER else 0)
