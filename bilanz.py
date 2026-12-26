#!/usr/bin/env python3
"""
bilanz.py — Auswertung der neuen Pushes (Lucas 17.10.2026: „du kannst gern die Push auswerten").

Jede gesendete Meldung der Arten Zufluss (vor Anpfiff), Live-Zufluss, Halbzeit-Geld und Fix-Verdacht
wird mit Auswahl und Quote zum Push-Zeitpunkt ins Buch geschrieben (.push_state/buch.json, lebt im
Actions-Cache, nicht im Repo). Danach misst jeder Lauf zwei Dinge:

  * Schlussquote (nur vor Anpfiff): die letzte Betfair-Quote derselben Auswahl vor dem Anpfiff.
    CLV = Push-Quote / Schlussquote − 1. Das ist die ehrliche Messlatte — ein Push, der regelmäßig
    eine bessere Quote erwischt als den Schlusskurs, hat eine Kante, egal wie die ersten Spiele ausgehen.
  * Ergebnis: aus dem End- und Halbzeitstand (Ergebnisbuch des alten Projekts, sonst der Betfair-Feed).
    Gewinn mit 2 % Kommission, wie im HZ-Buch.

Märkte, die sich aus dem Stand nicht sicher abrechnen lassen (z. B. Asiatische Linien), bekommen nur
die Schlussquote. bilanz.json fasst je Art zusammen; build.py liest sie im nächsten Lauf.
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASIS = Path(__file__).resolve().parent
BUCH = BASIS / ".push_state" / "buch.json"
BILANZ = BASIS / ".push_state" / "bilanz.json"
PREISE = BASIS / ".bf" / "betfair_prices.json"
ERGEBNISSE = BASIS / ".bf" / "ergebnisse.json"
KOMMISSION = 0.02
VERFALL_TAGE = 4          # nach 4 Tagen ohne Ergebnis: „unaufgelöst"
BEHALTEN = 6000           # 23.10.: Top-3-Messung kommt dazu
POLY_ARTEN = ("pserie", "wal", "top3p", "walKlein", "publicErg", "pserieGegen", "pk1", "pk1Streit", "cm1", "pk1Profi", "cm1Profi", "walUnter", "walStreit", "walProfiB", "top3pAus", "polyEcht", "t12p")   # t12p: 08.12. Top 3 neu (Polymarket) · polyEcht: 30.11. echte $5-Käufe · publicErg: 09.11. Public-Signal über Polymarket abrechnen
ARTEN = {"serie": "Dauerzufluss", "pserie": "Dauerzufluss Polymarket", "wal": "Wal-Einstieg Polymarket", "zufluss": "Zufluss vor Anpfiff", "live": "Live-Zufluss", "ht": "Halbzeit-Geld", "fix": "Fix-Verdacht", "pinn": "Pinnacle + Geld",
         "serieFuehrt": "Live-Dauerzufluss auf den Führenden (nicht gepusht, ab 30.10.)",
         "serieRuhig": "Dauerzufluss, der abgeebbt ist (Regel S4, nicht gepusht, ab 07.11.)",
         "pserieGegen": "Polymarket-Dauerzufluss gegen bewährtes Geld (Public-Regel 18, nicht public, ab 09.11.)",
         "htGegen05": "Gegen HZ-Unter-1,5-Push: Über 0,5 1. Halbzeit (nicht gepusht, ab 09.11.)",
         "htGegen15": "Gegen HZ-Unter-1,5-Push: Über 1,5 1. Halbzeit (nicht gepusht, ab 09.11.)",
         "liveFuehrt": "Live-Zufluss auf den Führenden (nicht gepusht, ab 30.10.)",
         "stakeFuehrt": "Stake live auf den Führenden (nicht gepusht, ab 31.10.)",
         "stakeTeam": "Stake-Spiel-Burst: nur der Sieg des Teams (nicht gepusht, ab 03.11.)",
         "stake": "Stake-Push: genau die gesendete Auswahl zur gesendeten Quote (ab 10.11.)",
         "ki": "AI-Pick (Test, Regel A1): eigenes Modell aus Startquote + Live-Statistik, Geld geht mit (ab 10.11.)",
         "kiModell": "AI-Modell allein, ohne Geld-Bedingung (still, ab 10.11.)",
         "kiTop3": "AI-Pick, der zugleich in den Top 3 in dieselbe Richtung stand (Test-Push, ab 10.11.; ab 11.11. abends K2: ≤ 20 Min, gleicher Stand, Quote zum Push)",
         "walKlein": "Wal unter ¼ seines üblichen Einsatzes (nicht gepusht, Wal-Regel 2 ab 06.11.)",
         "stakeKlein": "Stake-Spiel-Burst/Top 5 unter 5 % des Betfair-Volumens (Regel S7, nicht gepusht, ab 22.11.)",
         "cpoFaellt": "CPO, Quote sogar gefallen (Teilgruppe von CPO1, nicht gepusht, ab 22.11.)",
         "torHinweis": "Torprofil: torreich, erst ≤ 1 Tor, Druck — Über Tore+0,5 (TP1, still, ab 22.11.)",
         "cpo": "CPO: Geld + Druck + Quote hält gegen die Uhr, live (Regel CPO1, nicht gepusht, ab 22.11.)",
         "mmA": "Angriffs-Bild: ≥ 3 Märkte aus Sieg/HZ-Sieg/HZ-Über/Über zugleich (Regel MM2, Test-Push, ab 20.11. 23:55)",
         "mmABein": "MM2: die übrigen Märkte desselben Pushs (nicht einzeln gepusht)",
         "kiUeber": "A5: KI-Modell auf Über ohne Top-5 — Test-Push in Money (ab 07.12.)",
         "kiUeberU": "A6: zum A5-Push die Über-Linie darunter, still gemessen (ab 07.12.)",
         "kiUeberZ": "ZQ1: KI-Über zur Buchmacher-Quote 5 Min nach dem Pick, still (ab 22.12.)",
         "ulDarunter": "UL1: live ≥ 80 % des neuen Geldes auf Unter X,5 → Über (X−1),5, still (ab 10.12.)",
         "ulGleich": "UL1-Gegenthese: dasselbe Unter-Geld → Über X,5 selbst, still (ab 10.12.)",
         "stakeKS": "KS1: große Stake-Einzelwette (ab $10k) im kleinen Spiel (Betfair < €30k, Wette ≥ halb so groß) — Push in Money (ab 09.12.)",
         "stakeKSaus": "KS1-Vergleich: dieselben Stake-Großwetten in größeren Spielen, still (ab 09.12.)",
         "t12": "T12: Top 3 neu — KI-Über ohne Top-5, erster Einzug, still (ab 08.12.)",
         "t12p": "T12: Top 3 neu — Polymarket-Dauerzufluss live ohne Top-5, erster Einzug, still (ab 08.12.)",
         "mmAU": "MM3: Über 2,5 (sonst 1,5) aufs ganze Spiel aus dem Angriffs-Bild — Tipp-Zeile im MM2-Push (ab 05.12.)",
         "mmA2": "Angriffs-Bild mit genau 2 Märkten (Vergleich zu MM2, nicht gepusht)",
         "mm1": "Geld auf ≥ 3 Märkten gleichzeitig (Regel MM1, Test-Push, ab 20.11.) — gebucht die Auswahl mit dem meisten Geld",
         "mm1Bein": "MM1: die übrigen Märkte desselben Pushs (nicht einzeln gepusht)",
         "mm2": "Geld auf genau 2 Märkten gleichzeitig (Vergleich zu MM1, nicht gepusht)",
         "cm1": "Claude-Master: bewährte Wallet setzt ≥ 1× ihren Schnitt, keine Gegenwehr (Regel CM1, Test-Push, ab 20.11.)",
         "pk1": "Konsens: ≥ 2 bewährte Wallets einig, keine dagegen (Regel PK1, nicht gepusht, ab 20.11.)",
         "pk1Streit": "Konsens bewährter Wallets mit bewährtem Geld dagegen (Vergleich zu PK1, nicht gepusht, ab 20.11.)",
         "dropNachh": "Live: Quote fällt nachhaltig gegen die Uhr (≥ 15 Min, Hauptmarkt, ≥ €10k), ohne Druck — Regel LD7, still, ab 24.11.",
         "dropDruck": "Live: Quote fällt nachhaltig gegen die Uhr, Druck-Index ≥ 55 — Regel LD7, still, ab 24.11.",
         "top3Aus": "Top-3-Kandidat, von Regel T10 herausgefiltert (Betfair) — nicht gezeigt, ab 24.11.",
         "top3pAus": "Top-3-Kandidat, von Regel T10 herausgefiltert (Polymarket) — nicht gezeigt, ab 24.11.",
         "serieLay41": "Dauerzufluss, dessen Quote seit Serienbeginn ohne Tor > 5 % stieg (über dem Uhr-Anteil; Lay-Verdacht, Regel R41, ab 26.11.) — nicht public",
         "serieLayUhr": "Live-Dauerzufluss auf eine Tor-Linie, deren Quote ohne Tor > 15 % über der Uhr-Erwartung stieg (Lay-Verdacht, Regel R40, ab 25.11.) — nicht public",
         "profiWal": "Profi-Wal: Top-Sport-Profi (W9/W10) setzt über der Wal-Schwelle (Regel W12, ab 24.11.)",
         "profiEin": "Profi-Einstieg: Top-Sport-Profi setzt ≥ 3× seinen Schnitt, ab $1.000, unter der Wal-Schwelle (Regeln W11/W12, ab 24.11.)",
         "walProfiB": "Wal-Einstieg eines Sport-Profis unter der Top-Grenze (Untergrenze < 3 % oder < 100 Wetten) — nicht gepusht (Regel W9, ab 24.11.)",
         "walStreit": "Wal-Einstieg mit belegtem Geld dagegen (≥ halber Einsatz) — kein eigener Push (Regel W8, ab 24.11.)",
         "walUnter": "Wal-Einstieg unter der W7-Schwelle ($5k, Top-5 $10k) — nicht gepusht, ab 24.11.",
         "pk1Profi": "Konsens, der erst mit Sport-Profis (W4–W6) entsteht (getrennt von PK1, nicht gepusht, ab 24.11.)",
         "cm1Profi": "Claude-Master-Lage, die erst mit einem Sport-Profi entsteht (getrennt von CM1, nicht gepusht, ab 24.11.)",
         "layGegen": "Gegenseite bei Lay-Verdacht (Live-Dauerzufluss, Quote +15 % ohne Tor) — nicht gepusht, ab 06.11.",
         "ueberQuote": "Geld über der Quote (≥ 25 pp, nicht gepusht, ab 04.11.)",
         "ueberQuoteTop3": "Geld über der Quote: Instagram-Top-3 (ab 04.11.)"}


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def laden():
    try:
        return json.loads(BUCH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def eintragen(buch, beleg, jetzt):
    buch.append({**beleg, "ts": jetzt.isoformat(), "status": "offen"})


_STOP = {"al", "el", "fc", "sc", "cf", "ac", "as", "ud", "cd", "club", "de", "la", "le", "the", "real", "u19", "u21", "u23", "w", "team"}


def _team(n):
    """Erstes markantes Wort eines Teamnamens (23.10.: Betfair schreibt „FIRST VIENNA FC", das Spiel heißt „First Vienna Fc 1894")."""
    import unicodedata
    t = __import__("namen").ascii_flach(str(n or ""), "NFD").lower()
    t = re.sub(r"\(.*?\)", " ", t)
    w = [x for x in re.split(r"[^a-z0-9]+", t) if len(x) >= 3 and x not in _STOP]
    return w[0] if w else ""


# ── Abrechnung ───────────────────────────────────────────────────────────────────
def _asiatisch(diff, linie):
    """17.11.: asiatische Abrechnung. diff = Tordifferenz aus Sicht der Wette (ohne Linie). Viertel-Linien werden
    auf die zwei Nachbarlinien halbiert. → True, False, "void", "halbsieg", "halbverlust". REIN."""
    def eins(l):
        x = diff + l
        return 1 if x > 0 else 0 if x == 0 else -1
    if abs(linie * 4 - round(linie * 4)) > 1e-9:
        return None
    if abs(linie * 2 - round(linie * 2)) > 1e-9:           # Viertel-Linie
        a, b = eins(linie - 0.25), eins(linie + 0.25)
    else:
        a = b = eins(linie)
    return {(1, 1): True, (-1, -1): False, (0, 0): "void", (0, 1): "halbsieg", (1, 0): "halbsieg",
            (0, -1): "halbverlust", (-1, 0): "halbverlust"}.get((a, b))


def gewonnen(markt, auswahl, heim, gast, ft, ht):
    """True/False, oder None wenn der Markt aus dem Stand nicht sicher abrechenbar ist. REIN.
    17.11.: „Asian Handicap" (Auswahl „<Team> <Linie>") und „Pinnacle Total" (Auswahl „Over 2.75") können außerdem
    "void", "halbsieg" oder "halbverlust" liefern."""
    m, a = str(markt or ""), str(auswahl or "")
    if m.replace("First Half ", "") in ("Asian Handicap", "Pinnacle Total"):
        st_ = ht if m.startswith("First Half") else ft
        if not st_ or len(st_) != 2 or None in st_:
            return None
        h, g = st_
        m = m.replace("First Half ", "")
        mm = re.match(r"^(.*\S)\s+([+-]?\d+(?:\.\d+)?)$", a)
        if not mm:
            return None
        wer, linie = mm.group(1), float(mm.group(2))
        if m == "Pinnacle Total":
            if wer.lower() == "over":
                return _asiatisch(h + g, -linie)
            if wer.lower() == "under":
                return _asiatisch(-(h + g), linie)
            return None
        if wer == heim or (_team(wer) and _team(wer) == _team(heim) and _team(wer) != _team(gast)):
            return _asiatisch(h - g, linie)
        if wer == gast or (_team(wer) and _team(wer) == _team(gast) and _team(wer) != _team(heim)):
            return _asiatisch(g - h, linie)
        return None
    stand = ht if m in ("Half Time", "Half Time Score") or m.startswith("First Half Goals") else ft
    if not stand or len(stand) != 2 or None in stand:
        return None
    h, g = stand
    if m in ("Match Odds", "Half Time"):
        if a == heim or (_team(a) and _team(a) == _team(heim) and _team(a) != _team(gast)):
            return h > g
        if a == gast or (_team(a) and _team(a) == _team(gast) and _team(a) != _team(heim)):
            return g > h
        if a.lower() in ("the draw", "draw"):
            return h == g
        return None
    lm = re.match(r"^(Over/Under (\d+\.5) Goals|First Half Goals (\d+\.5))$", m)
    if lm:
        linie = float(lm.group(2) or lm.group(3))
        if a.lower().startswith("over"):
            return h + g > linie
        if a.lower().startswith("under"):
            return h + g < linie
        return None
    if m == "Both teams to Score?":
        if a.lower() == "yes":
            return h > 0 and g > 0
        if a.lower() == "no":
            return not (h > 0 and g > 0)
        return None
    if m == "Draw no Bet":                           # 10.11. (Betfair-Check): bei Remis Einsatz zurück
        seite = heim if (a == heim or _team(a) == _team(heim)) else gast if (a == gast or _team(a) == _team(gast)) else None
        if not seite or _team(heim) == _team(gast):
            return None
        if h == g:
            return "void"
        return (h > g) if seite == heim else (g > h)
    if m in ("Correct Score", "Half Time Score"):
        cs = re.match(r"^(\d+)\s*-\s*(\d+)$", a)
        return (h, g) == (int(cs.group(1)), int(cs.group(2))) if cs else None
    return None


def _ergebnisse(noetig, nur_dienst=False):
    """matchId -> (ft, ht) aus dem EIGENEN Ergebnisbuch (.bf/ergebnisse.json, ergebnisse.py) — Lucas 20.10.:
    unabhängig vom alten Projekt."""
    if not noetig:
        return {}
    try:
        erg = json.loads(ERGEBNISSE.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"  bilanz: Ergebnisbuch nicht lesbar ({str(exc)[:80]})")
        return {}
    # 10.11.: dazu, ob der Halbzeitstand sicher ist (Pause gesehen oder vom Ergebnisdienst) — Halbzeit-Märkte warten
    # darauf (ergebnisse.py fragt dafür nach)
    return {mid: (e.get("ft"), e.get("ht"), bool(e.get("htSicher"))) for mid, e in erg.items()
            if mid in noetig and e.get("ft") and (not nur_dienst or e.get("q") in ("results", "apif90"))}


def _hz_ungueltig(b):
    """20.10. (Liverpool – Villarreal, HZ-Push nach der Pause @ 100,00): HZ-Pushes, die nach der 1. HZ rausgingen oder auf
    einen praktisch entschiedenen Markt zeigten, waren Fehlalarme — sie zählen nicht in die Bilanz."""
    if b.get("art") not in ("ht", "fix"):
        return False
    q, t, ko = b.get("quote"), _ts(b.get("ts")), _ts(b.get("anpfiff"))
    return (isinstance(q, (int, float)) and q > 20) or bool(t and ko and (t - ko) > timedelta(minutes=52))


def aktualisieren(buch, jetzt):
    try:
        preise = json.loads(PREISE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        preise = {}
    spiele = {str(m.get("matchId")): m for m in preise.get("matches") or []}

    for b in buch:
        if b.get("status") == "nicht abrechenbar" and b.get("markt") == "Draw no Bet" and not b.get("void"):
            b["status"] = "offen"                          # 10.11.: Draw no Bet ist jetzt abrechenbar → neu versuchen
        if b.get("status") in ("offen", "abgerechnet") and _hz_ungueltig(b):
            b["status"] = "ungültig"
    # 1) Schlussquote: solange vor Anpfiff, die aktuelle Quote derselben Auswahl nachziehen
    for b in buch:
        if b.get("status") != "offen" or b.get("live"):
            continue
        ko = _ts(b.get("anpfiff"))
        m = spiele.get(str(b.get("id")))
        if not m or not ko or jetzt >= ko:
            continue
        mk = (m.get("markets") or {}).get(b.get("markt")) or {}
        for r in mk.get("runners") or []:
            if isinstance(r, dict) and r.get("name") == b.get("auswahl") and isinstance(r.get("odd"), (int, float)) and r["odd"] > 1:
                b["schluss"] = r["odd"]
                b["schlussTs"] = jetzt.isoformat()

    # 2) Ergebnis: ab ~2 h nach Anpfiff
    stake_abrechnen(buch, jetzt)                  # 10.11.: Stake-Pushes ohne Betfair-Spiel über die Stake-Wetten
    warten = {str(b.get("id")) for b in buch if b.get("status") == "offen" and b.get("art") not in POLY_ARTEN
              and not str(b.get("id")).startswith("stake:")
              and _ts(b.get("anpfiff")) and jetzt - _ts(b["anpfiff"]) > timedelta(hours=2)}
    erg = _ergebnisse(warten)
    for b in buch:
        if b.get("status") != "offen" or b.get("art") in POLY_ARTEN or str(b.get("id")) not in warten:
            continue
        ft, ht, ht_sicher = erg.get(str(b["id"]), (None, None, False))
        if not ft:
            m = spiele.get(str(b["id"]))
            li = (m or {}).get("liveInfo") or {}
            if li.get("finished") and li.get("goal_v1") is not None:
                ft = [li["goal_v1"], li["goal_v2"]]
        halbzeit = str(b.get("markt") or "") in ("Half Time", "Half Time Score") or str(b.get("markt") or "").startswith("First Half")
        if ft and halbzeit and not ht_sicher and jetzt - _ts(b["anpfiff"]) < timedelta(hours=36):
            continue                                       # Halbzeitstand noch nicht sicher → bis 36 h warten, dann nehmen, was da ist
        if ft:
            w = gewonnen(b.get("markt"), b.get("auswahl"), b.get("heim"), b.get("gast"), ft, ht)
            if w == "void":
                b["ft"], b["ht"], b["status"], b["void"] = ft, ht, "nicht abrechenbar", True   # wie Polymarket-void
                continue
            if w in ("halbsieg", "halbverlust"):          # 17.11.: Viertel-Linien (Pinnacle-Handicap/-Total)
                q = b.get("quote") or 0
                b["ft"], b["ht"], b["status"], b["win"] = ft, ht, "abgerechnet", w == "halbsieg"
                b["r"] = round((q - 1) / 2, 4) if w == "halbsieg" else -0.5
                b["halb"] = True
                continue
            if w is not None and b.get("gegen"):          # layGegen: gewinnt, wenn die Auswahl verliert
                w = not w
            b["ft"], b["ht"] = ft, ht
            if w is None:
                b["status"] = "nicht abrechenbar"
            else:
                b["status"] = "abgerechnet"
                b["win"] = w
                q = b.get("quote") or 0
                b["r"] = round((q - 1) * (1 - (0 if b.get("art") == "pinnLinie" else KOMMISSION)), 4) if w else -1.0
        elif jetzt - _ts(b["anpfiff"]) > timedelta(days=VERFALL_TAGE):
            b["status"] = "unaufgelöst"
    # 10.11. (Betfair-Check): ein Endstand „zuletzt gesehen ab Min. 85" kann ein spätes Tor verpassen. Kommt danach der
    # echte Endstand vom Ergebnisdienst, die letzten 2 Tage nachkorrigieren.
    pruefen = {str(b.get("id")) for b in buch if b.get("status") == "abgerechnet" and b.get("art") not in POLY_ARTEN
               and b.get("ft") and _ts(b.get("anpfiff")) and jetzt - _ts(b["anpfiff"]) < timedelta(days=2)}
    erg2 = _ergebnisse(pruefen, nur_dienst=True) if pruefen else {}
    for b in buch:
        if b.get("status") != "abgerechnet" or str(b.get("id")) not in erg2 or b.get("art") in POLY_ARTEN:
            continue
        ft, ht, _ = erg2[str(b["id"])]
        if list(ft) == list(b.get("ft") or []) and (ht is None or list(ht) == list(b.get("ht") or [])):
            continue
        w = gewonnen(b.get("markt"), b.get("auswahl"), b.get("heim"), b.get("gast"), ft, ht or b.get("ht"))
        if w is None or w == "void" or w in ("halbsieg", "halbverlust") or b.get("halb"):
            continue
        if b.get("gegen"):
            w = not w
        b["ft"], b["ht"] = ft, ht or b.get("ht")
        if w != b.get("win"):
            q = b.get("quote") or 0
            b["win"], b["r"], b["korrigiert"] = w, (round((q - 1) * (1 - KOMMISSION), 4) if w else -1.0), jetzt.isoformat()
    for b in buch:                                # Stake über die Stake-Wetten: nach 4 Tagen ohne Endstand aufgeben
        if (b.get("status") == "offen" and str(b.get("id")).startswith("stake:") and _ts(b.get("ts"))
                and jetzt - _ts(b["ts"]) > timedelta(days=VERFALL_TAGE)):
            b["status"] = "unaufgelöst"
    poly_kurse(buch, jetzt)
    poly_abrechnen(buch, jetzt)
    return buch[-BEHALTEN:]


# ── Stake (10.11., Stake-Check): gesendete Pushes ohne Betfair-Spiel (E-Sport, Sondermärkte) ─────────────────
STAKE_LEDGER = BASIS / ".st" / "stake_bet_ledger.json"


def stake_ergebnis(bets, auswahl, nur_sieg=False):
    """True/False/'void' aus den abgerechneten Stake-Wetten derselben Auswahl, None = noch nicht/keine. REIN."""
    a = str(auswahl or "").strip().lower()
    for w in bets:
        wa = str(w.get("auswahl") or "").strip().lower()
        # Torlinien-Burst: gepusht ist nur die Richtung („over") — dann die erste Wette dieser Richtung
        if not isinstance(w, dict) or w.get("kombi") or not (wa == a or (a in ("over", "under") and wa.startswith(a + " "))):
            continue
        if nur_sieg and not re.search(r"^(1x2|match result|match winner|winner|fulltime result|match winner - twoway)$",
                                      str(w.get("markt") or "").strip(), re.I):
            continue
        ab = w.get("abrechnung") or {}
        if not ab.get("endstand"):
            return None
        st = str(((ab.get("beine") or [{}])[0] or {}).get("status") or ab.get("status") or "").lower()
        if st == "won":
            return True
        if st == "lost":
            return False
        if st in ("voided", "cancelled", "void", "refunded", "push"):
            return "void"
    return None


def stake_abrechnen(buch, jetzt):
    offen = [b for b in buch if b.get("art") in ("stake", "stakeKS", "stakeKSaus") and b.get("status") == "offen" and str(b.get("id")).startswith("stake:")]
    if not offen:
        return
    try:
        idx = {w.get("id"): w for w in json.loads(STAKE_LEDGER.read_text(encoding="utf-8")).get("wetten") or [] if isinstance(w, dict)}
    except Exception as exc:  # noqa: BLE001
        print(f"  bilanz: Stake-Ledger nicht lesbar ({str(exc)[:80]})")
        return
    for b in offen:
        bets = [idx[i] for i in b.get("stakeBets") or [] if i in idx]
        w = stake_ergebnis(bets, b.get("auswahl"), nur_sieg=bool(b.get("nurSieg")))
        if w is None:
            continue
        if w == "void":
            b["status"], b["void"] = "nicht abrechenbar", True
            continue
        q = b.get("quote")
        if not isinstance(q, (int, float)) or q <= 1:
            a_ = str(b.get("auswahl") or "").strip().lower()
            q = next((x.get("beinQuote") or x.get("quote") for x in bets
                      if str(x.get("auswahl") or "").strip().lower() == a_
                      or (a_ in ("over", "under") and str(x.get("auswahl") or "").strip().lower().startswith(a_ + " "))), None)
            b["quote"] = q
        if not isinstance(q, (int, float)) or q <= 1:
            b["status"] = "nicht abrechenbar"
            continue
        b["status"], b["win"] = "abgerechnet", w
        b["r"] = round(q - 1, 4) if w else -1.0          # Stake: keine Kommission


# ── Polymarket (Lucas 20.10.: Dauerzufluss auf Polymarket ins Buch) ───────────────────────────────────────
def _poly_ausgang(event, auswahl, key=None, ko=None):
    """True/False, wenn der Markt der Auswahl entschieden ist; None = noch offen / nicht zuordenbar; 'void' = 50:50.
    Etiketten wie in poly_fluss.seiten(): Ja-Nein-Märkte → Titel / „gegen Titel", sonst „Ausgang (Titel)" oder Ausgang."""
    mks = event.get("markets") or []
    for mk in mks:
        try:
            outs = json.loads(mk.get("outcomes") or "[]")
            preise = [float(x) for x in json.loads(mk.get("outcomePrices") or "[]")]
        except Exception:  # noqa: BLE001
            continue
        titel = (mk.get("groupItemTitle") or "").strip()
        if [o.lower() for o in outs] == ["yes", "no"] and titel:
            lab = {"Yes": titel, "No": f"gegen {titel}"}
        elif titel and len(mks) > 1:
            lab = {o: f"{o} ({titel})" for o in outs}
        else:
            lab = {o: o for o in outs}
        # 24.10. (E-Sport: 25 Pushes seit 22.10., keiner abgerechnet): der Sieger-Markt eines E-Sport-Ereignisses heißt
        # „Match Winner" und steht neben vielen Spielmärkten — das Etikett wurde „Team (Match Winner)", der Push trägt
        # aber den blanken Teamnamen. Der Hauptmarkt (Slug = Ereignis, oder Match Winner) zählt auch mit blankem Namen.
        haupt = (key and mk.get("slug") == key) or titel.lower() in ("match winner", "moneyline", "winner")
        for i, o in enumerate(outs):
            if (lab.get(o) != auswahl and not (haupt and o == auswahl)) or i >= len(preise):
                continue
            if not mk.get("closed"):
                # 23.11.: Polymarket schließt Märkte oft Tage später — klarer Preis ≥ 0,985 ab 4 h nach Anpfiff zählt
                alt_h = (datetime.now(timezone.utc) - ko).total_seconds() / 3600 if ko else 0
                if (alt_h >= 4 and max(preise) >= 0.985) or (alt_h >= 12 and max(preise) >= 0.93):
                    return preise[i] == max(preise)
                return None
            if max(preise) >= 0.99:
                return preise[i] >= 0.99
            if preise and abs(preise[i] - 0.5) < 0.02:
                return "void"
            return None
    return None


POLY_EREIGNISSE = BASIS / ".pm" / "poly_ereignisse.json"   # vom Mac-Lauf (poly_markt.py) — Polymarket blockt GitHub


POLY_MAERKTE = BASIS / ".pm" / "poly_maerkte.json"
MESSUNG_AB = "2026-10-22T06:00:00+00:00"     # Lucas 22.10.: ab hier vorwärts gemessen, Regel vorher festgelegt
MESSUNG_PREIS = (0.34, 0.59)                 # = Quote 1,70 bis 2,94
MESSUNG_ZIEL = 60


def _poly_preis(m, auswahl):
    """Aktueller Preis der Auswahl im Markt-Scan; „gegen X" = 1 − Preis von X."""
    pr = (m or {}).get("prices") or {}
    a = str(auswahl or "")
    if a in pr:
        return pr[a]
    if a.startswith("gegen ") and a[6:] in pr:
        return 1 - pr[a[6:]]
    return None


