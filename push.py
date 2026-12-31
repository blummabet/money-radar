#!/usr/bin/env python3
"""
push.py — Pushes in den Test-Channel (Lucas, 17.10.2026).

Liest die gerade gebaute site/data.json und schickt nur, was NEU ist, an TELEGRAM_TEST_CHAT_ID.
Vier Arten, von Lucas gewählt: Frischer Zufluss (Betfair), HZ 0:0, belegte Wale (Polymarket),
Stake-Burst. Was schon gesendet wurde, steht in .push_state/gesehen.json — die Datei lebt im
GitHub-Actions-Cache, nicht im Repo (keine Daten-Commits).

Erster Lauf ohne Gedächtnis: alles Aktuelle wird nur als gesehen markiert, nichts gesendet —
sonst kommt eine Flut alter Meldungen.

Aufruf:  python3 push.py            (sendet, wenn TELEGRAM_TOKEN + TELEGRAM_TEST_CHAT_ID gesetzt)
         python3 push.py --trocken  (zeigt nur, was gesendet würde)
"""
from __future__ import annotations

import html
import json
import os
import sys
import re
import urllib.parse
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import abgesagt
import public as pubmod

BASIS = Path(__file__).resolve().parent
DATEN = BASIS / "site" / "data.json"
STAND = BASIS / ".push_state" / "gesehen.json"
SEITE = "https://blummabet.github.io/money-radar/"
JETZT = datetime.now(timezone.utc)

# Lucas 17.10.: Schwellen getrennt nach Top-5 und Rest, sonst kommt zu viel. Geeicht an 3,5 Tagen
# Betfair-Historie (größter Sieg-Markt-Zuwachs je Spiel): in den Top-5 kommen fast in JEDEM Spiel
# 50–100k in 30 Min dazu, im Rest liegt die Mitte bei unter 3k vor Anpfiff und ~2,4k live.
# Gezählt wird hier nur das Geld auf EINE Auswahl mit mind. 65 % des neuen Geldes im Markt.
SCHWELLE = {                  # (vor Anpfiff in 30 Min, live in 15 Min)
    True:  (50000, 100000),   # Top-5
    False: (10000, 15000),    # alle anderen Ligen
}
ZUFLUSS_MIN_EUR = SCHWELLE[False][0]
ZUFLUSS_PAUSE_H = 6          # dasselbe Spiel + dieselbe Seite höchstens alle 6 h
FRISCH_MIN = 45              # HZ/Stake-Meldungen, die älter sind, gelten als verpasst und werden nicht nachgeschickt
# Regel W7 (24.11., Lucas zu „$1,5k auf Team Yandex": „solche Beträge sind halt wirklich nichts Besonderes"):
# Wal-Einstieg ab $5k (Top-5 $10k) — oder ab der Hälfte davon, wenn es mindestens 3× sein üblicher Einsatz ist.
WAL_MIN_USD = 5000
WAL_STARK_FAKTOR = 3.0
# Regel W9 (24.11., Lucas zu „JabJabich · Sport-Profi Nr. 101 von 130": „macht es echt Sinn, über 100 Wallets zu
# posten? Sollten wir da nicht strenger sein?"): Wal-Pushes von Sport-Profis nur noch von Top-Profis — Untergrenze der
# Rendite ≥ 3 % und ≥ 100 Wetten (24.11.: 48 von 130). Die übrigen still als „walProfiB".
W9_MIN_UG, W9_MIN_N = 3.0, 100
W11_MIN_USD = 1000           # W11: Top-Profi ab 3× eigenem Schnitt, aber nie unter $1.000
STAKE_BF_ANTEIL, STAKE_USD_EUR = 0.05, 0.92    # Regel S7 (22.11.): Spiel-Burst/Top 5 erst ab 5 % des Betfair-Volumens
# Regel KS1 (09.12.): große Stake-Einzelwette (Vorauswahl build.stake_ks1) in einem KLEINEN Spiel — klein heißt: auf Betfair
# liegen auf genau diesem Spiel unter €30k, und der Einsatz ist mindestens halb so groß wie dieses ganze Betfair-Geld.
KS1_SPIEL_MAX, KS1_ANTEIL = 30000, 0.5
# Regel KS2 (Lucas 09.12. 13:37, Ratchaburi – Manila Digger: Push in der 35. bei 1:0 für eine Wette aus der 18. bei 0:0 auf
# HZ Über 0,5 — „wie kann sowas kommen, wenn das Tor schon längst gefallen ist?"): live höchstens 12 Min alt, und ist seit der
# Wette ein Tor gefallen (oder fiel eins um die Wettzeit), weder Push noch Buchung — der Tipp ist dann kein Tipp mehr.
KS2_LIVE_ALTER_MIN = 12
STAKE_TOP5_MIN_USD = 50000   # Regel ST5 (12.11.)
STAKE_ES_TIER1 = re.compile(r"\b(blast|iem|intel extreme|pgl|esl pro league|esl one|major|starladder|perfect world|"
                            r"the international|riyadh|esports world cup|ewc|worlds|world championship|msi|vct|champions tour|masters)\b", re.I)  # Regel ST6
# 16.11. (Regel-Durchsicht): „worlds" griff nicht, Stake nennt die LoL-WM „World Championship" — Gen.G – Bilibili (14.11.)
# und T1 (09.11.) kamen deshalb durch. Gemeint war sie von Anfang an.
STAKE_TOP5_EINDEUTIG = {"UEFA Champions League", "UEFA Nations League", "LaLiga", "Ligue 1"}
WAL_MIN_USD_TOP5 = 10000     # W7 (24.11.): vorher 3000 — in den Top-5 sind ein paar Tausend Alltag
WAL_MIN_FAKTOR = 0.25        # Wal-Regel 2 (06.11.): mindestens ¼ des üblichen Einsatzes
MAX_JE_LAUF = 12             # Notbremse gegen Spam
SERIE_NEU_ANTEIL, SERIE_NEU_MIN = 0.5, 5000   # Regel S6 (19.11.): weitere Stufe nur mit ≥ 50 % neuem Geld seit dem letzten Push
SERIE_GELD = BASIS / ".push_state" / "serie_geld.json"
# 23.11. Regel AW1 (Lucas: „Live-Zufluss und Dauerzufluss — indirekt dasselbe … ja, als Antwort in Telegram drauf"):
# kommt binnen 15 Min der jeweils andere der beiden Pushes zum selben Spiel + Markt + Auswahl, geht keine zweite volle
# Karte raus, sondern eine Kurzzeile als Antwort auf die erste. Gebucht wird unverändert (beide Signale einzeln).
ANTWORT = BASIS / ".push_state" / "antwort.json"
AW_MIN = 15
# 24.11. Regel W8 „Wal-Streit" (Lucas zu FaZe – GOSH: zwei Wal-Pushes, entgegengesetzt — „die Info bringt mir zum Wetten
# wenig, außer dass ich nichts mache"): hält belegtes Geld auf den anderen Seiten mindestens die Hälfte des Einsatzes,
# kein Wal-Push (still „walStreit"). Kommt ein Gegen-Wal, nachdem schon ein Wal-Push zu dem Markt raus ist, geht keine
# zweite Karte raus, sondern eine Kurzzeile als Antwort auf den ersten Push. Rückblick 20.11. (E-Sport): mit Gegen-Wal
# 149 von 278 Wal-Pushes, ±0 % ROI.
WAL_MIDS = BASIS / ".push_state" / "wal_mids.json"
W8_ANTEIL = 0.5


def _serie_basis(key):
    """Schlüssel einer Serie ohne die Stufe: se|id|markt|auswahl[|stand], ps|id|auswahl, ss|id|markt|auswahl. REIN."""
    t = key.split("|")
    if t[0] == "ps":
        return "|".join(t[:3])
    return "|".join(t[:4] + t[5:])


SERIE_ABSTAND_MIN = 30       # Lucas 18.10. (Igdir 7× und 8× im 5-Min-Abstand): dieselbe Serie frühestens nach 30 Min wieder


def ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def e(t) -> str:
    return html.escape(str(t if t is not None else ""), quote=False)


def flagge(cc) -> str:
    cc = str(cc or "").upper()
    if cc == "UK":
        cc = "GB"
    if len(cc) == 2 and cc.isalpha():
        return "".join(chr(0x1F1E6 + ord(c) - 65) for c in cc) + " "
    return ""


def q2(v) -> str:
    return "–" if v is None else f"{float(v):.2f}".replace(".", ",")


def geld(v, z="€") -> str:
    if v is None:
        return "–"
    a = abs(float(v))
    if a >= 1e6:
        return f"{z}{a / 1e6:.1f}".replace(".", ",") + " Mio"
    if a >= 1e4:
        return f"{z}{round(a / 1e3)}k"
    if a >= 1e3:
        return f"{z}{a / 1e3:.1f}k".replace(".", ",")
    return f"{z}{round(a)}"


def anpfiff(iso) -> str:
    k = ts(iso)
    if not k:
        return ""
    m = round((k - JETZT).total_seconds() / 60)
    if m <= 0:
        return "läuft"
    if m < 60:
        return f"Anpfiff in {m} Min"
    wien = k.astimezone(ZoneInfo("Europe/Vienna"))
    return f"Anpfiff {wien:%H:%M}" if m < 18 * 60 else f"Anpfiff {wien:%d.%m. %H:%M}"


def remis(n) -> str:
    return "Remis" if str(n or "").lower().startswith(("the draw", "draw")) else str(n or "")


# ── die vier Arten ───────────────────────────────────────────────────────────────
def _auswahl_de(n):
    import re as _re
    m = _re.match(r"^(Over|Under) (\d+)\.5( Goals)?$", str(n or ""))
    if m:
        return f"{'Über' if m.group(1) == 'Over' else 'Unter'} {m.group(2)},5"
    return {"The Draw": "Remis", "Yes": "Ja", "No": "Nein"}.get(n, n)


def _markt_de(n):
    import re as _re
    n = str(n or "")
    m = _re.match(r"^Over/Under (\d)\.5 Goals$", n) or _re.match(r"^First Half Goals (\d)\.5$", n)
    if m:
        return ("HZ-Tore " if n.startswith("First") else "Über/Unter ") + f"{m.group(1)},5"
    return {"Match Odds": "Sieg-Markt", "Both teams to Score?": "Beide treffen", "Half Time": "HZ-Sieger",
            "Correct Score": "Ergebnis", "Half Time Score": "HZ-Ergebnis"}.get(n, n)


def pinnacle_zeile(d, z, fl):
    """Lucas 17.10.: „Pinnacle in die Push, sofern die Ligen Pini auch haben". Nur für den Sieg-Markt
    (Pinnacle-Quoten haben wir nur als 1X2). Wahrscheinlichkeit rauf = Quote fällt = zieht mit dem Geld."""
    if fl.get("markt") != "Match Odds":
        return ""
    p = next((x for x in d.get("pinnAlle") or [] if str(x.get("id")) == str(z.get("id"))), None)
    if not p:
        return ""
    a = str(fl.get("auswahl") or "")
    name = "Remis" if a.lower() in ("the draw", "draw") else a
    o = next((x for x in p.get("ausgaenge") or [] if x.get("name") == name), None)
    if not o or not o.get("quote"):
        return ""
    k = o.get("kurve") or []
    pp30 = round(k[-1] - k[-7], 1) if len(k) >= 7 else (round(k[-1] - k[0], 1) if len(k) >= 2 else None)
    if pp30 is None or abs(pp30) < 0.5:
        wie = "ruhig"
    elif pp30 > 0:
        wie = f"zieht mit ✅ ({pp30:+.1f} pp in 30 Min)".replace(".", ",")
    else:
        wie = f"geht dagegen ⚠️ ({pp30:+.1f} pp in 30 Min)".replace(".", ",")
    vorher = f", seit Beginn {q2(o['vorher'])} → {q2(o['quote'])}" if o.get("vorher") and abs((o.get("pp") or 0)) >= 0.5 else ""
    return f"📌 Pinnacle {q2(o['quote'])}: {wie}{vorher}\n"


def _beleg(art, z, fl, live=False):
    return {"art": art, "id": str(z.get("id")), "heim": z.get("heim"), "gast": z.get("gast"), "liga": z.get("liga"),
            "anpfiff": z.get("anpfiff"), "top5": bool(z.get("top5")), "live": live,
            "markt": fl.get("markt"), "auswahl": fl.get("auswahl"), "quote": fl.get("quote"), "eur": fl.get("eur")}


GD_ARTEN = ("serie", "live", "zufluss")


def druck_merken(d, b):
    """30.11. Messung GD1 (Lucas: „ein Team, das drückt und statistisch überlegen ist … dass das im Minus ist, kann ich mir
    schwer vorstellen"): bei jedem Betfair-Live-Push den Druck-Index beider Teams im Moment des Pushes mitschreiben.
    druckAus = Index der gespielten Seite (Sieg-Markt) bzw. der höhere beider Teams (Tor-Linien). REIN bis auf b."""
    if not b or b.get("art") not in GD_ARTEN or not b.get("live"):
        return
    sp = next((x for x in ((d.get("druck") or {}).get("spiele") or []) if str(x.get("id")) == str(b.get("id"))), None)
    if not sp or not isinstance(sp.get("teams"), dict):
        return
    ih = (sp["teams"].get("heim") or {}).get("index")
    ig = (sp["teams"].get("gast") or {}).get("index")
    if not isinstance(ih, (int, float)) or not isinstance(ig, (int, float)):
        return
    b["druckH"], b["druckG"] = int(ih), int(ig)
    a = str(b.get("auswahl") or "")
    if "Match Odds" in str(b.get("markt") or "") and a in (b.get("heim"), b.get("gast")):
        b["druckAus"], b["druckGeg"] = (int(ih), int(ig)) if a == b.get("heim") else (int(ig), int(ih))
    elif re.match(r"(?i)^(over|under|über|unter)\b", a):
        b["druckAus"] = int(max(ih, ig))


def _pbalken(pct):
    n = max(0, min(10, round((pct or 0) / 10)))
    return "▰" * n + "▱" * (10 - n)


def _dauer(mn):
    mn = int(mn or 0)
    return f"{mn} Min" if mn < 90 else f"{round(mn / 60)} Std."


def _live_von(d, sid):
    sp = next((x for x in (d.get("radar") or {}).get("spiele") or [] if str(x.get("id")) == str(sid)), None) or {}
    lv = sp.get("live") or {}
    return lv.get("min"), lv.get("stand")


def _mit(pub, eur=None, n=None):
    """02.11. (Public-Regel 4): Zahlen, nach denen der Topf die Kandidaten bewertet — Geld (€ bzw. $) und Kettenlänge."""
    if pub:
        pub["eur"] = float(eur) if isinstance(eur, (int, float)) else None
        pub["n"] = n
    return pub


def _pub(art, spiel, liga, quote, auswahl, *, roh=None, markt=None, anpfiff=None, live=False, minute=None, stand=None,
         sport=None, betrag=None, gruende=()):
    """Lucas 31.10.: Daten für die Public-Fassung (public.py) — nur das, was dort steht."""
    return {"art": art, "spiel": spiel, "liga": liga, "quote": quote, "auswahl": auswahl, "auswahlRoh": roh,
            "markt": None if markt in (None, "", "Match Odds", "Sieg-Markt") or str(markt).startswith("Über/Unter")
            else "1. Halbzeit" if str(markt).startswith("HZ-Tore") else markt, "anpfiff": anpfiff,
            "live": bool(live), "minute": minute, "stand": stand, "sport": sport, "betrag": betrag, "gruende": list(gruende)}


POLY_SCHATTEN_AB = "2026-11-09"
_TEAM_WEG = re.compile(r"\b(fc|cf|sc|ac|afc|cd|ca|fk|sk|bk|if|club|de|the|u\d\d)\b")


def _tn(x):
    x = _TEAM_WEG.sub(" ", str(x or "").lower())
    return re.sub(r"[^a-z0-9]", "", x)


def _team_gleich(a, b):
    a, b = _tn(_flach(a)), _tn(_flach(b))
    return bool(a and b) and (a in b or b in a or a[:5] == b[:5])


# 10.12. (Lucas: FC Copenhagen – Lugano kam im Public, auf Polymarket nicht gekauft — dort heißt es „FC København"):
# Städte, die Betfair englisch und Polymarket in der Landessprache schreiben (oder umgekehrt). Vor dem Vergleich
# werden Akzente/ø/æ/ß abgeflacht und diese Namen auf eine Form gebracht.
_STADT = {"kobenhavn": "copenhagen", "koebenhavn": "copenhagen", "munchen": "munich", "muenchen": "munich",
          "koln": "cologne", "koeln": "cologne", "praha": "prague", "beograd": "belgrade", "bucuresti": "bucharest",
          "kyiv": "kiev", "kijev": "kiev", "lisboa": "lisbon", "sevilla": "seville", "torino": "turin", "roma": "rome",
          "milano": "milan", "napoli": "naples", "moskva": "moscow", "athina": "athens", "zurich": "zurich",
          "geneve": "geneva", "wien": "vienna", "warszawa": "warsaw", "krakow": "cracow", "goteborg": "gothenburg",
          "malmo": "malmo", "bruxelles": "brussels", "brussel": "brussels", "antwerpen": "antwerp", "den haag": "the hague",
          "sankt": "saint", "st": "saint", "sporting cp": "sporting lisbon"}


def _flach(x):
    """Akzente und Sonderbuchstaben weg (ø → o, æ → ae, ß → ss), Städtenamen vereinheitlicht. REIN."""
    import unicodedata
    x = str(x or "").lower().replace("ø", "o").replace("æ", "ae").replace("ß", "ss").replace("đ", "d").replace("ł", "l")
    x = __import__("namen").ascii_flach(x)
    for k, v in _STADT.items():
        x = re.sub(rf"\b{re.escape(k)}\b", v, x)
    return x


def _team_aehnlich(a, b):
    """04.12. (Al Nassr – Al-Quadisiya (KSA) fand „Al Qadisiyah Saudi Club" nicht): Schreibweisen-tolerant — Länderzusatz,
    „Saudi Club", führendes Al/El weg, dann Ähnlichkeit ≥ 0,85. Nur zusammen mit einem exakt passenden zweiten Team."""
    import difflib

    def n(x):
        x = re.sub(r"\((ksa|uae|qat|egy|kuw|bhr|omn|w|u\d+)\)", "", _flach(x))
        x = re.sub(r"\b(saudi club|club|fc|sc|cf|ac)\b", "", x)
        x = re.sub(r"^\s*(al|el)[\s-]+", "", x.strip())
        return re.sub(r"[^a-z0-9]", "", x)
    a_, b_ = n(a), n(b)
    return bool(a_ and b_) and (_team_gleich(a, b) or difflib.SequenceMatcher(None, a_, b_).ratio() >= 0.85)


def _paar_gleich(h, g, eh, eg):
    """Beide exakt, oder eins exakt und das andere ähnlich."""
    return ((_team_gleich(h, eh) and _team_aehnlich(g, eg)) or (_team_aehnlich(h, eh) and _team_gleich(g, eg)))


def _poly_token(ev, auswahl):
    """Gamma-Ereignis + Auswahl aus poly_fluss („Young27" oder „gegen Young27") → CLOB-Token dieser Seite oder None. REIN."""
    import poly_markt
    a = str(auswahl or "").strip().lower()
    if not a.startswith("gegen "):
        return next((str(o["token"]) for o in poly_markt.ausgaenge(ev or {})
                     if str(o.get("label") or "").strip().lower() == a and o.get("token")), None)
    for m in (ev or {}).get("markets") or []:
        if str(m.get("groupItemTitle") or "").strip().lower() != a[6:]:
            continue
        try:
            namen, tok = json.loads(m.get("outcomes") or "[]"), json.loads(m.get("clobTokenIds") or "[]")
            return str(tok[[str(n).lower() for n in namen].index("no")])
        except (ValueError, IndexError, TypeError):
            return None
    return None


def poly_frisch(x, hole=None, buch=None):
    """26.12. (Lucas, LUNTIKI – Young27: „kann sein, dass um 15 Uhr die Quote schon mieser war"): die Preise kommen vom letzten
    Polymarket-Lauf und sind beim Push bis zu ~6 Min alt. Der Tipp ging mit 1,56 raus, da stand der Markt schon bei 88 ¢
    (1,13), fünf Minuten später war das Spiel aus. Darum live direkt vor dem Senden den echten Kaufpreis (bester Ask) holen.
    Keine neue Regel: Die bestehende Mindestquote gilt damit für die JETZIGE Quote. Kein Verkäufer mehr da oder ab 98,5 ¢ =
    Spiel entschieden → kein Tipp. Klappt der Abruf nicht, bleibt der alte Preis."""
    if not x.get("live") or not x.get("quote") or x["quote"] < SERIE_PUSH_MIN_QUOTE:
        return x
    if hole is None:
        if not os.environ.get("GITHUB_ACTIONS"):
            return x
        import poly_markt
        hole = lambda slug: (poly_markt._get(f"https://gamma-api.polymarket.com/events?slug={urllib.parse.quote(slug)}") or [None])[0]  # noqa: E731
        buch = lambda t: (poly_markt._post(poly_markt.CLOB_BUECHER, [{"token_id": t}]) or [None])[0]  # noqa: E731
    try:
        tok = _poly_token(hole(str(x["id"])), x.get("auswahl"))
        b = buch(tok) if tok else None
        if not isinstance(b, dict) or "asks" not in b:
            print(f"  poly-frisch: {x['id']} kein Buch, alter Preis {x.get('preis')}")
            return x
        asks = [float(a["price"]) for a in b["asks"] or []]
    except Exception as exc:  # noqa: BLE001
        print(f"  poly-frisch: {x.get('id')} {type(exc).__name__}, alter Preis {x.get('preis')}")
        return x
    ask = min(asks) if asks else 1.0
    print(f"  poly-frisch: {x['id']} {x.get('auswahl')} {x.get('preis')} → {ask}")
    return {**x, "preisAlt": x.get("preis"), "preis": ask, "quote": round(1 / ask, 3) if ask < 0.985 else 1.0}