def poly_kurse(buch, jetzt):
    """Lucas 22.10.: Kursmessung für Polymarket-Pushes — die Messlatte, die bei Betfair die Schlussquote ist.
    Vor Anpfiff: letzter Preis vor dem Anpfiff (als Quote in „schluss", gleiche CLV-Formel wie Betfair).
    Für alle (auch live): der Preis 15 Min nach dem Push („nach15") — steigt er, lag der Push vor dem Markt."""
    try:
        d = json.loads(POLY_MAERKTE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    t = _ts(d.get("generatedAt"))
    if not t or jetzt - t > timedelta(minutes=20):
        return                                    # veralteter Scan misst nichts
    mk = d.get("maerkte") or {}
    for b in buch:
        if b.get("art") not in POLY_ARTEN or b.get("status") != "offen":
            continue
        p = _poly_preis(mk.get(str(b.get("id"))), b.get("auswahl"))
        if not p or not 0.01 < p < 0.99:
            continue
        ko, ts = _ts(b.get("anpfiff")), _ts(b.get("ts"))
        if not b.get("live") and ko and t < ko:
            b["schluss"], b["schlussTs"] = round(1 / p, 4), t.isoformat()
        if ts and "nach15" not in b and timedelta(minutes=13) <= t - ts <= timedelta(minutes=35):
            b["nach15"] = round(1 / p, 4)
        # 17.11. (Reddit-Kommentar: „log the price a few minutes after the signal"): auch nach ~5 Min
        if ts and "nach5" not in b and timedelta(minutes=3) <= t - ts < timedelta(minutes=10):
            b["nach5"] = round(1 / p, 4)


WAL_MESSUNG_AB = "2026-10-24T20:30:00+00:00"   # Lucas 24.10. („messen wir auch die guten Wallets mit?") — ab hier vorwärts
WAL_MESSUNG_PREIS = (0.20, 0.80)              # = Quote 1,25 bis 5,0: keine Fast-Sicheren, keine Lottoscheine


def _kachel(sp, z, ziel):
    """Kennzahlen + Urteil einer Gruppe (z = Buchzeilen dieser Gruppe)."""
    k = _gruppe(z)
    urteil = None
    if k["abgerechnet"] >= ziel:
        urteil = "bestanden" if k["_roi"] - (k["_se"] or 0) > 0 and k["_kante"] else "nicht bestanden"
    return {"sport": sp, **{x: v for x, v in k.items() if not x.startswith("_")}, "urteil": urteil}


def _erste_und_folge(z):
    """Lucas 24.10.: fürs Urteil zählt nur der ERSTE Push je Spiel + Seite (sonst zählt ein Spiel mit 3×/5×/8× dreifach).
    Folge-Pushes werden extra geführt — und die ersten Pushes danach getrennt, ob noch einer kam („mehr kam = Aussage")."""
    z = sorted(z, key=lambda b: b.get("ts") or "")
    erst, folge, n_je = [], [], {}
    for b in z:
        k = (b.get("id"), b.get("auswahl"))
        n_je[k] = n_je.get(k, 0) + 1
        (folge if n_je[k] > 1 else erst).append(b)
    mit = [b for b in erst if n_je[(b.get("id"), b.get("auswahl"))] > 1]
    ohne = [b for b in erst if n_je[(b.get("id"), b.get("auswahl"))] == 1]
    return erst, folge, mit, ohne


def messung(buch):
    """Die vorab festgelegten Regeln für Polymarket, je Sport — Fortschritt bis 60 und Urteil.
    Dauerzufluss: Preis 34–59 ¢ ab 22.10. · Wal-Einstieg (belegte Wallets): Preis 20–80 ¢ ab 24.10. abends.
    Gewertet wird je Spiel + Seite nur der erste Push."""
    ab = _ts(MESSUNG_AB)
    regel = [b for b in buch if b.get("art") == "pserie" and _ts(b.get("ts")) and _ts(b["ts"]) >= ab
             and b.get("preis") and MESSUNG_PREIS[0] <= b["preis"] <= MESSUNG_PREIS[1]]
    aus = []
    for sp in ("Fußball", "E-Sport", "Tennis"):
        z = [b for b in regel if (b.get("sport") or "Fußball") == sp]
        erst, folge, mit, ohne = _erste_und_folge(z)
        k = _kachel(sp, erst, MESSUNG_ZIEL)
        k["teile"] = [{"name": n, **{x: v for x, v in _gruppe(g).items() if not x.startswith("_")}}
                      for n, g in (("Spiel bekam später noch einen Push", mit), ("nur ein Push", ohne), ("Folge-Pushes selbst", folge)) if g]
        aus.append(k)
    wab = _ts(WAL_MESSUNG_AB)
    wr = [b for b in buch if b.get("art") == "wal" and _ts(b.get("ts")) and _ts(b["ts"]) >= wab
          and b.get("preis") and WAL_MESSUNG_PREIS[0] <= b["preis"] <= WAL_MESSUNG_PREIS[1]]
    wal = []
    for sp in ("Fußball", "E-Sport", "Tennis"):
        erst, _, _, _ = _erste_und_folge([b for b in wr if (b.get("sport") or "Fußball") == sp])
        wal.append(_kachel(sp, erst, MESSUNG_ZIEL))
    return {"ab": MESSUNG_AB, "preis": MESSUNG_PREIS, "ziel": MESSUNG_ZIEL, "sport": aus,
            "wal": {"ab": WAL_MESSUNG_AB, "preis": WAL_MESSUNG_PREIS, "sport": wal}}


TOP3_AB = "2026-10-23T17:45:00+00:00"        # Lucas 23.10. 19:43: „ja bitte" — ab hier vorwärts
TOP3_ZIEL = 60


def _gruppe(z):
    """Kennzahlen einer Gruppe aus dem Buch: Treffer gegen Quote, Rendite mit Fehler, Schlussquote, Kurs 15 Min danach."""
    fertig = [b for b in z if b.get("status") == "abgerechnet"]
    n = len(fertig)
    r = [b["r"] for b in fertig]
    roi = sum(r) / n if n else None
    se = (math.sqrt(sum((x - roi) ** 2 for x in r) / (n - 1)) / math.sqrt(n)) if n > 1 else None
    clv = [b["quote"] / b["schluss"] - 1 for b in z if not b.get("live") and b.get("schluss") and b.get("quote")
           and _ts(b.get("schlussTs")) and _ts(b.get("anpfiff")) and _ts(b["schlussTs"]) >= _ts(b["anpfiff"]) - timedelta(minutes=20)]
    mo = [b["quote"] / b["nach15"] - 1 for b in z if b.get("nach15") and b.get("quote")]
    return {"gesendet": len(z), "abgerechnet": n, "offen": sum(1 for b in z if b.get("status") == "offen"),
            "treffer": round(100 * sum(1 for b in fertig if b["win"]) / n) if n else None,
            "erwartet": round(100 * sum(1 / b["quote"] for b in fertig) / n) if n else None,
            "roi": round(100 * roi, 1) if roi is not None else None, "fehler": round(100 * se, 1) if se is not None else None,
            "clv": round(100 * sum(clv) / len(clv), 1) if clv else None, "clvN": len(clv),
            "kurs15": round(100 * sum(mo) / len(mo), 1) if mo else None, "kurs15N": len(mo),
            "_roi": roi, "_se": se, "_kante": bool((clv and sum(clv) > 0) or (mo and sum(mo) > 0))}


def top3_messung(buch):
    """Top 3 jetzt: jeder erste Einzug zur Quote in dem Moment — gesamt, je Platz, je Punkte, Betfair/Polymarket."""
    ab = _ts(TOP3_AB)
    alle = sorted((b for b in buch if b.get("art") in ("top3", "top3p") and _ts(b.get("ts")) and _ts(b["ts"]) >= ab),
                  key=lambda b: b.get("ts") or "")
    # 10.11. (Top-3-Check, Lucas „ja"): nur der ERSTE Einzug je Spiel zählt. Vorher stand jede neue Auswahl desselben Spiels
    # eigens im Buch (bis 9 je Spiel, bei 149 von 708 Spielen beide Sieg-Seiten) — die Messung wettete gegen sich selbst.
    erst, z, spaet = set(), [], []
    for b in alle:
        (spaet if str(b.get("id")) in erst else z).append(b)
        erst.add(str(b.get("id")))
    r6 = [b for b in z if (b.get("regel") or 1) >= 6]
    gruppen = [("Alle", z),
               ("Ab Regel 6 (17.11.: Liga-Norm ohne Punkte, Stake zählt mehr)", r6),
               ("Ab Regel 9 (24.11.: Mehrere Märkte und Liga gut ohne Punkte)", [b for b in z if (b.get("regel") or 1) >= 9]),
               ("🎰 Stake auf derselben Seite", [b for b in z if "stake" in (b.get("signale") or [])]),
               ("× über der Liga-Norm (vor Regel 6 mit Punkten, danach still)",
                [b for b in z if "norm" in (b.get("signale") or []) or b.get("normStill")]),
               ("Spätere Auswahl im selben Spiel (nur gemessen)", spaet), ("Platz 1 beim Einzug", [b for b in z if b.get("rang") == 1]),
               ("Platz 2–3 beim Einzug", [b for b in z if (b.get("rang") or 9) > 1]),
               ("Irgendwann Platz 1", [b for b in z if b.get("bestRang") == 1]),
               ("ab 6 Punkte", [b for b in z if (b.get("punkte") or 0) >= 6]), ("unter 6 Punkte", [b for b in z if (b.get("punkte") or 0) < 6]),
               ("Vor Anpfiff", [b for b in z if not b.get("live")]), ("Live", [b for b in z if b.get("live")]),
               ("Betfair", [b for b in z if b.get("art") == "top3"]), ("Polymarket", [b for b in z if b.get("art") == "top3p"]),
               # Lucas 25.10.: mehrere Märkte eines Spiels gleichgerichtet bespielt — ab Regel 2 erfasst
               ("🧩 Mehrere Märkte gleichgerichtet", [b for b in z if "maerkte" in (b.get("signale") or [])]),
               ("📊 Druck stützt die Richtung", [b for b in z if "druck" in (b.get("signale") or [])]),
               ("ohne Druck-Signal (ab Regel 3)", [b for b in z if b.get("art") == "top3" and (b.get("regel") or 1) >= 3
                                                   and "druck" not in (b.get("signale") or [])]),
               ("ohne mehrere Märkte (ab 25.10.)", [b for b in z if b.get("art") == "top3" and (b.get("regel") or 1) >= 2
                                                    and "maerkte" not in (b.get("signale") or [])]),
               # Lucas 05.11.: bewegte sich Pinnacle mit dem Geld? Nur Sieg-Markt, ab Regel 4
               ("🎯 Pinnacle bewegte sich mit (Sieg-Markt, ab 05.11.)", [b for b in z if b.get("pinnMit") is True]),
               ("ohne Pinnacle-Bewegung (Sieg-Markt, ab 05.11.)", [b for b in z if b.get("pinnMit") is False]),
               *[(LIGA_NAME[n], [b for b in z if b.get("art") == "top3" and ligagroesse(b) == n]) for n in LIGA_STUFEN],
               # 30.10. (Volendam 37' 1:0): live Geld auf die Seite, die schon führt — trägt das, oder läuft es nur der Uhr nach?
               ("Live: Auswahl führt schon", [b for b in z if b.get("lage") == "vorn"]),
               ("Live: Stand gleich", [b for b in z if b.get("lage") == "gleich"]),
               ("Live: Auswahl liegt hinten", [b for b in z if b.get("lage") == "hinten"])]
    aus = []
    for name, g in gruppen:
        k = _gruppe(g)
        if name == "Alle":
            gesamt = k
        if k["gesendet"]:
            aus.append({"name": name, **{x: v for x, v in k.items() if not x.startswith("_")}})
    urteil = None
    if gesamt["abgerechnet"] >= TOP3_ZIEL:
        urteil = "bestanden" if gesamt["_roi"] - (gesamt["_se"] or 0) > 0 and gesamt["_kante"] else "nicht bestanden"
    letzte = [{k: b.get(k) for k in ("art", "heim", "gast", "markt", "auswahl", "quote", "rang", "punkte", "signale", "status", "win", "ts", "live", "sport")}
              for b in reversed(z)][:15]
    k6 = _gruppe(r6)
    urteil6 = None
    if k6["abgerechnet"] >= TOP3_ZIEL:
        urteil6 = "bestanden" if k6["_roi"] - (k6["_se"] or 0) > 0 and k6["_kante"] else "nicht bestanden"
    return {"ab": TOP3_AB, "ziel": TOP3_ZIEL, "urteil": urteil, "gruppen": aus, "letzte": letzte,
            "r6": {"ab": "2026-11-17", "urteil": urteil6, **{x: v for x, v in k6.items() if not x.startswith("_")}},
            "alt": {"urteil": urteil, **{x: v for x, v in gesamt.items() if not x.startswith("_")}}}


# Lucas 10.11. („muss void sein, darf nicht zählen"): Pushes, die zu einem Preis rausgingen, den es nie gab. Je Eintrag
# Markt-/Spiel-Id + Zeitfenster (UTC) der Belege. Gilt für alle Arten (pserie, top3p, publicErg …), auch nachträglich.
VOID_MANUELL = [
    # 10.12. A5 um 19:02 direkt nach dem 0:1 (unser Abruf sah das Tor 18:01:21 UTC), Über-2,5-Quoten von vor dem Tor
    # gebucht (Jagiellonia @ 2,42, Rennes @ 1,67, KuPS @ 2,14) — seit A7 gesperrt
    ("36367718", "2026-12-10T17:55:00+00:00", "2026-12-10T18:15:00+00:00", "A5 mit Quote von vor dem Tor (A7)", {"kiUeber", "kiUeberU"}),
    ("36367800", "2026-12-10T17:55:00+00:00", "2026-12-10T18:15:00+00:00", "A5 mit Quote von vor dem Tor (A7)", {"kiUeber", "kiUeberU"}),
    ("36381146", "2026-12-10T17:55:00+00:00", "2026-12-10T18:15:00+00:00", "A5 mit Quote von vor dem Tor (A7)", {"kiUeber", "kiUeberU"}),
    # 09.12. KS1 am ersten Lauf: Ratchaburi – Manila Digger, Stake-Wette 12:17 UTC (18., 0:0) auf HZ Über 0,5 erst um 12:36
    # gepusht/gebucht, als es schon 1:0 stand — gewonnen, bevor gebucht (seit KS2: live ≤ 12 Min, kein Tor seit der Wette)
    ("36417545", "2026-12-09T12:25:00+00:00", "2026-12-09T13:30:00+00:00", "Wette vor einem Tor, erst danach gebucht", {"stakeKS", "stakeKSaus"}),
    # Butterfly – Honvéd: Public-Push 19:05 „@ 1,62", Polymarket stand schon bei 99 % (Preis-Schnitt ohne Käufe ≥ 92 ¢)
    ("cs2-btf-hon1-2026-11-10", "2026-11-10T17:30:00+00:00", "2026-11-10T19:30:00+00:00", "Preis war veraltet (Spiel schon entschieden)"),
    # AI-Pick Chelsea (W) @ 1,25 in der 28. bei 0:1 — Betwatch-Quote stand noch auf dem Stand vor Anpfiff (Regel A2)
    ("BK Hacken (W) – Chelsea (W)", "2026-11-10T18:00:00+00:00", "2026-11-10T20:00:00+00:00", "Quote veraltet (Live-Markt nicht aktualisiert)",
     {"ki", "kiModell", "kiTop3"}),
    # 11.11. 11:18 GZG – Frank Esports (LoL BO5): Public „@ 1,83", Polymarket stand da schon bei 64 % (= 1,56) — Map 1 war
    # gerade an Frank gegangen, der Preis war der Schnitt der letzten Stunde
    ("Ground Zero Gaming", "2026-11-11T09:45:00+00:00", "2026-11-11T10:45:00+00:00", "Preis war veraltet (Markt hatte neu bewertet)",
     {"pserie", "top3p", "publicErg", "wal"}),
    # 12.11. Wal-Push „$4,3k auf Remis" @ 99¢ (1,01) — Spiel offenbar abgesagt, Markt praktisch entschieden (Lucas)
    ("Técnica de Cajamarca", "2026-11-12T09:00:00+00:00", "2026-11-12T14:00:00+00:00", "Markt praktisch entschieden (99 ¢)", {"wal"}),
    # 12.11. Germany U19 – Sweden U19 Über 0,5 @ 1,74 bei „72' 0:0": das Tor fiel ~15:29, der Push kam ~15:31 (Lucas)
    ("Germany U19 – Sweden U19", "2026-11-12T14:24:00+00:00", "2026-11-12T14:36:00+00:00", "Tor fiel vor dem Push"),
    # 19.11. Corinthians – Botafogo, Public „26' 0:0" Corinthians @ 1,59 — das 1:0 fiel genau beim Push (Lucas: „bitte auf void")
    ("Corinthians – Botafogo FR", "2026-11-19T00:30:00+00:00", "2026-11-19T01:30:00+00:00", "Tor fiel beim Push", {"publicErg", "top3p", "public"}),
    # 01.12. Beijing Guoan – Ratchaburi, Public 13:35 „18' 0:0" Beijing @ 1,62 — es stand schon 0:1, Betfair-Stand und
    # -Quote waren veraltet (Lucas: „muss void sein"). Alle Signal-Arten: die 1,62 gab es nach dem 0:1 nicht mehr.
    # NICHT polyEcht: der echte $5-Kauf lief verzögert nach dem 0:1 zu 2,33 durch — echtes Geld, echter Preis (ECHT1).
    ("Beijing Guoan – Ratchaburi", "2026-12-01T12:30:00+00:00", "2026-12-01T12:45:00+00:00", "Tor fiel vor dem Push (Betfair-Stand veraltet)",
     {"public", "publicErg", "top3p", "serie", "live", "pserie", "publicPoly", "publicNL", "ki", "kiModell", "kiTop3", "mmA2", "mmABein", "druck", "cpo"}),
]


# 26.12. LUNTIKI – Young27: Tipp mit 1,56 gesendet, Polymarket stand beim Senden schon bei 88,5 ¢ (Preis war ~6 Min alt).
# Lucas: „Ja aktualisier auf 1.13" → zählt mit der Quote, die es wirklich noch gab. (Spiel-Id, von, bis, Quote)
QUOTE_MANUELL = [("cs2-lun-young2-2026-12-26", "2026-12-26T13:59:00+00:00", "2026-12-26T14:03:00+00:00", 1.13)]


def quote_manuell(b, spiel_id, ts_):
    """Beleg oder Public-Zeile auf die wirklich erhältliche Quote setzen, alte Quote bleibt als quoteGesendet. REIN bis auf b."""
    t = _ts(ts_)
    for mid, von, bis, q in QUOTE_MANUELL:
        if str(spiel_id) == mid and t and _ts(von) <= t <= _ts(bis) and not b.get("quoteGesendet") and b.get("quote"):
            b["quoteGesendet"], b["quote"] = b["quote"], q
            if b.get("win") and isinstance(b.get("r"), (int, float)):
                b["r"] = round(q - 1, 4)
            return True
    return False


def manuell_void(buch):
    for b in buch:
        quote_manuell(b, b.get("id"), b.get("ts"))
        t = _ts(b.get("ts"))
        for mid, von, bis, grund, *arten in VOID_MANUELL:
            treffer = (str(b.get("id")) == mid or f"{b.get('heim')} – {b.get('gast')}" == mid
                       or (len(mid) > 12 and mid in f"{b.get('titel') or ''} {b.get('spiel') or ''} {b.get('heim') or ''}"))
            if arten and b.get("art") not in arten[0]:
                # 01.12.: Art nachträglich ausgenommen (echter Kauf) → ein schon gesetztes Void zurücknehmen
                if treffer and b.get("voidManuell") and b.get("voidGrund") == grund:
                    b["status"], b["void"], b["voidManuell"] = "offen", False, False
                    b.pop("voidGrund", None)
                continue
            if treffer and t and _ts(von) <= t <= _ts(bis) and not b.get("voidManuell"):
                b["status"], b["void"], b["voidManuell"], b["voidGrund"] = "nicht abrechenbar", True, True, grund
                b["win"], b["r"] = None, None


def ou_abrechnen(buch, jetzt, erg=None):
    """04.12.: echte Polymarket-Käufe auf Über/Unter (ouLinie) über den eigenen Endstand abrechnen — Ergebnisbuch
    (.bf/ergebnisse.json) plus Ergebnis-Archiv (.push_state/ergebnisse_alt.json); Teams + Anpfiff ±6 h."""
    offen = [b for b in buch if b.get("ouLinie") and b.get("status") == "offen" and _ts(b.get("anpfiff"))]
    if not offen:
        return
    if erg is None:
        erg = {}
        for f in (BASIS / ".push_state" / "ergebnisse_alt.json", BASIS / ".bf" / "ergebnisse.json"):
            try:
                erg.update(json.loads(f.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                pass
    for b in offen:
        th, tg, ko = _team(b.get("heim")), _team(b.get("gast")), _ts(b.get("anpfiff"))
        ft = None
        for e in erg.values():
            if not isinstance(e, dict) or not e.get("ft") or not _ts(e.get("ko")):
                continue
            if abs((_ts(e["ko"]) - ko).total_seconds()) <= 6 * 3600 and _team(e.get("h")) == th and _team(e.get("a")) == tg:
                ft = e["ft"]
                break
        if ft is None:
            if jetzt - ko > timedelta(days=VERFALL_TAGE):
                b["status"] = "unaufgelöst"
            continue
        tore = sum(ft)
        w = tore > b["ouLinie"] if b.get("ouSeite") == "over" else tore < b["ouLinie"]
        q = b.get("quote") or 0
        b["status"], b["win"], b["ft"] = "abgerechnet", w, ft
        b["r"] = round(q - 1, 4) if w else -1.0


def poly_abrechnen(buch, jetzt):
    """Polymarket-Pushes (Dauerzufluss „pserie", Wal-Einstiege „wal") über die nachgeschlagenen Ereignisse abrechnen."""
    manuell_void(buch)
    try:
        evs = json.loads(POLY_EREIGNISSE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        evs = {}
    ou_abrechnen(buch, jetzt)
    for b in buch:
        if b.get("art") not in POLY_ARTEN or b.get("status") != "offen" or not _ts(b.get("anpfiff")) or b.get("ouLinie"):
            continue
        ev = evs.get(str(b.get("id")))
        w = None
        if ev:
            # 23.11.: pserieGegen trägt „gegen X" wie die Serie — lief bisher über den Sieger-Abgleich und blieb offen
            if b["art"] in ("pserie", "top3p", "pserieGegen", "top3pAus", "t12p") or str(b.get("auswahl") or "").startswith("gegen "):
                w = _poly_ausgang(ev, b.get("auswahl"), str(b.get("id")), _ts(b.get("anpfiff")))
            else:
                import poly_markt
                preise = poly_markt.aufloesung_ev(ev, _ts(b.get("anpfiff")))
                if preise:
                    gew = poly_markt.sieger(preise)
                    w = "void" if gew is None else (gew == b.get("auswahl") if b.get("auswahl") in preise else None)
        if w == "void":
            b["status"] = "nicht abrechenbar"
        elif w is not None:
            b["status"], b["win"] = "abgerechnet", w
            q = b.get("quote") or 0
            b["r"] = round(q - 1, 4) if w else -1.0          # Polymarket: keine Kommission auf den Gewinn
        elif jetzt - _ts(b["anpfiff"]) > timedelta(days=VERFALL_TAGE):
            b["status"] = "unaufgelöst"


DRUCK_ZIEL = 100


def druck_messung(buch):
    """Druck-Radar (Lucas 25.10.): Index ≥ 70 → „noch ein Tor" zur Quote in dem Moment. Gruppen vorab festgelegt (druck.py)."""
    z = [b for b in buch if b.get("art") == "druck"]
    gruppen = [("Alle", z), ("ab Regel 2 (Tore im Fenster abgezogen)", [b for b in z if (b.get("regel") or 1) >= 2]),
               ("ab Regel 3 (xG nie gemischt)", [b for b in z if (b.get("regel") or 1) >= 3]),
               ("ab Regel 5 (Anlauf ohne xG kippt nicht mehr)", [b for b in z if (b.get("regel") or 1) >= 5]),
               ("Index 70–84", [b for b in z if (b.get("index") or 0) < 85]),
               ("Index ab 85", [b for b in z if (b.get("index") or 0) >= 85]),
               ("xG gemessen", [b for b in z if b.get("quelle") == "xG"]), ("xG geschätzt", [b for b in z if b.get("quelle") != "xG"]),
               ("Druck-Team liegt hinten", [b for b in z if b.get("lage") == "hinten"]),
               ("Unentschieden", [b for b in z if b.get("lage") == "gleich"]),
               ("Druck-Team führt", [b for b in z if b.get("lage") == "vorn"]),
               ("ab Regel 7: Druck-Team führt (still, zählt nicht mehr)", [b for b in buch if b.get("art") == "druckVorn"]),
               ("ab Regel 7 (ohne Führung)", [b for b in z if (b.get("regel") or 1) >= 7]),
               ("mit frischem Geld", [b for b in z if b.get("geld")]), ("ohne frisches Geld", [b for b in z if not b.get("geld")]),
               # Druck-Regel 4 (01.11.): Rote Karten — nur Einträge, bei denen sie mitgeschrieben wurden
               ("Rote Karte: Druck-Team in Überzahl", [b for b in z if b.get("zahl") == "ueber"]),
               ("Rote Karte: Druck-Team in Unterzahl", [b for b in z if b.get("zahl") == "unter"]),
               ("Ohne Rote Karte", [b for b in z if b.get("zahl") == "keine"]),
               ("1. Halbzeit", [b for b in z if (b.get("min") or 0) <= 45]), ("2. Halbzeit", [b for b in z if (b.get("min") or 0) > 45]),
               *[(LIGA_NAME[n], [b for b in z if ligagroesse(b) == n]) for n in LIGA_STUFEN]]
    aus = []
    gesamt = _gruppe(z)
    for name, g in gruppen:
        k = _gruppe(g)
        if k["gesendet"]:
            aus.append({"name": name, **{x: v for x, v in k.items() if not x.startswith("_")}})
    urteil = None
    if gesamt["abgerechnet"] >= DRUCK_ZIEL:
        urteil = "bestanden" if gesamt["_roi"] - (gesamt["_se"] or 0) > 0 else "nicht bestanden"
    letzte = [{k: b.get(k) for k in ("heim", "gast", "auswahl", "quote", "index", "min", "stand", "lage", "status", "win", "ts")}
              for b in reversed(z)][:15]
    # 30.10.: Next Goal — wer trifft als Nächstes? (ohne Quote: nur Anteile; „unklar" zählt nicht)
    def nt(g):
        e = [b.get("naechstes") for b in g if b.get("naechstes") in ("eigen", "gegner", "keins")]
        return {"n": len(e), "eigen": sum(1 for x in e if x == "eigen"), "gegner": sum(1 for x in e if x == "gegner"),
                "keins": sum(1 for x in e if x == "keins")} if e else None
    naechstes = [{"name": name, **k} for name, g in gruppen if (k := nt(g))]
    return {"ziel": DRUCK_ZIEL, "urteil": urteil, "gruppen": aus, "letzte": letzte, "naechstes": naechstes}


NORM_ZIEL = 100


def norm_messung(buch):
    """Über der Liga-Norm (Lucas 25.10.): ab ×2 der Liga — folgt das Ergebnis dem Geld? Zwei Lesarten (norm_mess.py)."""
    aus = {}
    for art in ("norm", "normMeist"):
        z = [b for b in buch if b.get("art") == art]
        x = lambda b: b.get("xnorm") or 0
        gruppen = [("Alle", z), ("×2 bis 3", [b for b in z if x(b) < 3]), ("×3 bis 5", [b for b in z if 3 <= x(b) < 5]),
                   ("ab ×5", [b for b in z if x(b) >= 5]),
                   ("vor Anpfiff", [b for b in z if not b.get("live")]), ("live", [b for b in z if b.get("live")]),
                   *[(LIGA_NAME[n], [b for b in z if ligagroesse(b) == n]) for n in LIGA_STUFEN],
                   ("Top-5-Ligen", [b for b in z if b.get("top5")]), ("andere Ligen", [b for b in z if not b.get("top5")])]
        if art == "norm":
            gruppen.append(("Überhang ab 10 Punkten", [b for b in z if (b.get("ueberhang") or 0) >= 10]))
        g_aus = []
        gesamt = _gruppe(z)
        for name, g in gruppen:
            k = _gruppe(g)
            if k["gesendet"]:
                g_aus.append({"name": name, **{kk: v for kk, v in k.items() if not kk.startswith("_")}})
        urteil = None
        if gesamt["abgerechnet"] >= NORM_ZIEL:
            urteil = "bestanden" if gesamt["_roi"] - (gesamt["_se"] or 0) > 0 and gesamt["_kante"] else "nicht bestanden"
        aus[art] = {"ziel": NORM_ZIEL, "urteil": urteil, "gruppen": g_aus}
    return aus


def zusammenfassen(buch):
    aus = {}
    for art, name in ARTEN.items():
        alle = [b for b in buch if b.get("art") == art]
        ab = [b for b in alle if b.get("status") == "abgerechnet"]
        clv = [b["quote"] / b["schluss"] - 1 for b in alle
               if not b.get("live") and b.get("schluss") and b.get("quote") and _ts(b.get("anpfiff")) and _ts(b.get("schlussTs"))
               and _ts(b["schlussTs"]) >= _ts(b["anpfiff"]) - timedelta(minutes=20)]   # nur echte Schlussquoten
        n = len(ab)
        aus[art] = {"name": name, "n": len(alle), "offen": sum(1 for b in alle if b.get("status") == "offen"),
                    "abgerechnet": n,
                    "treffer": round(100 * sum(1 for b in ab if b["win"]) / n) if n else None,
                    "erwartet": round(100 * sum(1 / b["quote"] for b in ab if b.get("quote")) / n) if n else None,
                    "roi": round(100 * sum(b["r"] for b in ab) / n, 1) if n else None,
                    "clvN": len(clv), "clv": round(100 * sum(clv) / len(clv), 1) if clv else None}
    aus_teile = {"serie": teile([b for b in buch if b.get("art") == "serie"]),
                 "pserie": teile([b for b in buch if b.get("art") == "pserie"]),
                 "wal": teile([b for b in buch if b.get("art") == "wal"])}
    letzte = [{k: b.get(k) for k in ("art", "heim", "gast", "titel", "anzeige", "eur", "liga", "markt", "auswahl", "quote", "schluss", "ts",
                                    "status", "win", "ft", "live", "top5")}
              for b in reversed(buch) if b.get("status") in ("abgerechnet", "offen") and b.get("art") in ARTEN and b.get("art") not in ("serieFuehrt", "serieRuhig", "pserieGegen", "htGegen05", "htGegen15", "liveFuehrt", "stakeFuehrt", "stakeTeam", "layGegen", "walKlein", "pk1", "pk1Streit", "pk1Profi", "cm1Profi", "walUnter", "walStreit", "walProfiB", "top3Aus", "top3pAus", "dropNachh", "dropDruck", "mm1Bein", "mm2", "mmABein", "mmAU", "kiUeber", "kiUeberU", "kiUeberZ", "t12", "t12p", "mmA2", "cpo", "cpoFaellt", "stakeKlein", "torHinweis", "ueberQuote", "ueberQuoteTop3", "stake", "ki", "kiModell", "kiTop3")][:40]
    # Lucas 20.10. („Übersichtskurve auf die neuen Betfair-Pushes, weil das zählt"): jeder Push als
    # [Zeit UTC, Rendite je Einheit, 1/0] — offen mit None. build.py baut daraus die Bilanz-Kurve.
    grenze = datetime.now(timezone.utc) - timedelta(days=60)
    verlauf = []
    for b in buch:
        t = _ts(b.get("ts"))
        if not t or t < grenze or b.get("status") not in ("abgerechnet", "offen") or b.get("art") in ("pserie", "wal", "top3", "top3p", "druck", "druckVorn", "norm", "normMeist", "serieFuehrt", "serieRuhig", "pserieGegen", "htGegen05", "htGegen15", "liveFuehrt", "stakeFuehrt", "stakeTeam", "layGegen", "walKlein", "pk1", "pk1Streit", "pk1Profi", "cm1Profi", "walUnter", "walStreit", "walProfiB", "top3Aus", "top3pAus", "dropNachh", "dropDruck", "mm1Bein", "mm2", "mmABein", "mmAU", "kiUeber", "kiUeberU", "kiUeberZ", "t12", "t12p", "mmA2", "cpo", "cpoFaellt", "stakeKlein", "torHinweis", "ueberQuote", "ueberQuoteTop3", "stake", "ki", "kiModell", "kiTop3"):
            continue
        ab = b.get("status") == "abgerechnet"
        verlauf.append([t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M"), b.get("r") if ab else None,
                        (1 if b.get("win") else 0) if ab else None])
    # Wal-Pushes: eigener Verlauf mit Sportart (die Übersichtskurve zeigt sie als „Wale")
    wale = []
    for b in buch:
        t = _ts(b.get("ts"))
        if b.get("art") != "wal" or not t or t < grenze or b.get("status") not in ("abgerechnet", "offen"):
            continue
        ab = b.get("status") == "abgerechnet"
        wale.append({"zeit": t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M"), "r": b.get("r") if ab else None,
                     "w": (1 if b.get("win") else 0) if ab else None, "sport": b.get("sport"), "key": b.get("id"),
                     "seite": b.get("auswahl"), "anzeige": b.get("anzeige"), "titel": b.get("titel"), "preis": b.get("preis"),
                     "usd": b.get("usd"), "wallet": b.get("wallet"), "typ": b.get("typ"),   # W12: profiWal/profiEin
                     "status": "won" if ab and b.get("win") else "lost" if ab else "pending"})
    return {"messung": messung(buch), "top3": top3_messung(buch), "druck": druck_messung(buch), "norm": norm_messung(buch), "walVerlauf": wale, "arten": aus, "teile": aus_teile, "letzte": letzte, "seit": buch[0]["ts"] if buch else None, "verlauf": verlauf}


def _kennz(ab):
    n = len(ab)
    if not n:
        return None
    return {"n": n, "treffer": round(100 * sum(1 for b in ab if b["win"]) / n),
            "erwartet": round(100 * sum(1 / b["quote"] for b in ab if b.get("quote")) / n),
            "roi": round(100 * sum(b["r"] for b in ab) / n, 1)}


# Grenzen 25.10. aus der gelernten Verteilung (181 Ligen, Endstand-Median): groß ≈ 15 Ligen (EPL €6,1M, CL, Serie A,
# La Liga, Bundesliga, Ligue 1, EL, Brasilien, 2. Bundesliga, Portugal, Türkei, Eredivisie), mittel bis zum Median
# aller Ligen (€50k: Championship, MLS, Schweiz, Norwegen …), klein = untere Hälfte (Ungarn, Faröer, Reserven …).
# Lucas 25.10.: nicht pauschal über alle Ligen urteilen. Ohne Ligagröße (weniger als 5 fertige Spiele mit ≥ €3k in
# 60 Tagen) → klein: fast immer Ligen, in denen kaum Geld liegt.
LIGA_STUFEN = ("groß", "mittel", "klein")
LIGA_NAME = {"groß": "Große Ligen (≥ €400k je Spiel)", "mittel": "Mittlere Ligen (€50k–400k)", "klein": "Kleine Ligen (< €50k)"}


def ligagroesse(b):
    # 25.10. nachgeschärft: nach der Ligagröße (Endstand-Median der Liga), NICHT nach normEur — das ist der Median der
    # Phase, in der gepusht wurde, und machte dieselbe Liga vor Anpfiff „klein" und live „groß".
    if "ligaEur" not in b:
        return None                      # vor dem 25.10. ~10:30 mitgeschrieben — Ligagröße unbekannt
    n = b.get("ligaEur")
    if not n:
        return "klein"
    return "groß" if n >= 400000 else "mittel" if n >= 50000 else "klein"


def teile(alle):
    """Lucas 19.10. („kannst du die Dauerfluss-Spiele auswerten? Ich spiel die ur oft"): dieselbe Bilanz in Teilen.
    Jede Stufe (3×, 5×, 8×, 12×) ist ein eigener Push — „je Spiel" zählt nur den ERSTEN Push je Spiel+Auswahl."""
    ab = [b for b in alle if b.get("status") == "abgerechnet" and b.get("quote")]
    erst, gesehen = [], set()
    for b in sorted(ab, key=lambda b: b.get("ts") or ""):
        k = (b.get("id"), b.get("markt"), b.get("auswahl"))
        b["_folge"] = k in gesehen
        if k not in gesehen:
            gesehen.add(k)
            erst.append(b)
    tore = lambda b: "Goals" in str(b.get("markt") or "")
    gruppen = [
        ("Alle Pushes", ab), ("Je Spiel (nur der erste Push)", erst), ("Folge-Pushes (5×, 8×, 12×)", [b for b in ab if b["_folge"]]),
        ("Vor Anpfiff", [b for b in ab if not b.get("live")]), ("Live", [b for b in ab if b.get("live")]),
        ("Sieg-Markt", [b for b in ab if b.get("markt") == "Match Odds"]), ("Tore (Über/Unter)", [b for b in ab if tore(b)]),
        ("Über", [b for b in ab if tore(b) and str(b.get("auswahl") or "").startswith("Over")]),
        ("Unter", [b for b in ab if tore(b) and str(b.get("auswahl") or "").startswith("Under")]),
        ("Quote unter 1,60", [b for b in ab if b["quote"] < 1.6]), ("Quote 1,60 bis 2,00", [b for b in ab if 1.6 <= b["quote"] <= 2.0]),
        ("Quote über 2,00", [b for b in ab if b["quote"] > 2.0]),
        ("Top-5-Ligen", [b for b in ab if b.get("top5")]), ("Andere Ligen", [b for b in ab if not b.get("top5")]),
        *[(LIGA_NAME[n], [b for b in ab if ligagroesse(b) == n]) for n in LIGA_STUFEN],
    ]
    if any(b.get("sport") for b in ab):          # Polymarket: dazu je Sportart
        gruppen += [(sp, [b for b in ab if (b.get("sport") or "Fußball") == sp]) for sp in ("Fußball", "E-Sport", "Tennis")]
    for b in ab:
        b.pop("_folge", None)
    return [{"name": n, **k} for n, g in gruppen if (k := _kennz(g))]


def schreiben(buch, jetzt):
    BUCH.parent.mkdir(parents=True, exist_ok=True)
    BUCH.write_text(json.dumps(buch, ensure_ascii=False), encoding="utf-8")
    BILANZ.write_text(json.dumps({"stand": jetzt.isoformat(), **zusammenfassen(buch)}, ensure_ascii=False), encoding="utf-8")