def poly_schatten(m) -> dict:
    """Lucas 08.11. („so als würden wir auf Polymarket im Hintergrund mitspielen"): zu jedem gesendeten Public-Signal
    der Polymarket-Preis (bester Ask) und die Liquidität bis +2 Cent im Moment des Posts — oder warum es ihn nicht gab."""
    teile = re.split(r"\s+[–-]\s+", str(m.get("spiel") or ""), maxsplit=1)
    if len(teile) != 2:
        return {"fehlt": "Spiel nicht lesbar"}
    ausw = str(m.get("auswahlRoh") or m.get("auswahl") or "")
    # 04.12. (Lucas: Annecy – Laval Unter 2,5 „nicht nachgespielt … baue es"): Über/Unter aufs ganze Spiel geht über das
    # „More Markets"-Ereignis (O/U 0,5 … 8,5). Halbzeit, Ecken, Handicap, BTTS bleiben draußen.
    ou = re.match(r"^(over|under|über|unter)\s+(\d+[.,]5)\b", ausw, re.I)
    if ou and re.search(r"(?i)half|halbzeit|1st|ht\b|corner|ecke|card|karte", str(m.get("markt") or "") + " " + ausw):
        ou = None
        return {"fehlt": "Markt nicht auf Polymarket"}
    if not ou and (m.get("markt") or re.match(r"^(über|unter|over|under|beide|btts|ja|nein|yes|no)\b", ausw, re.I)
                   or re.search(r"\d[.,]5", ausw)):
        return {"fehlt": "Markt nicht auf Polymarket"}
    try:
        buch = json.loads((BASIS / "poly_buch.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"fehlt": "Polymarket-Daten fehlten"}
    # 15.11.: ohne frisches Orderbuch im ganzen Buch ist der Abruf tot (12.–14.11. gzip-Ausfall) — dann nicht
    # „Spiel nicht auf Polymarket" behaupten
    frisch = [t for t in (ts(e.get("buchTs")) for e in buch) if t]
    if not buch or not frisch or (JETZT - max(frisch)).total_seconds() > 60 * 60:
        return {"fehlt": "Polymarket-Daten fehlten"}
    h, g = teile
    for e in buch:
        if ou and (_paar_gleich(h, g, e["heim"], e["gast"]) or _paar_gleich(h, g, e["gast"], e["heim"])):
            linie = float(ou.group(2).replace(",", "."))
            seite = "over" if ou.group(1).lower() in ("over", "über") else "under"
            return {"key": e["key"], "ou": linie, "seite": f"{seite}{linie:g}", "ouSeite": seite, "ask": None,
                    "label": f"{'Over' if seite == 'over' else 'Under'} {linie:g}", "anpfiff": e.get("anpfiff"),
                    "heim": h.strip(), "gast": g.strip()}
        if _paar_gleich(h, g, e["heim"], e["gast"]) or _paar_gleich(h, g, e["gast"], e["heim"]):
            if re.match(r"^(remis|unentschieden|draw|x)\b", ausw, re.I):
                seite = "remis"
            elif _team_aehnlich(ausw, e["heim"]) and not _team_aehnlich(ausw, e["gast"]):
                seite = "heim"
            elif _team_aehnlich(ausw, e["gast"]) and not _team_aehnlich(ausw, e["heim"]):
                seite = "gast"
            else:
                return {"fehlt": "Auswahl nicht zuzuordnen", "key": e["key"]}
            ask = (e.get("ask") or {}).get(seite)
            if not isinstance(ask, (int, float)) or not 0 < ask < 1:
                return {"fehlt": "kein Orderbuch", "key": e["key"]}
            alter = None
            t = ts(e.get("buchTs"))
            if t:
                alter = round((JETZT - t).total_seconds() / 60)
            return {"key": e["key"], "seite": seite, "ask": ask, "quote": round(1 / ask, 3),
                    "tiefe": (e.get("tiefe") or {}).get(seite), "alterMin": alter,
                    "label": (e.get("labels") or {}).get(seite), "anpfiff": e.get("anpfiff")}
    return {"fehlt": "Spiel nicht auf Polymarket"}


def liga_zeile(d, liga):
    """Lucas 19.10.: Liga-Bilanz in den Pushes — trägt hohes Geld in DIESER Liga bisher?"""
    lb = ((d.get("ligaBilanz") or {}).get("ligen") or {}).get(liga)
    if not lb:
        return ""
    h = lb["hoch"]
    marke = {"trägt": "✅ trägt", "trägt nicht": "⛔ trägt nicht"}.get(lb["urteil"], "noch offen")
    roi = ("+" if h["roi"] > 0 else "") + str(h["roi"]).replace(".", ",")
    return (f"📚 <i>Liga-Bilanz hohes Geld: {h['treffer']} % getroffen, Quote sagte {h['erwartet']} % · ROI {roi} % "
            f"· {h['n']} Märkte · <b>{marke}</b></i>\n")


def _quote_ok(q, q0, live=False):
    """Lucas 20.10. (Porto U19, Über 3,5: das Geld drückte die Quote von 1,63 auf 1,35 — kein Push, weil 1,35 < 1,40):
    vor Anpfiff zählt die Quote VOR dem Geldfluss. Drückt das Geld sie unter die Grenze, ist das ein Zeichen, kein
    Ausschluss. Live bleibt es bei der aktuellen Quote — dort fallen Quoten auch ohne Geld, allein durch die Spielzeit
    (Unter-Linien, Führende), und das wären keine Signale."""
    if not isinstance(q, (int, float)):
        return True
    if q >= SERIE_PUSH_MIN_QUOTE:
        return True
    return (not live) and isinstance(q0, (int, float)) and q0 >= SERIE_PUSH_MIN_QUOTE and q >= 1.15


def _drop_zeile(q, q0):
    """Markant, wenn das Geld die Quote gedrückt hat (mind. 3 %)."""
    if isinstance(q, (int, float)) and isinstance(q0, (int, float)) and q0 > 0 and q < q0 * 0.97:
        return f"🔻 <b>Quote gedrückt: {q2(q0)} → {q2(q)}</b> (−{round(100 * (1 - q / q0))} %)\n"
    return ""


def _in_serie(d, sid, markt, auswahl):
    """Lucas 18.10. (Avaí: Dauerzufluss UND Frischer Zufluss gleichzeitig, dieselben €11k): läuft auf dieselbe
    Auswahl schon eine Serie, meldet nur die Serie — sie zeigt mehr (Verlauf, wie oft in Folge)."""
    return any(str(x.get("id")) == str(sid) and x.get("markt") == markt and x.get("auswahl") == auswahl
               and _quote_ok(x.get("quote"), x.get("quoteStart"), bool(x.get("live")))
               for x in d.get("serien") or [])


def stat_zeile(d, sid):
    """Lucas 19.10. (APISPORTS_KEY im neuen Repo): Live-Statistik aus live_stats.py, wenn vorhanden."""
    x = (d.get("liveStats") or {}).get(str(sid)) or {}
    st = _hz_stat(x.get("statistik") or {}) if x.get("statistik") else None
    if not st:
        return ""
    minute = f" bis {x['min']}'" if x.get("min") else ""
    return f"📊 <b>Live-Stats</b>{minute}: {st}\n" + rot_zeile(d, sid)


def rot_zeile(d, sid):
    """Lucas 03.11. (Port FC – Beijing 72' 3:4, Beijing zu zehnt): Rote Karten sichtbar machen (API-Football: Anzahl je Team)."""
    x = (d.get("liveStats") or {}).get(str(sid)) or {}
    st = x.get("statistik") or {}
    r = [(st.get("heim") or {}).get("rot"), (st.get("gast") or {}).get("rot")]
    if not all(isinstance(v, (int, float)) for v in r) or not any(r):
        return ""
    sp = next((s for s in (d.get("radar") or {}).get("spiele") or [] if str(s.get("id")) == str(sid)), {})
    namen = [sp.get("heim") or "Heim", sp.get("gast") or "Gast"]
    teile = [f"{e(namen[i])} zu {'zehnt' if r[i] == 1 else 'neunt' if r[i] == 2 else str(11 - int(r[i]))}" for i in (0, 1) if r[i]]
    return f"🟥 <b>Rote Karte</b>: {' · '.join(teile)}\n"


def _geld_quote(d, sid, markt, auswahl):
    """16.11. (Lucas): Ø Quote, zu der das neue Betfair-Geld der letzten 60 Min gematcht wurde ([Quote, €]) oder None."""
    sp = next((x for x in (d.get("radar") or {}).get("spiele") or [] if str(x.get("id")) == str(sid)), None) or {}
    for mk in (sp.get("maerkteDetail") or []) + (sp.get("maerkteAbs") or []):
        if mk.get("name") != markt:
            continue
        a = next((x for x in mk.get("auswahl") or [] if x.get("name") == auswahl), None)
        qg = (a or {}).get("qGeld")
        return qg if isinstance(qg, list) and len(qg) == 2 else None
    return None


def _geld_quote_zeile(qg, q, live=False):
    """„💶 Geld kam im Schnitt zu 1,62 · jetzt 1,68 ⚠️ läuft dagegen" — ab ±3 % ein Urteil, sonst nur die Zahl."""
    if not qg or not isinstance(q, (int, float)):
        return ""
    s, eur = qg
    # live steigt die Quote schon durch die Spielzeit — dort nur die Zahlen, kein Urteil (Tor-Abstände sind rausgerechnet)
    urteil = "" if live else (" ⚠️ <b>läuft dagegen</b>" if q >= s * 1.03 else " ✅ zieht mit" if q <= s / 1.03 else "")
    return f"💶 Geld der letzten Stunde ({geld(eur)}) kam im Schnitt zu <b>{q2(s)}</b> · jetzt {q2(q)}{urteil}\n"


def zufluss(d):
    """Lucas 17.10.: nicht das Geld aufs ganze Spiel, sondern auf WELCHE Auswahl es einseitig floss."""
    for z in d.get("zufluss30") or []:
        fl = (z.get("fluss") or [None])[0]
        if not fl or fl.get("eur", 0) < SCHWELLE[bool(z.get("top5"))][0]:
            continue
        if not _quote_ok(fl.get("quote"), fl.get("quoteVorher")):
            continue                    # Lucas 18.10.: Pushes erst ab Quote 1,40 — gemessen VOR dem Geldfluss (20.10.)
        if _in_serie(d, z.get("id"), fl.get("markt"), fl.get("auswahl")):
            continue
        key = f"zf|{z.get('id')}|{fl.get('markt')}|{fl.get('auswahl')}"
        q, qv = fl.get("quote"), fl.get("quoteVorher")
        drop = _drop_zeile(q, qv)
        qg_ = _geld_quote(d, z.get("id"), fl.get("markt"), fl.get("auswahl"))
        richtung = "" if drop else (f" ↓ (war {q2(qv)})" if q < qv else f" ↑ (war {q2(qv)})") if q and qv and abs(q - qv) >= 0.02 else ""
        text = (f"🟡 <b>Frischer Zufluss</b> · Betfair\n"
                f"{flagge(z.get('land'))}<b>{e(z.get('heim'))} – {e(z.get('gast'))}</b>\n"
                f"{e(z.get('liga'))} · {anpfiff(z.get('anpfiff'))}\n\n"
                f"💶 <b>+{geld(fl.get('eur'))}</b> in 30 Min auf <b>{e(remis(_auswahl_de(fl.get('auswahl'))))}</b> @ <b>{q2(q)}</b>{richtung}\n"
                f"<i>= {fl.get('anteil')} % von allem, was in diesem Markt neu kam</i>\n"
                + drop
                + _geld_quote_zeile(qg_, q) + "\n"
                + _geld_block(fl, 30)
                + pinnacle_zeile(d, z, fl)
                + liga_zeile(d, z.get("liga")))
        gedr = isinstance(q, (int, float)) and isinstance(qv, (int, float)) and q < qv * 0.97
        pub = _pub("zufluss", f"{z.get('heim')} – {z.get('gast')}", z.get("liga"), q, remis(_auswahl_de(fl.get("auswahl"))),
                   roh=fl.get("auswahl"), markt=_markt_de(fl.get("markt")), anpfiff=z.get("anpfiff"),
                   gruende=[f"{_pbalken(fl.get('anteil'))} {fl.get('anteil')} % des neuen Geldes",
                            f"⚡ +{geld(fl.get('eur'))} in den letzten 30 Min" + (f" · Quote {q2(qv)} → {q2(q)}" if gedr else "")])
        _mit(pub, fl.get("eur"))
        pub["x"] = {"anteil": fl.get("anteil"), "min": 30, "qv": qv}
        yield key, text, ZUFLUSS_PAUSE_H, {**_beleg("zufluss", z, fl), "qGeld": qg_}, pub


# Regel T1 (Lucas 16.11. 14:39, Marko – Zakynthos 3:0 nach 20 Min, €67k neu auf Über 5,5, Quote 1,64 → 1,23, kein Push:
# „Ich will das gar nicht in Public haben, aber in meinem Money-Ordner … wenn die Quote passt. Wenn die Quote nur 1,2 ist,
# ist es mir egal"): in klar entschiedenen Spielen (klarVorn / entschieden) dürfen Live-Zufluss und Dauerzufluss auf
# TOR-LINIEN (Über/Unter x,5) wieder in den Money-Kanal — bis zur 84. Minute und ab Quote 1,50. Nie in den Public,
# eigene Zeilen in der Statistik („…Klar"). Sieg-Märkte in solchen Spielen bleiben stumm (Regel vom 18.10.).
TOR_KLAR_MIN_QUOTE = 1.50


def _tor_klar(d, sid, markt, quote):
    """None = Spiel nicht klar entschieden (normal weiter), True = Ausnahme T1 greift, False = stumm wie bisher."""
    sp = next((x for x in (d.get("radar") or {}).get("spiele") or [] if str(x.get("id")) == str(sid)), None)
    if not sp or not (sp.get("klarVorn") or sp.get("entschieden")):
        return None
    mi = (sp.get("live") or {}).get("min")
    return bool(re.match(r"^Over/Under \d+\.5 Goals$", str(markt or "")) and isinstance(mi, (int, float)) and mi < 85
                and isinstance(quote, (int, float)) and quote >= TOR_KLAR_MIN_QUOTE)


T1_ZEILE = "\n<i>⚠️ Spiel ist praktisch entschieden — Tor-Linie, nur hier im Money-Kanal (Regel T1)</i>"


def live(d):
    """Lucas 17.10.: „Ja, inplay will ich auch" — einseitiges neues Geld in laufenden Spielen (15 Min).
    Je Spiel + Markt + Auswahl nur einmal (12 h Pause), entschiedene Spiele kommen gar nicht in die Liste."""
    tot = {str(s.get("id")) for s in (d.get("radar") or {}).get("spiele") or [] if s.get("entschieden") or s.get("klarVorn")}
    for z in d.get("liveZufluss") or []:
        fl = (z.get("fluss") or [None])[0]
        klar = False
        if str(z.get("id")) in tot:   # 24.10.: die Seite zeigt solche Spiele (Tor-Märkte), gepusht wird nicht — außer Regel T1
            if not fl or not _tor_klar(d, z.get("id"), fl.get("markt"), fl.get("quote")):
                continue
            klar = True
        if not fl or fl.get("eur", 0) < SCHWELLE[bool(z.get("top5"))][1]:
            continue
        if isinstance(fl.get("quote"), (int, float)) and fl["quote"] < SERIE_PUSH_MIN_QUOTE:
            continue
        if _in_serie(d, z.get("id"), fl.get("markt"), fl.get("auswahl")):
            continue
        lv = z.get("live") or {}
        st = lv.get("stand") or [0, 0]
        # Lucas 14.11.: nach einem Tor ist es ein anderes Spiel — der Stand gehört zum Schlüssel, damit Geld aufs selbe Team
        # z. B. bei 1:1 nach einem Push bei 0:0 wieder gemeldet werden kann (das Fenster zählt nur Geld seit dem Tor).
        key = f"lz|{z.get('id')}|{fl.get('markt')}|{fl.get('auswahl')}|{st[0]}:{st[1]}"
        # Lucas 30.10. (RKC – Almere 70' 0:1, „+€17k auf Almere — und wieso kommt dann die Push?"): derselbe Filter wie beim
        # Dauerzufluss — Geld auf das Team, das schon führt, wird nicht gepusht, nur still gemessen (art „liveFuehrt").
        k_l = 0 if fl.get("auswahl") == z.get("heim") else 1 if fl.get("auswahl") == z.get("gast") else None
        if k_l is not None and st[0] is not None and st[1] is not None and st[k_l] > st[1 - k_l]:
            yield (f"lf|{z.get('id')}|{fl.get('markt')}|{fl.get('auswahl')}", None, None,
                   {**_beleg("liveFuehrt", z, fl, live=True), "stand": st, "minute": lv.get("min"), "lage": "vorn"})
            continue
        q, qv = fl.get("quote"), fl.get("quoteVorher")
        drop = _drop_zeile(q, qv)
        richtung = "" if drop else (f" ↓ (war {q2(qv)})" if q < qv else f" ↑ (war {q2(qv)})") if q and qv and abs(q - qv) >= 0.02 else ""
        minute = f"{lv.get('min')}'" if lv.get("min") is not None else "live"
        qg_ = _geld_quote(d, z.get("id"), fl.get("markt"), fl.get("auswahl"))
        # 23.11. (Basaksehir – Corum „live · None:None"): direkt nach Anpfiff hat Betfair noch keinen Stand
        st_txt = f" · <b>{st[0]}:{st[1]}</b>" if st[0] is not None and st[1] is not None else " · gerade angepfiffen"
        text = (f"🔴 <b>Live-Zufluss</b> · Betfair\n"
                f"{flagge(z.get('land'))}<b>{e(z.get('heim'))} – {e(z.get('gast'))}</b>\n"
                f"{e(z.get('liga'))} · {minute}{st_txt}\n\n"
                f"💶 <b>+{geld(fl.get('eur'))}</b> in 15 Min auf <b>{e(remis(_auswahl_de(fl.get('auswahl'))))}</b> @ <b>{q2(q)}</b>{richtung}\n"
                f"<i>= {fl.get('anteil')} % von allem, was in diesem Markt neu kam</i>\n"
                + drop
                + _geld_quote_zeile(qg_, q, live=True)
                + stat_zeile(d, z.get("id")) + "\n"
                + _geld_block(fl, 15)
                + liga_zeile(d, z.get("liga"))
                + (T1_ZEILE if klar else ""))
        yield key, text, 12, {**_beleg("live", z, fl, live=True), "qGeld": qg_, **({"klar": True, "regelT": "T1"} if klar else {})}


def _hz_q(q):
    """„@1,26 (79 %)" — Quote mit der Wahrscheinlichkeit, die sie sagt."""
    return f"@{q2(q)} <i>({round(100 / q)} %)</i>" if q else "–"


def _hz_k(v):
    return f"{v / 1000:.1f}K".replace(".", ",") if v >= 1000 else f"{round(v)}"


def _hz_zufluss(z):
    if not z:
        return None
    teile = []
    for kurz, lab in (("o15", "O/U 1,5"), ("o05", "O/U 0,5")):
        x = z.get(kurz)
        if not x:
            continue
        summe = (x.get("over") or 0) + (x.get("under") or 0)
        teile.append(f"{lab}: kein neues Geld" if summe < 1 else f"{lab}: €{_hz_k(summe)}, davon {round(100 * (x.get('overAnteil') or 0))} % auf Over")
    return f"💶 <b>Geld letzte {z.get('minuten')} Min:</b> " + " · ".join(teile) if teile else None


def _hz_stat(st):
    h, g = st.get("heim") or {}, st.get("gast") or {}
    teile = [f"{lab} {h[f]}–{g[f]}" for f, lab in (("aufsTor", "aufs Tor"), ("schuesse", "Schüsse"), ("ecken", "Ecken"),
                                                   ("gefAngriffe", "gef. Angriffe")) if f in h and f in g]
    if "ballbesitz" in h and "ballbesitz" in g:
        teile.append(f"Ballbesitz {round(h['ballbesitz'])}–{round(g['ballbesitz'])} %")
    if "xg" in h and "xg" in g:
        teile.append(f"xG {h['xg']:.2f}–{g['xg']:.2f}".replace(".", ","))
    return " · ".join(teile) or None


def _hz_serie(s):
    if not s:
        return "noch keine Spiele"
    if s.get("toreFuer") is not None and s.get("toreGegen") is not None:
        tore = f"Ø {s['toreFuer']:.1f}:{s['toreGegen']:.1f} Tore".replace(".", ",")
    else:
        tore = f"Ø {s.get('toreSchnitt') or 0:.1f} Tore".replace(".", ",")
    txt = f"{' '.join(s.get('form') or '')} · {tore} · O2,5 {s.get('over25')}/{s.get('n')}"
    if s.get("nHz"):
        txt += f" · Tor in 2. HZ {s.get('torIn2hz')}/{s['nHz']}"
    return txt


def halbzeit(d):
    """Lucas 17.10.: die HZ-Pushes „waren im alten sehr wichtig für mich" — darum im selben Aufbau wie
    dort (Vorher-Erwartung, Pausenquoten mit Wahrscheinlichkeit, Geld rund um die Pause, Statistik
    der 1. HZ, Form beider Teams). Je Spiel eine Nachricht."""
    for h in (d.get("hz") or {}).get("heute") or []:
        t = ts(h.get("zeit"))
        if not t or (JETZT - t).total_seconds() > FRISCH_MIN * 60:
            continue
        key = f"hz|{h.get('spiel')}|{t:%Y-%m-%d}"
        q, v, gr = h.get("quoten") or {}, h.get("vor") or {}, h.get("gruppen") or []
        wann = "zur Pause" if (h.get("phase") or "HZ") == "HZ" else f"{h.get('minute')}' · 2. HZ läuft schon"
        z = [f"⏸️ <b>HALBZEIT 0:0</b>\n",
             f"{flagge(h.get('land'))}<b>{e(h.get('spiel'))}</b>\n<i>{e(str(h.get('liga') or '')[:38])} · {wann}</i>\n\n"]
        erw = ([f"Over 2,5 {_hz_q(v.get('over25'))}"] if "tore" in gr and v.get("over25") else []) + \
              ([f"Heimsieg {_hz_q(v.get('heim'))}"] if "heim" in gr and v.get("heim") else []) + \
              ([f"Auswärtssieg {_hz_q(v.get('gast'))}"] if "gast" in gr and v.get("gast") else [])
        if erw:
            z.append(f"🎯 <b>Vorher:</b> {' · '.join(erw)}\n")
        jetzt = []
        if q.get("over05"):
            jetzt.append(f"Tor in 2. HZ <b>{_hz_q(q['over05'])}</b>")
        if q.get("over15"):
            jetzt.append(f"2+ Tore {_hz_q(q['over15'])}")
        # Lucas 20.10.: Sieg nur für den Favoriten vor Anpfiff — ein Underdog-Heimsieg ist kein Tipp
        if "heim" in gr and q.get("heim"):
            jetzt.append(f"<b>Heimsieg {_hz_q(q['heim'])}</b>")
        if "gast" in gr and q.get("gast"):
            jetzt.append(f"<b>Auswärtssieg {_hz_q(q['gast'])}</b> <i>(neu, wird gemessen)</i>")
        z.append("💰 <b>Jetzt:</b>\n   " + ("\n   ".join(jetzt) if jetzt else "–") + "\n")
        zt = _hz_zufluss(h.get("zufluss"))
        if zt:
            z.append(zt + "\n")
        st = _hz_stat(h.get("statistik") or {}) if h.get("statistik") else None
        if st:
            z.append(f"📊 <b>1. HZ:</b> {st}\n")
        # Lucas 18.10.: Chancen da, Tore nicht → eigenes Urteil, mit der bisherigen Bilanz genau dieser Gruppe
        ch = h.get("chancen")
        if ch:
            cb = ((d.get("hz") or {}).get("chancenBuch") or {}).get(ch) or {}
            sx = h.get("statistik") or {}
            mit_xg = (sx.get("heim") or {}).get("xg") is not None
            if ch == "hoch":
                z.append("🔥 <b>Chancen da, Tore nicht</b> — " + ("xG ≥ 1,0 in der 1. HZ" if mit_xg else "≥ 5 Schüsse aufs Tor") + "\n")
            else:
                z.append("🧊 <b>Wenig Chancen</b> — " + ("xG unter 1,0 in der 1. HZ" if mit_xg else "unter 5 Schüssen aufs Tor") + "\n")
            if cb.get("n"):
                roi = lambda v: ("+" if v > 0 else "") + str(v).replace(".", ",") + " %"
                z.append(f"   <i>bisher in dieser Gruppe: {cb['n']} Spiele, {cb['torPct']} % noch ein Tor"
                         + (f" · 2+ Tore ROI {roi(cb['o15Roi'])}" if cb.get("o15Roi") is not None else "")
                         + (" — noch wenige Spiele, nur ein Hinweis" if cb["n"] < 50 else "") + "</i>\n")
        s = h.get("serie") or {}
        if s.get("heim") or s.get("gast"):
            z.append(f"📈 <b>Form</b> (neueste zuerst)\n   {e(h.get('heim') or 'Heim')}: {_hz_serie(s.get('heim'))}\n"
                     f"   {e(h.get('gast') or 'Gast')}: {_hz_serie(s.get('gast'))}\n")
        b = next((x for x in (d.get("hz") or {}).get("bericht") or [] if "Tor in 2" in str(x.get("wette"))), None)
        if b and b.get("n"):
            z.append(f"\n🔬 <i>Buch „Tor in 2. HZ“: {b['n']} abgerechnet · getroffen {round(b.get('treffer') or 0)} %, "
                     f"Quote sagte {round(b.get('erwartet') or 0)} % · ROI {str(round(b.get('roi') or 0, 1)).replace('.', ',')} %</i>\n")
        yield key, "".join(z), None


def _hz_liga_zeile(a):
    """Lucas 25.10.: der HZ-Markt gegen das, was in dieser Liga bis Minute 30 üblich darauf liegt."""
    if not a.get("xLiga"):
        return ""
    return (f"📏 {str(a['xLiga']).replace('.', ',')}× so viel wie in dieser Liga üblich"
            f" <i>(sonst {geld(a.get('ligaNorm'))} bis Min. 30)</i>\n")


def bf_halbzeit(d):
    """Lucas 17.10.: die Betfair-HZ-Pushes aus dem alten Projekt („die sollen auch rein") —
    🔵 Halbzeit-Geld (einseitig) und ⚫ Fix-Verdacht. Erneut gemeldet erst, wenn das Geld um +50 % wuchs."""
    import math
    spiele_ = {str(s.get("id")): s for s in (d.get("radar") or {}).get("spiele") or []}
    for a in d.get("bfHtPushes") or []:
        # Lucas 09.11. 20:37 („bei Unter 1,5 in der 1. Halbzeit spiele ich dagegen das Over — ich gehe davon aus, das
        # ist gelayt"): still mitmessen, Über 0,5 und Über 1,5 1. HZ zur Betfair-Quote beim Push (einmal je Spiel)
        if str(a.get("markt")) == "First Half Goals 1.5" and str(a.get("auf") or "").lower().startswith("under"):
            sp_ = spiele_.get(str(a.get("id"))) or {}
            lv_ = sp_.get("live") or {}
            for mk_, aus_, art_ in (("First Half Goals 0.5", "Over 0.5 Goals", "htGegen05"), ("First Half Goals 1.5", "Over 1.5 Goals", "htGegen15")):
                m_ = next((m for m in sp_.get("maerkteDetail") or [] if m.get("name") == mk_), None)
                q_ = next((r.get("quote") for r in (m_ or {}).get("auswahl") or [] if r.get("name") == aus_), None)
                if isinstance(q_, (int, float)) and q_ > 1:
                    yield (f"hzg|{a.get('id')}|{art_}", None, None,
                           {"art": art_, "id": str(a.get("id")), "heim": a.get("heim"), "gast": a.get("gast"), "liga": a.get("liga"),
                            "anpfiff": a.get("anpfiff"), "top5": a.get("top5"), "live": bool(lv_), "markt": mk_, "auswahl": aus_,
                            "quote": q_, "stand": lv_.get("stand"), "minute": lv_.get("min"), "pushArt": a.get("art")})
        stufe = int(math.log(max(a.get("eur") or 1, 1)) / math.log(1.5))
        key = f"bfht|{a.get('art')}|{a.get('id')}|{a.get('markt')}|{a.get('auf')}|{stufe}"
        lv = a.get("live")
        st = (f"🔴 live {lv.get('min')}' · {lv['stand'][0] or 0}:{lv['stand'][1] or 0}" if lv
              else f"⏰ {anpfiff(a.get('anpfiff'))}")
        kopf = (f"{flagge(a.get('land'))}<b>{e(a.get('heim'))} – {e(a.get('gast'))}</b>\n"
                f"<i>{e(str(a.get('liga') or '')[:48])}</i>\n{st}\n\n")
        auf = remis(_auswahl_de(a.get("auf")))
        quote = f" @ <b>{q2(a.get('quote'))}</b>" if a.get("quote") else ""
        if a.get("art") == "fix":
            text = (f"⚫ <b>Betfair · Fix-Verdacht</b>\nmehr Geld auf die Halbzeit als aufs Spiel\n" + kopf
                    + f"💷 {e(_markt_de(a.get('markt')))}: <b>{geld(a.get('eur'))}</b>  vs  {e(_markt_de(a.get('ftMarkt')))}: {geld(a.get('ftEur'))}"
                      f" · <b>{str(a.get('faktor')).replace('.', ',')}×</b>\n"
                    + _hz_liga_zeile(a)
                    + _anteil_balken(auf, a.get("anteil"), quote.replace("<b>", "").replace("</b>", "") + (" · sehr einseitig" if (a.get("anteil") or 0) >= 90 else ""))
                    # Lucas 23.10.: bei niedriger Quote auf Über 0,5 spielt er die asiatische Linie 0,75 oder 1,0
                    + ("💡 Quote niedrig → asiatisch Über 0,75 oder 1,0 (1. HZ)\n"
                       if "0.5" in str(a.get("markt")) and str(a.get("auf") or "").lower().startswith("over")
                       and isinstance(a.get("quote"), (int, float)) and a["quote"] < 1.35 else ""))
        else:
            seiten = " · ".join(f"{e(remis(_auswahl_de(x['name'])))} {x['anteil']} %" for x in a.get("seiten") or [])
            text = (f"🔵 <b>Betfair · Halbzeit-Geld (einseitig)</b>\n" + kopf
                    + f"💷 {e(_markt_de(a.get('markt')))}: <b>{geld(a.get('eur'))}</b> gematcht\n"
                    + _hz_liga_zeile(a)
                    + _anteil_balken(auf, a.get("anteil"), quote.replace("<b>", "").replace("</b>", ""))
                    + (f"<i>{seiten}</i>\n" if seiten else ""))
        pub = _pub(a.get("art"), f"{a.get('heim')} – {a.get('gast')}", a.get("liga"), a.get("quote"), auf, roh=a.get("auf"),
                   markt=_markt_de(a.get("markt")), anpfiff=a.get("anpfiff"), live=bool(lv),
                   minute=(lv or {}).get("min"), stand=(lv or {}).get("stand"),
                   gruende=[f"📏 {str(a.get('faktor')).replace('.', ',')}× mehr Geld auf die 1. Halbzeit als aufs ganze Spiel"
                            if a.get("faktor") else "",
                            f"{_pbalken(a.get('anteil'))} {a.get('anteil')} % des Geldes in diesem Markt" if a.get("anteil") else ""])
        _mit(pub, a.get("eur"))
        yield key, text, None, {"art": a.get("art"), "id": str(a.get("id")), "heim": a.get("heim"), "gast": a.get("gast"),
                                "liga": a.get("liga"), "anpfiff": a.get("anpfiff"), "top5": bool(a.get("top")), "live": bool(lv),
                                "markt": a.get("markt"), "auswahl": a.get("auf"), "quote": a.get("quote"), "eur": a.get("eur")}, pub


SPORT = {"Fußball": "⚽", "E-Sport": "🎮", "Tennis": "🎾"}


X_EXTRA = {}          # 10.11.: Zusatz-Bausteine für die X-Fassung je Push-Schlüssel (nur im Lauf)
PINN_PUSH_MIN_QUOTE = 1.40
PINN_PAUSE_H = 3


def pinnacle(d):
    """Lucas 18.10.: Pinnacle-Drops aus dem eigenen Scan über alle Spiele — live (Team, das nicht führt,
    gewinnt ohne Tor) und frische Drops vor Anpfiff. Dasselbe Spiel + dieselbe Seite höchstens alle 3 h."""
    pd = d.get("pinnDrops") or {}
    import top3
    spiele = {str(s.get("id")): s for s in (d.get("radar") or {}).get("spiele") or []}
    for x, live in [(x, True) for x in pd.get("live") or []] + [(x, False) for x in pd.get("vor") or [] if x.get("frisch")]:
        if not x.get("quote") or x["quote"] < PINN_PUSH_MIN_QUOTE:
            continue
        # Lucas 25.10. („ein Pinnacle-Drop allein — keinen Plan, was ich damit mach. Sinn macht nur: Pinnacle dropt UND
        # Betfair oder Poly zieht mit — dann ist bei dem Spiel was"): gepusht wird nur noch mit Bestätigung durch Geld.
        sp = spiele.get(str(x.get("bfId") or ""))
        if not sp:
            continue
        mo = next((m for m in sp.get("maerkteDetail") or [] if m.get("name") == "Match Odds"), None)
        a = next((r for r in (mo or {}).get("auswahl") or []
                  if top3.seite_von(sp.get("heim"), sp.get("gast"), r.get("name")) == x.get("ausgang")), None)
        if not a:
            continue
        belege = []
        neu = a.get("neu") or 0
        top_neu = max([r.get("neu") or 0 for r in (mo or {}).get("auswahl") or []] or [0])
        if neu >= max(1000, 0.03 * (sp.get("eur") or 0)) and neu >= top_neu:
            belege.append(f"💶 Betfair: <b>+{geld(neu)}</b> neu auf {e(x['auf'])} in {sp.get('fensterMin') or 30} Min")
        if a.get("q60") and a.get("quote") and a["quote"] < a["q60"] * 0.97:
            belege.append(f"📉 Betfair-Quote zieht mit: {q2(a['q60'])} → <b>{q2(a['quote'])}</b>")
        pm = ((d.get("auchWoanders") or {}).get(str(sp.get("id"))) or {}).get("poly") or {}
        if (pm.get("usd") or 0) >= 1000 and top3.seite_von(sp.get("heim"), sp.get("gast"), pm.get("auf")) == x.get("ausgang"):
            belege.append(f"🟣 Polymarket: <b>+{geld(pm['usd'], '$')}</b> auf {e(x['auf'])} in 30 Min")
        if not belege:
            continue
        key = f"pd|{x['id']}|{x['ausgang']}|{'l' if live else 'v'}"
        kopf = (f"{flagge(x.get('land'))}<b>{e(x['heim'])} – {e(x['gast'])}</b>\n<i>{e(x.get('liga'))}</i> · "
                + (f"🔴 {x.get('min')}' · {x['stand'][0]}:{x['stand'][1]}" if live else f"⏰ {anpfiff(x.get('anpfiff'))}") + "\n\n")
        v = x.get("verlauf") or []
        lo, hi = (min(v), max(v)) if v else (0, 0)
        kurve = "".join("▁▂▃▄▅▆▇█"[round((w - lo) / (hi - lo) * 7)] for w in v) if hi > lo else ""
        if live:
            text = (f"📉 <b>Pinnacle · Live-Drop</b>\n" + kopf
                    + f"🎯 <b>{e(x['auf'])}</b>: {q2(x['vonQuote'])} → <b>{q2(x['quote'])}</b>\n"
                    + f"<i>Chance {str(x['vonPct']).replace('.', ',')} → {str(x['nachPct']).replace('.', ',')} % in {x['fensterMin']} Min, ohne Tor — "
                      f"{'bei Gleichstand' if x['stand'][0] == x['stand'][1] else 'obwohl hinten'}. Die Zeit allein würde die Chance senken.</i>\n"
                    + (f"<code>{kurve}</code> <i>Pinnacle-Chance{' je 5 Min' if live else ''}</i>\n" if len(kurve) >= 3 else ""))
        else:
            text = (f"📉 <b>Pinnacle · Drop vor Anpfiff</b>\n" + kopf
                    + f"🎯 <b>{e(x['auf'])}</b>: {q2(x['vonQuote'])} → <b>{q2(x['quote'])}</b>\n"
                    + f"<i>Chance {str(x['vonPct']).replace('.', ',')} → {str(x['nachPct']).replace('.', ',')} %, davon +{str(x['pp60']).replace('.', ',')} pp in der letzten Stunde</i>\n"
                    + (f"<code>{kurve}</code> <i>Pinnacle-Chance{' je 5 Min' if live else ''}</i>\n" if len(kurve) >= 3 else ""))
        text += "\n<b>Das Geld zieht mit:</b>\n" + "\n".join(belege) + "\n"
        q_bf = a.get("quote")
        # 10.11. (Lucas: „€44 on CD Pamplona … die Beträge sind irgendwas"): beim Pinnacle-Push ist der Kurs das Signal,
        # nicht der Betrag (oft zieht nur die Betfair-Quote mit). Für X die Bausteine des Telegram-Pushes mitgeben.
        X_EXTRA[key] = {"von": x.get("vonQuote"), "nach": x.get("quote"), "vonPct": x.get("vonPct"), "nachPct": x.get("nachPct"),
                        "pp60": x.get("pp60"), "min": x.get("fensterMin"), "verlauf": v, "bfNeu": neu,
                        "bfVon": a.get("q60") if a.get("q60") and a.get("quote") and a["quote"] < a["q60"] * 0.97 else None,
                        "bfNach": a.get("quote"), "poly": pm.get("usd") if (pm.get("usd") or 0) >= 1000 and
                        top3.seite_von(sp.get("heim"), sp.get("gast"), pm.get("auf")) == x.get("ausgang") else None,
                        "auf": x.get("auf"), "stand": x.get("stand") if live else None, "minute": x.get("min") if live else None}
        beleg = ({"art": "pinn", "id": str(sp.get("id")), "heim": sp.get("heim"), "gast": sp.get("gast"), "liga": sp.get("liga"),
                  "anpfiff": sp.get("anpfiff"), "top5": bool(sp.get("top5")), "live": live, "markt": "Match Odds",
                  "auswahl": a.get("name"), "quote": q_bf, "eur": neu}
                 if isinstance(q_bf, (int, float)) and q_bf >= PINN_PUSH_MIN_QUOTE else None)
        yield key, text, PINN_PAUSE_H, beleg


def _poly_topf(d, markt):
    """Das Spiel aus „Wo am meisten liegt", in dem dieser Polymarket-Markt steckt (Betfair/Pinnacle/Stake daneben)."""
    basis = re.sub(r"^(.*?\d{4}-\d{2}-\d{2})-.+$", r"\1", str(markt or ""))   # jeder Nebenmarkt → das Spiel (29.10.)
    return next((g for g in d.get("toepfe") or [] if ((g.get("q") or {}).get("poly") or {}).get("key") == basis), None)


def _seite_von(g, o):
    for w in g.get("wale") or []:
        if w.get("wallet") == o.get("wallet") and w.get("seite") == o.get("seite"):
            return w.get("k")
    n = str(o.get("seite") or "").lower()
    if n.startswith("draw"):
        return "remis"
    for k in ("heim", "gast"):
        t = str(g.get(k) or "").lower()
        if t and (t in n or n in t):
            return k
    return None


def _preis_balken(p, breite=12):
    n = max(0, min(breite, round(p * breite)))
    return "█" * n + "░" * (breite - n)


REMIS_ABSAGE = 0.74        # 29.11.: Remis-Preis vor Anpfiff ab hier = vermutlich abgesagt (Quote < 1,35)


def wale(d):
    """Lucas 18.10. („Geht poly auch cooler?"): nicht nur Betrag + CLV-Zahl, sondern die drei Fragen, die zählen —
    WER setzt (Bilanz in Worten, wie überzeugt: Einsatz vs. sein Schnitt), WAS sagt der Markt (alle Preise als
    Balken, Betfair/Pinnacle-Quote daneben) und SIND ANDERE dabei (Geld der anderen Plattformen, weitere Wale)."""
    wallets = {w.get("wallet"): w for w in (d.get("poly") or {}).get("wallets") or []}
    for o in (d.get("poly") or {}).get("setzen") or []:
        # 30.11.: „setzen" führt Profi-Einsätze schon ab $25 (für die Seite) — Wal-Pushes und ihre stillen Buchungen
        # (walUnter, walKlein …) sehen weiter nur Positionen ab $500, wie vorher
        if float(o.get("usd") or 0) < 500:
            continue
        top5 = str(o.get("markt") or "").split("-")[0] in {"epl", "bun", "lal", "sea", "fl1", "lig1", "ucl", "unl"}
        grenze = WAL_MIN_USD_TOP5 if top5 else WAL_MIN_USD
        u0, sch0 = float(o.get("usd") or 0), float(o.get("schnittUsd") or 0)
        unter_w7 = u0 < grenze and not (u0 >= grenze / 2 and sch0 > 0 and u0 >= WAL_STARK_FAKTOR * sch0)
        # W11 (24.11., Lucas: „spielt immer 500, dann mit 2000 drin — das sagt schon was aus"): Top-Profi (W9 + W10)
        # mit ≥ 3× seinem Schnitt und ≥ $1.000 → Push auch unter der Dollar-Schwelle
        top_profi = bool(o.get("profi")) and (o.get("n") or 0) >= W9_MIN_N and min(
            o.get("renditeUg") or 0, o.get("flachUg") if o.get("flachUg") is not None else 0) >= W9_MIN_UG
        w11 = bool(unter_w7 and top_profi and u0 >= W11_MIN_USD and sch0 > 0 and u0 >= WAL_STARK_FAKTOR * sch0)
        if w11:
            unter_w7 = False
        key = f"wal|{o.get('wallet')}|{o.get('markt')}|{o.get('seite')}"
        pin_pp = None                                  # 30.11.: Pinnacle-Bewegung dieser Seite (Messung)
        w = wallets.get(o.get("wallet")) or {}
        g = _poly_topf(d, o.get("markt"))
        k = _seite_von(g, o) if g else None
        neben_m = re.match(r"^.*?\d{4}-\d{2}-\d{2}-(.+)$", str(o.get("markt") or ""))
        nebenmarkt = bool(neben_m)
        seite = remis(_pm_label(o.get("seite")) if nebenmarkt else o.get("seite"))
        if nebenmarkt and seite in ("Over", "Under"):
            seite = "Über" if seite == "Over" else "Unter"      # Linie liefert der Track nicht mit
            if "corners" in neben_m.group(1):
                seite += " (Ecken)"
        preis = o.get("jetzt") if o.get("jetzt") is not None else o.get("preis")
        ein = o.get("einstieg") or o.get("preis")
        usd = float(o.get("usd") or 0)
        # 12.11. (Lucas: „$4,3k auf Remis" bei 99¢ = Quote 1,01 — „wertlos wegen Quote", das Spiel ist offenbar abgesagt
        # und der Markt praktisch entschieden): ab 90¢ (Quote ≤ 1,11) kein Wal-Push, weder Einstieg noch aktueller Preis.
        if max(float(preis or 0), float(ein or 0)) >= 0.90:
            continue
        # 29.11. (Lucas „ja", VVV – RKC Remis @ 1,23 und Harrogate – Yeovil Remis @ 1,16 als 🎯-„Gewinne"): Remis vor Anpfiff
        # ab 74 ¢ (Quote < 1,35) gibt es bei einem offenen Spiel praktisch nicht — der Profi weiß von der Absage
        if seite == "Remis" and not nebenmarkt and not o.get("live") and max(float(preis or 0), float(ein or 0)) >= REMIS_ABSAGE:
            continue

        # W8: belegtes Geld auf den anderen Seiten desselben Spiels
        w8_gegen = []
        if g and k:
            w8_gegen = [x for x in g.get("wale") or [] if x.get("wallet") != o.get("wallet") and x.get("k") and x["k"] != k]
        w8_usd = sum(float(x.get("usd") or 0) for x in w8_gegen)
        w8_streit = usd > 0 and w8_usd >= W8_ANTEIL * usd

        # Kopf
        titel = e(o.get("spiel"))
        if g and not nebenmarkt:
            titel = f"{e(g.get('heim'))} – {e(g.get('gast'))}"
        liga = str((g or {}).get("liga") or "")
        liga = "" if liga.isupper() else e(liga)          # „ESPORTS"/„SOCCER" aus Polymarket sagt nichts
        # W12 (24.11., Lucas: „ein Wal kann ein Profi sein, aber ein Profi muss kein Wal sein"): drei Push-Arten
        typ = "profiEin" if w11 else "profiWal" if top_profi else "wal"
        kopf = {"wal": "🐋 <b>Wal-Einstieg", "profiWal": "🐋🎯 <b>Profi-Wal", "profiEin": "🎯 <b>Profi-Einstieg"}[typ]
        zeilen = [f"{kopf} · {geld(usd, '$')} auf {e(seite)}</b>",
                  f"{SPORT.get(o.get('sport'), '')} <b>{titel}</b>" + (f"\n<i>{flagge((g or {}).get('land'))}{liga}</i>" if liga else ""),
                  f"🕒 {anpfiff(o.get('anpfiff'))}", ""]

        # Was der Markt sagt: alle Poly-Preise als Balken, die Wal-Seite markiert, Quote daneben
        pp = ((g or {}).get("q") or {}).get("poly", {}).get("preise") or {} if not nebenmarkt else {}
        namen = {"heim": (g or {}).get("heim"), "remis": "Remis", "gast": (g or {}).get("gast")}
        reihe = [(sk, pp[sk]) for sk in ("heim", "remis", "gast") if isinstance(pp.get(sk), (int, float))]
        if k and reihe and any(sk == k for sk, _ in reihe):
            zeilen.append("<b>Polymarket-Preise</b>")
            for sk, p in reihe:
                nm = str(namen[sk] or "")[:12].ljust(12)
                z = f"{e(nm)} {_preis_balken(p)} {round(p * 100):>2}¢"
                zeilen.append(f"<b><code>{z} ◀</code></b>" if sk == k else f"<code>{z}</code>")
            zeilen.append("")
        if preis:
            bew = ""
            if ein and abs(preis - ein) >= 0.01:
                bew = f" · seit Einstieg {round(ein * 100)}→{round(preis * 100)}¢ {'↑' if preis > ein else '↓'}"
            zeilen.append(f"💵 <b>{round(preis * 100)}¢</b> = Quote <b>{q2(1 / preis)}</b>{bew}")
        # Gegencheck an den anderen Börsen (nur Sieg-Markt)
        if g and k and not nebenmarkt:
            vgl = []
            bq = (((g.get("q") or {}).get("betfair") or {}).get("quoten") or {}).get(k)
            if bq:
                vgl.append(f"Betfair {q2(bq)}")
            pin = next((x for x in d.get("pinnAlle") or [] if str(x.get("id")) == str(g.get("id"))), None)
            po = next((a for a in (pin or {}).get("ausgaenge") or [] if a.get("name") == namen[k]), None)
            if po and po.get("quote"):
                vgl.append(f"Pinnacle {q2(po['quote'])}")
            if vgl:
                besser = bq and preis and 1 / preis > bq * 1.01
                zeilen.append("⚖️ " + " · ".join(vgl) + (" → Poly zahlt mehr" if besser else ""))
            if po and isinstance(po.get("pp"), (int, float)) and not (pin or {}).get("live"):
                pin_pp = po["pp"]
                if _pin_zeile((po["pp"], po.get("vorher"), po.get("quote"), po.get("name"))):
                    zeilen.append(_pin_zeile((po["pp"], po.get("vorher"), po.get("quote"), po.get("name"))))
        mgr = (((g or {}).get("q") or {}).get("poly") or {}).get("betrag") if not nebenmarkt else None
        if mgr and usd and float(mgr) > 0:              # heutige Marktgröße, nicht die beim Einstieg
            ant = round(100 * min(usd, float(mgr)) / float(mgr))
            if ant >= 10:
                zeilen.append(f"🏋️ das sind <b>{ant} %</b> des ganzen Marktes")
        zeilen.append("")

        # Wer setzt
        n, pnl, schnitt = o.get("n") or w.get("fensterN"), o.get("pnl") or w.get("pnl"), o.get("schnittUsd") or w.get("schnittUsd")
        wer = f"🧠 <b>Wallet {e(str(o.get('wallet'))[2:6])}</b>"
        if o.get("profi"):                      # W4–W6: Sport-Profi — gewertet über seine Polymarket-Positionen, kein CLV
            if o.get("name"):
                wer = f"🧠 <b>{e(str(o['name'])[:24])}</b>"
            wer += " · Sport-Profi" + (f" Nr. {o['rang']} von {o['rangVon']}" if o.get("rang") and o.get("rangVon") else "")
        elif o.get("rang") and o.get("rangVon"):
            wer += f" · Nr. {o['rang']} von {o['rangVon']} belegten"
        zeilen.append(wer)
        bil = []
        if o.get("profi"):
            if n:
                bil.append(f"{n} Wetten in 90 Tagen")
            if o.get("rendite") is not None:
                p1 = lambda x: ("+" if x >= 0 else "−") + f"{abs(x):.1f}".replace(".", ",")   # noqa: E731
                bil.append(f"Rendite {p1(o['rendite'])} %" + (f" (sicher ≥ {p1(o['renditeUg'])} %)" if o.get("renditeUg") is not None else "")
                           + (f" · je Wette {p1(o['flach'])} %" if o.get("flach") is not None else ""))
            if o.get("gewinn") is not None:
                bil.append(("+" if o["gewinn"] >= 0 else "−") + geld(abs(o["gewinn"]), "$"))
        else:
            if n:
                bil.append(f"{n} Wetten")
            if pnl is not None:
                bil.append(("+" if pnl >= 0 else "−") + geld(abs(pnl), "$"))
            bil.append(f"schlägt den Schlusskurs um Ø {q2(o.get('clv'))} pp (sicher ≥ {q2(o.get('clvUg'))})")
        zeilen.append("   " + " · ".join(bil))
        if schnitt and usd:
            f = usd / float(schnitt)
            if f >= 1.5:
                zeilen.append(f"   🔥 setzt sonst Ø {geld(schnitt, '$')} — diesmal <b>{q2(f)}×</b> so viel")
            elif f <= 0.5:
                zeilen.append(f"   setzt sonst Ø {geld(schnitt, '$')} — diesmal eher klein")

        # Sind andere dabei
        if g and k:
            mit, gegen = [], []
            for x in g.get("wale") or []:
                if x.get("wallet") == o.get("wallet") or not x.get("k"):
                    continue
                (mit if x["k"] == k else gegen).append(x)
            andere = []
            for qn, label, z in (("betfair", "Betfair", "€"), ("stake", "Stake", "$")):
                q = (g.get("q") or {}).get(qn) or {}
                sv = q.get("seiten") or {}
                summe = sum(sv.values())
                if summe >= 3000:
                    pc = round(100 * (sv.get(k) or 0) / summe)
                    andere.append(f"{label} {pc} % " + ("✅" if pc >= 55 else "⚠️ dagegen" if pc <= 35 else "≈ geteilt"))
            if andere or mit or gegen:
                zeilen.append("")
                zeilen.append(f"🤝 <b>Geld auf {e(namen.get(k) or seite)} anderswo</b>")
                if andere:
                    zeilen.append("   " + " · ".join(andere))
                if mit or gegen:
                    t = []
                    if mit:
                        t.append(f"+{len(mit)} belegte{'r' if len(mit) == 1 else ''} Wal{'e' if len(mit) > 1 else ''} mit ({geld(sum(x['usd'] for x in mit), '$')})")
                    if gegen:
                        t.append(f"⚠️ {len(gegen)} dagegen ({geld(sum(x['usd'] for x in gegen), '$')})")
                    zeilen.append("   " + " · ".join(t))

        mk = urllib.parse.quote(re.sub(r"^(.*?\d{4}-\d{2}-\d{2})-.+$", r"\1", str(o.get("markt") or "")))
        zeilen.append("")
        zeilen.append(f'<a href="https://polymarket.com/event/{mk}">Markt öffnen</a> · '
                      f'<a href="https://polymarket.com/profile/{e(o.get("wallet"))}">Wallet ansehen</a>')
        # Lucas 20.10.: Wal-Pushes ins eigene Buch (vorher rechnete nur das alte Projekt sie ab)
        beleg = ({"art": "wal", "id": o.get("markt"), "titel": o.get("spiel"), "heim": None, "gast": None,
                  "liga": (g or {}).get("liga"), "sport": o.get("sport") or "Fußball", "anpfiff": o.get("anpfiff"),
                  "markt": "Polymarket", "auswahl": o.get("seite"), "anzeige": seite, "quote": round(1 / preis, 3),
                  "preis": preis, "usd": round(usd), "wallet": o.get("wallet"), "live": False,
                  "faktor": round(usd / float(schnitt), 2) if schnitt and usd else None,   # 02.11.: Einsatz ÷ üblicher Einsatz
                  "top5": top5, "pinPp": pin_pp} if preis and 0 < preis < 1 else None)
        gr = []
        if pnl and pnl > 0:
            gr.append(f"🏆 Wallet mit +{geld(pnl, '$')} Gewinn")
        if schnitt and usd and usd / float(schnitt) >= 1.5:
            gr.append(f"🔥 setzt sonst Ø {geld(schnitt, '$')}, diesmal {q2(usd / float(schnitt))}× so viel")
        pub = (_pub("wal", (f"{g.get('heim')} – {g.get('gast')}" if g and not nebenmarkt else str(o.get("spiel") or "")),
                    (g or {}).get("liga"), round(1 / preis, 2), seite, roh=o.get("seite"), anpfiff=o.get("anpfiff"),
                    sport=o.get("sport"), betrag=pubmod.geld(usd, "$"), gruende=gr) if preis and 0 < preis < 1 else None)
        if pub:
            pub["faktor"] = round(usd / float(schnitt), 2) if schnitt and usd else None     # Public-Regel 3
            pub["usd"] = usd                                                                    # Public-Regel 36
            _mit(pub, usd)
            # 10.11. (Lucas: X-Post „lieblos"): dieselben Bausteine wie der Telegram-Push, für die englische X-Fassung
            pub["x"] = {"bars": [[str(namen[sk] or ""), round(p, 3), sk == k] for sk, p in reihe] if (k and reihe) else [],
                        "pnl": pnl, "n": n, "clv": o.get("clv"), "preis": preis, "ein": ein,
                        "faktor": round(usd / float(schnitt), 2) if schnitt and usd else None, "slug": o.get("markt")}
        # Wal-Regel 2 (Lucas 06.11. 13:50, Dynamo Dresden: $1,1k bei einem Wallet, das sonst Ø $17k setzt): unter ¼ des
        # üblichen Einsatzes kein Push — still als „walKlein" mitbuchen (bis 06.11.: unter ¼ n=13, −39 %)
        if beleg:
            wer_k = e(str(o.get("name") or "")[:24]) if o.get("profi") and o.get("name") else f"Wallet {e(str(o.get('wallet'))[2:6])}"
            beleg = {**beleg, "w8": {"markt": o.get("markt"), "seite": k or o.get("seite"), "streit": w8_streit, "gegenUsd": round(w8_usd),
                                     "kurz": f"⚠️ <b>Gegen-Wal</b> · {geld(usd, '$')} auf <b>{e(seite)}</b> ({wer_k}"
                                             + (", Sport-Profi" if o.get("profi") else "") + ") — beide Seiten belegt, <b>Signal neutral</b>"}}
        # W7: unter der Schwelle kein Push — still als „walUnter" gebucht, damit sich die neue Grenze prüfen lässt
        if unter_w7:
            if beleg:
                yield f"wu|{o.get('wallet')}|{o.get('markt')}|{o.get('seite')}", None, None, {**beleg, "art": "walUnter"}
            continue
        if schnitt and usd and usd / float(schnitt) < WAL_MIN_FAKTOR:
            if beleg:
                yield f"wk|{o.get('wallet')}|{o.get('markt')}|{o.get('seite')}", None, None, {**beleg, "art": "walKlein"}
            continue
        if w11 and beleg:
            beleg = {**beleg, "w11": True}
        if typ != "wal" and beleg:
            beleg = {**beleg, "typ": typ}         # Statistik zählt sie eigens (build.statistik)
        if typ == "profiEin":
            pub = None                            # W12: Profi-Einstieg erst nur im Money-Channel, bis die Bilanz steht
        # W9: Sport-Profi unterhalb der Top-Grenze → kein Push, still
        # W10: die Untergrenze muss in beiden Rechnungen (aufs Geld und je Wette) halten → die kleinere zählt
        if o.get("profi") and not (min(o.get("renditeUg") or 0, o.get("flachUg") if o.get("flachUg") is not None else 0) >= W9_MIN_UG
                                   and (o.get("n") or 0) >= W9_MIN_N):
            if beleg:
                yield f"wb|{o.get('wallet')}|{o.get('markt')}|{o.get('seite')}", None, None, {**beleg, "art": "walProfiB", "regelW": "W9"}
            continue
        # W8: Streit → keine eigene Karte; main() antwortet auf einen früheren Wal-Push zum Markt oder bucht still
        yield key, "\n".join(zeilen) + "\n", None, beleg, (None if w8_streit else pub)


def _stake_fuehrt(g, auswahl, markt, radar):
    """Liegt die Stake-Auswahl (Sieg-Markt) live gerade vorn? → Beleg fürs Schattenbuch, sonst None. REIN."""
    if not auswahl or str(markt or "").lower() not in ("match result", "1x2", "winner", "match winner", "match odds", "fulltime result"):
        return None
    teile = [x.strip().lower() for x in str(g.get("spiel") or "").split(" - ")]
    if len(teile) != 2:
        return None
    for sp in radar:
        h, gg = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
        if not (h[:5] and gg[:5] and h[:5] in teile[0] and gg[:5] in teile[1]):
            continue
        st = (sp.get("live") or {}).get("stand")
        if not st or st[0] is None or st[1] is None:
            return None
        a = str(auswahl).lower()
        k = 0 if h[:5] in a else 1 if gg[:5] in a else None
        if k is None or st[k] <= st[1 - k]:
            return None
        return {"art": "stakeFuehrt", "id": str(sp.get("id")), "heim": sp.get("heim"), "gast": sp.get("gast"), "liga": sp.get("liga") or g.get("liga"),
                "anpfiff": sp.get("anpfiff") or g.get("anpfiff"), "top5": bool(sp.get("top5")), "live": True, "markt": "Match Odds",
                "auswahl": sp.get("heim") if k == 0 else sp.get("gast"), "stand": st, "lage": "vorn"}
    return None


def _stake_team(gruppe, radar, t0):
    """Lucas 03.11. (Platense, Deportivo: Team gewann, Spiel-Burst-Paket verlor): still mitmessen, ob „dem Team folgen"
    trägt — Sieg-Markt bei Betfair zur Quote beim Erkennen, art „stakeTeam". Nur Fußball (Betfair-Radar). REIN."""
    z = next((x for x in sorted(gruppe, key=lambda x: -(x.get("usd") or 0)) if "Spiel-Burst" in str(x.get("art") or "")), None)
    if not z or not z.get("auswahl"):
        return None
    teile = [x.strip().lower() for x in str(z.get("spiel") or "").split(" - ")]
    if len(teile) != 2:
        return None
    a = str(z["auswahl"]).lower()
    for sp in radar:
        h, gg = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
        if not (h[:5] and gg[:5] and h[:5] in teile[0] and gg[:5] in teile[1]):
            continue
        k = "heim" if (h[:5] in a or teile[0][:5] in a) else "gast" if (gg[:5] in a or teile[1][:5] in a) else None
        q = (sp.get("quoten") or {}).get(k) if k else None
        if not isinstance(q, (int, float)) or q <= 1:
            return None
        lv = sp.get("live") or {}
        return (f"tm|{z.get('spiel')}|{t0:%Y-%m-%dT%H:%M}", None, None,
                {"art": "stakeTeam", "id": str(sp.get("id")), "heim": sp.get("heim"), "gast": sp.get("gast"),
                 "liga": sp.get("liga") or z.get("liga"), "anpfiff": sp.get("anpfiff") or z.get("anpfiff"),
                 "top5": bool(sp.get("top5")), "live": z.get("phase") == "live", "markt": "Match Odds",
                 "auswahl": sp.get(k), "quote": q, "usd": z.get("usd"), "maerkte": z.get("markt"),
                 "stand": lv.get("stand"), "minute": lv.get("min")})
    return None


# REGEL S7 (Lucas 16.11. 14:59, „das nimm noch rein, wenn noch nicht im Money-Channel"): das Stake-Paket als Team-Sieg
# vor Anpfiff (bisher still „stakeTeam": 38 Tipps, 71 % bei 51 % erwartet, +58 % ±26) geht in den Money-Kanal — nur wenn
# derselbe Burst NICHT schon als normaler Stake-Push kam (12 von 38 kamen schon so). Quote ab 1,40 (wie Stake-Pushes),
# nicht Public. Gemessen wird weiter über „stakeTeam" (die stille Zeile ist dieselbe Wette).
def _stake_team_push(b, gruppe):
    q = b.get("quote")
    if not isinstance(q, (int, float)) or q < 1.40:
        return None
    ko = ts(b.get("anpfiff"))
    if ko and ko <= JETZT:
        return None
    usd = sum(z.get("usd") or 0 for z in gruppe if "Spiel-Burst" in str(z.get("art") or "")) or b.get("usd") or 0
    wann = f"Anpfiff {ko.astimezone(ZoneInfo('Europe/Vienna')):%H:%M}" if ko else "vor Anpfiff"
    text = (f"🟢 <b>Stake-Paket · Team-Sieg</b>\n"
            f"<b>{e(b.get('heim'))} – {e(b.get('gast'))}</b>\n{e(b.get('liga'))} · {wann}\n\n"
            f"💵 <b>{geld(usd, '$')}</b> Stake-Highroller auf <b>{e(b.get('auswahl'))}</b> in mehreren Märkten"
            + (f" ({e(b.get('maerkte'))})" if b.get("maerkte") else "") + "\n"
            f"🎯 Als Sieg-Tipp: <b>{e(b.get('auswahl'))}</b> @ <b>{q2(q)}</b> (Betfair)\n"
            # 30.11. (Lucas „ja"): die „71 % getroffen" stammten aus der Strähne, aus der S7 entstand (45 Tipps +52 %);
            # vorwärts seit 16.11. 50 Tipps, 58 % bei 57 % erwartet, +6 % — die Zahl weckte falsche Erwartungen
            f"<i>Info, kein belegter Vorsprung (Regel S7)</i>")
    return f"tp|{b.get('id')}|{b.get('auswahl')}", text, 24, None


def _bf_sieg_quote(spiel, auswahl, markt, radar):
    """Betfair-Quote (Sieg-Markt) für eine Stake-Auswahl ohne eigene Quote — nur Team-Sieg oder Remis. REIN."""
    # 07.11. 17:30 (Lucas: „Stake trifft so gut, kommt aber nie in den Kanal"): auch Pakete aus mehreren Märkten
    # („Asian Handicap, Match Result, …") — gemessen als stakeTeam: 33 Tipps, 67 % bei 50 % erwartet, +37,7 %.
    # Nur Märkte, die eindeutig KEIN Team-Tipp sind (Tore, Ecken …), bleiben ohne Quote.
    if markt and not re.search(r"match result|1x2|winner|match odds|asian handicap|draw no bet|double chance|handicap",
                               str(markt), re.I):
        return None
    teile = [x.strip().lower() for x in str(spiel or "").split(" - ")]
    if len(teile) != 2:
        return None
    a = str(auswahl or "").lower()
    for sp in radar:
        h, gg = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
        if not (h[:5] and gg[:5] and h[:5] in teile[0] and gg[:5] in teile[1]):
            continue
        k = ("remis" if a in ("draw", "remis", "unentschieden", "x") else
             "heim" if (h[:5] in a or teile[0][:5] in a) else "gast" if (gg[:5] in a or teile[1][:5] in a) else None)
        q = (sp.get("quoten") or {}).get(k) if k else None
        return q if isinstance(q, (int, float)) and q > 1 else None
    return None


_KS1_RAUSCHEN = {"club", "city", "united", "sport", "sports", "sporting", "football", "futbol", "calcio", "deportivo", "atletico",
                 "athletic", "reserve", "reserves", "women", "youth"}


def _ks1_worte(name):
    import unicodedata
    t = __import__("namen").ascii_flach(str(name or "")).lower()
    return {x for x in re.split(r"[^a-z0-9]+", t) if len(x) >= 4 and x not in _KS1_RAUSCHEN}


def _ks1_spiel(w, radar):
    """Regel KS1: Betfair-Spiel, wenn der Namensanfang nicht passt (Kuching City FC – Borneo Samarinda bei Stake, Kuching FA –
    Pusamania Borneo FC bei Betfair). Beide Seiten teilen ein Namenswort, oder eine Seite und der Anpfiff (± 20 Min) —
    und nur, wenn genau ein Spiel passt. REIN."""
    teile = [x.strip() for x in str(w.get("spiel") or "").split(" - ")]
    if len(teile) != 2:
        return None
    h0, g0, ko = _ks1_worte(teile[0]), _ks1_worte(teile[1]), ts(w.get("anpfiff"))
    treffer = []
    for sp in radar:
        h, g = bool(h0 & _ks1_worte(sp.get("heim"))), bool(g0 & _ks1_worte(sp.get("gast")))
        k = ts(sp.get("anpfiff"))
        nah = bool(ko and k and abs((ko - k).total_seconds()) <= 20 * 60)
        if (h and g) or ((h or g) and nah):
            treffer.append(sp)
    return treffer[0] if len(treffer) == 1 else None


def _ks1_beleg(w, sp, radar):
    """Regel KS1: die Stake-Auswahl beim Betfair-Spiel buchen, damit sie über unsere Ergebnisse abgerechnet wird — Sieg,
    Tore aufs ganze Spiel und auf die 1. Halbzeit (x.5 als Betfair-Markt, asiatische Linien als „Pinnacle Total").
    Andere Märkte (Torschütze, n-tes Tor …) über die Stake-Wette selbst. REIN."""
    markt, a = str(w.get("markt") or "").strip(), str(w.get("auswahl") or "").strip()
    basis = {"liga": sp.get("liga") or w.get("liga"), "anpfiff": sp.get("anpfiff") or w.get("anpfiff"),
             "live": w.get("phase") == "live", "quote": w.get("quote"), "usd": w.get("usd"), "sport": "Fußball",
             "minute": w.get("minute"), "id": str(sp.get("id")), "heim": sp.get("heim"), "gast": sp.get("gast"),
             "top5": bool(sp.get("top5"))}
    mt = re.match(r"^(over|under)\s+(\d+(?:\.\d+)?)$", a, re.I)
    hz = re.match(r"^(1st half|first half|half time)\b", markt, re.I)
    if mt and re.search(r"(^|- |half time )(total|total goals|asian total|over/under|goals over/under)$", markt, re.I):
        r, linie = mt.group(1).capitalize(), mt.group(2)
        if linie.endswith(".5"):
            m_ = f"First Half Goals {linie}" if hz else f"Over/Under {linie} Goals"
            return {**basis, "markt": m_, "auswahl": f"{r} {linie} Goals"}
        return {**basis, "markt": ("First Half " if hz else "") + "Pinnacle Total", "auswahl": f"{r} {linie}"}
    if not hz and re.search(r"^(1x2|match result|match winner|winner|fulltime result)$", markt, re.I):
        teile = [x.strip().lower() for x in str(w.get("spiel") or "").split(" - ")]
        al = a.lower()
        h, g = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
        wer = ("The Draw" if al in ("draw", "remis", "x") else
               sp.get("heim") if len(teile) == 2 and (h[:5] in al or teile[0][:5] in al) else
               sp.get("gast") if len(teile) == 2 and (g[:5] in al or teile[1][:5] in al) else None)
        if wer:
            return {**basis, "markt": "Match Odds", "auswahl": wer}
    if not w.get("betId"):
        return None
    return {**basis, "id": f"stake:{w.get('eventId')}", "markt": markt or None, "auswahl": a, "stakeBets": [w["betId"]]}


def _stake_beleg(g, z, auswahl, quote, radar):
    """10.11. (Stake-Check, Lucas „ja"): den GESENDETEN Stake-Push selbst ins Buch — genau diese Auswahl zu genau dieser
    Quote. Fußball mit Betfair-Spiel und Sieg-/Tor-Markt: über unsere Ergebnisse; sonst (E-Sport, Sondermärkte): über die
    abgerechnete Stake-Wette derselben Auswahl. Vorher maß die Statistik das Gesamtergebnis des Wals. REIN."""
    if not auswahl:
        return None
    markt = str(z.get("markt") or "").strip()
    nur_sieg = "Spiel-Burst" in str(z.get("art") or "") or "," in markt
    basis = {"art": "stake", "liga": g.get("liga"), "anpfiff": g.get("anpfiff"), "live": g.get("phase") == "live",
             "quote": quote if isinstance(quote, (int, float)) else None, "usd": g.get("usd"), "faktor": g.get("faktor"),
             "sport": g.get("kat"), "stakeArt": z.get("art"), "stakeMarkt": markt or None, "minute": g.get("minute")}
    teile = [x.strip().lower() for x in str(g.get("spiel") or "").split(" - ")]
    a = str(auswahl).strip()
    if (g.get("kat") or "Fußball") == "Fußball" and len(teile) == 2:
        for sp in radar:
            h, gg = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
            if not (h[:5] and gg[:5] and h[:5] in teile[0] and gg[:5] in teile[1]):
                continue
            bf = None
            if nur_sieg or re.search(r"^(1x2|match result|match winner|winner|fulltime result|match odds)$", markt, re.I):
                al = a.lower()
                k = ("The Draw" if al in ("draw", "remis", "x", "unentschieden") else
                     sp.get("heim") if (h[:5] in al or teile[0][:5] in al) else sp.get("gast") if (gg[:5] in al or teile[1][:5] in al) else None)
                if k:
                    bf = ("Match Odds", k)
            else:
                m_ = re.match(r"^(over|under)\s+(\d+\.5)$", a, re.I)
                if m_ and re.search(r"^(total|total goals|asian total|over/under|goals over/under)$", markt, re.I):
                    bf = (f"Over/Under {m_.group(2)} Goals", f"{m_.group(1).capitalize()} {m_.group(2)} Goals")
            if bf:
                return {**basis, "id": str(sp.get("id")), "heim": sp.get("heim"), "gast": sp.get("gast"),
                        "anpfiff": sp.get("anpfiff") or g.get("anpfiff"), "top5": bool(sp.get("top5")),
                        "markt": bf[0], "auswahl": bf[1], "liga": sp.get("liga") or g.get("liga")}
            break
    if not z.get("betIds"):
        return None
    hg = [x.strip() for x in str(g.get("spiel") or "").split(" - ")]
    return {**basis, "id": f"stake:{z.get('eventId') or g.get('spiel')}", "heim": hg[0] if len(hg) == 2 else g.get("spiel"),
            "gast": hg[1] if len(hg) == 2 else "", "markt": markt or None, "auswahl": a,
            "stakeBets": list(z.get("betIds") or []), "nurSieg": nur_sieg}


def stake(d):
    """Lucas 18.10. (Brighton 3:0: Push „$127k @ 1,48, live" — die $127k und 1,48 waren der Burst von VOR dem Spiel,
    ausgelöst hat ein neuer $17k-Spiel-Burst bei 3:0): je Push nur die Signale, die zusammen kamen (≤ 5 Min), mit
    IHREN Zahlen. Führt ein Team bei Betfair unter 1,40, oder liegt die Quote des Bursts unter 1,40 → kein Push."""
    sig = []
    for z in (d.get("stake") or {}).get("heute") or []:
        t = ts(z.get("zeit"))
        if t and (JETZT - t).total_seconds() <= FRISCH_MIN * 60:
            sig.append((t, z))
    sig.sort(key=lambda x: x[0], reverse=True)
    radar = (d.get("radar") or {}).get("spiele") or []

    def klar_vorn(spiel):
        teile = [x.strip().lower() for x in str(spiel or "").split(" - ")]
        if len(teile) != 2:
            return False
        for sp in radar:
            h, g = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
            if h[:5] and g[:5] and h[:5] in teile[0] and g[:5] in teile[1]:
                return bool(sp.get("klarVorn") or sp.get("entschieden"))
        return False

    def stand_bei(spiel, t0):
        """09.12. (Lucas, Garhwal – Hindustan, Über 2,5 @ 1,60 bei „Stand 1:1" — die Wette kam bei 0:1): Stand zum
        Zeitpunkt der Wette aus dem Betfair-Torverlauf. → (stand, unsicher) oder None. unsicher = ein Tor fiel zwischen
        zwei Betfair-Ständen, die die Wette einrahmen."""
        teile = [x.strip().lower() for x in str(spiel or "").split(" - ")]
        if len(teile) != 2 or not t0:
            return None
        for sp in radar:
            h, g = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
            if not (h[:5] and g[:5] and h[:5] in teile[0] and g[:5] in teile[1]):
                continue
            tore = [x for x in (sp.get("saeulen") or {}).get("tore") or [] if x.get("t")]
            if not tore:
                lv = sp.get("live") or {}
                return (lv["stand"], False) if lv.get("stand") == [0, 0] else None
            stand, unsicher = tore[0].get("vor"), False
            for x in tore:
                if ts(x["t"]) <= t0:
                    stand, unsicher = x["stand"], False
                elif x.get("tVor") and ts(x["tVor"]) < t0:
                    unsicher = True
            return (stand, unsicher) if isinstance(stand, list) and len(stand) == 2 else None
        return None

    def jetzt_live(spiel):
        """Lucas 03.11. (Ryukyu – Gifu: Push sagte 16', im Spiel stand es schon 30' und 1:2): die Stake-Daten kommen
        über den Mac-Runner bis ~15 Min verspätet an. Darum steht der aktuelle Stand vom Betfair-Radar dabei."""
        teile = [x.strip().lower() for x in str(spiel or "").split(" - ")]
        if len(teile) != 2:
            return None
        for sp in radar:
            h, g = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
            if h[:5] and g[:5] and h[:5] in teile[0] and g[:5] in teile[1]:
                lv = sp.get("live") or {}
                st = lv.get("stand")
                if isinstance(lv.get("min"), (int, float)) and isinstance(st, list) and len(st) == 2:
                    return int(lv["min"]), st
        return None

    def stake_top5(z):
        teile = [x.strip().lower() for x in str(z.get("spiel") or "").split(" - ")]
        if len(teile) == 2:
            for sp in radar:
                h, g_ = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
                if h[:5] and g_[:5] and h[:5] in teile[0] and g_[:5] in teile[1]:
                    return bool(sp.get("top5"))
        return str(z.get("liga") or "") in STAKE_TOP5_EINDEUTIG

    import top3 as _t3

    def bf_spiel(z):
        """Betfair-Spiel zum Stake-Spiel: Namensanfang wie stake_top5, sonst Team-Schlüssel wie in den Top 3."""
        teile = [x.strip().lower() for x in str(z.get("spiel") or "").split(" - ")]
        if len(teile) != 2:
            return None
        for sp in radar:
            h, g_ = str(sp.get("heim") or "").lower(), str(sp.get("gast") or "").lower()
            if h[:5] and g_[:5] and h[:5] in teile[0] and g_[:5] in teile[1]:
                return sp
        k = _t3.schluessel(teile[0], teile[1])
        return next((sp for sp in radar if k and _t3.schluessel(sp.get("heim"), sp.get("gast")) == k), None)

    benutzt = set()
    for t0, z0 in sig:
        if id(z0) in benutzt:
            continue
        gruppe = [z for t, z in sig if z.get("spiel") == z0.get("spiel") and abs((t - t0).total_seconds()) <= 300]
        for z in gruppe:
            benutzt.add(id(z))
        g = max(gruppe, key=lambda z: z.get("usd") or 0)
        tm = _stake_team(gruppe, radar, t0)
        if tm:
            yield tm
        regulaer = False
        for _einmal in (0,):           # 16.11.: continue verlässt nur diesen Block — danach ggf. der Team-Sieg-Push (S7)
            mit_auswahl = next((z for z in sorted(gruppe, key=lambda z: -(z.get("usd") or 0)) if z.get("auswahl")), None)
            auswahl = (mit_auswahl or {}).get("auswahl")
            quote = (mit_auswahl or {}).get("quote") or g.get("quote")
            quelle_q = "stake"
            if not quote and auswahl:
                # Public-Regel 10 (Lucas 07.11.): 83 von 123 Stake-Signalen kamen ohne Quote → nie im Kanal, nie abgerechnet.
                # Sieg-Markt: die Betfair-Quote derselben Auswahl nehmen (wie bei stakeTeam).
                quote = _bf_sieg_quote(g.get("spiel"), auswahl, (mit_auswahl or g).get("markt"), radar)
                quelle_q = "betfair" if quote else "stake"
            if (isinstance(quote, (int, float)) and quote < 1.40) or (g.get("phase") == "live" and klar_vorn(g.get("spiel"))):
                continue
            # REGEL S5 (Lucas 12.11., Italy – France $47k in 5 Wetten: „die Stake-Bursts in den Top-Ligen sind sonst zu einfach,
            # da spielen viele hohe Beträge"): in den Top-5 inkl. Champions League und Nations League erst ab $50k — dieselbe
            # Grenze wie beim Stake-Dauerzufluss dort. Liganamen bei Stake sind mehrdeutig („Premier League", „Bundesliga",
            # „Serie A" gibt es mehrfach), darum zuerst das Betfair-Spiel fragen, sonst nur die eindeutigen Namen.
            if (g.get("usd") or 0) < STAKE_TOP5_MIN_USD and stake_top5(g):
                continue
            # REGEL S6 (Lucas 13.11., G2 – Falcons BLAST: „$463k auf G2 @ 1,58" sofort verloren — „diese Top-Teams sind wertlos,
            # gibt bessere Picks"): bei den großen E-Sport-Turnieren setzen Fans auf die bekannten Teams riesige Beträge, oft auf
            # BEIDE Seiten (am selben Tag $62k auf Falcons vor Anpfiff, $463k auf G2 live; Vitality $75k, dann MOUZ $43k).
            # Dort keine Stake-Pushes mehr — still gemessen wird weiter.
            if g.get("kat") == "E-Sport" and STAKE_ES_TIER1.search(str(g.get("liga") or "")):
                continue
            # REGEL S7 (Lucas 22.11. 17:45: „wenn auf Stake 100.000 auf Barcelona gespielt werden — who cares … die Top 5 sind
            # Gambler, wie damals die großen E-Sport-Turniere"; Auswertung 93 Stake-Pushes seit 10.11.: Spiel-Burst 49, −15 %;
            # Top-Ligen 12, 33 % bei 57 % erwartet, −39 %): Spiel-Bursts und Top-5-Spiele nur noch, wenn das Stake-Geld
            # mindestens 5 % des Betfair-Volumens desselben Spiels ausmacht (wie Public-Regel R38). Darunter still („stakeKlein").
            # Dazu steht bei jedem Stake-Push das Betfair-Volumen im Buch (bfEur, bfAnteil) — Nachprüfung nach einer Woche.
            bsp = bf_spiel(g)
            bf_eur = (bsp or {}).get("eur") if isinstance((bsp or {}).get("eur"), (int, float)) else None
            bf_ant = round((g.get("usd") or 0) * STAKE_USD_EUR / bf_eur, 4) if bf_eur else None
            spiel_burst = any("Spiel" in str(z.get("art") or "") for z in gruppe)
            if bf_ant is not None and bf_ant < STAKE_BF_ANTEIL and (spiel_burst or (bsp or {}).get("top5") or stake_top5(g)):
                try:
                    bk = _stake_beleg(g, mit_auswahl or g, auswahl, quote, radar)
                except Exception:  # noqa: BLE001
                    bk = None
                if bk:
                    yield (f"sk|{g.get('spiel')}|{t0:%Y-%m-%dT%H:%M}", None, None,
                           {**bk, "art": "stakeKlein", "bfEur": round(bf_eur), "bfAnteil": bf_ant, "spielBurst": spiel_burst})
                continue
            # Lucas 31.10. (Accrington – Northampton 40' 1:0, $18k auf Accrington @ 1,40: „Macht keinen Sinn, oder?"): REGEL S2 —
            # wie beim Betfair-Zufluss seit 30.10.: Live-Geld auf das Team, das gerade führt (egal wie knapp), wird nicht gepusht,
            # nur still gemessen (art „stakeFuehrt", Sieg-Markt beim Betfair-Spiel). Auswertung mit den anderen am 13.11.
            fs = _stake_fuehrt(g, auswahl, (mit_auswahl or g).get("markt"), radar) if g.get("phase") == "live" else None
            if fs:
                yield f"sf|{g.get('spiel')}|{t0:%Y-%m-%dT%H:%M}", None, None, {**fs, "quote": quote, "usd": g.get("usd"), "minute": g.get("minute")}
                continue
            # Lucas 18.10. (Málaga – Sociedad: Torlinien-Burst von 20:01 kam um 20:30, Spiel schon aus): live ist ein
            # Burst nach 10 Min Geschichte — die Stake-Datei des alten Projekts kommt manchmal 20–30 Min verspätet an.
            # 19.10.: 15 statt 10 Min — der Seitenbau sieht einen Burst erst mit dem nächsten Stake-Lauf (bis ~10 Min nach
            # Erkennung); mit 10 Min fiel z. B. Al Fayha – Al Ahli (Über, $42k, 16:49) knapp durch und kam nie.
            if g.get("phase") == "live" and (JETZT - t0).total_seconds() > 15 * 60:
                continue
            # Lucas 20.10. (Fenerbahçe – Slavia: Spiel-Burst kam ~10 Min nach Abpfiff, „live"): Fußball ist ~110 Min nach
            # Anpfiff aus. Kam der Burst so spät oder ab der 88. Minute, ist es Schluss-/Abrechnungsgeld, kein Signal.
            ko = ts(g.get("anpfiff"))
            minute = g.get("minute")
            # 10.11. (Stake-Check): 2 von 3 Live-Zeilen kamen ohne Anpfiff/Minute → Schlussgeld rutschte durch (bei denen mit
            # Anpfiff lagen 19 von 67 über 100 Min nach Anpfiff). Fehlt beides, die Minute beim Geld aus dem Betfair-Stand schätzen.
            if not ko and not isinstance(minute, (int, float)) and g.get("phase") == "live":
                jl0 = jetzt_live(g.get("spiel"))
                if jl0:
                    minute = jl0[0] - (JETZT - t0).total_seconds() / 60
            if (g.get("kat") or "Fußball") == "Fußball" and g.get("phase") == "live" and (
                    (ko and ((JETZT - ko).total_seconds() > 110 * 60 or (t0 - ko).total_seconds() > 100 * 60))
                    or (isinstance(minute, (int, float)) and minute >= 88)):
                continue
            arten = []
            for z in gruppe:
                if z.get("art") and z["art"] not in arten:
                    arten.append(z["art"])
            key = f"st|{g.get('spiel')}|{t0:%Y-%m-%dT%H:%M}"
            phase = ("live" + (f" {g['minute']}'" if g.get("minute") else "")) if g.get("phase") == "live" else "vor Anpfiff"
            if g.get("phase") == "live":
                alt_min = (JETZT - t0).total_seconds() / 60
                jl = jetzt_live(g.get("spiel"))
                sb = stand_bei(g.get("spiel"), t0)
                if sb:
                    phase += f" · Stand bei der Wette {sb[0][0]}:{sb[0][1]}" + (" (Tor um diese Zeit)" if sb[1] else "")
                if alt_min >= 4:
                    phase += f" (Geld um {t0.astimezone(ZoneInfo('Europe/Vienna')):%H:%M}, vor {alt_min:.0f} Min)"
                if jl:
                    phase += f"\n⏱ jetzt {jl[0]}' · Stand {jl[1][0]}:{jl[1][1]}"
                    if sb and not sb[1] and list(jl[1]) != list(sb[0]):
                        phase += "\n⚠️ seit der Wette ist ein Tor gefallen — die Quote gilt so nicht mehr"
            text = (f"🟢 <b>Stake · {e(' + '.join(arten))}</b>\n"
                    f"<b>{e(g.get('spiel'))}</b>\n{e(g.get('liga'))} · {phase}\n\n"
                    f"💵 <b>{geld(g.get('usd'), '$')}</b> in {g.get('wetten')} Wetten" + (f" auf <b>{e(auswahl)}</b>" if auswahl else "")
                    + (f" @ {q2(quote)}" + (" (Betfair-Quote)" if quelle_q == "betfair" else "") if quote else "") + "\n"
                    + (f"📏 {q2(g.get('faktor'))}-mal so viel wie in dieser Liga üblich\n" if g.get("faktor") else "")
                    + (f"🗂 {e((mit_auswahl or g).get('markt'))}\n" if (mit_auswahl or g).get("markt") else ""))
            mk = (mit_auswahl or g).get("markt")
            pub = _pub("stake", str(g.get("spiel") or "").replace(" - ", " – "), g.get("liga"), quote, auswahl,
                       markt=None if quelle_q == "betfair" or str(mk or "").lower() in ("match result", "1x2", "winner", "match winner")
                       else re.sub(r"\s*-\s*Twoway$", "", str(mk or "")) or None,
                       anpfiff=g.get("anpfiff"), live=g.get("phase") == "live", minute=g.get("minute"), sport=g.get("kat"),
                       betrag=pubmod.geld(g.get("usd"), "$"),
                       gruende=[f"🎯 {g.get('wetten')} Großwetten innerhalb weniger Minuten",
                                f"📏 {q2(g.get('faktor'))}× so viel wie in dieser Liga üblich" if g.get("faktor") else ""]) if auswahl else None
            _mit(pub, g.get("usd"))
            if pub:
                pub["x"] = {"wetten": g.get("wetten"), "faktor": g.get("faktor")}
                pub["faktor"] = g.get("faktor")                                                  # Public-Regel 37
                pub["burst"] = "Burst" in arten         # R44 (30.11.): live nur mit einer sehr großen Einzelwette
            try:
                beleg = _stake_beleg(g, mit_auswahl or g, auswahl, quote, radar)
            except Exception as exc:  # noqa: BLE001
                print(f"  stake-beleg: {exc}")
                beleg = None
            if beleg:
                beleg.update(bfEur=round(bf_eur) if bf_eur else None, bfAnteil=bf_ant, spielBurst=spiel_burst,   # Regel S7
                             burst="Burst" in arten)                                                          # R44
            regulaer = True
            yield key, text, None, beleg, pub
        if tm and not regulaer and not tm[3].get("live"):
            tp = _stake_team_push(tm[3], gruppe)
            if tp:
                yield tp

    # ── Regel KS1: große Einzelwette in einem kleinen Spiel (Spielgröße = Betfair-Geld auf diesem Spiel) ──
    for w in d.get("stakeKS") or []:
        t0 = ts(w.get("zeit"))
        bsp = bf_spiel(w) or _ks1_spiel(w, radar)
        bf_eur = (bsp or {}).get("eur") if isinstance((bsp or {}).get("eur"), (int, float)) else None
        if not t0 or not bsp or not bf_eur:
            continue                    # ohne Betfair-Spiel keine Größe — kein Urteil
        bf_name = f"{bsp.get('heim')} - {bsp.get('gast')}"       # Stand/Minute über das Betfair-Spiel selbst
        if w.get("phase") == "live":
            if (JETZT - t0).total_seconds() > KS2_LIVE_ALTER_MIN * 60:
                continue
            sb0, jl0 = stand_bei(bf_name, t0), jetzt_live(bf_name)
            if sb0 and (sb0[1] or (jl0 and list(jl0[1]) != list(sb0[0]))):
                continue
        ant = round((w.get("usd") or 0) * STAKE_USD_EUR / bf_eur, 3)
        klein = bf_eur < KS1_SPIEL_MAX and ant >= KS1_ANTEIL
        beleg = _ks1_beleg(w, bsp, radar)
        if beleg:
            beleg.update(art="stakeKS" if klein else "stakeKSaus", bfEur=round(bf_eur), bfAnteil=ant, regel="KS2",
                         stakeMarkt=w.get("markt"), stakeAuswahl=w.get("auswahl"), stakeQuote=w.get("quote"))
        key = f"ks|{w.get('eventId')}|{w.get('auswahlId') or w.get('auswahl')}"
        if not klein:
            if beleg:
                yield key + "|aus", None, None, beleg
            continue
        if w.get("phase") == "live":
            phase = "live" + (f" {w['minute']}'" if isinstance(w.get("minute"), (int, float)) else "")
            sb = stand_bei(bf_name, t0)
            if sb:
                phase += f" · Stand bei der Wette {sb[0][0]}:{sb[0][1]}" + (" (Tor um diese Zeit)" if sb[1] else "")
            alt_min = (JETZT - t0).total_seconds() / 60
            if alt_min >= 4:
                phase += f" (Wette um {t0.astimezone(ZoneInfo('Europe/Vienna')):%H:%M}, vor {alt_min:.0f} Min)"
            jl = jetzt_live(bf_name)
            if jl:
                phase += f"\n⏱ jetzt {jl[0]}' · Stand {jl[1][0]}:{jl[1][1]}"
                if sb and not sb[1] and list(jl[1]) != list(sb[0]):
                    phase += "\n⚠️ seit der Wette ist ein Tor gefallen — die Quote gilt so nicht mehr"
        else:
            ko = ts(w.get("anpfiff"))
            phase = f"Anpfiff {ko.astimezone(ZoneInfo('Europe/Vienna')):%H:%M}" if ko else "vor Anpfiff"
        mal = (w.get("usd") or 0) * STAKE_USD_EUR / bf_eur
        text = (f"🟢 <b>Stake · Großwette im kleinen Spiel</b>\n"
                f"<b>{e(w.get('spiel'))}</b>\n{e(w.get('liga'))} · {phase}\n\n"
                f"💵 <b>{geld(w.get('usd'), '$')}</b> in einer Wette auf <b>{e(w.get('auswahl'))}</b> @ {q2(w.get('quote'))}\n"
                f"🗂 {e(w.get('markt'))}\n"
                f"🏦 Auf Betfair liegen auf dem ganzen Spiel nur {geld(bf_eur)} — die Wette allein ist "
                + (f"{q2(mal)}-mal so viel" if mal >= 1 else f"{round(100 * mal)} % davon") + "\n"
                f"<i>Neue Regel KS2 · wird gemessen, noch kein Beleg</i>")
        yield key, text, None, beleg


def _geld_block(fl, minuten, vorher=None, seit=None):
    """Lucas 18.10. („immer noch verwirrend"): statt drei Prozentzahlen EIN Bild — der ganze Markt je Auswahl
    als Balken mit Betrag, das neue Geld dahinter. Die Auswahl mit dem Zufluss ist fett.
    30.11. (Lucas, Besiktas – Galatasaray: „davon €57k neu — das stimmt so nicht, es ist ja nicht neu zur Meldung davor"):
    vorher = {auswahl: Stand} aus der letzten Meldung derselben Serie → „(+€7k seit 18:10)"; sonst mit Bezugszeit
    „(+€57k seit 17:53)". Ohne beides bleibt „(davon … neu)"."""
    vt = fl.get("marktVerteilung") or []
    if not vt:
        return _anteil_balken(remis(_auswahl_de(fl.get("auswahl"))), fl.get("anteil"), " des neuen Geldes")
    mg = sum(x[1] for x in vt) or 1
    breite = max(len(remis(_auswahl_de(x[0]))[:14]) for x in vt)
    zeilen = []
    for name, vol, quote, neu in vt:
        n = max(0, min(10, round(10 * vol / mg)))
        lab = remis(_auswahl_de(name))[:14].ljust(breite)
        # Lucas 22.10. („liegen 16k auf Über 2,5 oder 13k+12k?"): der Betrag ist der STAND, das neue Geld steckt darin
        if vorher and vorher.get("vt") is not None:
            plus = vol - (vorher["vt"].get(name) or 0)
            z = f"{lab} {'▓' * n}{'░' * (10 - n)} {geld(vol):>6}" + (f" (+{geld(plus)} seit {vorher['zeit']})" if plus >= 500 else "")
        elif seit:
            z = f"{lab} {'▓' * n}{'░' * (10 - n)} {geld(vol):>6}" + (f" (+{geld(neu)} seit {seit})" if neu >= 500 else "")
        else:
            z = f"{lab} {'▓' * n}{'░' * (10 - n)} {geld(vol):>6}" + (f" (davon {geld(neu)} neu)" if neu >= 500 else "")
        zeilen.append(z)
    kopf = f"🏦 So liegt der <b>{e(_markt_de(fl.get('markt')))}</b> jetzt ({geld(mg)} im ganzen Markt):\n"
    return kopf + "<code>" + e("\n".join(zeilen)) + "</code>\n"


_VT_CACHE = {}


def _vt_spiel(b):
    """Betfair-Spiel zum Beleg: über die matchId, sonst (Stake-Belege „stake:…") über die Teamnamen wie in den Top 3."""
    import top3 as _t3
    bf = _VT_CACHE["bf"]
    sid = str(b.get("id") or "")
    if sid in bf:
        return bf[sid]
    k = _t3.schluessel(b.get("heim"), b.get("gast"))
    if not k:
        return None
    if "bfk" not in _VT_CACHE:
        _VT_CACHE["bfk"] = {}
        for m in bf.values():
            kk = _t3.schluessel(m.get("home"), m.get("away"))
            if kk:
                _VT_CACHE["bfk"].setdefault(kk, m)
    return _VT_CACHE["bfk"].get(k)


_VT_SIEG = ("Match Odds", "Draw No Bet", "Draw no Bet", "1x2", "Match Winner", "Moneyline", "Match Winner - Twoway")


def _vt_markt(m, markt, auswahl):
    """(Betfair-Markt, Runner-Name, nur zwei Teams?) — 21.11.: Stake nennt Märkte und Auswahlen anders („Over 1.5",
    „Rayo Vallecano de Madrid", „Draw No Bet"); bisher blieb die Verteilung dann „unbekannt"."""
    import top3 as _t3
    mks = (m or {}).get("markets") or {}
    a = str(auswahl or "")
    ou = re.match(r"^(Over|Under)\s+(\d+\.5)", a, re.I)
    if markt in mks:
        name = markt
    elif ou:
        name = f"Over/Under {ou.group(2)} Goals"
    elif not markt or any(str(markt).startswith(x) for x in _VT_SIEG):
        name = "Match Odds"
    else:
        return None, None, False
    mk = mks.get(name) or {}
    runner = [r.get("name") for r in mk.get("runners") or []]
    if a in runner:
        r = a
    elif ou:
        r = next((x for x in runner if re.match(rf"^{ou.group(1)}\s+{re.escape(ou.group(2))}\b", str(x), re.I)), None)
    elif re.match(r"^(the )?draw$|^x$|^remis$", a, re.I):
        r = "The Draw" if "The Draw" in runner else None
    else:
        t = _t3.team(a)
        r = next((x for x in runner if x != "The Draw" and _t3.team(x) == t), None)
    dnb = name == "Match Odds" and str(markt or "").lower().startswith("draw no bet")
    return (name if mk else None), r, dnb


def verteilung(d, b):
    """Public-Regel R34: (Anteil der gewählten Seite am ganzen Markt 0–1, Markt-Betrag) oder None. Betfair: gematchtes Geld je
    Auswahl im Markt (betfair_prices.json). Polymarket: offene Positionen je Seite (poly_buch.json), sonst die Käufe
    je Seite aus dem Fluss. REIN bis aufs einmalige Lesen der beiden Dateien.
    21.11. (Lucas „ja, repariert die Namensgeschichte"): Stake-Belege und abweichende Namen finden ihr Betfair-Spiel über
    die Teamnamen, ihren Markt und ihre Auswahl über die Linie bzw. das Team; „Draw No Bet" zählt ohne das Remis."""
    if not b:
        return None
    sid, art = str(b.get("id") or ""), b.get("art")
    try:
        if sid.isdigit() or sid.startswith("stake:") or art in ("stake", "stakeTeam", "stakeWal"):
            if "bf" not in _VT_CACHE:
                _VT_CACHE["bf"] = {str(m.get("matchId")): m for m in (json.loads((BASIS / ".bf" / "betfair_prices.json").read_text(encoding="utf-8")).get("matches") or [])}
            m = _vt_spiel(b)
            name, r, dnb = _vt_markt(m, b.get("markt"), b.get("auswahl"))
            if not name or not r:
                return None
            mk = m["markets"][name]
            v = {x.get("name"): float(x.get("vol") or 0) for x in mk.get("runners") or [] if not (dnb and x.get("name") == "The Draw")}
            ges = sum(v.values())
            return (round(v[r] / ges, 3), round(ges)) if ges >= 500 and r in v else None
        if art in ("pserie", "pfluss", "wal"):
            if "pm" not in _VT_CACHE:
                _VT_CACHE["pm"] = {str(x.get("key")): x for x in json.loads((BASIS / "poly_buch.json").read_text(encoding="utf-8"))}
            e_ = _VT_CACHE["pm"].get(sid) or {}
            lab = e_.get("labels") or {}
            seiten = {lab.get(k, k): float(v or 0) for k, v in (e_.get("seiten") or {}).items()}
            if seiten:                                   # Seiten ohne offene Positionen fehlen sonst → Anteil 0, nicht „unbekannt"
                for k_ in lab:
                    seiten.setdefault(lab[k_], 0.0)
            if not seiten or sum(seiten.values()) < 500:
                pf = next((m for m in (d.get("polyFluss") or {}).get("maerkte") or [] if str(m.get("key")) == sid), {})
                seiten = {str(k): float(v or 0) for k, v in (pf.get("alle") or {}).items()}
            ges = sum(seiten.values())
            if ges < 500:
                return None
            # 26.11. (Lucas: „Polymarket liefert alles — wie können wir die Verteilung nicht haben?"): das Remis-Label heißt
            # „Draw (Celta vs. Bournemouth)" und enthält beide Teamnamen → zwei Treffer → None → R34 „Verteilung unbekannt".
            # Erst exakter Name; Remis-Labels nur, wenn auch die Auswahl ein Remis ist.
            want = b.get("anzeige") or b.get("auswahl")
            remis_w = bool(re.match(r"^(draw|remis|the draw|unentschieden)\b", str(want or ""), re.I))
            ziel = [k for k in seiten if k in (b.get("auswahl"), b.get("anzeige"))]
            if not ziel:
                ziel = [k for k in seiten if bool(re.match(r"^draw\b", str(k), re.I)) == remis_w
                        and (remis_w or _team_gleich(k, want))]
            return (round(seiten[ziel[0]] / ges, 3), round(ges)) if len(ziel) == 1 else None
    except Exception as exc:  # noqa: BLE001
        print(f"  verteilung: {exc}")
    return None


def _poly_ein_wallet(d, x):
    """13.12. (Lucas, Lorient – Lille: „$245k in 40 Min … kann mir nicht vorstellen, dass die Kohle erst jetzt kam" — es war
    fast alles EIN Wallet, $208k in vier Käufen): wie viel der Serie von der größten Adresse kam. Grundlage sind die größten
    Einzelkäufe des Markts (polyFluss.gross, Top 5) — also eher zu wenig als zu viel. Zeile nur ab 40 % des Betrags. REIN."""
    m = next((m for m in ((d.get("polyFluss") or {}).get("maerkte") or []) if m.get("key") == x.get("id")), None)
    if not m or not x.get("usd"):
        return ""
    je = {}
    for g in m.get("gross") or []:
        if g.get("auf") == x.get("auswahl") and g.get("wallet") and (g.get("vor") or 0) <= (x.get("dauerMin") or 40):
            je[g["wallet"]] = je.get(g["wallet"], 0) + (g.get("usd") or 0)
    if not je:
        return ""
    w, b = max(je.items(), key=lambda t: t[1])
    if b < 0.4 * x["usd"]:
        return ""
    n = sum(1 for g in m.get("gross") or [] if g.get("wallet") == w and g.get("auf") == x.get("auswahl")
            and (g.get("vor") or 0) <= (x.get("dauerMin") or 40))
    return (f"👤 davon <b>{geld(round(b), '$')} von 1 Wallet</b> ({n} {'Kauf' if n == 1 else 'Käufe'}, {w[:6]}…{w[-4:]}) — "
            f"{'fast alles ein Käufer' if b >= 0.75 * x['usd'] else 'ein großer Käufer dabei'}\n")


def _poly_geld_block(d, x, lab):
    """Lucas 09.11. (Phantom – ILLYRIANS: „$9,3k — ist das jetzt viel oder wenig? Keinen Plan, wie viel gesamt auf dem
    Markt liegt"): wie beim Betfair-Push der ganze Markt je Seite als Balken, das neue Geld dahinter.
    Quelle: offene Positionen je Seite (Halter) aus poly_buch.json; sonst nur das gehandelte Volumen."""
    key = str(x.get("id"))
    neu = float(x.get("usd") or 0)
    pf = next((m for m in (d.get("polyFluss") or {}).get("maerkte") or [] if str(m.get("key")) == key), {})
    gesamt = float(pf.get("usd") or 0)
    try:
        e_ = next((b for b in json.loads((BASIS / "poly_buch.json").read_text(encoding="utf-8")) if str(b.get("key")) == key), None)
    except Exception:  # noqa: BLE001
        e_ = None
    gesamt = gesamt or float((e_ or {}).get("betrag") or 0)
    seiten = {(e_.get("labels") or {}).get(k, k): float(v or 0) for k, v in ((e_ or {}).get("seiten") or {}).items() if float(v or 0) >= 1} if e_ else {}
    # Lucas 09.11. 20:41 (Tecnico – Manta, Über 2,5 auf „More Markets"): Nebenmärkte haben keine Halter-Positionen —
    # dann die Käufe je Seite aus dem Polymarket-Fluss (so weit die Abfrage zurückreicht), nur dieselbe Linie
    if not (seiten and sum(seiten.values()) >= neu) and pf.get("alle"):
        alle = {str(k): float(v or 0) for k, v in pf["alle"].items() if float(v or 0) >= 1}
        m_ = re.search(r"\(([^)]*)\)\s*$", str(x.get("auswahl") or ""))
        if m_:
            alle = {k: v for k, v in alle.items() if k.endswith(f"({m_.group(1)})")}
        if alle and sum(alle.values()) >= neu:
            summe = sum(alle.values())
            reihen = sorted(alle.items(), key=lambda kv: -kv[1])[:4]
            name = lambda n: _pm_label(n)[:16]
            breite = max(len(name(n)) for n, _ in reihen)
            zeilen = []
            for n, v in reihen:
                k = max(0, min(10, round(10 * v / summe)))
                z = f"{name(n).ljust(breite)} {'▓' * k}{'░' * (10 - k)} {geld(v, '$'):>6}"
                if n == str(x.get("auswahl")) and neu >= 500:
                    z += f" (davon {geld(neu, '$')} neu)"
                zeilen.append(z)
            rw = pf.get("alleReichweiteMin")
            zeit = (f"letzte {round(rw / 60)} h" if rw and rw >= 90 else f"letzte {round(rw)} Min" if rw else "zuletzt")
            return (f"🏦 So liegt der Markt ({zeit}: {geld(summe, '$')} gekauft"
                    + (f", {geld(gesamt, '$')} gehandelt" if gesamt > summe * 1.05 else "") + "):\n"
                    + "<code>" + e("\n".join(zeilen)) + "</code>\n")
    if seiten and sum(seiten.values()) >= neu:
        summe = sum(seiten.values())
        reihen = sorted(seiten.items(), key=lambda kv: -kv[1])
        kurz = lambda n: "Remis" if str(n).lower().startswith("draw") else re.sub(r"\s+(A?FC|CF|CE|SC)\b", "", str(n))[:16]
        breite = max(len(kurz(n)) for n, _ in reihen)
        zeilen = []
        for n, v in reihen:
            k = max(0, min(10, round(10 * v / summe)))
            z = f"{kurz(n).ljust(breite)} {'▓' * k}{'░' * (10 - k)} {geld(v, '$'):>6}"
            if str(n) in (str(lab), str(x.get("auswahl"))) and neu >= 500:
                z += f" (davon {geld(neu, '$')} neu)"
            zeilen.append(z)
        kopf = (f"🏦 So liegt der Markt jetzt ({geld(summe, '$')} in offenen Positionen"
                + (f", {geld(gesamt, '$')} gehandelt" if gesamt > summe else "") + "):\n")
        return kopf + "<code>" + e("\n".join(zeilen)) + "</code>\n"
    if gesamt:
        return (f"🏦 Im ganzen Markt bisher <b>{geld(gesamt, '$')}</b> gehandelt — die {geld(neu, '$')} der letzten "
                f"{x.get('dauerMin')} Min sind <b>{max(1, round(100 * neu / gesamt))} %</b> davon\n")
    return ""


def _wie_einseitig(pct):
    p = pct or 0
    return (f"praktisch das ganze ({p} %)" if p >= 95 else f"fast das ganze ({p} %)" if p >= 85
            else f"der Großteil ({p} %)")


def _markt_gesamt(fl):
    """„🏦 Sieg-Markt gesamt €48k · davon auf RKC Waalwijk €31k (65 %)"."""
    mg, ag = fl.get("marktGesamt"), fl.get("auswahlGesamt")
    if not mg:
        return ""
    return (f"🏦 {e(_markt_de(fl.get('markt')))} gesamt <b>{geld(mg)}</b>"
            + (f" · davon {e(remis(_auswahl_de(fl.get('auswahl'))))} {geld(ag)} ({round(100 * ag / mg)} %)" if ag else "") + "\n")


def _anteil_balken(name, pct, zusatz=""):
    """Lucas 18.10.: „📊 Over 3.5 Goals ▓▓▓▓▓▓▓░░░ 71 %" — der Balken aus dem alten Push, in allen Pushes."""
    if pct is None:
        return ""
    n = max(0, min(10, round(pct / 10)))
    return f"📊 {e(name)}  <code>{'▓' * n}{'░' * (10 - n)}</code> <b>{round(pct)} %</b>{zusatz}\n"


def _pm_label(t):
    """Polymarket-Etikett lesbar machen — dieselben Regeln wie pmLabel auf der Seite."""
    import re as _re
    t = str(t or "")
    m = _re.match(r"^(Over|Under) \(O/U (\d+)\.5\)$", t)
    if m:
        return f"{'Über' if m.group(1) == 'Over' else 'Unter'} {m.group(2)},5"
    m = _re.match(r"^(.+?) \((.+?) \((-?\d+(?:\.\d+)?)\)\)$", t)
    if m:
        h = float(m.group(3)) * (1 if m.group(1) == m.group(2) else -1)
        return f"{m.group(1)} {'+' if h > 0 else '−'}{str(abs(h)).replace('.', ',')}"
    if t.lower().startswith("gegen both teams to score"):
        return "Beide treffen: Nein"
    if t.lower().startswith("both teams to score"):
        return "Beide treffen: Ja"
    return _re.sub(r"^gegen Draw.*$", "gegen Remis", _re.sub(r"^Draw.*$", "Remis", t))


def _balken(werte):
    """▁▂▃▅▇ — die Säulen als Text für Telegram."""
    zeichen, mx = "·▁▂▃▄▅▆▇█", max(werte or [0])
    return "".join(zeichen[0 if not v else max(1, round(v / mx * 8))] for v in werte) if mx > 0 else ""


SERIE_PUBLIC_LIVE_MIN = 5     # Regel S8 (24.11.): live ab 5× in Folge ein Public-Kandidat
SERIE_PUSH_MIN_QUOTE = 1.40   # Lucas 17.10. (Bayern 1,30): viel Geld auf den klaren Favoriten ist der Normalfall — anzeigen ja, pushen nein


def _stufe(n):
    return 3 if n < 5 else 5 if n < 8 else 8 if n < 12 else 12


def _tor_zeile(x):
    """Zeile „Tor während der Serie" (18.10.; 03.11. REGEL S3: live zählt oben nur das Geld seit dem letzten Tor)."""
    t = x.get("tor")
    if not t:
        return ""
    kopf = f"⚽ <b>Tor während der Serie</b> ({t['von'][0]}:{t['von'][1]} → {t['nach'][0]}:{t['nach'][1]}): "
    if x.get("eur_vorTor") is not None:
        return (kopf + f"oben nur das Geld seit dem {t['nach'][0]}:{t['nach'][1]} — davor kamen weitere "
                f"{geld(x['eur_vorTor'])} im Schnitt @ {q2(t['quoteVorher'])} (zählt nicht)\n")
    if t.get("seitStand") is not None:
        return (kopf + f"<b>{geld(t['seitStand'])}</b> seit dem {t['nach'][0]}:{t['nach'][1]}, "
                f"{geld(x['eur'] - t['seitStand'])} kamen davor im Schnitt @ {q2(t['quoteVorher'])}\n")
    return kopf + f"{geld(t['vorTor'])} kamen vorher, {geld(t['nachTor'])} danach\n"


def serie_vorher(id_, markt, auswahl, jetzt=None, buch=None):
    """30.11.: letzte gesendete Meldung derselben Betfair-Serie (Buch, ≤ 4 h) → {zeit HH:MM Wien, eur, vt}. REIN mit buch."""
    jetzt = jetzt or JETZT
    if buch is None:
        if "buch" not in _VT_CACHE:
            try:
                import bilanz as _b
                _VT_CACHE["buch"] = json.loads(_b.BUCH.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                _VT_CACHE["buch"] = []
        buch = _VT_CACHE["buch"]
    for b in reversed(buch):
        if b.get("art") == "serie" and str(b.get("id")) == str(id_) and b.get("markt") == markt and b.get("auswahl") == auswahl:
            t = ts(b.get("ts"))
            if not t or (jetzt - t).total_seconds() > 4 * 3600:
                return None
            return {"zeit": t.astimezone(ZoneInfo("Europe/Vienna")).strftime("%H:%M"), "eur": b.get("eur"), "vt": b.get("vt")}
    return None


def _zeitlich(x) -> str:
    """Lucas 07.11. (Boca – Defensa 45', „€57k in 75 Min"): die Summe las sich wie gerade eben gekommen, kam aber großteils
    rund um den Anpfiff. Deshalb: wann das Geld kam — Beginn, die letzten 15 Min und der größte Abruf."""
    if x.get("letzte15") is None:
        return ""
    wien = lambda i: ts(i).astimezone(ZoneInfo("Europe/Vienna")).strftime("%H:%M") if ts(i) else "?"
    teile = [f"seit {wien(x.get('seit'))}", f"letzte 15 Min <b>{geld(x['letzte15'])}</b>"]
    sp = x.get("spitze")
    if sp and sp[0]:
        teile.append(f"größter Schub {geld(sp[0])} um {wien(sp[1])}")
    return "⏱ " + " · ".join(teile) + "\n"


def _wien_hm(i):
    t = ts(i)
    return t.astimezone(ZoneInfo("Europe/Vienna")).strftime("%H:%M") if t else None


_GD = {}


def r41_erwartung(x, q0, mi, stand, sieg_markt):
    """Regel R41: Quote, die bei Serienbeginn q0 ohne Tor JETZT zu erwarten wäre. Vor Anpfiff = q0 (die Uhr erklärt
    nichts); live q0 × Uhr-Faktor (markout.uhr_erwartung von Serienbeginn bis jetzt ÷ Modell-Quote bei Serienbeginn — das
    Modell rechnet ohne Marge). None, wenn live nicht rechenbar. REIN."""
    if not x.get("live"):
        return q0
    if not isinstance(mi, (int, float)) or not stand:
        return None
    import markout as _m
    m0 = max(0, mi - (x.get("dauerMin") or 0))
    if mi <= m0 + 0.5:
        return q0
    sq = {v[0]: (q0 if v[0] == x["auswahl"] else v[2]) for v in x.get("marktVerteilung") or []
          if isinstance(v, (list, tuple)) and len(v) > 2 and isinstance(v[2], (int, float)) and v[2] > 1}
    kw = {"sieg_q0": sq, "heim": x.get("heim"), "gast": x.get("gast")} if sieg_markt else {}
    e1 = _m.uhr_erwartung(x.get("markt"), x.get("auswahl"), q0, m0, mi, list(stand), **kw)
    e0 = _m.uhr_erwartung(x.get("markt"), x.get("auswahl"), q0, m0, m0 + 0.01, list(stand), **kw)
    return q0 * e1 / e0 if e1 and e0 else None


def ueberschuss(d, beleg):
    """26.11. (Lucas: „dass da nicht einfach blind Geld am Favoriten gesetzt wird" — Top-5/CL/EL): Wie viel MEHR Geld liegt
    auf der Auswahl, als ihre Quote erwarten lässt? Anteil des gematchten Geldes im Markt minus Wahrscheinlichkeit aus den
    Quoten (auf 100 % normiert), in Prozentpunkten. 75 % auf einen 1,30-Favoriten ≈ 0 pp = blinder Fluss; 92 % ≈ +15 pp.
    Nur Messung (Statistik-Feld „ueb"), keine Regel. Betfair-Märkte: Sieg-Markt aus „verteilung", sonst maerkteDetail/Abs."""
    if not beleg or beleg.get("id") is None or not beleg.get("auswahl"):
        return None
    sp = next((s for s in (d.get("radar") or {}).get("spiele") or [] if str(s.get("id")) == str(beleg.get("id"))), None)
    if not sp:
        return None
    markt, ausw = str(beleg.get("markt") or ""), str(beleg.get("auswahl"))
    if markt in ("", "Match Odds") or not markt:
        reihe = [{"name": v.get("name"), "eur": v.get("eur"), "quote": v.get("quote")} for v in sp.get("verteilung") or []]
    else:
        m = next((m for m in (sp.get("maerkteDetail") or []) + (sp.get("maerkteAbs") or []) if m.get("name") == markt), None)
        reihe = (m or {}).get("auswahl") or []
    ges = sum(float(r.get("eur") or 0) for r in reihe)
    inv = [1 / r["quote"] for r in reihe if isinstance(r.get("quote"), (int, float)) and r["quote"] > 1]
    if ges < 1000 or len(inv) != len(reihe) or len(reihe) < 2:
        return None
    eig = next((r for r in reihe if str(r.get("name")) == ausw), None)
    if not eig:
        return None
    return round(100 * float(eig.get("eur") or 0) / ges - 100 * (1 / eig["quote"]) / sum(inv), 1)


def _uhr_drop(x, q, q_start, minute_jetzt):
    """Regel D1 (Lucas 18.11. 11:23, Kasem Bundit U21 77' 1:0, Über 1,5: „war da der Quotendrop nicht etwas, das man
    highlighten sollte?"): live steigt eine Quote meist mit der Uhr (Über ohne Tor, Führender …). Fällt sie während der
    Serie trotzdem um ≥ 3 % UND liegt ≥ 5 % unter dem, was die Uhr allein erwarten ließe (Grunddrift aus markout, je
    Markt-Art, Quote und Spielphase), hat das Geld sie gedrückt → eigene Zeile. Gemessen still über „uhrDrop" im Buch.
    → (Zeile, Prozent unter Erwartung oder None). REIN bis auf das einmalige Laden der Grunddrift."""
    if not x.get("live") or not isinstance(q, (int, float)) or not isinstance(q_start, (int, float)) or q_start <= 1:
        return "", None
    if q > q_start * 0.97:
        return "", None
    import markout as _m
    dauer = x.get("dauerMin") or 15
    if not isinstance(minute_jetzt, (int, float)):
        return "", None
    # 18.11. 14:30 (D1b): Erwartung per Tor-Rate in Spielminuten (markout.uhr_erwartung) statt Ø-Drift. Sieg-Markt hat
    # hier keine Start-Quoten aller drei Ausgänge → keine Zeile (lieber nichts als falsch).
    erw = _m.uhr_erwartung(x.get("markt"), x.get("auswahl"), q_start, minute_jetzt - min(dauer, 30), minute_jetzt,
                           list(x.get("stand") or (x.get("tor") or {}).get("nach") or []) or None)
    if not erw or q > erw * 0.95 or erw <= q_start * 1.03:     # LD4: nur wo die Uhr die Quote steigen ließe
        return "", None
    unter = round(100 * (1 - q / erw), 1)
    zusatz = f" — nur mit der Uhr wären eher ~{q2(erw)} zu erwarten" if erw and erw > q_start * 1.01 else ""
    return f"🔻 <b>Quote gegen die Uhr gedrückt: {q2(q_start)} → {q2(q)}</b> in {dauer} Min{zusatz}\n", unter


def serie(d):
    """Lucas 17.10.: wiederholter Zufluss auf dieselbe Auswahl („bei jedem Scan wieder 10.000") ist ein
    eigener KPI. Push ab 3 Abrufen in Folge, wieder bei 5, 8 und 12 — nicht bei jedem neuen Treffer."""
    tot_s = {str(s.get("id")) for s in (d.get("radar") or {}).get("spiele") or [] if s.get("entschieden") or s.get("klarVorn")}
    # REGEL S4 (07.11.): abgeebbte Serien still ins Buch — einmal je Auswahl, zur Quote von jetzt
    for x in d.get("serienRuhig") or []:
        if str(x.get("id")) in tot_s or not x.get("quote"):
            continue
        yield (f"sr|{x['id']}|{x['markt']}|{x['auswahl']}", None, None,
               {"art": "serieRuhig", "id": x["id"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": bool(x.get("live")), "markt": x["markt"],
                "auswahl": x["auswahl"], "quote": x["quote"], "eur": x["eur"], "n": x["n"],
                "letzte15": x.get("letzte15"), "schnitt15": x.get("schnitt15")})
    for x in d.get("serien") or []:
        klar = False
        if str(x.get("id")) in tot_s:  # 24.10.: auf der Seite sichtbar, gepusht wird nicht — außer Regel T1 (Tor-Linien, Money)
            if not x.get("live") or not _tor_klar(d, x.get("id"), x.get("markt"), x.get("quote")):
                continue
            klar = True
        if not _quote_ok(x.get("quote"), max([v for v in [x.get("quoteStart")] + [f.get("quoteVorher") for z_ in d.get("zufluss30") or []
                         if str(z_.get("id")) == str(x["id"]) for f in z_.get("fluss") or [] if f.get("auswahl") == x["auswahl"]]
                         if isinstance(v, (int, float))], default=None), bool(x.get("live"))):
            continue
        # Lucas 03.11. (Kobe – Ratchaburi: €241k „@ 1,96", das Geld kam großteils bei 1:0 zu ~1,20, dann 1:1 — „Punkt 1
        # einbauen"): REGEL S3 — live zählt nur das Geld SEIT DEM LETZTEN TOR. Ein Tor macht ein anderes Spiel; Geld davor
        # steht nur als Hinweis dabei. Seit dem Tor braucht es wieder 3 Abrufe in Folge und die Mindestsumme.
        # Regel D1/LD3: Start seit dem letzten Tor — ab dem ZWEITEN Abruf danach (der erste trägt oft noch Vor-Tor-Preise)
        q_seit_tor = x.get("quoteStartUhr") if x.get("eurGesamt") is not None else x.get("quoteStart")
        if x.get("eurGesamt") is not None:          # REGEL S3 (build.serien): Zahlen schon seit dem letzten Tor
            x = {**x, "eur_vorTor": x["eurGesamt"] - x["eur"], "quoteStart": None}
        key = f"se|{x['id']}|{x['markt']}|{x['auswahl']}|{_stufe(x['n'])}" + (f"|{x['tor']['nach'][0]}:{x['tor']['nach'][1]}" if x.get("eur_vorTor") is not None else "")
        q, q0 = x.get("quote"), x.get("quoteStart")
        # Lucas 30.10. (Elversberg 32' 2:0 @ 1,40: „da kommt viel rein, das so Schema hat — filtern wir raus, messen im
        # Hintergrund"): live Dauerzufluss auf ein Team, das schon FÜHRT, wird nicht gepusht, sondern nur still ins Buch
        # geschrieben (art „serieFuehrt"). Nach ~2 Wochen vergleichen mit den gepushten Serien.
        sp_l = next((sp for sp in (d.get("radar") or {}).get("spiele") or [] if sp.get("id") == x["id"]), None) or {}
        st_l = (sp_l.get("live") or {}).get("stand")
        k_l = 0 if x["auswahl"] == x["heim"] else 1 if x["auswahl"] == x["gast"] else None
        if x.get("live") and st_l and st_l[0] is not None and k_l is not None and st_l[k_l] > st_l[1 - k_l]:
            yield (f"sf|{x['id']}|{x['markt']}|{x['auswahl']}", None, None,
                   {"art": "serieFuehrt", "id": x["id"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                    "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": True, "markt": x["markt"], "auswahl": x["auswahl"],
                    "quote": q, "eur": x["eur"], "stand": st_l, "minute": (sp_l.get("live") or {}).get("min"), "lage": "vorn",
                    "n": x["n"]})
            continue
        # Lucas 02.11. (Mallorca – Cádiz 52' 0:1, Push „@ 1,60", Betfair stand längst bei 3,40): die Quote der Serie ist die
        # des letzten Ketten-Blocks — fällt danach ein Tor, ist sie veraltet. Live gilt der JETZIGE Preis der Auswahl; hat er
        # sich um mehr als ein Viertel bewegt, war das Geld vor dem Ereignis → kein Push (das Spiel ist ein anderes).
        if x.get("live"):
            q_jetzt = next((v[2] for v in x.get("marktVerteilung") or [] if isinstance(v, (list, tuple)) and len(v) > 2
                            and v[0] == x["auswahl"] and isinstance(v[2], (int, float)) and v[2] > 1), None)
            if q_jetzt and q and (q_jetzt > q * 1.25 or q_jetzt < q / 1.25):
                continue
            if q_jetzt:
                q = q_jetzt
        # die Quote vor dem Geldfluss kann älter sein als der Serienbeginn (Porto: 1,63 vor 30 Min, Serie ab 1,43)
        vorher = [f.get("quoteVorher") for z_ in d.get("zufluss30") or [] if str(z_.get("id")) == str(x["id"])
                  for f in z_.get("fluss") or [] if f.get("markt") == x["markt"] and f.get("auswahl") == x["auswahl"]]
        q_vor = max([v for v in [q0, *vorher] if isinstance(v, (int, float))], default=q0)
        drop = _drop_zeile(q, q_vor) if not x.get("live") else ""
        richtung = "" if drop else f" (Start {q2(q0)})" if q and q0 and abs(q - q0) >= 0.02 else ""
        # Live steigt die Quote des Führenden/Favoriten mit der Zeit — aber nicht um ein Viertel in einer Dreiviertelstunde.
        # Steigt sie stärker, wurde das gematchte Geld eher von Lay-Seite in den Markt gedrückt (Volumen hat keine Richtung).
        lay_hinweis = ""
        # 05.11. (Athletico-PR – Vasco 10' 0:0, 2,48 → 2,94, Endstand 1:3): nur Sieg-Märkte — bei Tor-Linien steigt die
        # Über-Quote ohne Tor ganz normal mit der Uhr, das ist kein Lay-Zeichen.
        sieg_markt = not re.search(r"Over/Under|Goals|Correct Score", str(x.get("markt") or ""))
        lay_verdacht = bool(x.get("live") and sieg_markt and q and q0 and q > q0 * 1.15 and not x.get("tor"))
        # Regel R40 (25.11., Lucas: Legia U19 – Super Nova U19, Über 3,5: Serie ab 1,44, live 6' 0:0 schon 2,10, 10' 2,46 —
        # „Stats, dass es normal 8:0 stehen müsste, und steht 1:0"): Tor-Linien steigen ohne Tor mit der Uhr — aber nur so
        # weit, wie die Tor-Rate es erklärt. Liegt die Quote > 15 % über dem, was die Uhr seit Serienbeginn allein ergäbe
        # (markout.uhr_erwartung, Poisson), war das gematchte Geld eher Lay → wie R8: kein Public, Hinweis im Money-Channel.
        uhr_lay = None
        if x.get("live") and not sieg_markt and q and q0 and not x.get("tor"):
            import markout as _m
            mi40, st40 = _live_von(d, x["id"])
            if isinstance(mi40, (int, float)) and st40:
                m0 = max(0, mi40 - (x.get("dauerMin") or 0))
                erw40 = _m.uhr_erwartung(x.get("markt"), x.get("auswahl"), q0, m0, mi40, list(st40)) if mi40 > m0 else None
                if erw40 and q > erw40 * 1.15:
                    uhr_lay = erw40
                    lay_verdacht = True
        # Regel R41 (26.11., Lucas: Svay Rieng – Machida, Serie ab 1,68 vor Anpfiff, Public beim Anpfiff zu 1,80 —
        # „wieder ein Kackpick"): R27/R28 sperrten steigende Quoten nur VOR Anpfiff, R8 live erst ab +15 %. Jetzt für
        # jeden Dauerzufluss: Quote beim Push gegen die Quote bei Serienbeginn, abzüglich dessen, was die Uhr erklärt
        # (läuft die Serie live; vor Anpfiff erklärt sie nichts). Bleibt ohne Tor > 5 % Anstieg → Lay-Verdacht wie R8/R40.
        r41 = None
        if not lay_verdacht and q and q0 and not x.get("tor"):
            mi41, st41 = _live_von(d, x["id"]) if x.get("live") else (None, None)
            erw41 = r41_erwartung(x, q0, mi41, st41, sieg_markt)
            if erw41 and q > erw41 * 1.05:
                r41 = erw41
                lay_verdacht = True
        if r41:
            lay_hinweis = (f"⚠️ <i>Quote stieg seit Serienbeginn von {q2(q0)} auf {q2(q)}"
                           + (f" — die Uhr erklärt nur ~{q2(r41)}" if abs(r41 - q0) >= 0.01 else "")
                           + ". Gematchtes Geld kann auch Lay sein: der Markt glaubt eher weniger an diese Seite.</i>\n")
        elif uhr_lay:
            lay_hinweis = (f"⚠️ <i>Quote stieg von {q2(q0)} auf {q2(q)} ohne Tor — die Uhr allein erklärt nur ~{q2(uhr_lay)}. "
                           f"Gematchtes Geld kann auch Lay sein: der Markt glaubt eher weniger an diese Seite.</i>\n")
        elif lay_verdacht:
            lay_hinweis = (f"⚠️ <i>Quote stieg um {round(100 * (q / q0 - 1))} % ohne Tor — mehr als die Spielzeit erklärt. "
                           f"Gematchtes Geld kann auch Lay sein: der Markt glaubt eher weniger an diese Seite.</i>\n")
        qg_ = _geld_quote(d, x["id"], x["markt"], x["auswahl"])
        lv = next((sp.get("live") for sp in (d.get("radar") or {}).get("spiele") or [] if sp.get("id") == x["id"]), None)
        uhr_zeile, uhr_drop = _uhr_drop({**x, "stand": (lv or {}).get("stand")}, q, q0 if q0 is not None else q_seit_tor, (lv or {}).get("min"))
        st = (f"🔴 {lv.get('min')}' · {(lv.get('stand') or [0, 0])[0]}:{(lv.get('stand') or [0, 0])[1]}" if lv else f"⏰ {anpfiff(x.get('anpfiff'))}")
        vh_ = serie_vorher(x["id"], x["markt"], x["auswahl"])
        plus_ = (x["eur"] - vh_["eur"]) if vh_ and isinstance(vh_.get("eur"), (int, float)) else None
        text = (f"🔁 <b>Dauerzufluss</b> · Betfair · <b>{x['n']}× in Folge</b>\n"
                f"{flagge(x.get('land'))}<b>{e(x['heim'])} – {e(x['gast'])}</b>\n{e(x.get('liga'))} · {st}\n\n"
                f"💶 <b>{geld(x['eur'])}</b> in {x['dauerMin']} Min auf <b>{e(remis(_auswahl_de(x['auswahl'])))}</b> @ <b>{q2(q)}</b>{richtung}\n"
                f"<i>= im Schnitt {x.get('anteil')} % von allem, was je Abruf in diesem Markt neu kam</i>\n"
                + _zeitlich(x)
                + (f"➕ seit der letzten Meldung ({vh_['zeit']}): <b>{'+' + geld(plus_) if plus_ >= 500 else 'kaum neues Geld'}</b>\n"
                   if plus_ is not None else "")
                + drop
                + uhr_zeile
                + _geld_quote_zeile(qg_, q, live=bool(x.get("live")))
                + lay_hinweis
                + (stat_zeile(d, x["id"]) if x.get("live") else "")
                + _tor_zeile(x)
                + "\n"
                + (_geld_block({"markt": x["markt"], "auswahl": x["auswahl"], "marktVerteilung": x["marktVerteilung"]}, 0,
                               vorher=vh_, seit=(_wien_hm(x.get("seit")) if x.get("seit") else None))
                   if x.get("marktVerteilung") else "")
                + (f"<code>{_balken(x['saeulen'][-24:])}</code> <i>letzte 2 h, je Säule 5 Min</i>\n" if any(x['saeulen'][-24:]) else "")
                + liga_zeile(d, x.get("liga")))
        mi_, st_ = _live_von(d, x["id"])
        pub = _pub("serie", f"{x['heim']} – {x['gast']}", x.get("liga"), q, remis(_auswahl_de(x["auswahl"])), roh=x["auswahl"],
                   markt=_markt_de(x["markt"]), anpfiff=x.get("anpfiff"), live=bool(x.get("live")), minute=mi_, stand=st_,
                   gruende=[f"{_pbalken(x.get('anteil'))} {x.get('anteil')} % des Geldes",
                            f"⏱ {x['n']}× in Folge · +{geld(x['eur'])} in {_dauer(x.get('dauerMin'))}"])
        pub["layVerdacht"] = lay_verdacht           # Public-Regel 8 (Sieg-Markt) / R40 (Tor-Linie gegen die Uhr)
        if uhr_lay:
            pub["r40"] = True
        if r41:
            pub["r41"] = True
        # Regel S8 → in main(): live erst die zweite (oder spätere) Push-Stufe derselben Serie ist ein Public-Kandidat
        _mit(pub, x.get("eur"), x.get("n"))
        pub["x"] = {"n": x["n"], "min": x.get("dauerMin"), "anteil": x.get("anteil"), "q0": q0, "saeulen": (x.get("saeulen") or [])[-24:]}
        if klar and not (isinstance(q, (int, float)) and q >= TOR_KLAR_MIN_QUOTE):
            continue                  # Regel T1: die JETZIGE Quote zählt
        yield key, text + (T1_ZEILE if klar else ""), None, {"art": "serie", "id": x["id"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                                "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": bool(x.get("live")),
                                "markt": x["markt"], "auswahl": x["auswahl"], "quote": q, "eur": x["eur"],
                                "quoteStart": q0, "anteil": x.get("anteil"), "lay": lay_verdacht, "layUhr": bool(uhr_lay), "lay41": bool(r41), "qGeld": qg_,
                                "n": x.get("n"), "dauerMin": x.get("dauerMin"),
                                "vt": {str(v[0]): v[1] for v in x.get("marktVerteilung") or [] if isinstance(v, (list, tuple)) and len(v) > 1},
                                **({"uhrDrop": uhr_drop, "regelD": "D1"} if uhr_drop is not None else {}),
                                **({"klar": True, "regelT": "T1"} if klar else {})}, (None if klar else pub)
        if lay_verdacht:
            # 06.11. (Lucas „Ja bitte" — Anregung „Reverse Line Movement nicht nur filtern, sondern invertieren"): still die
            # Gegenseite buchen = Lay der Auswahl zur Rück-Quote, auf 1 Einheit Risiko umgerechnet (gewinnt 1/(q−1), wenn die
            # Auswahl NICHT gewinnt). Je Spiel + Auswahl einmal.
            yield (f"lg|{x['id']}|{x['markt']}|{x['auswahl']}", None, None,
                   {"art": "layGegen", "id": x["id"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                    "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": True, "markt": x["markt"],
                    "auswahl": x["auswahl"], "gegen": True, "quoteRueck": q, "quote": round(q / (q - 1), 3),
                    "quoteStart": q0, "eur": x["eur"], "stand": (x.get("live") or {}).get("stand") if isinstance(x.get("live"), dict) else None})
    for x in d.get("polySerien") or []:
        x = poly_frisch(x)
        # wie bei Betfair/Stake: Favoriten-Geld (Quote < 1,40 ≙ Preis > 71 ¢) wird nicht gepusht; ohne Preis auch nicht
        if not x.get("quote") or x["quote"] < SERIE_PUSH_MIN_QUOTE:
            continue
        key = f"ps|{x['id']}|{x['auswahl']}|{_stufe(x['n'])}"
        lab = _pm_label(x["auswahl"])
        # Lucas 18.10.: „gegen Cruzeiro" ausschreiben
        import re as _re
        mg = _re.match(r"^gegen (.+)$", str(x.get("auswahl") or ""))
        if mg and not _re.match(r"^(Draw|Remis|Both)", mg.group(1), _re.I):
            teams = [t.strip() for t in _re.split(r"\s+vs\.?\s+", str(x.get("titel") or ""), flags=_re.I)]
            ander = next((t for t in teams if t and t != mg.group(1) and mg.group(1) not in t and t not in mg.group(1)), None)
            # 23.11. (Lucas, Brøndby – Midtjylland: „gespielt wird Midtjylland gewinnt nicht, aber der Balken ist bei
            # Midtjylland — das versteht keiner"): ein Nein-Kauf ist Geld GEGEN das Team → so schreiben.
            lab = (ander if (x.get("sport") or "Fußball") != "Fußball" and ander
                   else f"gegen {mg.group(1)}" + (f" ({ander} oder Remis)" if ander else ""))
        # Lucas 26.10. (Nemiga – Aurora: erst $37k auf Nemiga vor Anpfiff, 40 Min später live $117k auf Aurora — „passt
        # das?"): kam auf denselben Markt in den letzten 3 h schon ein Dauerzufluss auf die ANDERE Seite, steht das dabei.
        gegen = _poly_gegenrichtung(x)
        # PS1 (Lucas 30.11.: „ich sehe nicht, was man wirklich spielen kann"): Rückblick 381 Tipps live ohne Top-5
        # Fußball +29 %, E-Sport +13 % — vor Anpfiff +4 %, Top-5 −1 %. Kopfzeile sagt, was davon spielbar ist.
        ps1 = bool(x.get("live")) and not x.get("top5")
        kopf = ("✅ <b>Spielbar</b> · live, keine Top-5-Liga (Regel PS1)\n" if ps1
                else "ℹ️ <i>Info — " + ("Top-5-Liga" if x.get("top5") else "vor Anpfiff") + ": bisher ohne Vorsprung</i>\n")
        text = kopf + (f"🔁 <b>Dauerzufluss</b> · Polymarket · <b>{x['n']}× in Folge</b>\n"
                f"{SPORT.get(x.get('sport'), '')} <b>{e(x.get('titel'))}</b>\n{'🔴 live' if x.get('live') else '⏰ ' + anpfiff(x.get('anpfiff'))}\n"
                + (f"↔️ <b>Gegenrichtung</b>: vor {gegen['vorMin']} Min kam der Dauerzufluss auf <b>{e(gegen['anzeige'])}</b>"
                   f" @ {gegen['preis']} ¢ — jetzt kippt das Geld\n" if gegen else "") + "\n"
                + (f"💵 <b>{geld(x['usd'], '$')}</b> in {x['dauerMin']} Min <b>{e(lab.split(' (')[0])}</b>"
                   + (f" — gekauft „{e(mg.group(1))} gewinnt nicht“ = <b>{e(lab.split(' (', 1)[1].rstrip(')'))}</b>" if ' (' in lab else "")
                   if lab.startswith("gegen ") else f"💵 <b>{geld(x['usd'], '$')}</b> in {x['dauerMin']} Min auf <b>{e(lab)}</b>")
                + f" @ {round(x['preis'] * 100)} ¢ = Quote <b>{q2(x['quote'])}</b>\n"
                # Lucas 26.10. („erst 92 %, dann 97 % auf die andere Seite — wie geht das?"): der Anteil gilt nur für DIESES
                # Zeitfenster, nicht für den ganzen Markt — steht jetzt dabei, samt Summe aller Käufe darin
                + f"<i>= {round(x.get('anteil') or 0)} % aller Käufe in diesen {x['dauerMin']} Min "
                  f"({geld(round(x['usd'] * 100 / max(1, x.get('anteil') or 100)), '$')}, nicht nur Wale)</i>\n"
                + _poly_ein_wallet(d, x) + "\n"
                + (lambda blk: (f"<i>Die Liste zeigt, wer auf Sieg hält — das neue Geld läuft gegen {e(mg.group(1))}.</i>\n"
                                if blk and lab.startswith("gegen ") else "") + blk)(_poly_geld_block(d, x, lab))
                + f"<code>{_balken(x['saeulen'])}</code> <i>letzte 4 h, je Säule 10 Min</i>\n"
                f'<a href="https://polymarket.com/event/{urllib.parse.quote(str(x["id"]))}">Markt öffnen</a>\n')
        # Public-Regel 10 (Lucas 07.11.): Polymarket-Dauerzufluss darf in den Kanal, Regeln wie Betfair-Dauerzufluss
        pub = _pub("pserie", _re.sub(r"\s+(A?FC|CF)\b", "", _re.sub(r"\s+vs\.?\s+", " – ", str(x.get("titel") or ""), flags=_re.I)), x.get("liga"), x["quote"], _re.sub(r"\s+(A?FC|CF)\b", "", str(lab)),
                   roh=x["auswahl"], anpfiff=x.get("anpfiff"), live=bool(x.get("live")), sport=x.get("sport") or "Fußball",
                   betrag=pubmod.geld(x.get("usd"), "$"),
                   gruende=[f"🔁 {x['n']}× in Folge neues Geld auf diese Seite", f"{round(x.get('anteil') or 0)} % der Käufe"])
        if pub:
            pub["top5"] = bool(x.get("top5"))          # R43 (28.11.): Top-5 → nicht ins Public (public.passt)
        _mit(pub, x.get("usd"), x.get("n"))
        if pub:
            pub["x"] = {"n": x["n"], "min": x.get("dauerMin"), "anteil": x.get("anteil"), "preis": x.get("preis"), "saeulen": x.get("saeulen") or [], "slug": x.get("id")}
        # Public-Regel 18 (Lucas 09.11. FOKUS – Alliance: „solang sich die Seiten nicht einig sind, ist es ein Coinflip"):
        # hält ein bewährtes Wallet (Rangliste, CLV-Untergrenze > 0) ≥ $5k auf der Gegenseite, oder kam in den letzten 6 h
        # ein Wal-Push auf die Gegenseite, geht die Serie nicht in den Public-Kanal — still gemessen als „pserieGegen".
        # 24.11. Regel R39 (Lucas: „ok mach so — aber in der Push kein Hinweis, verunsichert Leute sonst"): P18 aufgehoben.
        # Gesperrt seit 09.11.: 69 Fälle +18 % ±12 gegen gesendet live +16 % ±6 — die Sperre kostete gute Picks.
        # Die Serie darf jetzt trotz Geld dagegen in den Public, OHNE Hinweis im Text. Weiter still als „pserieGegen"
        # gebucht (Vergleich über id + Auswahl mit den Public-Picks); nach 30 weiteren Public-Picks mit Geld dagegen:
        # liegen sie im Minus, wird wieder gesperrt.
        gw = _poly_gegenwal(d, x)
        if gw and pub:
            pub["gegenWal"] = True
            yield (f"pg|{x['id']}|{x['auswahl']}", None, None,
                   {"art": "pserieGegen", "id": x["id"], "titel": x.get("titel"), "heim": None, "gast": None,
                    "liga": x.get("liga"), "sport": x.get("sport") or "Fußball", "anpfiff": x.get("anpfiff"),
                    "markt": "Polymarket", "auswahl": x["auswahl"], "anzeige": lab, "quote": x["quote"],
                    "preis": x.get("preis"), "live": bool(x.get("live")), "top5": bool(x.get("top5")), "n": x["n"],
                    "gegenWal": gw})
        # Lucas 20.10.: Polymarket-Dauerzufluss ins Buch — Preis zum Push, abgerechnet über das Gamma-Ereignis
        yield key, text, None, {"art": "pserie", "id": x["id"], "titel": x.get("titel"), "heim": None, "gast": None,
                                "liga": x.get("liga"), "sport": x.get("sport") or "Fußball", "anpfiff": x.get("anpfiff"),
                                "markt": "Polymarket", "auswahl": x["auswahl"], "anzeige": lab, "quote": x["quote"],
                                "preis": x.get("preis"), "live": bool(x.get("live")), "top5": bool(x.get("top5")), "n": x["n"],
                                # 28.11. (Lucas, Torino – Lazio $31,9k: „das ist doch wenig für Serie A?"): Betrag mitschreiben,
                                # damit eine Top-5-Schwelle aus Daten statt aus dem Bauch kommt
                                "usd": x.get("usd"), "gegenrichtung": bool(gegen), "ps1": ps1,
                                **({"preisAlt": x["preisAlt"]} if x.get("preisAlt") else {})}, pub
    for x in d.get("stakeSerien") or []:
        if isinstance(x.get("quote"), (int, float)) and x["quote"] < SERIE_PUSH_MIN_QUOTE:
            continue
        key = f"ss|{x['id']}|{x['markt']}|{x['auswahl']}|{_stufe(x['n'])}"
        text = (f"🔁 <b>Dauerzufluss</b> · Stake · <b>{x['n']}× in Folge</b>\n"
                f"{SPORT.get(x.get('sport'), '')} <b>{e(x.get('titel'))}</b>\n{e(x.get('liga'))} · {'🔴 live' if x.get('live') else '⏰ ' + anpfiff(x.get('anpfiff'))}\n\n"
                f"💵 <b>{geld(x['usd'], '$')}</b> in {x['wetten']} Wetten über {x['dauerMin']} Min auf <b>{e(x['auswahl'])}</b>"
                + (f" · letzte @ {q2(x.get('quote'))}" if x.get("quote") else "") + "\n"
                + f"🗂 {e(x.get('markt'))}" + (f" · letzte Wette vor {x['letzteVorMin']} Min" if x.get("letzteVorMin") is not None else "") + "\n"
                + _anteil_balken(x['auswahl'], x.get("anteil"), " der großen Wetten")
                + f"<code>{_balken(x['saeulen'])}</code> <i>letzte 4 h, je Säule 10 Min</i>\n")
        yield key, text, None


GEGENWAL_MIN_USD = 5000


def _poly_gegenwal(d, x):
    """Public-Regel 18: bewährtes Geld auf der Gegenseite desselben Polymarket-Markts — Beschreibung oder None."""
    key, ausw = str(x.get("id")), str(x.get("auswahl"))
    gegen = [w for w in (d.get("polyBelegt") or {}).get(key) or []
             if str(w.get("seite")) != ausw and (w.get("usd") or 0) >= GEGENWAL_MIN_USD and ((w.get("clvUg") or 0) > 0 or w.get("profi"))]
    if gegen:
        w = max(gegen, key=lambda w: w.get("usd") or 0)
        return {"quelle": "belegt", "seite": w.get("seite"), "usd": round(w.get("usd") or 0), "wallet": str(w.get("wallet"))[-4:]}
    for w in ((d.get("pushBilanz") or {}).get("walVerlauf") or [])[-300:]:
        t = ts(str(w.get("zeit") or "") + ("" if "+" in str(w.get("zeit") or "") else "+00:00"))
        if (str(w.get("key")) == key and str(w.get("seite")) != ausw and t and JETZT - t <= timedelta(hours=6)):
            return {"quelle": "walPush", "seite": w.get("seite"), "usd": round(w.get("usd") or 0), "wallet": str(w.get("wallet"))[-4:]}
    return None


def _poly_gegenrichtung(x):
    """Letzter Polymarket-Dauerzufluss auf denselben Markt, aber eine ANDERE Auswahl, in den letzten 3 h — oder None."""
    try:
        import bilanz
        buch = bilanz.laden()
    except Exception:  # noqa: BLE001
        return None
    for b in reversed(buch):
        t = ts(b.get("ts"))
        if not t or JETZT - t > timedelta(hours=3):
            continue
        if b.get("art") == "pserie" and b.get("id") == x.get("id") and b.get("auswahl") != x.get("auswahl"):
            return {"vorMin": round((JETZT - t).total_seconds() / 60), "anzeige": b.get("anzeige") or b.get("auswahl"),
                    "preis": round((b.get("preis") or 0) * 100)}
    return None


def _gleiche_richtung(m1, a1, m2, a2):
    """Zeigen zwei Tipps in dieselbe Richtung? Sieg: dieselbe Auswahl; Tore: beide Über bzw. beide Unter. REIN."""
    m1, m2, a1, a2 = str(m1 or ""), str(m2 or ""), str(a1 or ""), str(a2 or "")
    if m1 == "Match Odds" and m2 == "Match Odds":
        return a1 == a2
    if m1.startswith("Over/Under") and m2.startswith("Over/Under"):
        return a1.lower()[:4] == a2.lower()[:4] and a1.lower()[:4] in ("over", "unde")
    return False


def ki_top3(d):
    """Lucas 10.11. 09:42 (TEST): „wenn ein Spiel sich überschneidet (AI-Pick und Top 3) — highlighten und in den
    CocoBet-Money-Push". Offener AI-Pick (≤ 60 Min alt) + dasselbe Spiel jetzt in den Top 3 in dieselbe Richtung →
    einmal je Spiel melden und still als „kiTop3" buchen.

    Regel K2 ab 11.11. 20:00 (Malmö (W) – Ajax (W): AI-Pick 23. Min @ 2,42, Top-3-Treffer erst zur Halbzeit, der Push
    zeigte trotzdem Minute und Quote von damals): Überschneidung nur, wenn der AI-Pick ≤ 20 Min alt ist UND der Stand
    seitdem gleich blieb. Gebucht wird zur Quote, die die Top 3 JETZT zeigen — die bekommt man beim Push. Vorher (K1):
    60 Min, Quote des AI-Picks."""
    K = d.get("kiPicks") or {}
    picks = [x for x in K.get("heute") or [] if x.get("status") == "offen" and ts(x.get("ts"))
             and (JETZT - ts(x["ts"])).total_seconds() <= 20 * 60]
    if not picks:
        return
    try:
        import top3 as _t3
        oben = _t3.rangliste_t10(d, JETZT)[0][:3]   # T10: dieselben drei wie auf der Seite
    except Exception as exc:  # noqa: BLE001
        print(f"  ki_top3: {exc}")
        return
    for x in picks:
        for rang, t in enumerate(oben, 1):
            if str(t.get("id")) != str(x.get("id")) or not _gleiche_richtung(x.get("markt"), x.get("auswahl"), t.get("markt"), t.get("auswahl")):
                continue
            st_ki, st_jetzt = list(x.get("stand") or []), list(t.get("stand") or [])
            if not st_jetzt or st_ki != st_jetzt:
                break                                  # K2: Tor seit dem AI-Pick (oder Stand unbekannt) → keine Überschneidung
            q_jetzt = t.get("quote")
            if not q_jetzt or q_jetzt < 1.2:
                break
            nm = {"serie": "Dauerzufluss", "neu": "neues Geld", "norm": "Liga-Norm", "quote": "Quote gedrückt", "poly": "Polymarket",
                  "stake": "Stake", "maerkte": "mehrere Märkte", "druck": "Druck", "push": "HZ-Push", "liga": "Liga trägt"}
            sig = ", ".join(nm.get(k, k) for k in t.get("signale") or [])
            text = (f"🤖⭐ <b>AI-Pick + Top 3</b> <i>(Test)</i>\n<b>{e(x.get('heim'))} – {e(x.get('gast'))}</b>\n"
                    f"{e(x.get('liga'))} · Stand {':'.join(str(v) for v in st_jetzt)} · AI-Pick vor {round((JETZT - ts(x['ts'])).total_seconds() / 60)} Min (in der {x.get('minute')}.)\n\n"
                    f"🎯 <b>{e(x.get('tipp') or x.get('auswahl'))}</b> @ {q2(q_jetzt)} jetzt · beim AI-Pick {q2(x.get('quote'))} · spielbar ab {q2(x.get('mindest'))}\n"
                    f"🤖 Modell: Wert +{100 * (x.get('wert') or 0):.0f} % · Geld drauf {geld(x.get('geldEur'))} ({x.get('geldAnteil')} %)\n"
                    f"🏆 Top 3: Platz {rang} mit {str(t.get('punkte')).replace('.', ',')} Punkten ({e(sig)})\n"
                    f"<i>Zwei unabhängige Wege zeigen auf dieselbe Wette — nur Test, nicht public.</i>")
            beleg = {k: x.get(k) for k in ("id", "heim", "gast", "liga", "markt", "auswahl", "tipp", "quote", "fair", "wert", "minute", "stand", "geldEur")}
            beleg.update({"quote": round(q_jetzt, 3), "kiQuote": x.get("quote"), "regel": "K2",
                          "art": "kiTop3", "live": True, "anpfiff": t.get("anpfiff"), "top3Rang": rang, "top3Punkte": t.get("punkte")})
            yield f"kt|{x.get('id')}", text, None, beleg, None
            break


# 17.11. (Lucas: „back und lays … bau das so ein und beobachte das mal"): Spanne der Betfair-Börse (Odds API) zur Auswahl
# 17.11. 09:35: Betfair kommt über die Odds API für Fußball nicht, nur Smarkets/Matchbook — deren Spannen sind vor Anpfiff
# meist riesig (Median 18 %), das sagt über Betfair nichts. Hinweis im Push darum AUS, nur still mitschreiben und beobachten.
SPANNE_HINWEIS = 999.0


def _bfx_index(beleg):
    """0/1/2 (Heim/Remis/Gast) für einen Sieg-Markt-Beleg, sonst None."""
    if not beleg or beleg.get("markt") not in ("Match Odds", None) or beleg.get("art") in ("pinnLinie",):
        return None
    a = str(beleg.get("auswahl") or "")
    if a.lower() in ("the draw", "draw", "remis", "x"):
        return 1
    if a and a == beleg.get("heim"):
        return 0
    if a and a == beleg.get("gast"):
        return 2
    return None


def spanne(d, beleg):
    sp_ = (d.get("bfSpanne") or {}).get(str((beleg or {}).get("id")))
    i = _bfx_index(beleg)
    if not sp_ or i is None or not ts(sp_.get("ts")) or (JETZT - ts(sp_["ts"])).total_seconds() > 12 * 60:
        return None
    bk, ly = sp_["back"][i], sp_["lay"][i]
    if not (isinstance(bk, (int, float)) and isinstance(ly, (int, float)) and bk > 1 and ly >= bk):
        return None
    q_ = {"smarkets": "Smarkets", "matchbook": "Matchbook"}.get(sp_.get("quelle") or "", "Betfair")
    return {"back": bk, "lay": ly, "pct": round((ly / bk - 1) * 100, 1), "quelle": q_}


def markout_live(d, buch):
    """17.11. (Reddit-Kommentar zu den Live-Signalen: „log the Betfair price a few minutes after the signal as well as at
    it, the gap shows how much of the edge is real"): für jeden Live-Beleg auf einem Betfair-Markt die Quote derselben
    Auswahl ~5 und ~10 Min nach dem Push, mit Stand und Minute → „nach5"/„nach10" = [Quote, Stand, Minute]."""
    sp_ = {str(x.get("id")): x for x in (d.get("radar") or {}).get("spiele") or []}
    for b in buch:
        if b.get("status") != "offen" or not b.get("live") or b.get("markt") in (None, "Polymarket"):
            continue
        t0 = ts(b.get("ts"))
        if not t0:
            continue
        alter = (JETZT - t0).total_seconds() / 60
        stufe = "5" if 3 <= alter < 9 else "10" if 9 <= alter < 20 else None
        if not stufe or ("nach" + stufe) in b:
            continue
        s = sp_.get(str(b.get("id")))
        if not s:
            continue
        m = next((m for m in s.get("maerkteDetail") or [] if m.get("name") == b.get("markt")), None)
        q = next((a.get("quote") for a in (m or {}).get("auswahl") or [] if a.get("name") == b.get("auswahl")), None)
        if q is None and b.get("markt") == "Match Odds":
            seite = "heim" if b.get("auswahl") == b.get("heim") else "gast" if b.get("auswahl") == b.get("gast") else \
                    "remis" if str(b.get("auswahl")).lower() in ("the draw", "draw") else None
            q = (s.get("quoten") or {}).get(seite) if seite else None
        lv = s.get("live") or {}
        if isinstance(q, (int, float)):
            b["nach" + stufe] = [q, lv.get("stand"), lv.get("min")]


def markt_vor(d, buch):
    """17.11. (Lucas, Hull City U21: „die Bestätigung des Marktes hat gefehlt" — erst messen, dann eine Topf-Regel):
    für jeden Beleg VOR Anpfiff Quote und Geld der Auswahl beim Push (vor0), nach ~15 (vor15) und ~30 Min (vor30):
    [Quote, Geld auf der Auswahl €, Geld auf den anderen Auswahlen desselben Markts €]."""
    sp_ = {str(x.get("id")): x for x in (d.get("radar") or {}).get("spiele") or []}
    for b in buch:
        if b.get("status") != "offen" or b.get("live") or b.get("markt") in (None, "Polymarket"):
            continue
        t0 = ts(b.get("ts"))
        s = sp_.get(str(b.get("id")))
        if not t0 or not s or s.get("live"):
            continue
        alter = (JETZT - t0).total_seconds() / 60
        stufe = "0" if alter < 6 else "15" if 12 <= alter < 21 else "30" if 27 <= alter < 40 else None
        if not stufe or ("vor" + stufe) in b:
            continue
        m = next((m for m in s.get("maerkteDetail") or [] if m.get("name") == b.get("markt")), None)
        if not m:
            continue
        a = next((a for a in m.get("auswahl") or [] if a.get("name") == b.get("auswahl")), None)
        if not a or not isinstance(a.get("quote"), (int, float)):
            continue
        rest = sum(x.get("eur") or 0 for x in m.get("auswahl") or [] if x is not a)
        b["vor" + stufe] = [a["quote"], round(a.get("eur") or 0), round(rest)]


def schluss_x(d, buch):
    """Vor Anpfiff die Mitte Back/Lay der Börse als zweite Schlussquote an offene Sieg-Markt-Belege schreiben."""
    for b in buch:
        if b.get("status") != "offen" or b.get("live"):
            continue
        ko = ts(b.get("anpfiff"))
        sp_ = (d.get("bfSpanne") or {}).get(str(b.get("id")))
        i = _bfx_index(b)
        if not ko or JETZT >= ko or not sp_ or i is None or not sp_.get("schluss"):
            continue
        x = sp_["schluss"]
        bk, ly = x[1 + i], x[4 + i]
        if isinstance(bk, (int, float)) and isinstance(ly, (int, float)) and bk > 1 and ly >= bk:
            b["schlussX"], b["schlussXTs"] = round((bk + ly) / 2, 3), x[0]


# 17.11. (Lucas: „HD-Märkte und Over-Under bei Pinnacle … im Pinnacle-Tab anzeigen", Regel PL1): jede Handicap-/Über-Unter-
# Bewegung vor Anpfiff, die der Tab zeigt, still ins Buch — zur Pinnacle-Quote, je Spiel, Markt und Seite nur einmal.
# Nur mit Betfair-Spiel (sonst kein Endstand zum Abrechnen). Kein Push, kein Public.
def pinn_linien_still(d):
    for x in (d.get("pinnLinien") or {}).get("vor") or []:
        if not x.get("bfId") or not isinstance(x.get("quote"), (int, float)) or x["quote"] <= 1:
            continue
        l = x.get("linie")
        if x["markt"] == "HZ":                      # Halbzeit-1X2 (Betfair-Name für Remis)
            markt, auswahl = "Half Time", ("The Draw" if x["seite"] == 1 else x["auf"])
        elif not isinstance(l, (int, float)):
            continue
        elif x["markt"].endswith("AH"):
            markt, auswahl = ("First Half " if x["markt"].startswith("HZ") else "") + "Asian Handicap", f"{x['auf']} {l:+g}"
        else:
            markt, auswahl = ("First Half " if x["markt"].startswith("HZ") else "") + "Pinnacle Total", f"{'Over' if x['seite'] == 0 else 'Under'} {l:g}"
        yield (f"pl|{x['id']}|{x['markt']}|{x['seite']}", None, None,
               {"art": "pinnLinie", "id": x["bfId"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": False, "markt": markt, "auswahl": auswahl,
                "quote": x["quote"], "lmarkt": x["markt"].replace("-", ""), "lart": x["art"], "pp": x.get("pp"),
                "schritte": x.get("schritte"), "regel": "PL1"})


def bf_drops_still(d):
    """17.11. Regel BD1 (Lucas: „auf jeden Fall mitschreiben"): Betfair-Drops für Spiele ohne Pinnacle still ins Buch,
    je Spiel + Markt + Auswahl einmal, zur Quote beim ersten Auftauchen. Kein Push."""
    for x in d.get("bfDrops") or []:
        if not isinstance(x.get("quote"), (int, float)) or x["quote"] <= 1:
            continue
        yield (f"bd|{x['id']}|{x['markt']}|{x['auf']}", None, None,
               {"art": "bfDrop", "id": x["id"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": False, "markt": x["markt"], "auswahl": x["auf"],
                "quote": x["quote"], "pp": x.get("pp"), "frisch": x.get("frisch"), "eur": x.get("eur"), "regel": x.get("regel") or "BD1"})


LD2_AN = False           # LD6 (24.11.): Test-Push abgeschaltet
LD_PUSH_UNTER = 15.0     # Regel LD2: Test-Push ab 15 % unter der Uhr (Anzeige/Messung ab 8 %)


def _uhr_text(d, x):
    st = x.get("stand") or [0, 0]
    neu = x.get("neu") or 0
    rot = x.get("rot")
    return (f"⏱ <b>Gegen die Uhr</b> · Betfair · <i>🧪 Test LD2</i>\n"
            f"{flagge(x.get('land'))}<b>{e(x['heim'])} – {e(x['gast'])}</b>\n{e(x.get('liga'))} · 🔴 {x.get('min')}' · {st[0]}:{st[1]}\n\n"
            f"🔻 <b>{e(remis(_auswahl_de(x['auswahl'])))}{' (Sieg)' if x['markt'] == 'Match Odds' else ' (1. HZ)' if str(x['markt']).startswith('First Half') else ''}: {q2(x.get('q0'))} → {q2(x['quote'])}</b>"
            + (f" ({x['spielMin'][0]}' → {x['spielMin'][1]}')" if x.get("spielMin") else "") + "\n"
            f"Nur mit der Uhr wären ~{q2(x.get('erwartet'))} zu erwarten — <b>{str(x.get('unter')).replace('.', ',')} % darunter</b>\n"
            + (f"💶 +{geld(neu)} auf diese Auswahl · {geld(x.get('marktEur'))} im Markt\n" if neu >= 500
               else f"<i>kaum neues Geld ({geld(max(0, neu))}) — nur die Quote bewegt sich · {geld(x.get('marktEur'))} im Markt</i>\n")
            + (f"🟥 Rote Karte im Spiel ({rot[0]}:{rot[1]})\n" if rot else "")
            + "<i>Quote fällt, obwohl die Spielzeit sie steigen ließe — kein Tor im Fenster.</i>\n"
            + liga_zeile(d, x.get("liga")))


def bf_uhr_still(d):
    """18.11. Regel LD1: Betfair live gegen die Uhr still ins Buch — je Spiel + Markt + Auswahl + Stand einmal.
    Markout 10 Min (markout_live) minus Grunddrift ergibt den Live-CLV in der Statistik.
    Regel LD2 (Lucas 18.11. 15:23 „gegen die Uhr können wir gern als Push in den Money-Channel"): ab 15 % unter der Uhr
    zusätzlich ein Test-Push, je Spiel höchstens einer (Schlüssel lp|<Spiel>|…, Sperre in main). Gebucht wird nur die
    stille Zeile — so zählt jeder Fall genau einmal."""
    tot_s = {str(s.get("id")) for s in (d.get("radar") or {}).get("spiele") or [] if s.get("entschieden")}
    for x in d.get("bfUhr") or []:
        if not isinstance(x.get("quote"), (int, float)) or x["quote"] <= 1:
            continue
        # LD6 (24.11., Lucas „wertlos hoch 100"): Test-Push LD2 aus — seit 18.11. 439 Fälle −15,3 %, selbst die echten
        # (≤ 15 % unter der Uhr) nur ±0. Anzeige und stille Messung (lu|) bleiben.
        if LD2_AN and (x.get("unter") or 0) >= LD_PUSH_UNTER and str(x["id"]) not in tot_s:
            yield (f"lp|{x['id']}|{x['markt']}|{x['auswahl']}", _uhr_text(d, x), None, None)
        st = x.get("stand") or [0, 0]
        yield (f"lu|{x['id']}|{x['markt']}|{x['auswahl']}|{st[0]}:{st[1]}", None, None,
               {"art": "bfUhr", "id": x["id"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": True, "markt": x["markt"], "auswahl": x["auswahl"],
                "quote": x["quote"], "quoteStart": x.get("q0"), "erwartet": x.get("erwartet"), "unter": x.get("unter"),
                "stand": st, "minute": x.get("min"), "rot": x.get("rot"), "eur": x.get("neu"), "regel": "LD1"})


def lu1_still(d):
    """09.12. Regel LU1: Quote steigt gegen die Uhr (build.bf_uhr → bfUhrHoch) still ins Buch — die Auswahl selbst zur Quote
    jetzt, je Spiel + Markt + Auswahl + Stand einmal. Kein Push (Lucas: „nur auf der Seite darstellen")."""
    for x in d.get("bfUhrHoch") or []:
        if not isinstance(x.get("quote"), (int, float)) or x["quote"] <= 1:
            continue
        st = x.get("stand") or [0, 0]
        yield (f"lh|{x['id']}|{x['markt']}|{x['auswahl']}|{st[0]}:{st[1]}", None, None,
               {"art": "bfUhrHoch", "id": x["id"], "heim": x["heim"], "gast": x["gast"], "liga": x.get("liga"),
                "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": True, "markt": x["markt"], "auswahl": x["auswahl"],
                "quote": x["quote"], "quoteStart": x.get("q0"), "erwartet": x.get("erwartet"), "ueber": x.get("ueber"),
                "marktEur": x.get("marktEur"), "stand": st, "minute": x.get("min"), "rot": x.get("rot"), "regel": "LU1"})


# Regel UL1 (Lucas 10.12. 12:38, Shashemene – NIB: 99 % des neuen Geldes auf Unter 2,5, er nahm Über 1,5 → 1:1): „es wird echt
# oft das Under gespielt … ich geh davon aus, dass die das Over wollen und Under layen" — still gemessen, kein Push. Auslöser:
# live bis Minute 80, in einer Über/Unter-X,5-Linie (1,5 bis 4,5, ganzes Spiel) im letzten Fenster (live 15 Min) ≥ €3k neues
# Geld und davon ≥ 80 % auf Unter, Über X,5 steht noch bei höchstens 15. Gebucht werden zwei Bücher, je Spiel + Linie einmal (beim ersten Auslösen):
#   ulDarunter — Über (X−1),5 zur Quote jetzt, wenn 1,40 bis 5,00 (Lucas' Spiel: „mindestens 1 Linie darunter")
#   ulGleich   — Über X,5 selbst zur Quote jetzt, wenn bis 15 (Lucas' These: das Unter-Geld ist in Wahrheit Over-Lay)
UL1_NEU_MIN, UL1_ANTEIL, UL1_MIN_MAX, UL1_Q_MIN, UL1_Q_MAX, UL1_Q_GLEICH_MAX = 3000, 0.80, 80, 1.40, 5.0, 15.0


def ul1_still(d):
    for sp in ((d.get("radar") or {}).get("spiele") or []):
        lv = sp.get("live")
        if not lv or (isinstance(lv.get("min"), (int, float)) and lv["min"] > UL1_MIN_MAX):
            continue
        mk = {}
        for m in (sp.get("maerkteDetail") or []) + (sp.get("maerkteAbs") or []):
            if isinstance(m, dict) and m.get("name") not in mk:
                mk[m.get("name")] = m
        for name, m in mk.items():
            r = re.match(r"^Over/Under (\d)\.5 Goals$", str(name))
            if not r or not 1 <= int(r.group(1)) <= 4:
                continue
            x = int(r.group(1))
            aw = {a.get("name"): a for a in (m.get("auswahl") or []) if isinstance(a, dict)}
            u, o = aw.get(f"Under {x}.5 Goals"), aw.get(f"Over {x}.5 Goals")
            neu = sum(max(0, a.get("neu") or 0) for a in aw.values())
            if not u or neu < UL1_NEU_MIN or (u.get("neu") or 0) < UL1_ANTEIL * neu:
                continue
            # fast entschiedene Linie (Über X,5 über 15): Unter-Geld dort ist Abschluss-Geld, kein Signal
            if not o or not isinstance(o.get("quote"), (int, float)) or o["quote"] > UL1_Q_GLEICH_MAX:
                continue
            basis = {"id": sp.get("id"), "heim": sp.get("heim"), "gast": sp.get("gast"), "liga": sp.get("liga"),
                     "anpfiff": sp.get("anpfiff"), "top5": sp.get("top5"), "live": True, "stand": lv.get("stand"),
                     "minute": lv.get("min"), "regel": "UL1", "unterNeu": round(u.get("neu") or 0), "marktNeu": round(neu),
                     "unterLinie": f"Under {x}.5 Goals", "unterQuote": u.get("quote")}
            dm = mk.get(f"Over/Under {x - 1}.5 Goals") if x >= 2 else None
            da = {a.get("name"): a for a in ((dm or {}).get("auswahl") or []) if isinstance(a, dict)}.get(f"Over {x - 1}.5 Goals")
            if da and isinstance(da.get("quote"), (int, float)) and UL1_Q_MIN <= da["quote"] <= UL1_Q_MAX:
                yield (f"ul|{sp.get('id')}|{x}|d", None, None,
                       {**basis, "art": "ulDarunter", "markt": f"Over/Under {x - 1}.5 Goals", "auswahl": f"Over {x - 1}.5 Goals",
                        "quote": da["quote"]})
            if o["quote"] > 1.01:
                yield (f"ul|{sp.get('id')}|{x}|g", None, None,
                       {**basis, "art": "ulGleich", "markt": name, "auswahl": f"Over {x}.5 Goals", "quote": o["quote"]})


def ld7_still(d):
    """24.11. Regel LD7: nachhaltiger Quoten-Drop live (build.bf_nachhaltig) still ins Buch, mit Druck-Index des Teams
    (bei Über: der höhere Index beider Teams) — je Spiel + Markt + Auswahl + Stand einmal."""
    druck = {str(x.get("id")): x for x in ((d.get("druck") or {}).get("spiele") or [])} if isinstance(d.get("druck"), dict) else {}
    for x in d.get("bfNachhaltig") or []:
        st = x.get("stand") or [0, 0]
        dr = druck.get(str(x["id"])) or {}
        if x["markt"] == "Match Odds":
            seite = "heim" if x["auswahl"] == x.get("heim") else "gast"
            idx = (dr.get("index") or 0) if dr.get("seite") == seite else 0
        else:
            idx = dr.get("index") or 0
        yield (f"l7|{x['id']}|{x['markt']}|{x['auswahl']}|{st[0]}:{st[1]}", None, None,
               {"art": "dropDruck" if idx >= 55 else "dropNachh", "id": x["id"], "heim": x["heim"], "gast": x["gast"],
                "liga": x.get("liga"), "anpfiff": x.get("anpfiff"), "top5": x.get("top5"), "live": True, "markt": x["markt"],
                "auswahl": x["auswahl"], "quote": x["quote"], "quoteStart": x.get("q0"), "erwartet": x.get("erwartet"),
                "unter": x.get("unter"), "fall": x.get("fall"), "abrufe": x.get("abrufe"), "druckIndex": idx, "stand": st,
                "minute": x.get("min"), "regel": "LD7"})


# Regel MM2 „Angriffs-Bild" (Lucas 20.11. 23:49, ersetzt MM1 von 22:27): Team Sieg FT/HZ, HZ Über 0,5/1,5, Über 1,5/2,5/3,5
# und Lay-Geld gegen Unter auf diesen Linien — ab 3 gleichzeitig ein Test-Push in den Money-Channel. Erkennung und
# Schwellen in build.mm2_angriff. Gebucht wird das Bein mit dem meisten Geld („mmA"; ein Lay gegen Unter als die
# Über-Wette derselben Linie), die übrigen still („mmABein"), Spiele mit genau 2 Beinen still („mmA2"). Nie Public/X.
# Urteil nach 100 Pushes: trägt, wenn mmA besser abschneidet als Frischer Zufluss / Live-Zufluss im selben Zeitraum.
MM2_MIN = 3


def _mm_wette(b):
    """Bein → (markt, auswahl, quote) der Wette, die das Geld nahelegt. Lay gegen Unter → Über derselben Linie."""
    if b.get("art") != "layUnter":
        return b["markt"], b["auswahl"], b.get("quote")
    ueber = str(b["auswahl"]).replace("Under", "Over")
    q = next((v[2] for v in b.get("marktVerteilung") or [] if v and v[0] == ueber), None)
    return b["markt"], ueber, q


# Regel MM3 (Lucas 05.12. 10:38, nach Rückblick 21.11.–4.12.: gebuchtes MM2-Bein meist Team-Sieg, 115 Pushes +1 % ± 8;
# die Über-Beine aufs ganze Spiel dagegen Über 2,5 98 Tipps +16 % ± 8, Über 1,5 73 Tipps +10 % ± 5, beide Hälften im Plus —
# nachträglich gefunden, Beine desselben Spiels hängen zusammen). Vorab festgelegt: hat ein Angriffs-Bild (≥ 3 Märkte) ein
# Über-Bein aufs ganze Spiel (auch Lay gegen Unter derselben Linie), wird zusätzlich Über 2,5 gebucht, sonst Über 1,5
# („mmAU"), und der Push nennt es als Tipp. mmA bleibt unverändert (Vergleich). Nie Public/X. Prüfung MM3: ab 60 Fällen
# Rendite > 0 mit Untergrenze (− 1 Standardfehler) > 0 → bleibt; sonst Tipp-Zeile wieder weg.
MM3_LINIEN = ("2.5", "1.5")


def mm3_ueber(wetten):
    """(bein, markt, auswahl, quote) des Über-Beins aufs ganze Spiel (2,5 vor 1,5) oder None."""
    for linie in MM3_LINIEN:
        for b, mk, aw, q in wetten:
            if q and re.match(rf"^Over {re.escape(linie)}\b", str(aw)) and not re.search(r"(?i)half|halbzeit|1st", str(mk)):
                return b, mk, aw, q
    return None


def _handel_an():
    """Steht der Polymarket-Kaufschalter (handel.json) auf an? Aus → auch keine „nicht gekauft"-Meldungen (22.12.)."""
    import poly_handel
    return poly_handel.einstellungen()["an"]


def mm2_push(d):
    for z in d.get("mmAngriff") or []:
        live = bool(z.get("live"))
        lv = z.get("live") or {}
        st = lv.get("stand") or [None, None]
        lage = f"{st[0]}:{st[1]}" if live and None not in st else "vor"
        beine = z.get("beine") or []
        wetten = [(b, *_mm_wette(b)) for b in beine]
        def beleg(art, b, mk, aw, q):
            return {**_beleg(art, z, {"markt": mk, "auswahl": aw, "quote": q, "eur": b.get("eur")}, live=live),
                    "nBeine": z.get("n"), "bein": b.get("art"), **({"stand": st, "minute": lv.get("min")} if live else {})}
        b0, mk0, aw0, q0 = wetten[0]
        if (z.get("n") or 0) < MM2_MIN:
            yield (f"a2|{z.get('id')}|{lage}", None, None, beleg("mmA2", b0, mk0, aw0, q0))
            continue
        kopf = (f"{e(z.get('liga'))} · {lv.get('min')}' · <b>{st[0]}:{st[1]}</b>" if live and lv.get("min") is not None and None not in st
                else f"{e(z.get('liga'))} · {anpfiff(z.get('anpfiff'))}")
        zeilen = []
        for b, mk, aw, q in wetten:
            qa, qv = b.get("quote"), b.get("quoteVorher")
            pf = f" ↓ {q2(qv)}" if qa and qv and qa < qv - 0.01 else f" ↑ {q2(qv)}" if qa and qv and qa > qv + 0.01 else ""
            if b.get("art") == "layUnter":
                zeilen.append(f"• <b>{e(_auswahl_de(aw))}</b> <i>{e(_markt_de(mk))}</i>" + (f" @ <b>{q2(q)}</b>" if q else "")
                              + f" · Lay gegen {e(_auswahl_de(b['auswahl']))} ({q2(qa)}{pf}) +{geld(b.get('eur'))}")
            else:
                zeilen.append(f"• <b>{e(remis(_auswahl_de(aw)))}</b> <i>{e(_markt_de(mk))}</i> @ <b>{q2(q)}</b>{pf}"
                              f" · +{geld(b.get('eur'))} ({b.get('anteil')} %)")
        uw = mm3_ueber(wetten)
        bild = (f"{e(z['team'])} soll gewinnen — mit Toren" if z.get("team") and any(b.get("art") != "team" for b in beine)
                else f"{e(z['team'])} soll gewinnen" if z.get("team") else "Tore erwartet")
        text = (f"⚔️ <b>ANGRIFFS-BILD · {z.get('n')} Märkte</b> · Betfair · Test\n"
                f"{flagge(z.get('land'))}<b>{e(z.get('heim'))} – {e(z.get('gast'))}</b>\n"
                f"{kopf}\n\n"
                f"🎯 <b>{bild}</b>\n"
                f"<b>In den letzten {15 if live else 30} Min gleichzeitig:</b>\n" + "\n".join(zeilen) + "\n\n"
                + (stat_zeile(d, z.get("id")) if live else "")
                + liga_zeile(d, z.get("liga"))
                + (f"\n🎯 <b>Tipp: {e(_auswahl_de(uw[2]))} @ {q2(uw[3])}</b> (Regel MM3: Tore-Bein aufs ganze Spiel)\n" if uw else "")
                + "\n<i>Regel MM2 (Test): ≥ 3 Märkte aus Sieg/HZ-Sieg/HZ-Über/Über zugleich, kein Geld dagegen. Nur im Money-Kanal.</i>")
        yield (f"ma|{z.get('id')}|{lage}", text, None, beleg("mmA", b0, mk0, aw0, q0))
        if uw:
            yield (f"mau|{z.get('id')}|{lage}", None, None, beleg("mmAU", *uw))
        for b, mk, aw, q in wetten[1:]:
            if q:
                yield (f"mab|{z.get('id')}|{lage}|{mk}|{aw}", None, None, beleg("mmABein", b, mk, aw, q))


def pin_gegen(d, heim_gast, seite):
    """30.11. (Lucas, Espanyol – Getafe: erst „Pinnacle-Drop Getafe 4,66 → 4,05", gleich danach Wal + CM1 auf Espanyol):
    läuft Pinnacle gegen diese Seite? → (pp, vorher, jetzt, name) oder None. Nur Anzeige + Messung (Feld pinPp)."""
    teile = re.split(r"\s+(?:[–-]|vs\.?)\s+", str(heim_gast or ""), maxsplit=1)
    if len(teile) != 2 or not seite:
        return None
    for x in d.get("pinnAlle") or []:
        if x.get("live") or not ((_team_gleich(teile[0], x.get("heim")) and _team_gleich(teile[1], x.get("gast")))
                                 or (_team_gleich(teile[0], x.get("gast")) and _team_gleich(teile[1], x.get("heim")))):
            continue
        for a in x.get("ausgaenge") or []:
            remis = bool(re.match(r"^(draw|remis)\b", str(seite), re.I))
            if (remis and a.get("name") == "Remis") or (not remis and a.get("name") != "Remis" and _team_gleich(seite, a.get("name"))):
                if isinstance(a.get("pp"), (int, float)):
                    return a["pp"], a.get("vorher"), a.get("quote"), a.get("name")
        return None
    return None


def _pin_zeile(pg):
    if pg and pg[0] <= -2:
        return f"⚠️ <b>Pinnacle läuft dagegen:</b> {e(pg[3])} {q2(pg[1])} → {q2(pg[2])} ({str(pg[0]).replace('.', ',')} pp)"
    return None


def cm1_push(d):
    """20.11. Regel CM1 „Claude-Master" (Lucas 19:13: „eine Push von dir … zum Testen"). Kriterien in build.cm1.
    Test-Push in den Money-Channel, nie Public, nie X. Je Markt höchstens einer (Sperre in main)."""
    for x in d.get("cm1") or []:
        mk = urllib.parse.quote(re.sub(r"^(.*?\d{4}-\d{2}-\d{2})-.+$", r"\1", str(x["key"])))
        z = [f"🧠 <b>CLAUDE-MASTER · Test</b>",
             f"{SPORT.get(x.get('sport'), '')} <b>{e(x.get('titel') or x['key'])}</b>",
             f"🕒 {anpfiff(x.get('anpfiff'))}", "",
             f"🎯 <b>{e(x['seite'])} @ {q2(x['quote'])}</b>  ({round(x['preis'] * 100)}¢ auf Polymarket)", "",
             "<b>Warum</b>",
             (f"✅ Sport-Profi {e(str(x.get('name') or str(x['wallet'])[2:6])[:24])}: {x.get('n')} Wetten in 90 Tagen, Rendite "
              f"{'+' if (x.get('rendite') or 0) >= 0 else ''}{q2(x.get('rendite'))} % (sicher ≥ {q2(x.get('renditeUg'))} %)"
              if x.get("profi") else
              f"✅ Bewährte Wallet {e(str(x['wallet'])[2:6])}" + (f" (Nr. {x['rang']})" if x.get("rang") else "")
              + f": schlägt den Schlusskurs um Ø {q2(x.get('clv'))} pp, sicher ≥ {q2(x.get('clvUg'))} pp, {x.get('n')} Wetten"),
             # 24.11. Regel W3: was sie bei uns und bei Polymarket insgesamt verdient hat
             (f"✅ Gewinn damit: <b>{geld(x['gewinn'], '$')}</b>" if isinstance(x.get("gewinn"), (int, float)) else "✅ Polymarket-Positionen geprüft (W4–W6)")
             if x.get("profi") else
             f"✅ Ihre Wetten bei uns: <b>{'+' if (x.get('roi') or 0) > 0 else ''}{q2(x.get('roi'))} %</b> Rendite ({x.get('nGeld')} abgerechnet)"
             + (f" · Polymarket gesamt <b>{geld(x['pnl'], '$')}</b>" if isinstance(x.get("pnl"), (int, float)) else ""),
             f"✅ Sie hält <b>{geld(x['usd'], '$')}</b> = <b>{q2(x['faktor'])}×</b> ihren üblichen Einsatz ({geld(x['schnittUsd'], '$')})",
             "✅ Kein bewährtes Geld dagegen" if not x.get("gegenUsd") else f"✅ Bewährtes Geld dagegen nur {geld(x['gegenUsd'], '$')}"]
        if x.get("mit"):
            z.append(f"➕ {len(x['mit'])} weitere bewährte Wallet{'s' if len(x['mit']) > 1 else ''} auf derselben Seite "
                     f"({geld(sum(y['usd'] for y in x['mit']), '$')})")
        if x.get("geldSeite") and x.get("geldAlle"):
            z.append(f"📊 {round(100 * x['geldSeite'] / x['geldAlle'])} % des Polymarket-Geldes auf dieser Seite")
        pg = pin_gegen(d, x.get("titel"), x.get("seite"))
        if _pin_zeile(pg):
            z.append(_pin_zeile(pg))
        z += ["", "<i>Rückblick 20.10.–20.11.: genau diese Lage schlug den Schlusskurs im Schnitt um +4,8 % (87 Fälle) — "
                  "der ROI war dabei ±0. Darum Test: Urteil nach 60 Fällen.</i>", "",
              f'<a href="https://polymarket.com/event/{mk}">Markt öffnen</a> · '
              f'<a href="https://polymarket.com/profile/{e(x["wallet"])}">Wallet ansehen</a>']
        yield (f"cm|{x['key']}|{x['seite']}", "\n".join(z), None,
               {"art": "cm1", "id": x["key"], "titel": x.get("titel"), "heim": None, "gast": None, "liga": x.get("liga"),
                "sport": x.get("sport") or "Fußball", "anpfiff": x.get("anpfiff"), "markt": "Polymarket", "auswahl": x["seite"],
                "anzeige": x["seite"], "quote": x["quote"], "preis": x["preis"], "usd": x["usd"], "faktor": x["faktor"],
                "wallet": x["wallet"], "mitN": len(x.get("mit") or []), "gegenUsd": x.get("gegenUsd"), "live": False, "regel": "CM1",
                "pinPp": pg[0] if pg else None})


def cpo_still(d):
    """22.11. Regel CPO1 (Cash · Pressure · Odds): still ins Buch zur Quote beim Erkennen — je Spiel, Markt, Auswahl und
    Spielstand einmal. Kein Push (Lucas: „testweise auf der Übersicht + Statistik")."""
    for x in d.get("cpo") or []:
        st = x.get("stand") or [None, None]
        yield (f"cpo|{x['id']}|{x['markt']}|{x['auswahl']}|{st[0]}:{st[1]}", None, None,
               {"art": "cpo", "id": x["id"], "titel": f"{x.get('heim')} – {x.get('gast')}", "heim": x.get("heim"), "gast": x.get("gast"),
                "liga": x.get("liga"), "land": x.get("land"),
                "anpfiff": x.get("anpfiff"), "markt": x["markt"], "auswahl": x["auswahl"], "anzeige": x["auswahl"], "quote": x["quote"],
                "eur": x.get("eur"), "anteil": x.get("anteil"), "live": True, "stand": st, "minute": x.get("min"),
                "druck": x.get("index"), "unterUhr": x.get("unterUhr"), "erwartet": x.get("erwartet"), "temp": x.get("temp"),
                "regel": "CPO1"})
        if x.get("faellt"):          # 22.11. 12:26 (Lucas: „beste wäre, wenn sie sogar leicht sinkt"): Teilgruppe still
            yield (f"cpof|{x['id']}|{x['markt']}|{x['auswahl']}|{st[0]}:{st[1]}", None, None,
                   {"art": "cpoFaellt", "id": x["id"], "titel": f"{x.get('heim')} – {x.get('gast')}", "heim": x.get("heim"),
                    "gast": x.get("gast"), "liga": x.get("liga"),
                    "land": x.get("land"), "anpfiff": x.get("anpfiff"), "markt": x["markt"], "auswahl": x["auswahl"],
                    "anzeige": x["auswahl"], "quote": x["quote"], "eur": x.get("eur"), "live": True, "stand": st,
                    "minute": x.get("min"), "druck": x.get("index"), "regel": "CPO1"})


def tp_still(d):
    """22.11. Regel TP1 (Torprofil): „torreich – erst x Tore" — live, ≤ 1 Tor, Druck ≥ 55, Form torreich. Still Über (Tore + 0,5)
    zur Betfair-Quote ins Buch, je Spiel und Stand einmal. Kein Push."""
    radar = {str(s.get("id")): s for s in (d.get("radar") or {}).get("spiele") or []}
    for rid, p in (d.get("torprofil") or {}).items():
        sp = radar.get(rid)
        if not p.get("hinweis") or not sp:
            continue
        lv = sp.get("live") or {}
        st, tore = lv.get("stand") or [None, None], p.get("tore")
        li = next((x for x in (sp.get("torFluss") or {}).get("linien") or [] if x.get("l") == tore + 0.5), None)
        q = (li or {}).get("oq")
        if not isinstance(q, (int, float)) or q <= 1.01:
            continue
        markt, aw = f"Over/Under {tore}.5 Goals", f"Over {tore}.5 Goals"
        yield (f"tp|{rid}|{st[0]}:{st[1]}", None, None,
               {"art": "torHinweis", "id": rid, "titel": f"{sp.get('heim')} – {sp.get('gast')}", "heim": sp.get("heim"),
                "gast": sp.get("gast"), "liga": sp.get("liga"), "land": sp.get("land"), "anpfiff": sp.get("anpfiff"),
                "markt": markt, "auswahl": aw, "anzeige": f"Über {tore},5", "quote": q, "live": True, "stand": st,
                "minute": lv.get("min"), "druck": p.get("druck"), "formErw": p.get("erwartung"), "marktRate": p.get("markt"),
                "ue25": p.get("ue25"), "nForm": p.get("n"), "regel": "TP1"})


def pk1_still(d):
    """20.11. Regel PK1: Konsens bewährter Polymarket-Wallets still ins Buch (kein Push) — je Markt + Seite einmal.
    pk1 = ≥ 2 bewährte Wale einig, ≤ $2k bewährtes Geld dagegen; pk1Streit = dieselbe Mehrheit mit Gegenseite."""
    for x in d.get("pk1") or []:
        art = "pk1Streit" if x.get("streit") else "pk1"
        yield (f"pk|{x['key']}|{x['seite']}", None, None,
               {"art": art, "id": x["key"], "titel": x.get("titel"), "heim": None, "gast": None, "liga": x.get("liga"),
                "sport": x.get("sport") or "Fußball", "anpfiff": x.get("anpfiff"), "markt": "Polymarket", "auswahl": x["seite"],
                "anzeige": x["seite"], "quote": x["quote"], "preis": x["preis"], "usd": x["usd"], "nWale": x["nWale"],
                "gegenUsd": x["gegenUsd"], "marktUsd": x.get("marktUsd"), "wale": x.get("wale"), "live": False, "regel": "PK1"})


def profi_still(d):
    """24.11. (Regel-Durchsicht): PK1/CM1-Lagen, die es nur durch Sport-Profis (W4–W6) gibt — still gebucht, damit PK1 und
    CM1 auf der vorab festgelegten Wallet-Menge (CLV-bewährt) bleiben und die Profis trotzdem gemessen werden."""
    for art, liste in (("pk1Profi", d.get("pk1Profi")), ("cm1Profi", d.get("cm1Profi"))):
        for x in liste or []:
            if art == "pk1Profi" and x.get("streit"):
                continue
            yield (f"{art}|{x['key']}|{x['seite']}", None, None,
                   {"art": art, "id": x["key"], "titel": x.get("titel"), "heim": None, "gast": None, "liga": x.get("liga"),
                    "sport": x.get("sport") or "Fußball", "anpfiff": x.get("anpfiff"), "markt": "Polymarket", "auswahl": x["seite"],
                    "anzeige": x["seite"], "quote": x["quote"], "preis": x["preis"], "usd": x["usd"], "live": False,
                    "wallet": x.get("wallet"), "gegenUsd": x.get("gegenUsd"), "marktUsd": x.get("marktUsd"),
                    "regel": "PK1/CM1 mit Profis"})


def ki_ueber(d):
    """Regel A5 (Lucas 07.12. 11:33, Test): Modell-Pick auf Über ohne Top-5 → Test-Push in den Money-Kanal, still als
    „kiUeber" gebucht. Kommt aus ki_picks.py (kiPicks.ueber: kiModell-Picks der letzten 10 Min). Einmal je Spiel."""
    for x in (d.get("kiPicks") or {}).get("ueber") or []:
        q = x.get("quote")
        if not isinstance(q, (int, float)) or q < 1.2:
            continue
        st = ":".join(str(v) for v in x.get("stand") or [])
        text = (f"🤖 <b>KI-Modell · Tore</b> <i>(Test)</i>\n<b>{e(x.get('heim'))} – {e(x.get('gast'))}</b>\n"
                f"{e(x.get('liga'))} · {x.get('minute')}' · {st}\n\n"
                f"🎯 <b>{e(x.get('tipp') or x.get('auswahl'))}</b> @ {q2(q)} · fair {q2(x.get('fair'))} · spielbar ab {q2(x.get('mindest'))}\n"
                f"📊 Modell aus Startquote + Live-Statistik (xG {e(str(x.get('xg') or '–'))}), ohne Blick aufs Geld\n"
                f"<i>Regel A5 (Test): nur Über, ohne Top-5-Ligen. Rückblick zur Quote 5 Min später: 112 Tipps +31 % ± 17 — "
                f"nachträglich gefunden, nur Test, nicht public.</i>")
        u = x.get("darunter") if isinstance(x.get("darunter"), dict) else None
        uq = u.get("quote") if u else None
        if u and isinstance(uq, (int, float)) and uq >= 1.2:
            # A6 (Lucas 07.12. 22:26: „oft ne line darunter mit 2er Quote"): Linie tiefer zeigen + still mitbuchen
            urteil = "Wert laut Modell" if (u.get("wert") or 0) > 0 else "laut Modell kein Wert"
            text += (f"\n↘️ Linie darunter: Über {str(u.get('linie')).replace('.', ',')} @ {q2(uq)} · fair {q2(u.get('fair'))} "
                     f"({urteil}) <i>— Regel A6, still gemessen</i>")
        beleg = {k: x.get(k) for k in ("id", "heim", "gast", "liga", "markt", "auswahl", "tipp", "fair", "wert", "minute", "stand", "anpfiff")}
        beleg.update({"art": "kiUeber", "quote": round(q, 3), "live": True, "top5": False, "regel": "A5"})
        yield f"ku|{x.get('id')}", text, None, beleg
        if u and isinstance(uq, (int, float)) and uq >= 1.2:
            bu = {k: x.get(k) for k in ("id", "heim", "gast", "liga", "minute", "stand", "anpfiff")}
            bu.update({"art": "kiUeberU", "markt": u.get("markt"), "auswahl": u.get("auswahl"), "tipp": u.get("auswahl"),
                       "fair": u.get("fair"), "wert": u.get("wert"), "quote": round(uq, 3), "live": True, "top5": False,
                       "regel": "A6"})
            yield f"kuu|{x.get('id')}", None, None, bu


# 16.11. (Lucas: AI-Picks abdrehen, wenn kein Potenzial): ki_top3 aus, der AI-Pick mit Geld ist beendet (A4)
ARTEN = (serie, zufluss, live, bf_halbzeit, halbzeit, pinnacle, wale, stake, pinn_linien_still, bf_drops_still, bf_uhr_still, pk1_still, cm1_push, mm2_push, ki_ueber, cpo_still, tp_still, profi_still, ld7_still, lu1_still, ul1_still)


# ── Wächter: meldet, wenn eine Datenquelle hängt (einmal), und wenn sie wieder da ist ─────────
# Lucas 17.10.: „Sind da Wächter notwendig?" — ja: Mac aus, Schlüssel abgelaufen, Betwatch down.
# Stake fehlt bewusst: dessen Zeitstempel ist die letzte Meldung, nicht der letzte Abruf (nachts ruhig).
# 25.10.: HZ-Finder und Polymarket laufen längst im eigenen 5-Min-Takt (nicht mehr altes Projekt) — Namen und Grenzen angepasst
WAECHTER = {"betfair": ("Betfair (Betwatch)", 30), "pinnacle": ("Pinnacle (API-Football)", 180), "hz": ("HZ-Finder", 30),
            "polymarket": ("Polymarket-Wale (Mac)", 40), "stakeAbruf": ("Stake-Abruf (Mac)", 30), "polyFluss": ("Polymarket-Fluss (Mac)", 40)}


WI_NAMEN = {"pmHalter": "Polymarket-Halter", "pmFehler": "Polymarket-Abrufe", "pmAufl": "Polymarket-Auflösung",
            "pmWertung": "Polymarket-Wallet-Wertung", "pmVerfall": "Polymarket-Positionen", "pmPnl": "Polymarket-Lebensbilanz",
            "pmFluss": "Polymarket-Fluss", "bfLeer": "Betfair-Radar", "lsLeer": "Live-Statistik",
            "pmProfi": "Polymarket-Profi-Prüfung", "pmProfiFehler": "Polymarket-Profi-Prüfung", "pmProfiDaten": "Polymarket-Profi-Daten",
            "pmProfiStau": "Polymarket-Profi-Prüfung", "pmProfiLuecke": "Polymarket-Sportart-Zuordnung", "pmFelder": "Polymarket-Daten"}


def inhalt_pruefen(d):
    """23.11. (Lucas: „in Zukunft Daten sammeln … so Lücken sind blöd"): der Zeit-Wächter sieht nur, OB eine Quelle läuft.
    Lücken entstanden aber, wenn sie lief und nichts lieferte (14.11. keine Wallet-Wertung, 10.–16.11. kein Geld in den
    Tageswerten, 23.11. ein Lauf ohne Halter, Wochen ohne Lebensbilanz). → {Schlüssel: (Name, Befund)} für alles, was gerade
    fehlt. REIN."""
    aus = {}
    g = [x for x in d.get("polyGesund") or [] if isinstance(x, dict) and ts(x.get("ts"))]
    letzte = lambda h: [x for x in g if (JETZT - ts(x["ts"])).total_seconds() <= h * 3600]   # noqa: E731
    l3 = g[-3:]
    if len(l3) == 3 and all(x.get("maerkte", 0) >= 50 and x.get("halter", 0) == 0 for x in l3):
        aus["pmHalter"] = ("Polymarket-Halter", "3 Läufe in Folge ohne Halter — keine Wale, keine Wal-Pushes, keine Wallet-Wertung")
    if len(l3) == 3 and all(x.get("fehler", 0) > max(20, 0.2 * (x.get("ok", 0) + x.get("fehler", 0))) for x in l3):
        aus["pmFehler"] = ("Polymarket-Abrufe", f"3 Läufe mit vielen Fehlern (zuletzt {l3[-1].get('fehler')} von {l3[-1].get('ok', 0) + l3[-1].get('fehler', 0)})")
    h12 = letzte(12)
    if len(h12) >= 30 and sum(x.get("faellig", 0) for x in h12) >= 100 and sum(x.get("entschieden", 0) for x in h12) == 0:
        aus["pmAufl"] = ("Polymarket-Auflösung", "12 h lang kein Spiel aufgelöst, obwohl welche fällig sind — die Wallet-Wertung steht")
    # 01.12. (Fehlalarm 08:19): die Seite bekommt nur die letzten 80 Läufe (≈ 6½ h), nicht 24 h — nachts wurden darin
    # 2 Spiele aufgelöst, beide ohne Wal-Position. Alarm nur noch, wenn genug Spiele aufgelöst wurden und trotzdem
    # keine Wette gewertet wurde; das ist der eigentliche Fehler (14.11.).
    h24 = letzte(24)
    aufg = sum(x.get("entschieden", 0) for x in h24)
    if len(h24) >= 60 and aufg >= 10 and sum(x.get("gewertet", 0) for x in h24) == 0:
        aus["pmWertung"] = ("Polymarket-Wallet-Wertung", f"{aufg} Spiele aufgelöst, aber keine einzige Wette gewertet — die Rangliste bekommt keine Daten")
    if g and g[-1].get("verfallen", 0) >= 50:
        aus["pmVerfall"] = ("Polymarket-Positionen", f"{g[-1]['verfallen']} Positionen ohne Ergebnis verworfen — sie fehlen in der Wertung")
    h3 = letzte(3)
    if len(h3) >= 12 and sum(x.get("pnlOk", 0) for x in h3) == 0:
        aus["pmPnl"] = ("Polymarket-Lebensbilanz", "3 h lang keine Gewinn-/Verlust-Zahl je Wallet geholt")
    # 24.11. W5 (Lucas: „keine Fehler mehr … neues Wallet muss erfasst werden"): die Profi-Prüfung wird mitbewacht
    gp = [x for x in g if x.get("profiLaeuft")]
    if len(gp) >= 12 and all(x.get("profiGeprueft", 0) == 0 for x in gp[-12:]) and gp[-1].get("profiOffenGesichtet", 0) > 0:
        aus["pmProfi"] = ("Polymarket-Profi-Prüfung", f"12 Läufe ohne geprüfte Wallet, {gp[-1]['profiOffenGesichtet']} gesichtete Wale warten")
    if len(gp) >= 3 and all(x.get("profiFehler", 0) >= 5 for x in gp[-3:]):
        aus["pmProfiFehler"] = ("Polymarket-Profi-Prüfung", f"3 Läufe mit je ≥ 5 Abruf-Fehlern (zuletzt {gp[-1]['profiFehler']})")
    # Einzelne Market-Maker (Split/Merge) sind immer unplausibel und bekommen kein Urteil — Alarm erst, wenn es VIELE
    # sind (Feld der API geändert / Rechnung falsch): über 25 % der geprüften Wallets in 12 Läufen.
    up, gpr = sum(x.get("profiUnplausibel", 0) for x in gp[-12:]), sum(x.get("profiGeprueft", 0) for x in gp[-12:])
    if gpr >= 20 and up > 0.25 * gpr:
        aus["pmProfiDaten"] = ("Polymarket-Profi-Daten", f"{up} von {gpr} geprüften Wallets mit unplausiblen Positionen (Verlust über Einsatz / fehlende Felder) — Felder der API prüfen")
    # 12 Läufe (1 h): nach einer Neuwertung (VERSION) stehen kurz alle gesichteten Wale wieder an — das ist kein Stau
    if len(gp) >= 12 and gp[-1].get("profiOffenGesichtet", 0) >= 60 and gp[-12].get("profiOffenGesichtet", 0) <= gp[-1]["profiOffenGesichtet"]:
        aus["pmProfiStau"] = ("Polymarket-Profi-Prüfung", f"{gp[-1]['profiOffenGesichtet']} gesichtete Wale ohne Wertung, Stau wird nicht kleiner")
    # Lernlücke: Slug-Präfixe, die keiner Sportart zugeordnet sind, aber viele Positionen haben (z. B. eine neue Liga)
    unb, bsp = {}, {}
    for x in gp[-12:]:
        for k, v in (x.get("profiUnbekannt") or {}).items():
            unb[k] = unb.get(k, 0) + v
        for k, v in (x.get("profiUnbekanntBsp") or {}).items():
            bsp.setdefault(k, v)
    gross = sorted(((k, v) for k, v in unb.items() if v >= 300), key=lambda kv: -kv[1])
    if gross:
        aus["pmProfiLuecke"] = ("Polymarket-Sportart-Zuordnung", "unbekannte Slug-Präfixe mit vielen Positionen: "
                                + ", ".join(f"{k} ({v}" + (f", z. B. {bsp[k]}" if bsp.get(k) else "") + ")" for k, v in gross[:6]) + " — Sportart nachtragen, sonst fehlen sie in der Wertung")
    # 26.11.: ein verschluckter Kommentar nahm build.poly „setzen"/„maerkte" weg — zwei Tage keine Wal-Pushes, niemand merkte es
    po = d.get("poly")
    if isinstance(po, dict) and po.get("wallets"):
        fehlt = [k for k in ("setzen", "maerkte", "walPushes") if k not in po]
        if fehlt:
            aus["pmFelder"] = ("Polymarket-Daten", "Feld fehlt in den Seitendaten: " + ", ".join(fehlt) + " — keine Wal-/Profi-Pushes, Märkte leer")
    pf = d.get("polyFluss") or {}
    if isinstance(pf.get("maerkte"), list) and not pf["maerkte"] and ts(pf.get("stand")):
        aus["pmFluss"] = ("Polymarket-Fluss", "Lauf ohne einen einzigen Markt mit Käufen")
    sp = (d.get("radar") or {}).get("spiele")
    if isinstance(sp, list) and not sp:
        aus["bfLeer"] = ("Betfair-Radar", "kein einziges Spiel im Radar")
    live = [x for x in sp or [] if x.get("live")]
    ls = d.get("liveStats") or {}
    # 29.11. (Fehlalarm So 10:42: 10 Live-Spiele aus Indonesien, Usbekistan, Taiwan, Hongkong — Ligen, für die
    # API-Football gar keine Statistik führt): nur Spiele aus Ligen zählen, die in den letzten 3 Wochen Statistik hatten
    info_ = d.get("liveStatsInfo") or {}
    mit = set(info_.get("ligenMitStat") or [])
    zaehlt = [x for x in live if not mit or str(x.get("liga") or "") in mit]
    if len(zaehlt) >= (3 if mit else 8) and sum(1 for x in zaehlt if str(x.get("id")) in ls) == 0:
        fe = (info_.get("diag") or {}).get("fehler")
        aus["lsLeer"] = ("Live-Statistik", f"{len(zaehlt)} Live-Spiele aus Ligen mit Statistik, keines hat welche"
                         + (f" ({fe} Abruf-Fehler)" if fe else "") + " — Druck-Radar und CPO blind")
    return aus


def waechter(d, gesehen):
    try:
        befund = inhalt_pruefen(d)
    except Exception as exc:  # noqa: BLE001
        print(f"  inhalt_pruefen: {exc}")
        befund = None
    if befund is not None:
        for k, (name, was) in befund.items():
            if f"wi|{k}" not in gesehen:
                yield f"wi|{k}", f"⚠️ <b>Daten-Wächter</b>: {e(name)} — {e(was)}.", "setzen"
        for key in [x for x in gesehen if x.startswith("wi|") and x[3:] not in befund]:
            yield key, f"✅ <b>Daten-Wächter</b>: {e(WI_NAMEN.get(key[3:], key[3:]))} liefert wieder.", "loeschen"
    q = dict(d.get("quellen") or {})
    q["polyFluss"] = (d.get("polyFluss") or {}).get("stand")
    for k, (name, grenze) in WAECHTER.items():
        t = ts(q.get(k))
        alt = (JETZT - t).total_seconds() / 60 if t else None
        key = f"wa|{k}"
        if alt is None or alt > grenze:
            if key not in gesehen:
                wie = f"seit {round(alt)} Min kein neuer Stand" if alt is not None else "gar kein Stand"
                yield key, f"⚠️ <b>Wächter</b>: {e(name)} — {wie} (Grenze {grenze} Min).\nPushes dieser Quelle fallen aus, bis sie wieder läuft.", "setzen"
        elif key in gesehen:
            yield key, f"✅ <b>Wächter</b>: {e(name)} läuft wieder (Stand vor {round(alt)} Min).", "loeschen"


# ── Senden ───────────────────────────────────────────────────────────────────────
STATUS = {"fehler": []}


def _x_live(d, spiel):
    """31.12.: Minute und Spielstand für den X-Post — fehlte bei 9 von 10 Live-Posts („🔴 LIVE", sonst nichts). Spiel an den
    Teams erkennen; hat die Statistik (Druck) mehr Tore als Betfair, gilt ihr Stand. → {} wenn unbekannt."""
    ks = {k for k in public_keys(spiel) if k.startswith("t:")}
    aus = {}
    for z in (d.get("radar") or {}).get("spiele") or []:
        lv = z.get("live")
        if lv and ks & public_keys(f"{z.get('heim')} – {z.get('gast')}"):
            st = lv.get("stand")
            aus = {"minute": "HT" if lv.get("ht") else lv.get("min"),
                   "stand": list(st) if isinstance(st, (list, tuple)) and len(st) == 2 and None not in st else None}
            break
    for z in (d.get("druck") or {}).get("spiele") or []:
        st = z.get("stand")
        if aus and isinstance(st, (list, tuple)) and len(st) == 2 and None not in st and ks & public_keys(f"{z.get('heim')} – {z.get('gast')}"):
            if not aus["stand"] or sum(st) > sum(aus["stand"]):
                aus["stand"] = list(st)
                aus["minute"] = z.get("min") or aus["minute"]
    return {k: v for k, v in aus.items() if v is not None}


def public_keys(spiel):
    return pubmod._spiel_keys(re.sub(r"\bMan\b", "Manchester", str(spiel or "")))


def _x_post():
    sys.path.insert(0, str(BASIS / "social"))
    import x_post
    return x_post


def senden(token, chat, text, link=True, antwort_auf=None):
    """→ message_id (truthy) bei Erfolg, sonst False."""
    f = {"chat_id": chat, "text": text + (f'\n<a href="{SEITE}">Geldradar</a>' if link else ""),
         "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if antwort_auf:
        f["reply_to_message_id"] = antwort_auf
        f["allow_sending_without_reply"] = "true"
    body = urllib.parse.urlencode(f).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=20) as r:
            j = json.loads(r.read().decode())
            return ((j.get("result") or {}).get("message_id") or True) if j.get("ok") else False
    except urllib.error.HTTPError as exc:
        msg = f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)[:200]
        # 04.12. (Lucas: Bielefeld – Dresden zweimal im Public, 17:52 und 18:57): Telegram hatte die Nachricht zugestellt,
        # nur die Antwort kam zu spät („The read operation timed out"). Als „nicht gesendet" gewertet wurde der Tipp nicht
        # gebucht und eine Stunde später wiederholt. Eine Zeitüberschreitung NACH dem Absenden gilt als gesendet —
        # lieber einmal fehlen als doppelt. -1 = gesendet, Nachrichten-ID unbekannt.
        if "timed out" in msg.lower() or isinstance(exc, TimeoutError):
            print(f"  ⚠️ Telegram: {msg.replace(token, '***')} — gilt als gesendet")
            STATUS["fehler"].append("Telegram-Zeitüberschreitung (als gesendet gewertet)")
            return -1
    msg = msg.replace(token, "***")
    print(f"  ⚠️ Telegram: {msg}")
    STATUS["fehler"].append(msg)
    return False


def _aw_schluessel(beleg):
    """AW1: nur Live-Zufluss (art live) und Dauerzufluss live (art serie, live)."""
    if not beleg or not beleg.get("live") or beleg.get("art") not in ("live", "serie"):
        return None
    return f"{beleg.get('id')}|{beleg.get('markt')}|{beleg.get('auswahl')}"


def _aw_kurz(beleg):
    a = e(remis(_auswahl_de(beleg.get("auswahl"))))
    if beleg.get("art") == "serie":
        n, mn = beleg.get("n"), beleg.get("dauerMin")
        return (f"➕ Jetzt auch <b>Dauerzufluss</b>{f' · {n}× in Folge' if n else ''} · <b>{geld(beleg.get('eur'))}</b>"
                f"{f' in {mn} Min' if mn else ''} auf <b>{a}</b> @ <b>{q2(beleg.get('quote'))}</b>")
    return f"➕ Jetzt auch <b>Live-Zufluss</b> · <b>+{geld(beleg.get('eur'))}</b> in 15 Min auf <b>{a}</b> @ <b>{q2(beleg.get('quote'))}</b>"


def main() -> int:
    trocken = "--trocken" in sys.argv
    token, chat = os.environ.get("TELEGRAM_TOKEN", "").strip(), os.environ.get("TELEGRAM_TEST_CHAT_ID", "").strip()
    if not trocken and not (token and chat):
        print("push: TELEGRAM_TOKEN/TELEGRAM_TEST_CHAT_ID fehlen — nichts gesendet")
        status_schreiben({"fehlt": [n for n, v in (("TELEGRAM_TOKEN", token), ("TELEGRAM_TEST_CHAT_ID", chat)) if not v]})
        return 0
    if os.environ.get("PUSH_TEST") == "1":
        ok = senden(token, chat, "✅ <b>Testnachricht</b> vom Geldradar — der Test-Channel ist verbunden.")
        status_schreiben({"test": ok, "fehler": STATUS["fehler"]})
        return 0
    d = json.loads(DATEN.read_text(encoding="utf-8"))
    erster_lauf = not STAND.exists()
    gesehen = {} if erster_lauf else json.loads(STAND.read_text(encoding="utf-8"))
    try:
        serie_geld = json.loads(SERIE_GELD.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        serie_geld = {}
    grenze = (JETZT - timedelta(days=3)).isoformat()
    gesehen = {k: v for k, v in gesehen.items() if v >= grenze or k.startswith(("wa|", "wi|", "pf|"))}      # alte Einträge vergessen

    try:
        antwort = json.loads(ANTWORT.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        antwort = {}
    antwort = {k: v for k, v in antwort.items() if ts(v[1]) and (JETZT - ts(v[1])).total_seconds() < 3 * AW_MIN * 60}
    try:
        wal_mids = json.loads(WAL_MIDS.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        wal_mids = {}
    wal_mids = {m: [x for x in v if ts(x[1]) and (JETZT - ts(x[1])).total_seconds() < 48 * 3600] for m, v in wal_mids.items()}
    gesendet = 0
    if not erster_lauf:
        # 24.11. (Lucas: „vergiss das alles nicht auszuwerten"): reife Prüfungen aus pruefungen.py einmal melden
        try:
            import pruefungen
            st_ = json.loads((BASIS / "site" / "statistik.json").read_text(encoding="utf-8")).get("zeilen") or []
            for x in pruefungen.stand(st_, JETZT):
                k_ = f"pf|{x['id']}"
                if x["reif"] and k_ not in gesehen:
                    t_ = (f"🧪 <b>Prüfung reif: {e(x['id'])}</b>"
                          + (f" — {x['n']} von {x['ziel']} Fällen" if x.get("ziel") else f" — Termin {x['datum']}") + "\n"
                          + f"{e(x['frage'])}\n<i>Ausgewertet wird im nächsten Montags-Check (oder sofort, wenn du fragst).</i>")
                    if trocken:
                        print("──", k_, "\n" + t_)
                    elif senden(token, chat, t_, link=False):
                        gesehen[k_] = JETZT.isoformat()
        except Exception as exc:  # noqa: BLE001
            print(f"  prüfungen: {exc}")
        for key, text, was in waechter(d, gesehen):
            ok = True if trocken else senden(token, chat, text)
            if trocken:
                print("──", key, "\n" + text)
            if ok:
                if was == "setzen":
                    gesehen[key] = JETZT.isoformat()
                else:
                    gesehen.pop(key, None)
    import bilanz
    public = pubmod
    buch = bilanz.laden()
    pub_stand = public.laden(JETZT)
    pub_chat = os.environ.get("PUBLIC_CHAT_ID", "").strip() or chat     # Lucas 31.10.: erst Test-Channel, dann Public

    def erkannt():
        heute = JETZT.astimezone(ZoneInfo("Europe/Vienna")).date()
        return sum(1 for k, v in gesehen.items() if not k.startswith(("wa|", "wi|", "sf|", "lf|", "tm|", "lg|", "wk|")) and ts(v)
                   and ts(v).astimezone(ZoneInfo("Europe/Vienna")).date() == heute)

    for art in ARTEN:
        for item in art(d):
            key, text, pause_h = item[:3]
            beleg = item[3] if len(item) > 3 else None
            pub = item[4] if len(item) > 4 else None
            # 27.11. (Lucas, Eerste Divisie abgesagt: $330k auf Polymarket-Remis zu 98,5 ¢): abgesagte Spiele nicht pushen
            if abgesagt.betroffen(d, beleg):
                gesehen.setdefault(key, JETZT.isoformat())
                continue
            if text is not None and public.ist_remis((beleg or {}).get("auswahl")):   # RM1 (28.12.): still weiter messen
                text, pub, beleg = None, None, {**beleg, "remisStill": True}
            alt = gesehen.get(key)
            if alt and (pause_h is None or (JETZT - ts(alt)).total_seconds() < pause_h * 3600):
                continue
            if key.startswith(("st|", "tm|")):
                basis = key.rsplit("|", 1)[0] + "|"
                # tm| (stakeTeam): je Spiel nur einmal messen — ein Paket kommt oft in mehreren Schüben
                if any(k.startswith(basis) and (key.startswith("tm|") or (JETZT - ts(v)).total_seconds() < 30 * 60) for k, v in gesehen.items()):
                    continue
            if key.startswith("lp|") and any(k.startswith("lp|" + key.split("|")[1] + "|") for k in gesehen):
                continue            # Regel LD2: je Spiel ein Test-Push
            if key.startswith("cm|") and any(k.startswith("cm|" + key.split("|")[1] + "|") for k in gesehen):
                continue            # Regel CM1: je Markt ein Push
            if key.startswith(("se|", "ps|", "ss|")):
                # 19.11. (Paris FC (W) – Koge: 3× um 19:33, 5× um 19:43 mit nur €5k neu): die Basis schnitt bei Schlüsseln
                # mit Spielstand („|1:1") den Stand statt der Stufe ab → die 30-Min-Sperre griff nur innerhalb derselben
                # Stufe. Jetzt: Basis = Schlüssel ohne die Stufe (Stand bleibt drin — nach einem Tor ist es eine neue Lage).
                basis = _serie_basis(key)
                fremd = [k for k in gesehen if k != key and _serie_basis(k) == basis]
                if any((JETZT - ts(gesehen[k])).total_seconds() < SERIE_ABSTAND_MIN * 60 for k in fremd):
                    continue        # nicht als gesehen markieren: die Stufe kommt nach der Pause mit frischen Zahlen
                # Regel S6 (Lucas 19.11.: „zu wenig neu, dass der Push relevant ist"): eine weitere Stufe derselben Serie
                # nur, wenn seit dem letzten Push ≥ 50 % mehr Geld dazukam (mindestens €/$ 5k)
                betrag = (beleg or {}).get("eur") or (beleg or {}).get("usd")
                vorher = serie_geld.get(basis)
                if fremd and isinstance(vorher, (int, float)) and isinstance(betrag, (int, float)) \
                        and betrag - vorher < max(SERIE_NEU_MIN, SERIE_NEU_ANTEIL * vorher):
                    continue
                # Regel S8 (24.11., Lucas 13:55 „Variante A"): live ist ein Dauerzufluss erst ab 5× in Folge ein
                # Public-Kandidat — auch wenn es der erste Push der Serie ist. Seit 18.10. live: erster Push (fast immer 3×)
                # −0,4 % ±3,0 (871), weitere Stufen +9,2 % ±5,2 (345). Erste Pushes, die schon ≥ 5× sind (Shanghai Port
                # 24.11.: erster Push bei 8×), sind selten und noch nicht gemessen → eigens markiert („erstLang").
                if key.startswith("se|") and (beleg or {}).get("live"):
                    if ((beleg or {}).get("n") or 0) < SERIE_PUBLIC_LIVE_MIN:
                        pub = None
                    elif not fremd:
                        beleg = {**beleg, "erstLang": True}
            if erster_lauf:
                gesehen[key] = JETZT.isoformat()
                continue
            try:                             # 26.11.: Überschuss mitschreiben (nur Messung)
                if beleg is not None and beleg.get("ueb") is None:
                    u_ = ueberschuss(d, beleg)
                    if u_ is not None:
                        beleg["ueb"] = u_
            except Exception as exc:  # noqa: BLE001
                print(f"  ueberschuss: {exc}")
            try:
                druck_merken(d, beleg)                    # 30.11. GD1
            except Exception as exc:  # noqa: BLE001
                print(f"  druck-merken: {exc}")
            try:                             # 17.11.: Spanne Back/Lay mitschreiben, Hinweis bei dünnem Markt
                sp_ = spanne(d, beleg)
                if sp_:
                    beleg["spanne"], beleg["spanneQuelle"] = sp_["pct"], sp_["quelle"]
                    if text is not None and sp_["pct"] >= SPANNE_HINWEIS:
                        text += (f"\n<i>⚠️ Dünner Markt: {sp_['quelle']} Back {sp_['back']:.2f} / Lay {sp_['lay']:.2f} "
                                 f"(Spanne {sp_['pct']:.0f} %)</i>").replace(".", ",", 2)
            except Exception as exc:  # noqa: BLE001
                print(f"  spanne: {exc}")
            if text is None:                 # 30.10.: nur messen, nicht senden (Schattenbuch)
                if beleg and not trocken:
                    bilanz.eintragen(buch, beleg, JETZT)
                gesehen[key] = JETZT.isoformat()
                continue
            if gesendet >= MAX_JE_LAUF:
                print(f"  Notbremse: mehr als {MAX_JE_LAUF} Meldungen, Rest im nächsten Lauf")
                break
            aw_k, aw_auf = _aw_schluessel(beleg), None
            w8 = (beleg or {}).get("w8") if (beleg or {}).get("art") == "wal" else None
            if w8:
                frueher = [x for x in wal_mids.get(str(w8["markt"])) or [] if x[2] != w8["seite"]]
                if frueher:                    # W8: Antwort auf den früheren Wal-Push statt zweiter Karte
                    aw_auf, text, pub = frueher[-1][0], w8["kurz"], None
                    beleg = {**beleg, "art": "walStreit", "regelW": "W8"}
                elif w8.get("streit"):         # W8: Geld dagegen schon da → kein Push, still
                    if not trocken:
                        bilanz.eintragen(buch, {**beleg, "art": "walStreit", "regelW": "W8"}, JETZT)
                    gesehen[key] = JETZT.isoformat()
                    continue
            if aw_k and aw_k in antwort:
                mid_, t_, art_ = antwort[aw_k]
                if art_ != beleg.get("art") and (JETZT - ts(t_)).total_seconds() <= AW_MIN * 60:
                    aw_auf, text = mid_, _aw_kurz(beleg)
                    beleg = {**beleg, "regelAW": "AW1"}
            if trocken:
                print("──", key, "\n" + text)
                ok = True
            else:
                ok = senden(token, chat, text, link=not aw_auf, antwort_auf=aw_auf)
            if ok and aw_k and not aw_auf and ok is not True and ok != -1:
                antwort[aw_k] = [ok, JETZT.isoformat(), beleg.get("art")]
            if ok and w8 and not aw_auf and ok is not True and ok != -1:      # W8: Wal-Push merken (Markt, Seite)
                wal_mids.setdefault(str(w8["markt"]), []).append([ok, JETZT.isoformat(), w8["seite"]])
            if ok:
                gesehen[key] = JETZT.isoformat()
                gesendet += 1
                if key.startswith(("se|", "ps|", "ss|")):           # Regel S6: Betrag beim Push merken
                    _b = (beleg or {}).get("eur") or (beleg or {}).get("usd")
                    if isinstance(_b, (int, float)):
                        serie_geld[_serie_basis(key)] = _b
                try:                 # Public-Regel 4 (02.11.): nicht sofort senden — in den Topf, bewertet wird unten
                    if pub:
                        _vt = verteilung(d, beleg)                                          # R34
                        _sp = next((x for x in (d.get("radar") or {}).get("spiele") or [] if str(x.get("id")) == str((beleg or {}).get("id"))), {})
                        public.sammeln(pub_stand, {**pub, "verteilung": _vt[0] if _vt else None, "vtMarkt": _vt[1] if _vt else None,
                                                   "top5": bool((beleg or {}).get("top5")), "xnorm": _sp.get("xnorm"),      # R51
                                                   "normGeschaetzt": bool(_sp.get("normGeschaetzt")),
                                                   "_q": {k: beleg.get(k) for k in ("id", "art", "markt", "auswahl", "anzeige", "heim", "gast")}}, JETZT)
                    if beleg and beleg.get("art") == "pinn":          # Public-Regel 30: Pinnacle-Drop verstärkt den Kandidaten
                        public.pinn_merken(pub_stand, beleg, JETZT)
                except Exception as exc:  # noqa: BLE001
                    print(f"  public: {exc}")
                try:                 # 10.11. (Lucas): jeder gesendete Push wird X-Kandidat (Cocobet auf X, Entwurf/echt)
                    if not trocken:
                        _xd = pub or beleg
                        if _xd and key in X_EXTRA:
                            _xd = {**_xd, "x": X_EXTRA[key]}
                        if _xd and _xd.get("live"):
                            _xd = {**_xd, **_x_live(d, _xd.get("spiel") or f"{_xd.get('heim')} – {_xd.get('gast')}")}
                        _x_post().merken((_xd or {}).get("art"), _xd, key, JETZT)
                        if beleg:
                            beleg = {**beleg, "xKey": key}         # 31.12.: Zuordnung fürs X-Buch (Statistik „xPost")
                except Exception as exc:  # noqa: BLE001
                    print(f"  x merken: {exc}")
                if beleg and not trocken:
                    # Lucas 25.10. („kleine Ligen mit 30k sagen mehr als 1 Mio auf Chelsea — nicht pauschal auswerten"):
                    # die Liga-Norm (übliches Geld je Spiel in dieser Liga) beim Push mitschreiben → Auswertung je Ligagröße
                    sp_ = next((x for x in (d.get("radar") or {}).get("spiele") or [] if str(x.get("id")) == str(beleg.get("id"))), None)
                    if sp_ and "normEur" not in beleg:
                        beleg = {**beleg, "normEur": sp_.get("normEur"), "ligaEur": sp_.get("ligaEur"), "liga": beleg.get("liga") or sp_.get("liga")}
                    # 30.10. (Elversberg 32' 2:0, Dauerzufluss auf Elversberg @ 1,40): Stand + Lage der Auswahl-Seite beim Push
                    # mitschreiben — trägt live Geld auf den, der schon führt?
                    lv_ = (sp_ or {}).get("live") or {}
                    if beleg.get("live") and lv_.get("stand") and lv_["stand"][0] is not None:
                        a_ = str(beleg.get("auswahl") or "")
                        k_ = 0 if a_ == sp_.get("heim") else 1 if a_ == sp_.get("gast") else None
                        st_ = lv_["stand"]
                        beleg = {**beleg, "stand": st_, "minute": lv_.get("min"),
                                 "lage": None if k_ is None else "vorn" if st_[k_] > st_[1 - k_] else "hinten" if st_[k_] < st_[1 - k_] else "gleich"}
                        # 03.11. (Beijing zu zehnt): Rote Karten still mitschreiben — Auswahl in Über-/Unterzahl? (Auswertung 15.11.)
                        ls_ = (((d.get("liveStats") or {}).get(str(beleg.get("id"))) or {}).get("statistik") or {})
                        r_ = [(ls_.get("heim") or {}).get("rot"), (ls_.get("gast") or {}).get("rot")]
                        if k_ is not None and all(isinstance(v, (int, float)) for v in r_):
                            beleg["rot"] = r_
                            beleg["zahl"] = ("keine" if r_[0] == r_[1] == 0 else "unter" if r_[k_] > r_[1 - k_]
                                             else "ueber" if r_[k_] < r_[1 - k_] else "gleich")
                    # 07.11. (Bucaramanga: derselbe Fix-Verdacht 4× im Buch, weil er bei +50 % Geld neu gemeldet wird):
                    # Halbzeit-Geld und Fix je Spiel + Markt + Auswahl nur EINMAL buchen — sonst verzerren Wiederholungen die Bilanz
                    if beleg.get("art") in ("ht", "fix") and any(
                            b.get("art") == beleg["art"] and str(b.get("id")) == str(beleg.get("id"))
                            and b.get("markt") == beleg.get("markt") and b.get("auswahl") == beleg.get("auswahl") for b in buch):
                        continue
                    bilanz.eintragen(buch, beleg, JETZT)
    if not trocken:
        try:                         # Lucas 23.10.: Top 3 jetzt mitschreiben und abrechnen (Messung, kein Push)
            import top3
            n3 = top3.eintragen(d, buch, JETZT)
            if n3:
                print(f"  top3: {n3} neu im Buch")
        except Exception as exc:  # noqa: BLE001
            print(f"  top3: {exc}")
        try:                         # 17.11. Top-3-Regel 7: Kandidaten-Buch + dynamische Gewichte (erst nach Walk-Forward scharf)
            import t3_dynamik
            print("  " + t3_dynamik.lauf(d, JETZT, buch, top3.rangliste(d, JETZT)))
        except Exception as exc:  # noqa: BLE001
            print(f"  t3-dynamik: {exc}")
        try:                         # Lucas 04.11.: „Geld über der Quote" still mitmessen + Instagram-Top-3 (ab 17 Uhr)
            import ueber_quote
            nu = ueber_quote.eintragen(d, buch, JETZT, BASIS / ".push_state")
            if nu:
                print(f"  ueberQuote: {nu} neu im Buch")
        except Exception as exc:  # noqa: BLE001
            print(f"  ueberQuote: {exc}")
        try:                         # die Top-3-Datei liegt im Gedächtnis; jede Seite bekommt sie mit (Instagram liest sie)
            import shutil
            if (BASIS / ".push_state" / "ig_top3.json").exists():
                shutil.copy(BASIS / ".push_state" / "ig_top3.json", BASIS / "site" / "ig_top3.json")
        except Exception as exc:  # noqa: BLE001
            print(f"  ig_top3: {exc}")
        try:                         # Lucas 25.10.: Druck-Radar still mitmessen (Index ≥ 70 → „noch ein Tor")
            import druck
            nd = druck.eintragen(d, buch, JETZT)
            if nd:
                print(f"  druck: {nd} neu im Buch")
            nt = druck.naechstes_tor(d, buch)       # 30.10.: wer macht das nächste Tor?
            if nt:
                print(f"  druck: {nt}× nächstes Tor festgestellt")
        except Exception as exc:  # noqa: BLE001
            print(f"  druck: {exc}")
        try:                         # Lucas 25.10.: „über der Liga-Norm" still mitmessen — folgt das Ergebnis dem Geld?
            import norm_mess
            nn = norm_mess.eintragen(d, buch, JETZT)
            if nn:
                print(f"  norm: {nn} neu im Buch")
        except Exception as exc:  # noqa: BLE001
            print(f"  norm: {exc}")
        try:
            markout_live(d, buch)
        except Exception as exc:  # noqa: BLE001
            print(f"  markout: {exc}")
        try:                         # 17.11. (Lucas „Punkt 3 machen"): Live-CLV — Grunddrift, HZ-Schlussquote, Stake-Wal-Seite
            import markout as _mo
            _ps = BASIS / ".push_state"
            _mo.drift(d, _ps / "live_drift.json", JETZT)
            try:
                _finder = json.loads((BASIS / ".bf" / "hz_finder.json").read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                _finder = {}
            _mo.hz(d, _finder, _ps / "hz_markout.json", JETZT)
            _mo.stake(d, _ps / "stake_markout.json", JETZT)
        except Exception as exc:  # noqa: BLE001
            print(f"  live-clv: {exc}")
        try:
            markt_vor(d, buch)
        except Exception as exc:  # noqa: BLE001
            print(f"  markt-vor: {exc}")
        try:
            schluss_x(d, buch)
        except Exception as exc:  # noqa: BLE001
            print(f"  schlussX: {exc}")
        try:
            bilanz.schreiben(bilanz.aktualisieren(buch, JETZT), JETZT)
        except Exception as exc:  # noqa: BLE001  — Auswertung darf das Pushen nie aufhalten
            print(f"  bilanz: {exc}")
        STAND.parent.mkdir(parents=True, exist_ok=True)
        try:                                   # Regel S6: nur Serien behalten, die noch im Gedächtnis stehen
            _bas = {_serie_basis(k) for k in gesehen if k.startswith(('se|', 'ps|', 'ss|'))}
            SERIE_GELD.write_text(json.dumps({k: v for k, v in serie_geld.items() if k in _bas}), encoding='utf-8')
        except Exception as exc:  # noqa: BLE001
            print(f'  serie_geld: {exc}')
        STAND.write_text(json.dumps(gesehen, ensure_ascii=False), encoding="utf-8")
        try:
            WAL_MIDS.write_text(json.dumps({m: v for m, v in wal_mids.items() if v}), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"  wal_mids: {exc}")
        try:
            ANTWORT.write_text(json.dumps(antwort), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"  antwort: {exc}")
        try:                         # Public-Regel 13: Liga-Wertung aus dem eigenen Buch
            public.LIGA_WERT.clear(); public.LIGA_WERT.update(public.liga_werte(bilanz.laden(), ((d.get("ligaBilanz") or {}).get("ligen"))))
        except Exception as exc:  # noqa: BLE001
            print(f"  liga-wertung: {exc}")
        try:                         # Public-Regel 4: zu den Terminen den besten Kandidaten aus dem Topf
            _jetzt_live = {public._norm(f"{x.get('heim')} – {x.get('gast')}"): (x.get("live") or {}).get("stand")
                           for x in (d.get("radar") or {}).get("spiele") or [] if x.get("live")}
            # 01.12. (Lucas: Beijing Guoan – Ratchaburi „muss void sein, war 0:1 bevor Pick in public kam"): Betfair stand
            # noch auf 18' 0:0, die API-Football-Statistik (Druck) im selben Lauf schon auf 21' 0:1. Hat die Statistik mehr
            # Tore als Betfair, gilt ihr Stand — dann greift Regel 9 (Tor seit dem Signal) und der Kandidat bleibt draußen.
            for _x in (d.get("druck") or {}).get("spiele") or []:
                _st = _x.get("stand")
                if not (isinstance(_st, (list, tuple)) and len(_st) == 2):
                    continue
                _k = public._norm(f"{_x.get('heim')} – {_x.get('gast')}")
                _bf = _jetzt_live.get(_k)
                if _k in _jetzt_live and (not _bf or sum(_st) > sum(_bf)):
                    _jetzt_live[_k] = list(_st)
            # 27.11.: Kandidaten aus abgesagten Spielen raus, bevor gewählt wird
            _ab = set()
            for _s in (d.get("radar") or {}).get("spiele") or []:
                if _s.get("abgesagt"):
                    _ab |= public._spiel_keys(f"{_s.get('heim')} – {_s.get('gast')}")
            for _k in [k for k, c in (pub_stand.get('topf') or {}).items() if public._spiel_keys((c.get('m') or {}).get('spiel')) & _ab]:
                pub_stand['topf'].pop(_k, None)
            for _c in (pub_stand.get('topf') or {}).values():      # R34: Verteilung vor der Auswahl frisch lesen
                _qb = (_c.get('m') or {}).get('_q')
                _vt = verteilung(d, _qb) if _qb else None
                if _vt:
                    _c['vt'], _c['vtMarkt'] = _vt
            for m_, pl_, pkt_, grund_ in public.auswahl(pub_stand, JETZT, aktuell=lambda m: _jetzt_live.get(public._norm(m.get("spiel"))),
                                                         toepfe=d.get("toepfe") or [],
                                                         quoten=lambda m: public.quote_lage(m, (d.get("radar") or {}).get("spiele"),
                                                                                            d.get("pinnAlle")),
                                                         info=lambda m: public.quote_info(m, (d.get("radar") or {}).get("spiele"))):
                pt = public.text(m_, pl_, erkannt(), JETZT)
                if senden(token, pub_chat, pt, link=False):
                    public.buchen(pub_stand, m_, pl_, JETZT, punkte=pkt_, grund=grund_)
                    if JETZT.strftime("%Y-%m-%d") >= POLY_SCHATTEN_AB:
                        try:
                            pp_ = pub_stand["liste"][-1]["poly"] = poly_schatten(m_)
                            # 09.11.: über Polymarket selbst abrechnen lassen (E-Sport/Tennis haben kein eigenes Ergebnisbuch)
                            if pp_.get("key") and pp_.get("label") and not pp_.get("ou") and not trocken:
                                b_ = bilanz.laden()
                                bilanz.eintragen(b_, {"art": "publicErg", "id": pp_["key"], "auswahl": pp_["label"],
                                                      "quote": m_.get("quote"), "anpfiff": pp_.get("anpfiff") or m_.get("anpfiff"),
                                                      "spiel": m_.get("spiel"), "pubZeit": JETZT.strftime("%Y-%m-%dT%H:%M"),
                                                      "liga": m_.get("liga")}, JETZT)
                                bilanz.schreiben(b_, JETZT)
                            # 04.12. (Lucas: „es kam im Money Channel keine Meldung, nicht platziert oder platziert"):
                            # findet die Suche den Markt nicht, das auch melden — sonst bleibt ein fehlender Kauf unsichtbar
                            if pp_.get("fehlt") and _handel_an() and not trocken and not os.environ.get("PUSH_TEST") \
                                    and JETZT.strftime("%Y-%m-%d") >= "2026-12-01":
                                senden(token, chat, f"⏭ <b>Polymarket nicht gekauft</b> · {html.escape(str(m_.get('spiel')))}\n"
                                                    f"{html.escape(str(m_.get('auswahl')))} · Grund: {html.escape(pp_['fehlt'])}", link=False)
                            # 30.11. (Lucas: „wenn dann automatisch"): Public-Tipp mit $5 auf Polymarket mitspielen (Test)
                            if pp_.get("key") and pp_.get("label") and not trocken and not os.environ.get("PUSH_TEST"):
                                import poly_handel

                                def _ins_buch(beleg_):
                                    b2_ = bilanz.laden()
                                    bilanz.eintragen(b2_, beleg_, JETZT)
                                    bilanz.schreiben(b2_, JETZT)
                                poly_handel.kaufen(pp_, m_, JETZT, melden=lambda t_: senden(token, chat, t_, link=False),
                                                   buch_eintragen=_ins_buch)
                        except Exception as exc:  # noqa: BLE001
                            print(f"  poly-schatten: {exc}")
                    print(f"  public: {m_.get('spiel')} · {pkt_} Punkte · {grund_}")
        except Exception as exc:  # noqa: BLE001
            # 04.12.: 16:13–16:28 dreimal „int + NoneType" ohne Ort — jetzt mit den letzten Zeilen des Tracebacks
            import traceback
            print(f"  public: {exc}")
            print("   " + " | ".join(l.strip() for l in traceback.format_exc().strip().splitlines()[-6:]))
        try:                         # 13.12.: Betfair-Schlussquote für gesendete Public-Tipps vor Anpfiff (CLV)
            public.schluss_mitschreiben(pub_stand, (d.get("radar") or {}).get("spiele"), JETZT)
        except Exception as exc:  # noqa: BLE001
            print(f"  public-schluss: {exc}")
        try:                         # 13.12.: Betfair-Siegquoten vor Anpfiff für gesendete Live-Public-Tipps (Favorit live)
            public.start_mitschreiben(pub_stand, (d.get("radar") or {}).get("spiele"), JETZT)
        except Exception as exc:  # noqa: BLE001
            print(f"  public-start: {exc}")
        public.speichern(pub_stand)
        try:                         # 10.11.: Cocobet auf X — höchstens 3 je Stunde, nichts, was im Public steht
            nx = _x_post().lauf(pub_stand, JETZT, lambda t: senden(token, chat, t, link=False), public._norm, public._spiel_keys)
            if nx:
                print(f"  x: {nx} {'gepostet' if os.environ.get('X_LIVE') == '1' else 'als Entwurf'}")
        except Exception as exc:  # noqa: BLE001
            print(f"  x: {exc}")
        try:                         # 11.11. (Lucas zum „How the money moved"-Bild: „haben wir dazu ein Signal gepostet?
            # Sonst ist das komisch"): welche Spiele hatten in den letzten 2 Tagen ein öffentliches Signal — X oder Public-Kanal.
            # Das Band-Bild (social/posten.py x_bilder) nimmt nur noch diese Spiele.
            # Je Spiel das FRÜHESTE Signal mit Zeit (UTC), Auswahl, Markt, Quote und wo — fürs Band als Markierung + Ergebnis.
            _xs = json.loads(_x_post().STAND.read_text(encoding="utf-8")) if _x_post().STAND.exists() else {}
            _xq = {k_.get("key"): k_ for k_ in (json.loads(_x_post().QUEUE.read_text(encoding="utf-8")) if _x_post().QUEUE.exists() else [])}
            _sig = {}

            def _merk(nk, zeit, wo, auswahl, markt, quote):
                alt_ = _sig.get(nk)
                if not alt_ or str(zeit) < str(alt_.get("zeit")):
                    _sig[nk] = {"zeit": str(zeit)[:16], "wo": wo, "auswahl": auswahl, "markt": markt, "quote": quote}
            for t_ in _xs.get("gepostet") or []:
                if len(t_) > 2 and t_[2]:
                    k_ = _xq.get(t_[0]) or {}
                    _merk(t_[2], t_[1], "X", k_.get("auswahl"), k_.get("markt"), k_.get("quote"))
            _gr = (JETZT - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
            for l_ in pub_stand.get("liste") or []:
                if l_.get("gesendet") and str(l_.get("zeit") or "") >= _gr and l_.get("spiel"):
                    _merk(public._norm(l_["spiel"]), l_.get("zeit"), "Telegram", l_.get("auswahl"), None, l_.get("quote"))
            (BASIS / "site" / "x_signale.json").write_text(json.dumps({"stand": JETZT.isoformat(), "spiele": _sig}, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"  x_signale: {exc}")
        try:                         # 02.11.: den Topf auf der Seite zeigen (Statistik → Public-Kanal)
            (BASIS / "site" / "topf.json").write_text(json.dumps(public.export(pub_stand, JETZT), ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"  topf: {exc}")
    print(f"push: {'erster Lauf, ' + str(len(gesehen)) + ' als gesehen markiert' if erster_lauf else str(gesendet) + ' gesendet'}")
    if not trocken:
        heute = JETZT.astimezone(ZoneInfo("Europe/Vienna")).strftime("%Y-%m-%d")
        je_art = {}
        for k, v in gesehen.items():
            t = ts(v)
            if t and t.astimezone(ZoneInfo("Europe/Vienna")).strftime("%Y-%m-%d") == heute:
                je_art[k.split("|")[0]] = je_art.get(k.split("|")[0], 0) + 1
        status_schreiben({"ersterLauf": erster_lauf, "gesendet": gesendet, "gesehen": len(gesehen),
                          "heuteJeArt": je_art, "fehler": STATUS["fehler"][:5]})
    return 0


def status_schreiben(info):
    """Kurzer Lauf-Bericht neben der Seite (site/push_status.json) — ohne Token/Chat-ID, nur zum Nachsehen."""
    try:
        (BASIS / "site" / "push_status.json").write_text(json.dumps({"zeit": JETZT.isoformat(), **info}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
