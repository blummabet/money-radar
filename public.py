"""
public.py — Public-Regel 1 (Lucas 31.10.2026): welche Pushes in den öffentlichen Kanal gehen und wie sie aussehen.

Regel, festgelegt am 31.10. vor der Messung (Auswertung seit 16.10.: 3 je Fenster ≈ 10 Signale/Tag):
  • große Ligen (GROSS) + Dauerzufluss / Zufluss vor Anpfiff / Fix-Verdacht / Stake-Burst / Wal, Quote 1,60–3,00
  • ODER Stake-Burst / Fix-Verdacht in jeder Liga, Quote 1,80–3,00
  • ODER Wal-Einstieg (Polymarket) in jeder Liga und im E-Sport, Quote 1,60–3,00 (Lucas 31.10. 11:23)
  • je Spiel höchstens 1× am Tag
  • 4 Zeitfenster (Wiener Zeit: bis 12, 12–16, 16–20, ab 20 Uhr), je Fenster höchstens 3 — wer zuerst kommt
Abgerechnet wird über die Statistik (build.py hängt die Public-Signale als Art „public" an), Ziel 60.

Ziel-Chat: PUBLIC_CHAT_ID. Ist sie nicht gesetzt, geht alles in den Test-Channel — so kann nichts aus Versehen
öffentlich werden, solange Lucas den Stil prüft.
"""
from __future__ import annotations

import html
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import top3 as _top3

BASIS = Path(__file__).resolve().parent
STAND = BASIS / ".push_state" / "public.json"
WIEN = ZoneInfo("Europe/Vienna")
REGEL = "R55"   # R55 28.12. (Lucas nach dem Montagscheck): Betfair-Dauerzufluss/-Zufluss vor Anpfiff ohne Pinnacle oder zweite Quelle −3 Topf-Punkte (Public vor Anpfiff 30 Tage 44 Tipps −26 % ± 14) · R54 R54 21.12. ~18:30 Inventur (Lucas „zu viele Regeln, wir schneiden uns"; Notiz regel-inventur-dezember): R35, R45, R46, R49, R15-Einschränkung, R23/R26, R14 raus (gesperrte Gruppen nicht schlechter als das Erlaubte); Topf-Punkte nur noch Quellen, Pinnacle, Wal, Alter — Geld-, Liga-, Ketten- und Signal-Punkte raus (trennten nicht); Termin ab 2 Punkten, sofort ab 9, kurz vor Anpfiff/live vorziehen ab 5 · R53 R53 21.12. ~17:30 Quote steigt vor Anpfiff OHNE Zeitfenster: gesperrt, wenn die Betfair-Quote der Auswahl seit €1k Geld im Spiel schon ≥ 3 % tiefer stand (Lucas, Al-Ittihad – Al-Shabab 2,14 → 2,32 über 3 h — R52 sah nur 60 Min) · R52 10.12. ~18:35 Quote steigt vor Anpfiff wird gegen BEIDE Bezüge geprüft — Ø Geld-Quote der letzten Stunde UND Quote vor 60 Min; steigt sie gegen einen um ≥ 3 %, gesperrt (Lucas, Jagiellonia – Crystal Palace: 1,74 → 1,92, €280k im Schnitt zu 1,88 — R28 maß nur gegen die 1,88 und ließ es durch) · R51 08.12. ~18:50 Betfair vor Anpfiff in Top-5/Europacup nur ab ×2 Liga-Norm (echte Norm) UND Seite ≥ 85 % des Markts (Lucas nach Barcelona – Man City: „Kriterien bei Top 5 viel strenger") · R50 08.12. ~10:30 Odds API gekündigt (Lucas, endet 22.12.): Pinnacle-Teil von R27/R28 (Quote vom 3-h-Hoch) entfällt — der Pinnacle-Abgleich für Betfair-Spiele kam nur aus der Odds API; R27/R28 prüfen nur noch Betfair. R30 (Pinnacle-Drop-Push auf derselben Seite) bleibt, Pinnacle kommt dafür aus API-Football (Stand bis ~3 h alt) · R49 07.12. ~11:35 Stake nicht mehr ins Public (seit R44 48 Tipps, 42 % bei 48 % erwartet, −24 % ± 14, beide Hälften im Minus) · R48 05.12. ~08:10 Unter aus keiner Quelle mehr ins Public (Public Unter 8 Tipps −31 %, Zufluss vor Anpfiff 50 −13 %) · R46 30.11. ~11:45 Polymarket-Wal nicht mehr ins Public (442 Tipps −0,1 %, im Public erlaubt 69 −6 %) · R45 30.11. ~11:35 Betfair-Geld vor Anpfiff auf Über nicht ins Public (Zufluss 69 Tipps −11 %, Dauerzufluss 48 −10 %) · R44 30.11. ~11:30 Stake live nur mit Burst (große Einzelwette) ins Public — live mit Burst 21 Tipps +24 %, ohne 60 Tipps −10 % · R43 28.11. ~19:00 Polymarket-Dauerzufluss Top-5 nicht ins Public · R42 26.11. ~20:20 live Geld auf den Sieg des führenden Teams in keiner Art im Kanal · R41 26.11. ~15:20 Dauerzufluss (vor Anpfiff, beim Anpfiff, live), dessen Quote seit Serienbeginn ohne Tor > 5 % über dem Uhr-Anteil stieg, nicht in den Kanal (Lay-Verdacht) · R40 25.11. ~13:40 Live-Dauerzufluss auf Tor-Linie mit Quote > 15 % über der Uhr-Erwartung ohne Tor (Lay-Verdacht) nicht in den Kanal, wie R8 · R38 22.11. 16:15 Stake-Geld relativ zum Betfair-/Polymarket-Markt des Spiels (voll ab 5 %) · R37 22.11. 16:05 Stake nur ab 2× Liga-Norm (unter 2×: 20 Tipps −20 %) · R36 21.11. ~19:50 Wal nur ab $10.000 Einsatz (Messung seit 03.11.: ≥ $10k +14,8 %, darunter −13,7 %) · R35 20.11. ~18:40 60–70 % nur mit Wal/Stake/Pinnacle auf derselben Seite (Dauerzufluss-Ausnahme weg); Geld-Punkte relativ zum Markt (voll ab 10 % Polymarket / 3 % Betfair) · R34 18.11. ~18:40 Verteilung Pflicht: Seite ≥ 70 % des Markts (60–70 % nur mit Wal), unbekannt nur bei ≥ 2 Quellen; Stake 3 nur mit ≥ 2 Quellen · R33 18.11. ~11:00 Liga-Teil im Topf aus dem geschrumpften Liga-Gewicht (Liga-Regel LW2): (Gewicht − Schnitt) / 3, höchstens ±4 — im Mittel kleiner als vorher (|Punkte| Ø 1,4 → 0,9) · R32 18.11. Tor-Linie still mitgemessen (T8) · R31 17.11. Topf-Gewichte lernen still (R31) · R30 16.11. ~13:00 Pinnacle-Drop mit Geld (Push „Pinnacle · Drop vor Anpfiff") auf dieselbe Seite: +3 Punkte für den Kandidaten im Topf, keine eigenen Pinnacle-Picks · R29 16.11. ~12:45 Betfair-Geld auf Unter vor Anpfiff wieder im Kanal (R7 gilt nur noch live) · R28 16.11. ~12:45 wie R27, Betfair-Teil misst gegen die Ø Quote, zu der das Geld der letzten Stunde gematcht wurde (qGeld, ab €2k gezählt), sonst wie bisher gegen die Quote vor 60 Min · R27 15.11. ~12:10 vor Anpfiff: Quote steigt (Betfair +3 % in 60 Min oder Pinnacle −1,5 pp vom 3-h-Hoch) → gesperrt, fällt sie → +2 Punkte · R26 14.11. ~23:40 ALLE Nations Leagues (UEFA A–D, CONCACAF …) in keiner Art im Kanal (ersetzt R24) · R25 14.11. ~22:30 Gegenwind: Stake/Polymarket/Betfair klar auf der Gegenseite → nicht in den Kanal · R24 14.11. ~22:30 UEFA Nations League A in keiner Art im Kanal · R23 14.11. ~11:45 Freundschaftsspiele in keiner Art im Kanal · R22 13.11. ~17:25 Termin erst ab 9 Punkten (vorher 5) · R20 10.11. ~9:00 Liga-Wertung aus dem Liga-Buch (Fußball, 90 Tage, alle Spiele mit klarem hohem Geld) bzw. allen eigenen Messungen, jedes Spiel+Auswahl einmal · R19 09.11. ~18:50 Geld vor Anpfiff aus allen Ligen (Regel-5-Sperre auf große Ligen aufgehoben, Regel 2 entfernt) · R18 09.11. ~15:30 Polymarket-Dauerzufluss nicht public, wenn bewährtes Geld (≥ $5k, CLV-Untergrenze > 0) oder ein Wal-Push der letzten 6 h auf der Gegenseite liegt (FOKUS – Alliance) · R17 07.11. ~18:00 englische Championship in keiner Art im Kanal · R16 07.11. ~17:30 Stake-Pakete auf ein Team → Team-Sieg zur Betfair-Quote · R15 07.11. ~17:20 Polymarket-Dauerzufluss wieder, nur live + Team-Sieg · R14 07.11. ~17:05 Fix-Verdacht nicht mehr im Kanal · R13 07.11. ~17:00 Liga-Wertung im Topf (±4 Punkte aus eigener Liga-Bilanz) · R12 07.11. ~16:05 Polymarket-Dauerzufluss wieder raus (Lucas „0815-Dreck"; über alles n=384, 56 % bei 54 % erwartet, +4 %) · R11 07.11. ~13:30 Premier League in keiner Art im Kanal · R10 07.11. ~8:45 Polymarket-Dauerzufluss in den Kanal; Stake ohne eigene Quote nimmt die Betfair-Quote · R9 05.11. ~20:15 Live-Kandidat nur ohne Tor seit dem Signal und höchstens 10 Min alt · R8 05.11. ~6:15 Live-Dauerzufluss mit Quote +15 % ohne Tor (Lay-Verdacht) nicht in den Kanal · R7 04.11. ~12:40 Betfair-Geld auf Unter nicht in den Kanal · R6 03.11. ~13:10 live Dauerzufluss: nur Geld seit dem letzten Tor zählt (Kobe – Ratchaburi) · R5 02.11. 21:30 Dauerzufluss aus allen Ligen, 21:35 Quote ab 1,50 überall (Geld vor Anpfiff weiter nur große Ligen) · (R4 ab 02.11. 16 Uhr: Live-Kandidaten dürfen den nächsten Termin vorziehen, ab 18 Uhr erst ab 10 Punkten) · R1 31.10. 10:30 · R2 31.10. 13:10 ohne PL-Betfair-Signale · R3 02.11. ~14:15 Wal nur ≥ 2× üblicher Einsatz, max. 1 je Fenster
#                · R4 02.11. ~15 Uhr: sammeln statt sofort — Topf, Punkte, drei Termine je Fenster
WAL_MIN_FAKTOR = 2.0
WAL_MIN_USD = 10000    # Regel 36 (21.11.)
STAKE_MIN_FAKTOR = 2.0  # Regel 37 (22.11.)
WAL_JE_FENSTER = 1
AB = "2026-10-31T10:30:00+00:00"
ZIEL = 60
JE_FENSTER = 3
FENSTER = ((0, 12, "12:00"), (12, 16, "16:00"), (16, 20, "20:00"), (20, 24, None))   # von, bis, „nächste ab"
ARTEN = {"serie", "zufluss", "stake", "wal", "pserie", "fix"}   # R54 21.12.: fix wieder drin (R14 aufgehoben)
_ARTEN_ALT = {"serie", "zufluss", "stake", "wal", "pserie"}   # pserie nur live + Team-Sieg (R15) · fix raus R14 (07.11. 17:05: seit 02.11. −22 %) · pserie war R10 (07.11. 8:45) – R12 (07.11. 16:05) wieder raus
NUR_ALLE_LIGEN = {"stake", "fix"}

GROSS = re.compile(
    r"(English Premier League|^Premier League$|La Liga|Bundesliga|Italian Serie [AB]|^Serie [AB]$|Ligue [12]|Championship$|"
    r"Eredivisie|Primeira|Belgian|Jupiler|Scottish Premiership|Super Lig|Turkish Super|UEFA Champions League|"
    r"UEFA Europa League|UEFA Conference League|Austrian|Swiss Super|Danish Superliga|Segunda|FA Cup|DFB|Copa del Rey|"
    r"Coppa Italia|Brazilian Serie A|AFC Champions League$)", re.I)

# Lucas 02.11. („so simpel wie möglich, dass es der dümmste User versteht"): Namen nach der Quelle, je Nachricht nur
# noch die Geld-Zeile + höchstens der Anteil-Balken, Fußzeile ohne „heute N Geldbewegungen erkannt".
KOPF = {"serie": ("🔁", "BETFAIR INFO"), "zufluss": ("💶", "BETFAIR VOR ANPFIFF"), "fix": ("🚨", "AUFFÄLLIGES GELD"),
        "stake": ("🟢", "STAKE.com GELD"), "wal": ("🐋", "POLYMARKET WAL"), "pserie": ("🔁", "POLYMARKET INFO")}
LIGA_KURZ = {"English Premier League": "Premier League", "Spanish La Liga": "La Liga", "German Bundesliga": "Bundesliga",
             "Italian Serie A": "Serie A", "French Ligue 1": "Ligue 1", "English Sky Bet Championship": "Championship",
             "German Bundesliga 2": "2. Bundesliga", "Italian Serie B": "Serie B", "French Ligue 2": "Ligue 2",
             "Spanish Segunda Division": "Segunda División", "Dutch Eredivisie": "Eredivisie",
             "Portuguese Primeira Liga": "Primeira Liga", "Turkish Super League": "Süper Lig",
             "UEFA Champions League": "Champions League", "UEFA Europa League": "Europa League",
             "UEFA Conference League": "Conference League", "Brazilian Serie A": "Brasileirão"}
SPORT = {"Fußball": "⚽", "E-Sport": "🎮", "Tennis": "🎾"}


def e(t) -> str:
    return html.escape(str(t if t is not None else ""), quote=False)


def q2(v) -> str:
    return f"{float(v):.2f}".replace(".", ",")


def geld(v, z="€") -> str:
    a = abs(float(v or 0))
    if a >= 1e6:
        return f"{z}{a / 1e6:.1f}".replace(".", ",") + " Mio"
    if a >= 1e5:
        return f"{z}{round(a / 1e3)}k"
    return f"{z}{round(a, -2 if a >= 1e4 else 0):,.0f}".replace(",", ".")


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())[:14]


# 21.11. (Nice – PSG ging zweimal in Public, „Nice – Paris St-G" aus Betfair und „Nice - Paris Saint Germain" aus Stake):
# „schon gesendet" prüfte nur die ersten 14 Zeichen des Titels. Jetzt zusätzlich der Team-Schlüssel aus top3 (erstes
# tragendes Wort beider Teams, sortiert) — dieselbe Zuordnung, die Top 3 für Stake ↔ Betfair nutzt.
def _spiel_keys(spiel):
    ks = {_norm(spiel)} - {""}
    h, g = _top3._teams_aus_titel(spiel)
    tk = _top3.schluessel(h, g)
    if tk:
        ks.add("t:" + tk)
    return ks


# 29.11. (Lucas, Philadelphia – New England: 23:08 „Signal 3 von 3 heute Nacht", 00:13 wieder „Signal 1 von 3"): die
# Liste „heute schon gesendet" wurde um Mitternacht geleert — ein Spiel über Mitternacht kam zweimal. Jetzt merkt sich
# jedes Spiel 24 h mit Zeitstempel (spieleZeit), unabhängig vom Tageswechsel.
def _schon(s, spiel) -> bool:
    ks = _spiel_keys(spiel)
    return bool(ks & set(s.get("spiele") or [])) or bool(ks & set(s.get("spieleZeit") or {}))


def _merken(s, spiel, jetzt=None):
    L = s.setdefault("spiele", [])
    L.extend(k for k in _spiel_keys(spiel) if k not in L)
    z = s.setdefault("spieleZeit", {})
    for k in _spiel_keys(spiel):
        z[k] = (jetzt or datetime.now(timezone.utc)).isoformat()


def _fenster(jetzt):
    h = jetzt.astimezone(WIEN).hour
    return next(i for i, (v, b, _) in enumerate(FENSTER) if v <= h < b)


NL_A_RX = re.compile(r"nations\s*league", re.I)   # R26 (vorher R24: nur UEFA Nations League A)

# Regel 25 (Lucas 14.11. 22:03: „wenn es eindeutig dagegen gespielt ist, will ich nie einen Pick haben — muss nicht voll
# zustimmen, aber viel Gegenwind ist nicht sinnvoll"). Vorab festgelegt: eine ANDERE Quelle als die des Picks hat im
# Sieg-Markt desselben Spiels ihr meistes Geld auf einer anderen Seite, diese Seite hält ≥ 65 % des Geldes dieser Quelle
# und mindestens den Betrag unten. Nur Sieg/Remis-Picks (Tore/Handicap haben in den Töpfen keine Seiten).
# Portugal – Dänemark 14.11.: Stake $360k von $470k (77 %) auf Dänemark → gesperrt. Gemessen wird weiter („publicNein").
GEGENWIND_ANTEIL = 0.65
GEGENWIND_MIN = {"stake": 50000, "poly": 20000, "betfair": 50000}


def gegenwind(m, toepfe):
    """Grund (Text) oder None. toepfe: d["toepfe"] aus dem Seitenbau (heim/gast + q.{betfair,poly,stake}.seiten)."""
    sk = _norm(m.get("spiel"))
    g = next((x for x in toepfe or [] if _norm(f"{x.get('heim')} – {x.get('gast')}") == sk), None)
    if not g:
        return None
    if NL_A_RX.search(str(g.get("liga") or "")):
        return "R26 Nations League"
    roh = _norm(m.get("auswahlRoh") or m.get("auswahl"))
    if not roh:
        return None
    if roh.startswith(("thedraw", "draw", "remis", "unentsch")):
        seite = "remis"
    elif _norm(g.get("heim")) and (_norm(g.get("heim"))[:6] in roh or roh[:6] in _norm(g.get("heim"))):
        seite = "heim"
    elif _norm(g.get("gast")) and (_norm(g.get("gast"))[:6] in roh or roh[:6] in _norm(g.get("gast"))):
        seite = "gast"
    else:
        return None
    eigen = QUELLE.get(m.get("art"))
    for quelle, mindest in GEGENWIND_MIN.items():
        if quelle == eigen:
            continue
        seiten = ((g.get("q") or {}).get(quelle) or {}).get("seiten") or {}
        ges = sum(float(v or 0) for v in seiten.values())
        if not ges:
            continue
        top, betrag = max(seiten.items(), key=lambda kv: float(kv[1] or 0))
        if top != seite and betrag >= mindest and betrag / ges >= GEGENWIND_ANTEIL:
            name = {"heim": g.get("heim"), "gast": g.get("gast"), "remis": "Remis"}.get(top, top)
            return f"R25 Gegenwind {quelle}: {round(100 * betrag / ges)} % auf {name} ({round(betrag / 1000)}k)"
    return None


# Regel 27 (Lucas 15.11. 12:01, Portugal – Dänemark: Betfair 1,58 → 1,68 in der Stunde vor dem Pick, Pinnacle 62 % → 60 %,
# obwohl €460k auf Portugal kamen: „wenn die Quote steigt, egal wo, vor allem Pinnacle oder Betfair, sollte der Push nicht
# rausgehen — und andersrum hilft eine fallende Quote bei der Auswahl"). NUR vor Anpfiff (live laufen Quoten allein durch
# die Spielzeit). Vorab festgelegt:
#   gesperrt  Betfair-Quote der Auswahl ≥ 3 % über der von vor 60 Min, ODER Pinnacle-Wahrscheinlichkeit (ohne Marge,
#             nur Sieg-Markt) ≥ 1,5 pp unter ihrem Höchststand der letzten ~3 h
#   +2 Punkte Betfair-Quote ≥ 3 % unter der von vor 60 Min, ODER Pinnacle ≥ 1,5 pp über dem Tiefststand der letzten ~3 h
#             (beides zusammen +4)
QUOTE_STEIGT, PINN_PP, PINN_PUNKTE = 1.03, 1.5, 6        # Pinnacle-Kurve: ein Punkt je ~30 Min → 6 ≈ 3 h


GELD_AB_EUR = 1000     # R53: Quoten zählen erst, wenn im Spiel insgesamt so viel gematcht ist (frühe Mini-Märkte ignorieren)


def _tief_seit_geld(g, roh):
    """R53 (Lucas 21.12. Al-Ittihad – Al-Shabab @ 2,32: „wir haben 5x darüber geredet, dass Picks, wo die Quote steigt,
    Scheiße sind"): R52 sah nur 60 Min, der Anstieg 2,14 → 2,32 kam über 3 h. Jetzt EIN Maßstab ohne Fenster: die
    niedrigste Betfair-Quote der Auswahl, seit im Spiel €1k gematcht sind (Spielreihe bis 6 h zurück, 10-Min-Schritte;
    für die Siegwetten zusätzlich die 15-Min-Reihe). → (Quote jetzt, Tief) oder None. REIN."""
    roh_l = str(roh or "").strip().lower()
    werte = []
    s = g.get("saeulen") or {}
    w = s.get("w") or []
    for t in s.get("teile") or []:
        if str(t.get("auswahl") or "").strip().lower() != roh_l:
            continue
        summe = 0
        for i, q in enumerate(t.get("q") or []):
            summe += w[i] if i < len(w) and isinstance(w[i], (int, float)) else 0
            if summe >= GELD_AB_EUR and isinstance(q, (int, float)) and q > 1:
                werte.append(q)
    ko = _ts(g.get("anpfiff"))
    idx = {str(g.get("heim") or "").strip().lower(): 2, str(g.get("gast") or "").strip().lower(): 4,
           "the draw": 3, "draw": 3, "remis": 3}.get(roh_l)
    if idx and ko:
        ko_min = ko.timestamp() // 60
        for z in g.get("reihe") or []:
            if isinstance(z, list) and len(z) >= 6 and isinstance(z[5], (int, float)) and z[5] < ko_min \
                    and (z[1] or 0) >= GELD_AB_EUR and isinstance(z[idx], (int, float)) and z[idx] > 1:
                werte.append(z[idx])
    q_jetzt = None
    for mk in (g.get("maerkteDetail") or []) + (g.get("maerkteAbs") or []):
        a = next((x for x in mk.get("auswahl") or [] if str(x.get("name") or "").strip().lower() == roh_l), None)
        if a and isinstance(a.get("quote"), (int, float)):
            q_jetzt = a["quote"]
            break
    if not werte or not q_jetzt:
        return None
    return q_jetzt, min(werte)


def quote_lage(m, radar, pinn):
    """(sperre-Text oder None, Bonus-Punkte). radar: d["radar"]["spiele"], pinn: d["pinnAlle"]. REIN."""
    if m.get("live"):
        return None, 0
    sk, roh = _norm(m.get("spiel")), str(m.get("auswahlRoh") or m.get("auswahl") or "")
    if not sk or not roh:
        return None, 0
    bonus, gruende = 0, []
    g = next((x for x in radar or [] if _norm(f"{x.get('heim')} – {x.get('gast')}") == sk), None)
    tief = _tief_seit_geld(g, roh) if g else None
    if tief:
        q_jetzt, q_tief = tief
        if q_jetzt >= q_tief * QUOTE_STEIGT:
            return f"R53 Quote steigt: Betfair stand heute schon bei {q_tief:.2f} → jetzt {q_jetzt:.2f}", 0
    if g:
        for mk in (g.get("maerkteDetail") or []) + (g.get("maerkteAbs") or []):
            a = next((x for x in mk.get("auswahl") or [] if str(x.get("name") or "").lower() == roh.lower()), None)
            q, q60 = (a or {}).get("quote"), (a or {}).get("q60")
            # Regel 28 (Lucas 16.11. 12:25 „die neue Durchschnittsquote sollte im Topf schon eine Auswirkung haben"):
            # Bezug ist, wo vorhanden, die Ø Quote, zu der das Geld der letzten Stunde gematcht wurde — nicht ein fester
            # Zeitpunkt. Ab €2k gezähltem Geld, sonst wie R27 die Quote vor 60 Min. Gleiche Grenze (3 %), gleicher Bonus.
            qg = (a or {}).get("qGeld")
            if isinstance(qg, list) and len(qg) == 2 and (qg[1] or 0) >= 2000 and isinstance(qg[0], (int, float)) and qg[0] > 1:
                bezug, wie = qg[0], f"Geld kam im Schnitt zu {qg[0]:.2f}"
            elif isinstance(q60, (int, float)) and q60 > 1:
                bezug, wie = q60, f"vor 60 Min {q60:.2f}"
            else:
                bezug = None
            # Regel 52 (Lucas 10.12. 18:28, Jagiellonia – Crystal Palace „Geld auf Crystal Palace @ 1,92 … die Quote ist
            # ziemlich gestiegen, kommt von 1,7 irgendwas — wieso posten wir das?"): €280k kamen in der Stunde, aber zu
            # steigenden Quoten (1,74 → 1,92) — das Geld hat den Preis hochgetrieben, also Lay-Geld gegen Palace. Die Ø Geld-
            # Quote (1,88) lief mit hoch, gegen sie waren es nur 2 %. Jetzt gesperrt, wenn die Quote gegen EINEN der beiden
            # Bezüge (Ø Geld-Quote oder Quote vor 60 Min) um ≥ 3 % gestiegen ist. Bonus unverändert über den Hauptbezug.
            if isinstance(q, (int, float)) and isinstance(q60, (int, float)) and q60 > 1 and q >= q60 * QUOTE_STEIGT:
                return f"R52 Quote steigt: Betfair vor 60 Min {q60:.2f} → jetzt {q:.2f}", 0
            if isinstance(q, (int, float)) and bezug:
                if q >= bezug * QUOTE_STEIGT:
                    return f"R28 Quote steigt: Betfair {wie} → jetzt {q:.2f}", 0
                if q <= bezug / QUOTE_STEIGT:
                    bonus += 2
                    gruende.append("bf")
                break
    p = next((x for x in pinn or [] if _norm(f"{x.get('heim')} – {x.get('gast')}") == sk and not x.get("live")), None)
    if p:
        name = "Remis" if roh.lower() in ("the draw", "draw", "remis") else roh
        o = next((x for x in p.get("ausgaenge") or [] if str(x.get("name") or "").lower() == name.lower()), None)
        k = [v for v in (o or {}).get("kurve") or [] if isinstance(v, (int, float))][-(PINN_PUNKTE + 1):]
        if len(k) >= 3:
            if k[-1] <= max(k) - PINN_PP:
                return f"R28 Quote steigt: Pinnacle {max(k):.1f} % → {k[-1]:.1f} %", 0
            if k[-1] >= min(k) + PINN_PP:
                bonus += 2
    return None, bonus


def quote_info(m, radar):
    """15.11. (Lucas: „live sollten wir schon erfassen — dass eine Quote mit der Zeit langsam steigt, ist normal"): nur
    MITSCHREIBEN, keine Regel. Betfair-Quote jetzt und vor 60 Min für jede Auswahl im Topf, live und vor Anpfiff, plus
    Minute und Stand. Später rechnen wir dagegen, was die Spielzeit allein erwarten lässt. REIN."""
    sk, roh = _norm(m.get("spiel")), str(m.get("auswahlRoh") or m.get("auswahl") or "").lower()
    g = next((x for x in radar or [] if _norm(f"{x.get('heim')} – {x.get('gast')}") == sk), None)
    if not g or not roh:
        return None
    for mk in (g.get("maerkteDetail") or []) + (g.get("maerkteAbs") or []):
        a = next((x for x in mk.get("auswahl") or [] if str(x.get("name") or "").lower() == roh), None)
        if a and isinstance(a.get("quote"), (int, float)):
            return {"q": a.get("quote"), "q60": a.get("q60"), "qGeld": a.get("qGeld"), "live": bool(m.get("live")),
                    "min": m.get("minute"), "stand": m.get("stand")}
    return None


def schluss_mitschreiben(stand, radar, jetzt):
    """13.12. (Lucas „ja, gegen die Betfair-Quote mitmessen"): Für jeden gesendeten Public-Tipp vor Anpfiff die Betfair-
    Quote der Auswahl bei jedem Lauf bis zum Anpfiff überschreiben → die letzte vor Anpfiff ist die Schlussquote
    (schlussB, schlussBTs, anpfiff). Live-Tipps haben keine Schlussquote. Nur die letzten 24 h. Ändert nichts am Kanal."""
    n = 0
    for e in stand.get("liste") or []:
        if not e.get("gesendet") or e.get("live"):
            continue
        t0 = _ts(e.get("zeit"))
        if not t0 or (jetzt - t0).total_seconds() > 24 * 3600:
            continue
        sk = _norm(e.get("spiel"))
        g = next((x for x in radar or [] if _norm(f"{x.get('heim')} – {x.get('gast')}") == sk), None)
        if not g:
            continue
        ko = _ts(g.get("anpfiff"))
        if not ko or jetzt >= ko or g.get("live"):
            continue
        qi = quote_info(e, [g])
        if qi and isinstance(qi.get("q"), (int, float)) and qi["q"] > 1:
            e["schlussB"], e["schlussBTs"], e["anpfiff"] = qi["q"], jetzt.strftime("%Y-%m-%dT%H:%M:%SZ"), g.get("anpfiff")
            n += 1
    return n


def start_mitschreiben(stand, radar, jetzt):
    """13.12. (Lucas: Viking 1,1 vor Anpfiff, zur Pause 1,44 — „Favorit live statt −1 vor Anpfiff"): Für jeden gesendeten
    Live-Public-Tipp die Betfair-Siegquoten vor Anpfiff aus der Spielreihe (letzte Zeile vor dem Anpfiff) festhalten:
    startFav = die kleinere der beiden Siegquoten, startB = Vor-Anpfiff-Quote der Auswahl (nur bei Sieg/Remis-Auswahl).
    Nur mitschreiben, keine Regel. Einmal je Eintrag, letzte 24 h."""
    n = 0
    for e in stand.get("liste") or []:
        if not e.get("gesendet") or not e.get("live") or "startFav" in e:
            continue
        t0 = _ts(e.get("zeit"))
        if not t0 or (jetzt - t0).total_seconds() > 24 * 3600:
            continue
        sk = _norm(e.get("spiel"))
        g = next((x for x in radar or [] if _norm(f"{x.get('heim')} – {x.get('gast')}") == sk), None)
        ko = _ts((g or {}).get("anpfiff"))
        if not g or not ko:
            continue
        ko_min = int(ko.timestamp() // 60)
        vor = [z for z in g.get("reihe") or [] if isinstance(z, list) and len(z) >= 6 and isinstance(z[5], (int, float))
               and z[5] < ko_min and all(isinstance(z[i], (int, float)) and z[i] > 1 for i in (2, 3, 4))]
        if not vor:
            continue
        hw, dr, aw = vor[-1][2], vor[-1][3], vor[-1][4]
        e["startFav"] = min(hw, aw)
        roh = str(e.get("auswahlRoh") or e.get("auswahl") or "").strip().lower()
        sb = {str(g.get("heim") or "").strip().lower(): hw, str(g.get("gast") or "").strip().lower(): aw,
              "the draw": dr, "remis": dr, "unentschieden": dr}.get(roh)
        if sb:
            e["startB"] = sb
        n += 1
    return n


# RM1 (Lucas 28.12. 15:27, Doma United – Shooting Stars, 100 % auf HZ-Remis @ 2,48 bei 1:0: „Bitte keine Remis-Picks. Das ist
# Blödsinn, das sind alles Lay. Keine Remis-Picks auf HT oder FT"): kein Push auf Remis, weder Halbzeit noch Spiel, in keinem
# Kanal; still gemessen wird weiter (Feld remisStill). „gegen Remis" und „Draw No Bet" auf ein Team sind keine Remis-Tipps.
_REMIS = re.compile(r"(?i)^\s*(((the\s+)?draw)(?!\s+no\s+bet)\b|remis\b|unentschieden\b|x\s*$)")


def ist_remis(auswahl) -> bool:
    return bool(_REMIS.match(str(auswahl or "")))


def passt(m) -> bool:
    if ist_remis(m.get("auswahlRoh")) or ist_remis(m.get("auswahl")):       # RM1
        return False
    """m: {art, liga, quote, …} — gilt die Public-Regel 1 für diese Meldung (ohne Kontingent)?"""
    art, q, liga = m.get("art"), m.get("quote"), str(m.get("liga") or "")
    if art not in ARTEN or not isinstance(q, (int, float)):
        return False
    # (Regel 2 — PL ohne Betfair-Geld — am 09.11. entfernt: durch Regel 11 überholt)
    # Regel 11 (Lucas 07.11. 13:23, Leeds – Tottenham „$34.700 auf Tottenham" über Polymarket: „Bitte Premier League immer
    # raus — Drecks-Liga zum Wetten"): Premier League in KEINER Art mehr im Kanal (auch Stake, Wal, Polymarket).
    # Polymarket nennt sie „EPL". Trades-Channel und Buch bleiben.
    if re.search(r"^(English )?Premier League$|^EPL$", liga.strip(), re.I):
        return False
    # Regel 17 (Lucas 07.11. 17:59: „bitte nimm diese Championship raus — die Liga macht mich aggressiv"; bei uns
    # 29 Tipps, 34 % getroffen bei 50 % erwartet, −33 %): englische Championship in keiner Art im Kanal.
    if re.search(r"^(English )?(Sky Bet )?Championship$|^EFL Championship$|^ELC$", liga.strip(), re.I):
        return False
    # Regel 23 (Lucas 14.11. 11:38, der letzte Public-Pick war ein Länderspiel-Testspiel: „bitte setz diese Liga auch aus,
    # da sind wir sehr schwach"): Freundschaftsspiele in keiner Art im Kanal — international, U-Teams, Frauen und Klub-
    # Testspiele (Statistik bis 14.11.: Public 2 Tipps, beide verloren; Dauerzufluss 7 Tipps, 1 getroffen bei 57 %
    # erwartet, −79 %). Trades-Channel und Buch bleiben.
    # R54 (21.12.): R23 aufgehoben — Freundschaft/Nations League seit Regelstart 119 Tipps +5 %, nicht schlechter als das Erlaubte
    # Regel 24 (Lucas 14.11. 22:03, Portugal – Dänemark 0:2 nach Betfair-Geld vor Anpfiff auf Portugal: „die Ansage war,
    # dass wir die Nations League A sperren — B, C und die anderen Gruppen nicht"): UEFA Nations League A in keiner Art
    # im Kanal. Stake schreibt nur „UEFA Nations League" (ohne Gruppe) — das prüft gegenwind() über das Betfair-Spiel.
    # Regel 26 (Lucas 14.11. 23:36: „pass die 24er Regel so an, dass alle Nations League raus sind — ist zu mühsam diese
    # Liga. Die messen wir einfach weiter, aber bitte aus Public raus"): jede Nations League, jede Gruppe, auch CONCACAF.
    # R54 (21.12.): R26 aufgehoben (siehe R23)
    # Regel 3 (Lucas 02.11., Penafiel – Feirense „$2.770 auf Penafiel — wieso kam der?"): ein Wal nur, wenn die Wallet
    # mindestens doppelt so viel setzt wie sonst (Überzeugung statt Größe). Vor GROSS geprüft — sonst ließ „Segunda"
    # (gemeint war die spanische) auch die portugiesische 2. Liga ohne diese Prüfung durch.
    if art == "wal" and not (isinstance(m.get("faktor"), (int, float)) and m["faktor"] >= WAL_MIN_FAKTOR):
        return False
    # Regel 36 (Lucas 21.11. 19:45 „definitiv erst ab mindestens 10.000 — Wal muss getrackt sein und halbwegs Geld
    # spielen"; vorab festgelegte Messung seit 03.11.: Wal-Pushes ab $10k 61 Tipps, 57 % bei 52 % erwartet, +14,8 % —
    # unter $10k 106 Tipps, 45 % bei 51 %, −13,7 %): ein Wal kommt nur ab $10.000 Einsatz in den Kanal.
    if art == "wal" and not (isinstance(m.get("usd"), (int, float)) and m["usd"] >= WAL_MIN_USD):
        return False
    # R46 (Lucas 30.11. 11:41 „nehmen wir raus, sind sowieso wertlos"): Polymarket-Wal in keinem Fall mehr ins Public.
    # Wal-Pushes über alles 442 Tipps −0,1 %; im Public erlaubt (ab $10k, vor Anpfiff) 69 Tipps −6 %, zuletzt 15 Tage −23 %.
    # Money-Kanal (🐋/🎯) und Messung bleiben.
    # R54 (21.12.): R46 aufgehoben — Wal seit 30.11. 132 Tipps −1 %, nicht schlechter als das Erlaubte (R3/R36 bleiben)
    # Regel 37 (Lucas 22.11. 16:03 „ja", Anlass Barcelona – Villarreal: $51.700 auf Barcelona in Public, nur 1,8× der
    # Liga-Norm auf Stake): Stake-Geld zählte absolut. Stake-Pushes seit 10.11. unter 2× der Norm: 20 Tipps, 45 % bei 56 %
    # erwartet, −20 %. Jetzt kommt ein Stake-Pick nur mit mindestens doppelt so viel wie in Liga und Phase üblich in den
    # Kanal (wie Regel 3 beim Wal). Ohne bekannten Faktor: nicht.
    if art == "stake" and not (isinstance(m.get("faktor"), (int, float)) and m["faktor"] >= STAKE_MIN_FAKTOR):
        return False
    # R44 (Lucas 30.11. 11:11 „ja", 11:12 „und das Burst-Ding?"): Stake live nur noch mit einem Burst (eine sehr große
    # Einzelwette). Unsere Stake-Pushes live: mit Burst 21 Tipps +24 %, ohne (Spiel-Burst, Kleine Liga) 60 Tipps −10 %.
    # Burst über alles (Quote des Wals): 505 Tipps, 61 % bei 56 % erwartet, +13,5 % (Untergrenze +6,2), live +15 %.
    # Money-Kanal und Messung bleiben → Prüfung ST1.
    if art == "stake" and m.get("live") and not m.get("burst"):
        return False
    # R49 (Lucas 07.12. 11:33 „jetzt aus dem Public", Montags-Check 07.12.): Stake seit R44 48 Tipps, 42 % Treffer bei
    # 48 % erwartet, −24 % ± 14, beide Hälften im Minus (vor Anpfiff 25 · −27 %, live 23 · −21 %). ST1 (Ziel 60) nicht
    # abgewartet. Stake geht aus keiner Lage mehr als eigene Quelle in den Kanal. Als Bestätigung/Gegenwind (R25, R34, R35)
    # zählt Stake-Geld weiter; Money-Kanal und Messung bleiben.
    # R54 (21.12.): R49 aufgehoben — Stake seit 07.12. 149 Tipps +8 % ± 12 (R37/R44 bleiben)
    # Regel 7 (Lucas 04.11., Pohang – G-Osaka 12' 0:0 „Unter 2,5 @ 1,51", Endstand 2:3: „im alten Projekt haben wir Under
    # rausgenommen … bei hohen Einsätzen auf Unter ist viel gelayed"): Betfair-Geld auf Unter geht nicht in den Kanal.
    # Push in den Trades-Channel und Buch bleiben (gemessen wird weiter). Stake/Wal sind nicht betroffen (dort gibt es kein Lay).
    # Regel 29 (Lucas 16.11. 12:37 „nimm Unter wieder rein — wobei ich immer noch glaub, dass es Lay ist; wenn es
    # nachweislich schlecht performt, kann es wieder raus"; gemessen seit 04.11.: Unter 41 Tipps, 71 % bei 60 % erwartet,
    # +15,5 % — Über 96, −16,5 %; vor Anpfiff Unter seit 16.10. 10 · +41 %, live 32 · +4 %): Regel 7 gilt nur noch LIVE.
    if art in ("serie", "zufluss", "fix", "live") and m.get("live") \
            and re.match(r"^\s*(under|unter)\b", str(m.get("auswahlRoh") or m.get("auswahl") or ""), re.I):
        return False
    # R48 (Lucas 05.12. 08:04 „nimm under picks raus, das ist wertlos im Public … da ärgere ich mich nur, wenn dann 5 Tore,
    # weil die Leute eigentlich kein Under wollten"): Unter geht aus KEINER Quelle und zu keinem Zeitpunkt in den Kanal.
    # Seit Okt.: Public Unter 8 Tipps 3–5 −31 %; Betfair-Zufluss vor Anpfiff Unter 50 · −13 %, Dauerzufluss vor 14 · −25 %
    # (Annecy – Laval 04.12., Unter 2,5 @ 2,08). Money-Kanal, Seite und Messung bleiben.
    if re.match(r"^\s*(under|unter)\b", str(m.get("auswahlRoh") or m.get("auswahl") or ""), re.I):
        return False
    # R45 (Lucas 30.11. 11:32 „nimm's raus"): Betfair-Geld VOR Anpfiff auf Über geht nicht in den Kanal. Zufluss vor
    # Anpfiff Über 69 Tipps, 52 % bei 57 % erwartet, −11 % (30 Tage: 38 · −18,5 %); Dauerzufluss vor Anpfiff Über 48 · −10 %.
    # Live-Über bleibt erlaubt. Money-Kanal und Messung bleiben.
    # R54 (21.12.): R45 aufgehoben — Über vor Anpfiff seit 30.11. 29 Tipps +17 % (± 16)
    # Regel 8 (Lucas 05.11. 06:08, Athletico-PR – Vasco 10' 0:0: €72k auf Athletico, Quote trotzdem 2,48 → 2,94, Endstand
    # 1:3): Live-Dauerzufluss im Sieg-Markt, dessen Quote seit Serienbeginn ohne Tor um mehr als 15 % stieg, geht nicht in
    # den Kanal — gematchtes Geld war dann eher Lay. Trades-Push (mit ⚠️) und Buch bleiben, gemessen wird weiter.
    if art == "serie" and m.get("layVerdacht"):
        return False
    # Regel 21 (Lucas 10.11. 20:26, Metalul Buzau – Steaua 74' 1:1 „Geld auf Remis @ 1,90", Endstand 2:1: „wenn es Remis
    # steht in der 75. und viel Geld kommt rein, lädt da jemand das Remis oder steigt aus … Back the Draw"): Betfair-Geld
    # live auf Remis, während es unentschieden steht, geht nicht in den Kanal (Stand unbekannt = auch nicht). Remis-Geld,
    # während ein Team führt, bleibt erlaubt. Trades-Channel und Buch bleiben, gemessen wird weiter.
    if art in ("serie", "zufluss", "fix", "live") and m.get("live") \
            and re.match(r"^\s*(the draw|draw|remis|unentschieden)\b", str(m.get("auswahlRoh") or m.get("auswahl") or ""), re.I):
        st = m.get("stand")
        if not (isinstance(st, (list, tuple)) and len(st) == 2 and None not in st and st[0] != st[1]):
            return False
    # R42 (Lucas 26.11. 20:17, Olympiakos – Milan 2:1 → 2:2: „bei Betfair folgen viele Gambler dem führenden Team …
    # solange wir es nicht im Public pushen"): live Geld auf den Sieg des Teams, das gerade führt, geht in KEINER Art in
    # den Kanal. Top 3, Trades-Channel und Buch bleiben, gemessen wird weiter (Feld „lage" = vorn).
    if m.get("live"):
        st, teams = m.get("stand"), str(m.get("spiel") or "").split(" – ")
        aw = _norm(m.get("auswahlRoh") or m.get("auswahl"))
        if isinstance(st, (list, tuple)) and len(st) == 2 and None not in st and len(teams) == 2 and aw:
            k = 0 if aw == _norm(teams[0]) else 1 if aw == _norm(teams[1]) else None
            if k is not None and st[k] > st[1 - k]:
                return False
    # Regel 5 (02.11. 21:35, Lucas „allgemein auf 1,5?"): Quote ab 1,50 für alle Arten außer Geld vor Anpfiff (Band 1,50–1,60:
    # 199 Tipps +8,0 %, besser als 1,60–1,80 mit +2,0 %; Geld vor Anpfiff dort −11,3 %), in allen Ligen gleich.
    # Regel 19 (Lucas 09.11. 18:44, Regel-Durchsicht): Geld vor Anpfiff aus ALLEN Ligen — kleine Ligen seit 16.10.
    # 42 Tipps +10,4 % gegen große 138 · +7,0 %; die Sperre (Regel 5) bremste genau die kleinen Ligen.
    if art == "zufluss":
        return 1.5 <= q < 3.0
    if art == "wal":                      # Lucas 31.10. 11:23: Wale in jeder Liga + E-Sport (seit 16.10.: 77 · +10,9 %)
        return 1.5 <= q < 3.0
    # Regel 5 (Lucas 02.11. 21:29: „diese Sperre hab ich nie definiert — ich bin größter Fan von kleinen Ligen und viel
    # Geld"): Dauerzufluss aus ALLEN Ligen. Gemessen: kleine Ligen 315 Tipps +10,9 % (große 240 · +7,6 %).
    # Regel 10 (Lucas 07.11. 08:30, „mach beides, dann schauen wir, wie die nächsten Tage laufen"): Polymarket-Dauerzufluss
    # wie der Betfair-Dauerzufluss (seit 02.11.: 123 Tipps, 59 % getroffen bei 53 % erwartet, +9,3 %).
    # Regel 15 (Lucas 07.11. 17:17): Polymarket-Dauerzufluss nur LIVE und nur auf den Sieg eines Teams (live Team-Sieg
    # 180 Tipps, 63 % bei 57 % erwartet, +16,2 %; vor Anpfiff −8,5 % — von dort kamen Leeds und Frosinone).
    if art == "pserie":
        # R43 (Lucas 28.11. 18:55, Torino – Lazio $31,9k: „das ist doch wenig für Lazio in Serie A"): Polymarket-Dauerzufluss
        # in den Top-5 nicht ins Public — live Team-Sieg Top-5 19 Tipps, 58 % bei 57 % erwartet, +4 % (±35); andere Ligen
        # 242 Tipps, +14 %. Money-Channel + Messung bleiben; Betrag wird seit 28.11. mitgeschrieben → Prüfung R43.
        # Gilt bewusst auch für große E-Sport-Turniere (top5 = großes Turnier): Lucas 28.12. „die großen E-Sport-Spiele sind
        # Mist, das ist zu viel Coinflip" — nicht als Versehen aufmachen.
        if m.get("top5"):
            return False
        # R54 (21.12.): R15 aufgehoben — Polymarket-Dauerzufluss auch vor Anpfiff und in anderen Märkten (vor Anpfiff seit
        # 07.11. 330 Tipps +5 %, „gegen X" vor Anpfiff +24 %); Unter bleibt über R48 draußen
        return 1.5 <= q < 3.0
    if art == "serie":
        return 1.5 <= q < 3.0
    return art in NUR_ALLE_LIGEN and 1.5 <= q < 3.0     # Stake + Auffälliges Geld: alle Ligen ab 1,50 (vorher kleine Ligen erst ab 1,80)


# ── Public-Regel 4 (Lucas 02.11.: „ein bisschen sammeln, sehen wo Bewegung ist … sonst wird der erstbeste Blödsinn
# gepostet"; „was am Vormittag kommt, wird weiter beobachtet und wird stärker, je näher das Spiel kommt") ─────────────
# Jedes passende Signal kommt in den Topf, je Spiel + Tipp EIN Kandidat; spätere Signale zum selben Tipp machen ihn stärker.
# Der Topf überlebt die Fenster (Vormittags-Geld zählt im Fenster 12–16 mit). Zu drei Terminen je Fenster geht der beste
# Kandidat raus; ein sehr starker sofort; einer kurz vor Anpfiff darf einen Termin vorziehen.
TERMINE = {0: (540, 620, 700), 1: (60, 140, 220), 2: (60, 140, 220), 3: (60, 140, 220)}   # Minuten ab Fensterbeginn (0–12: 9:00 10:20 11:40)
# Regel 22 (Lucas 13.11. 17:15, Moldova – Kazakhstan „wonach hat das System das ausgewählt?" — ein einziges Signal, €16k,
# ~5,4 Punkte, ging um 17:00 als Lückenfüller raus): Termin erst ab 9 Punkten. Topf seit 31.10. nach Punkten (gesendet +
# nicht gesendet): 5–9 Punkte 148 Tipps ≈ ±0 %, 9–12 71 · ≈ +7 %, ab 12 51 · ≈ +14 %. Lieber ein leerer Termin.
# R54 (21.12.): neue Skala ohne Geld/Liga/Kette/Signale — Grundwert 2, +4 je weiterer Quelle, +3 Pinnacle, Wal bis +4.
# Termin: jeder Kandidat, der alle Sperren übersteht. Sofort: zweite Quelle + Pinnacle. Kurz vor Anpfiff (war −23 %) und
# live vorziehen nur mit Bestätigung (zweite Quelle oder Pinnacle oder Wal-Faktor ≥ 3).
MIN_PUNKTE, EXPRESS, LETZTE_CHANCE, NAH_H = 2.0, 9.0, 5.0, 4
LIVE_VORZIEHEN = 5.0  # 02.11. 16 Uhr: ein Live-Kandidat lebt nur 20 Min, die Termine liegen 80 Min auseinander → er darf vorziehen
R55_ABZUG = -3.0   # R55 28.12.: Betfair-Zufluss vor Anpfiff ohne Bestätigung
QUELLE = {"serie": "betfair", "zufluss": "betfair", "fix": "betfair", "stake": "stake", "wal": "poly", "pserie": "poly"}


def _key(m):
    return f"{_norm(m.get('spiel'))}|{_norm(m.get('auswahlRoh') or m.get('auswahl'))}"


def sammeln(s, m, jetzt):
    """Signal in den Topf (nur wenn es die Regel erfüllt und das Spiel heute noch nicht gepostet wurde)."""
    if not passt(m) or not _norm(m.get("spiel")) or _schon(s, m.get("spiel")):
        return
    t = s.setdefault("topf", {})
    k = _key(m)
    c = t.get(k) or {"erst": jetzt.isoformat(), "ereignisse": []}
    c["m"] = {x: v for x, v in m.items()}
    if isinstance(m.get("verteilung"), (int, float)):      # R34: letzter bekannter Anteil der Seite am Markt
        c["vt"], c["vtMarkt"] = m["verteilung"], m.get("vtMarkt")
    if isinstance(m.get("xnorm"), (int, float)):           # R51: letzter bekannter Faktor zur Liga-Norm
        c["xnorm"], c["normGeschaetzt"] = m["xnorm"], bool(m.get("normGeschaetzt"))
    c["letzt"] = jetzt.isoformat()
    c["ereignisse"] = (c["ereignisse"] + [{"zeit": jetzt.isoformat(), "art": m.get("art"), "eur": m.get("eur"), "n": m.get("n"),
                                            "faktor": m.get("faktor")}])[-30:]
    t[k] = c
    if _pinn_frisch(s, k, jetzt):
        c["pinn"] = True


# Regel 30 (Lucas 16.11. 12:51, „das im Topf ein Pinni-Drop mitgenommen wird"): der Push „Pinnacle · Drop vor Anpfiff"
# (Pinnacle senkt die Quote UND Geld zieht mit) macht keinen eigenen Public-Pick, verstärkt aber einen Kandidaten auf
# dieselbe Seite um +3 Punkte. Gemessen 30 Tage, vor Anpfiff, Quote 1,50–3,00: Pinnacle-Push UND Betfair-Push auf
# dieselbe Seite, aber nicht im Public 52 Tipps, 65 % bei 53 % erwartet, +25 %; Pinnacle allein 83 · +4 %.
# Gilt in beide Richtungen: Pinnacle vor dem Betfair-Signal (Spur, 6 h gültig) oder danach.
PINN_PUNKTE_BONUS, PINN_SPUR_H = 3.0, 6


def _pinn_frisch(s, k, jetzt):
    t0 = _ts((s.get("pinnSpur") or {}).get(k))
    return bool(t0 and (jetzt - t0).total_seconds() <= PINN_SPUR_H * 3600)


def pinn_merken(s, beleg, jetzt):
    """beleg: Buch-Eintrag des Pinnacle-Pushs (art „pinn", heim, gast, auswahl = Betfair-Auswahl, live)."""
    if not beleg or beleg.get("live") or not beleg.get("heim"):
        return
    k = _key({"spiel": f"{beleg.get('heim')} – {beleg.get('gast')}", "auswahlRoh": beleg.get("auswahl")})
    sp = s.setdefault("pinnSpur", {})
    sp[k] = jetzt.isoformat()
    for x in [x for x, v in sp.items() if not _ts(v) or (jetzt - _ts(v)).total_seconds() > PINN_SPUR_H * 3600]:
        sp.pop(x, None)
    c = (s.get("topf") or {}).get(k)
    if c:
        c["pinn"] = True


# Regel 13 (Lucas 07.11. 16:44, „ein Ranking nach Liga — welche Liga trifft am besten, die kriegt Bonuspunkte"):
# je Liga Bonus/Malus aus unseren eigenen abgerechneten Signalen (Betfair, Stake, Wal): Treffer minus Erwartung der
# Quote, gedämpft mit n/(n+30), erst ab 20 Tipps, höchstens ±4 Punkte. push.py füllt LIGA_WERT vor der Auswahl.
LIGA_WERT: dict = {}
LIGA_MIN_N, LIGA_DAEMPFUNG, LIGA_FAKTOR, LIGA_MAX = 20, 30, 0.4, 4.0


def liga_schluessel(liga):
    l = LIGA_KURZ.get(str(liga or "").strip(), str(liga or "").strip())
    return {"epl": "premier league", "english premier league": "premier league"}.get(l.lower(), l.lower())


# R20 (Lucas 10.11. 08:55, „das mit der Liga ist mir sehr wichtig"): die Liga-Wertung stützt sich nicht mehr nur auf ein
# paar Push-Arten der letzten 11 Tage. Fußball auf Betfair: das Liga-Buch (jedes Spiel × Markt, 90 Tage — dort, wo hohe
# Einsätze klar auf einer Seite lagen, wie im Liga-Reiter). Sonst (E-Sport, Tennis, Ligen ohne genug Liga-Buch): alle
# eigenen abgerechneten Messungen, still oder gesendet, jedes Spiel + Auswahl nur einmal.
LIGA_ARTEN_AUS = {"publicErg", "layGegen"}     # publicErg = Doppel einer anderen Zeile; layGegen = Gegenseite der Quote


def liga_werte(buch, liga_bilanz=None):
    """buch: Bilanz-Einträge, liga_bilanz: build.liga_bilanz()["ligen"] → {liga: (punkte, n, treffer %, erwartet %, quelle)}. REIN."""
    g, gesehen, lw2 = {}, set(), {}
    for b in sorted(buch, key=lambda x: x.get("ts") or ""):
        if b.get("status") != "abgerechnet" or b.get("art") in LIGA_ARTEN_AUS or b.get("gegen") or b.get("void"):
            continue
        q = b.get("quote")
        if not isinstance(q, (int, float)) or q <= 1 or b.get("win") is None or (b.get("r") == 0 and not b.get("win")):
            continue
        sk = (str(b.get("id")), b.get("markt"), b.get("auswahl"))
        if sk in gesehen:
            continue
        gesehen.add(sk)
        k = liga_schluessel(b.get("liga"))
        if not k:
            continue
        x = g.setdefault(k, [0, 0.0, 0.0, "eigen"])
        x[0] += 1; x[1] += 1 if b.get("win") else 0; x[2] += 1 / q
    for l, v in (liga_bilanz or {}).items():
        h = (v or {}).get("hoch") or {}
        n = h.get("n") or 0
        if n >= LIGA_MIN_N and isinstance(h.get("treffer"), (int, float)) and isinstance(h.get("erwartet"), (int, float)):
            g[liga_schluessel(l)] = [n, n * h["treffer"] / 100, n * h["erwartet"] / 100, "ligabuch"]
            if isinstance((v or {}).get("lw2Diff"), (int, float)):      # Liga-Regel LW2 (18.11.)
                lw2[liga_schluessel(l)] = v["lw2Diff"]
    out = {}
    for k, (n, t, e_, quelle) in g.items():
        if n < LIGA_MIN_N:
            continue
        diff_pp = 100 * (t - e_) / n
        pkt = max(-LIGA_MAX, min(LIGA_MAX, diff_pp * n / (n + LIGA_DAEMPFUNG) * LIGA_FAKTOR))
        if quelle == "ligabuch" and k in lw2:     # LW2: (Liga-Gewicht − Ø) / 3, höchstens ±4
            pkt = max(-LIGA_MAX, min(LIGA_MAX, lw2[k] / 3))
        out[k] = (round(pkt, 1), n, round(100 * t / n), round(100 * e_ / n), quelle)
    return out


def _topf_faktoren():
    """Topf-Regel R31 (17.11., Lucas „ja"): Faktoren je Punkte-Teil aus topf_dynamik — nur wenn dort „aktiv"."""
    try:
        import topf_dynamik
        return topf_dynamik.aktive_faktoren()
    except Exception:  # noqa: BLE001
        return {}


_JUNG = re.compile(r"\b(u ?1\d|u ?2[0-3]|reserves?|women|frauen|youth|primavera|ii)\b|\(res\)|\bw\)", re.I)
# 18.11. Regel T8/R32 (Betwatch-Oktober: Tor-Linien in allen vier Betfair-Signalen schwächer als der Sieg-Markt)
_TORLINIE = re.compile(r"^(over|under|über|unter) \d", re.I)


def ist_torlinie(markt, auswahl):
    return bool(re.search(r"goals|tore", str(markt or ""), re.I) or _TORLINIE.match(str(auswahl or "")))


def merkmale(c):
    """Still mitgeschriebene Merkmale eines Kandidaten (keine Punkte), für die Messung in topf_dynamik. REIN."""
    m = c.get("m") or {}
    q = m.get("quote")
    return {"serieLive": m.get("art") == "serie" and bool(m.get("live")),
            "q22": isinstance(q, (int, float)) and q >= 2.2,
            "jung": bool(_JUNG.search(f"{m.get('liga') or ''} {m.get('spiel') or ''}")),
            "torlinie": ist_torlinie(m.get("markt"), m.get("auswahlRoh") or m.get("auswahl"))}


def punkte(c, jetzt):
    p = _punkte_roh(c, jetzt)
    if p is None:
        return None
    # R54 (21.12.): Liga-Punkte raus — Kandidaten mit Liga-Bonus −7 %, mit Abzug −5 %, ohne +5 %; gute Ligen bleiben
    # nicht gut (+20 % → ±0). Der Wert wird nur noch mitgeschrieben.
    w = LIGA_WERT.get(liga_schluessel((c.get("m") or {}).get("liga")))
    (c.get("teile") or {}).pop("liga", None)
    if w:
        c.setdefault("stillPunkte", {})["liga"] = round(w[0], 2)
    F = _topf_faktoren()
    if F and c.get("teile"):
        return round(2 + sum(v * float(F.get(k, 1.0)) for k, v in c["teile"].items()), 1)
    return p


def _punkte_roh(c, jetzt):
    """Stärke eines Kandidaten — None = nicht mehr spielbar (verfällt). REIN.
    Grundwert 2 · +1 je weiterem Signal (max. 5) · +4 je weiterer Quelle (Betfair/Stake/Polymarket) · Geld: +2 je
    Verdopplung über €5k (max. 8, je Art der höchste Stand, dann summiert) · Dauerzufluss-Kette: +½ je Glied (max. 4)
    · Wal: + sein Vielfaches des üblichen Einsatzes (max. 4) · −3, wenn seit 90 Min nichts mehr kam."""
    m, ev = c.get("m") or {}, c.get("ereignisse") or []
    if not ev:
        return None
    letzt = _ts(c.get("letzt"))
    alter = (jetzt - letzt).total_seconds() / 60 if letzt else 999
    if m.get("live"):
        if alter > 20 or (isinstance(m.get("minute"), (int, float)) and m["minute"] >= 80):   # Lucas 07.11.: bis 79. ok, ab 80. nicht nachspielbar
            return None
    else:
        ko = _ts(m.get("anpfiff"))
        if alter > 240 or not ko or (ko - jetzt).total_seconds() < 20 * 60:
            return None
    quellen = {QUELLE.get(e.get("art")) for e in ev}
    je_art = {}
    for e in ev:
        if isinstance(e.get("eur"), (int, float)):
            je_art[e["art"]] = max(je_art.get(e["art"], 0), e["eur"])
    # R35 (Lucas 20.11. 18:27, Team Spirit – Nemesis: „$21k in so einem Turnier ist einfach nichts"): Geld-Punkte
    # relativ zur Marktgröße — Geld aus der Quelle, deren Markt wir kennen, zählt voll erst ab 10 % (Polymarket) bzw.
    # 3 % (Betfair) des ganzen Markts, darunter anteilig.
    mk = c.get("vtMarkt")
    vq = QUELLE.get(((m.get("_q") or {}).get("art")))
    # R38 (Lucas 22.11. 16:09, Barcelona – Villarreal: „$51.000 auf Barcelona eher peinlich — Stake darf da nicht der
    # ausschlaggebende Grund sein"): Stake-Geld wird an der Marktgröße gemessen, die wir für das Spiel kennen (Betfair,
    # sonst Polymarket) — voll erst ab 5 % davon, darunter anteilig. Barcelona: €4,3 Mio auf Betfair, $51.700 ≈ 1 %.
    # Ohne Vergleichsmarkt bleibt es beim Betrag (R37 prüft dann die Größe der einzelnen Wetten).
    if isinstance(mk, (int, float)) and mk > 0:
        for a in list(je_art):
            qa = QUELLE.get(a)
            if qa == "stake":
                je_art[a] *= min(1.0, je_art[a] / mk / GELD_REF["stake"])
            elif qa == vq and vq in GELD_REF:
                je_art[a] *= min(1.0, je_art[a] / mk / GELD_REF[vq])
    geld = sum(je_art.values())
    kette = max([e.get("n") or 0 for e in ev if e.get("art") in ("serie", "pserie")] or [0])
    # R54 (21.12., Inventur): Geld-, Ketten- und Signal-Punkte trennten nicht (mit Bonus −5 bis −36 %, ohne +2 bis +5 %) —
    # sie bleiben nur zum Mitschreiben im Feld „still" erhalten. Das Geld bleibt Eintrittskarte, nicht Rangfolge.
    c["stillPunkte"] = {"signale": min(5, len(ev) - 1), "geld": round(min(8, max(0, 2 * math.log2(geld / 5000))) if geld > 0 else 0, 2),
                        "kette": min(4, kette / 2)}
    teile = {"quellen": 4 * (len(quellen) - 1),
             "wal": min(4, max([e.get("faktor") or 0 for e in ev if e.get("art") == "wal"] or [0])),
             "alt": -3 if alter > 90 else 0, "pinn": PINN_PUNKTE_BONUS if c.get("pinn") else 0,      # Regel 30
             # R55 (Lucas 28.12.: „Betfair-Zufluss vor Anpfiff bremsen, wenn notwendig mit Punkteabzug"): Betfair-Dauerzufluss
             # und -Zufluss vor Anpfiff ohne andere Quelle −3 → unter MIN_PUNKTE, geht nur noch mit Pinnacle (+3) oder
             # zweiter Quelle (+4). Montagscheck 28.12.: Public vor Anpfiff aus diesen Arten 30 Tage 44 Tipps −26 % ± 14;
             # die 11 mit Pinnacle-Bonus +20 %, die übrigen 33 −42 %. Alle erlaubten Pushes vor Anpfiff 60 Tage +4 % ± 3.
             "r55": R55_ABZUG if (not m.get("live") and m.get("art") in ("serie", "zufluss")
                                  and quellen - {None} == {"betfair"}) else 0}
    # 17.11. (R31): die Teile einzeln merken — die Messung lernt daraus, welcher Teil trägt
    c["teile"] = {k: round(v, 2) for k, v in teile.items() if v}
    return round(2 + sum(teile.values()), 1)


# ── Staking-Regel S1 (Lucas 14.11. 14:51, „Staking-Angaben würden die Signale attraktiver machen — erst still
# mitschreiben, nur für den Public-Kanal, alles andere bleibt flat"): Stake 1–3 aus den Topf-Punkten. Festgelegt VOR der
# Messung. Gemessen: Topf 9–12 Punkte n=71 ≈ +7 %, ab 12 n=51 ≈ +14 %; Dauerzufluss vor Anpfiff n=68 +17 %;
# Polymarket live Team-Sieg n=180 +16 %; live Dauerzufluss bei gleichem Stand n=154 +1 %.
#   3 = ab 12 Punkten UND mind. 2 Quellen (Betfair/Polymarket/Stake), oder ab 14 Punkten
#   2 = ab 12 Punkten, oder eine starke Art: Betfair-Geld vor Anpfiff, Wal ≥ 3× üblich, Polymarket-Serie live
#   1 = sonst
#   Abzüge: live Betfair-Dauerzufluss bei gleichem Stand höchstens 1 · Quote ab 2,50 eine Stufe weniger
STAKING_REGEL = "S1"


def stake(c, p):
    """Stake 1–3 für einen Topf-Kandidaten c mit Punkten p. REIN."""
    m, ev = c.get("m") or {}, c.get("ereignisse") or []
    if p is None:
        return None
    art, q, live = m.get("art"), m.get("quote"), bool(m.get("live"))
    quellen = {QUELLE.get(e.get("art")) for e in ev} - {None}
    stark = (art in ("serie", "zufluss") and not live) \
        or (art == "wal" and isinstance(m.get("faktor"), (int, float)) and m["faktor"] >= 3) \
        or (art == "pserie" and live)
    # R34: Stake 3 nur mit mindestens 2 Quellen
    st = 3 if len(quellen) >= 2 and p >= 9 else 2 if (p >= 5 or stark) else 1     # R54: Skala ohne Geld-Punkte
    stand = m.get("stand")
    if art == "serie" and live and isinstance(stand, (list, tuple)) and len(stand) == 2 and stand[0] == stand[1]:
        st = 1
    if isinstance(q, (int, float)) and q >= 2.5:
        st = max(1, st - 1)
    return st


# ── Public-Regel R34 (Lucas 18.11. 18:23, Team Spirit – PARIVISION, Stake 3 bei $131k : $119k im Markt: „eine
# Verteilung müssen wir immer haben … Konstruktionsfehler hoch 5"). Die Geld-Punkte zählten den Betrag, nicht wie
# einseitig der Markt danach liegt — in großen Märkten reicht dann jeder Umsatz. Vorab festgelegt (18.11., 18:40 Wien):
# * Anteil der gewählten Seite am ganzen Markt (Betfair: gematchtes Geld im Markt; Polymarket: offene Positionen,
#   sonst Käufe je Seite) muss bekannt sein und ≥ 70 % betragen.
# * 60–70 % nur, wenn im Kandidaten ein Polymarket-Wal auf dieselbe Seite steht (gute Wallets erklären eine knappere
#   Verteilung) ODER ein Dauerzufluss den Markt gedreht hat: die Serie brachte ≥ 30 % des ganzen Markts (R34b, Lucas
#   18:26: „wenn so ein Dauerfluss mehr sticht als die Verteilung über den Tag, kann das gern zählen"). Unter 60 % nie —
#   auch kein Dauerzufluss: dann hat er den Markt nicht auf eine Seite gebracht (Team Spirit: $100k neu, danach 52 %).
# * Unbekannte Verteilung nur bei mindestens 2 Quellen (Betfair/Polymarket/Stake).
# * Gesperrte Kandidaten gehen mit Grund als „nicht gesendet" in die Liste (gemessen wie Regel 24/25).
# * Stake 3 nur noch mit mindestens 2 Quellen (vorher auch ab 14 Punkten allein).
VT_VOLL, VT_MIN, VT_FLUSS = 0.70, 0.60, 0.30
GELD_REF = {"poly": 0.10, "betfair": 0.03, "stake": 0.05}   # stake: R38 (22.11.)     # R35: ab diesem Anteil am Markt zählt das Geld voll


def vt_sperre(c):
    """R34 → Grund (Text) oder None. REIN."""
    ev = c.get("ereignisse") or []
    quellen = {QUELLE.get(e.get("art")) for e in ev} - {None}
    v = c.get("vt")
    if not isinstance(v, (int, float)):
        return None if len(quellen) >= 2 else "R34: Verteilung im Markt unbekannt"
    pct = round(100 * v)
    if v < VT_MIN:
        return f"R34: Markt zu ausgeglichen ({pct} % auf dieser Seite)"
    # R35 (20.11.): 60–70 % nur mit einer zweiten starken Bestätigung auf derselben Seite — Polymarket-Wal,
    # Stake (Wal/Paket) oder Pinnacle-Drop. Die Dauerzufluss-Ausnahme (R34b) fällt weg (Team Spirit – Nemesis, 61 %).
    # R54 (21.12.): R35 aufgehoben — die gesperrten 60–70-%-Kandidaten liefen 63 Tipps +18 % (± 12)
    return None


# ── Public-Regel R51 (Lucas 08.12. 18:43, Barcelona – Man City @ 2,10, „81 % des neuen Geldes" bei ×0,8 Liga-Norm: „bei
# Top 5 müssen die Kriterien viel strenger sein … das Vielfache gespielt, viel klarer verteilt … vor allem Europacup, da
# denk ich trotzdem, dass gute Spiele dabei sind, wenn Geld sehr einseitig"): Betfair-Geld VOR Anpfiff in Top-5-Ligen und
# Europacup (Flag top5) nur noch in den Public, wenn das Spiel mindestens ×2 über seiner Liga-Norm liegt (echte Norm, nicht
# geschätzt) UND die Seite mindestens 85 % des Markts hat. Stand vorher: Public Top-5 vor Anpfiff 29 Tipps −6 % (±17);
# rückwirkend Seite ≥ 85 % nur 6 Tipps −49 % — ehrlich: die Verteilung allein hat bisher nicht geholfen, der Liga-Norm-
# Faktor wurde nicht gespeichert und wird es jetzt (Feld xnorm in der Liste). Prüfung nach 30 Public-Fällen unter R51.
R51_XNORM, R51_VT = 2.0, 0.85


def r51_sperre(c):
    """R51 → Grund (Text) oder None. REIN."""
    m = c.get("m") or {}
    if QUELLE.get(m.get("art")) != "betfair" or not m.get("top5") or m.get("live"):
        return None
    x, v = c.get("xnorm"), c.get("vt")
    if not isinstance(x, (int, float)) or c.get("normGeschaetzt"):
        return "R51: Top-5/Europacup vor Anpfiff, Liga-Norm unbekannt"
    if x < R51_XNORM:
        return f"R51: Top-5/Europacup vor Anpfiff, nur ×{x:g} Liga-Norm (nötig ×{R51_XNORM:g})"
    if not isinstance(v, (int, float)) or v < R51_VT:
        return f"R51: Top-5/Europacup vor Anpfiff, nur {round(100 * v) if isinstance(v, (int, float)) else '?'} % auf dieser Seite (nötig {round(100 * R51_VT)} %)"
    return None


def _termine_vorbei(f, jetzt):
    w = jetzt.astimezone(WIEN)
    ab = (w.hour - FENSTER[f][0]) * 60 + w.minute
    return sum(1 for t in TERMINE[f] if ab >= t)


LIVE_FRISCH_MIN = 10   # Regel 9


def _ueberholt(c, jetzt, aktuell):
    """Public-Regel 9 (Lucas 05.11. 20:05, Sparta Prag – Bournemouth: Signal zur Pause bei 1:0, im Kanal erst ~20 Min
    später mit „45' · 1:0" — da stand es längst 1:1, Lucas hat es als void gewertet): ein Live-Kandidat geht nur raus,
    solange seit dem Spielstand im Signal KEIN Tor fiel und das letzte Signal höchstens 10 Min alt ist."""
    m = c.get("m") or {}
    if not m.get("live"):
        return False
    letzt = _ts(c.get("letzt"))
    if not letzt or (jetzt - letzt).total_seconds() > LIVE_FRISCH_MIN * 60:
        return True
    jetzt_stand = aktuell(m) if aktuell else None
    alt = m.get("stand")
    return bool(jetzt_stand and alt and list(jetzt_stand) != list(alt))


def auswahl(s, jetzt, aktuell=None, toepfe=None, quoten=None, info=None):
    """Was jetzt aus dem Topf in den Kanal geht: [(m, (nr, fenster), punkte, grund)]. Räumt Verfallenes ab
    (mit seinen besten Punkten als „nicht gesendet" in der Liste — so lässt sich später messen, ob die Auswahl besser trifft).
    aktuell(m) → aktueller Spielstand [h, a] oder None (Regel 9)."""
    if jetzt < _ts(AB):
        return []
    t = s.setdefault("topf", {})
    bewertet = []
    for k, c in list(t.items()):
        p = None if _ueberholt(c, jetzt, aktuell) else punkte(c, jetzt)
        c.pop("r27", None)
        if info is not None and p is not None:
            try:
                (c.get("m") or {})["qInfo"] = info(c.get("m") or {})
            except Exception:  # noqa: BLE001
                pass
        if p is not None and quoten is not None:
            try:
                sp27, bonus = quoten(c.get("m") or {})
            except Exception:  # noqa: BLE001
                sp27, bonus = None, 0
            p = round(p + bonus, 1)
            if sp27:
                c["r27"] = sp27
        if p is None or _schon(s, (c.get("m") or {}).get("spiel")):
            m = c.get("m") or {}
            if c.get("best") is not None and not _schon(s, m.get("spiel")):
                s["liste"].append({"zeit": (c.get("bestZeit") or c.get("letzt") or "")[:16], "art": m.get("art"), "spiel": m.get("spiel"),
                                   "auswahl": m.get("auswahlRoh") or m.get("auswahl"), "quote": m.get("quote"), "liga": m.get("liga"),
                                   "live": bool(m.get("live")), "regel": REGEL, "gesendet": False, "punkte": c.get("best"),
                                   "stake": stake(c, c.get("best")), "stakeRegel": STAKING_REGEL, "qInfo": m.get("qInfo"),
                                   "signale": len(c.get("ereignisse") or []), "p": c.get("bestTeile") or c.get("teile"),
                                   "still": {**merkmale(c), **(c.get("stillPunkte") or {})}, "vt": c.get("vt"), "xnorm": c.get("xnorm"), "ev": _ev_kurz(c.get("ereignisse"))})
            t.pop(k, None)
            continue
        if c.get("best") is None or p > c["best"]:
            c["best"], c["bestZeit"], c["bestTeile"] = p, jetzt.isoformat(), dict(c.get("teile") or {})
        bewertet.append((p, k, c))
    bewertet.sort(key=lambda x: (-x[0], -((_ts(x[2].get("letzt")) or jetzt).timestamp())))   # R54: bei Gleichstand das frischere Signal
    f = _fenster(jetzt)
    gesendet = s["fenster"].get(str(f)) or 0
    vorbei = _termine_vorbei(f, jetzt)
    aus = []
    for p, k, c in bewertet:
        if gesendet >= JE_FENSTER:
            break
        m = c["m"]
        try:
            sperre = c.get("r27") or vt_sperre(c) or r51_sperre(c) or (gegenwind(m, toepfe) if toepfe is not None else None)
        except Exception:  # noqa: BLE001
            sperre = c.get("r27") or vt_sperre(c) or r51_sperre(c)
        if sperre:              # Regel 24/25: nicht in den Kanal, als „nicht gesendet" mit Grund in die Liste (gemessen)
            s["liste"].append({"zeit": jetzt.strftime("%Y-%m-%dT%H:%M"), "art": m.get("art"), "spiel": m.get("spiel"),
                               "auswahl": m.get("auswahlRoh") or m.get("auswahl"), "quote": m.get("quote"), "liga": m.get("liga"),
                               "live": bool(m.get("live")), "regel": REGEL, "gesendet": False, "punkte": p, "sperre": sperre,
                               "stake": stake(c, p), "stakeRegel": STAKING_REGEL, "qInfo": m.get("qInfo"), "signale": len(c.get("ereignisse") or []),
                               "p": c.get("teile"), "still": {**merkmale(c), **(c.get("stillPunkte") or {})}, "vt": c.get("vt"), "xnorm": c.get("xnorm"), "ev": _ev_kurz(c.get("ereignisse"))})
            _merken(s, m.get("spiel"))     # das Spiel heute nicht mehr
            t.pop(k, None)
            print(f"  public gesperrt: {m.get('spiel')} · {sperre}")
            continue
        if m.get("art") == "wal" and ((s.get("arten") or {}).get(str(f)) or []).count("wal") + sum(1 for x in aus if x[0].get("art") == "wal") >= WAL_JE_FENSTER:
            continue
        ko = _ts(m.get("anpfiff"))
        bald = bool(not m.get("live") and ko and (ko - jetzt).total_seconds() < 40 * 60)
        # Lucas: Geld vom Vormittag für ein Abendspiel wird weiter beobachtet und stärker — zu einem Termin nur, was live
        # ist oder in den nächsten 4 h anpfeift (früher nur, wenn es „sehr stark" ist)
        nah = bool(m.get("live") or (ko and (ko - jetzt).total_seconds() <= NAH_H * 3600))
        if vorbei - gesendet > 0 and p >= MIN_PUNKTE and nah:
            grund = "Termin"
        elif p >= EXPRESS:
            grund = "sehr stark"
        elif bald and p >= LETZTE_CHANCE and vorbei + 1 - gesendet > 0:
            grund = "kurz vor Anpfiff"
        elif m.get("live") and p >= LIVE_VORZIEHEN and vorbei + 1 - gesendet > 0:
            grund = "live"
        else:
            continue
        if any(_spiel_keys(m.get("spiel")) & _spiel_keys(x[0].get("spiel")) for x in aus):
            continue            # 21.11.: dasselbe Spiel aus zwei Quellen im selben Lauf (Nice – PSG) — nur das stärkere
        gesendet += 1
        m["_stake"] = stake(c, p)
        m["_teile"], m["_still"], m["_vt"], m["_xnorm"] = dict(c.get("teile") or {}), merkmale(c), c.get("vt"), c.get("xnorm")
        m["_ev"] = _ev_kurz(c.get("ereignisse"))
        aus.append((m, (gesendet, f), p, grund))
        t.pop(k, None)
    return aus


def export(s, jetzt):
    """Für die Seite (Statistik → Public-Kanal, Lucas 02.11.: „den Topf irgendwo darstellen"): was gerade drinliegt,
    mit Punkten, und wie die Termine im laufenden Fenster stehen."""
    f = _fenster(jetzt)
    v, b, _ = FENSTER[f]
    gesendet = s["fenster"].get(str(f)) or 0
    ab = jetzt.astimezone(WIEN).replace(hour=v, minute=0, second=0, microsecond=0)
    termine = []
    for i, t in enumerate(TERMINE[f]):
        zt = ab + timedelta(minutes=t)
        termine.append({"uhr": zt.strftime("%H:%M"), "vorbei": zt <= jetzt.astimezone(WIEN), "gefuellt": i < gesendet})
    kand = []
    for k, c in (s.get("topf") or {}).items():
        p = punkte(c, jetzt)
        if p is None:
            continue
        m, ev = c.get("m") or {}, c.get("ereignisse") or []
        ko = _ts(m.get("anpfiff"))
        je_art = {}
        for e in ev:
            if isinstance(e.get("eur"), (int, float)):
                je_art[e["art"]] = max(je_art.get(e["art"], 0), e["eur"])
        kand.append({"spiel": m.get("spiel"), "auswahl": m.get("auswahl"), "markt": m.get("markt"), "liga": LIGA_KURZ.get(m.get("liga"), m.get("liga")),
                     "sport": m.get("sport"), "quote": m.get("quote"), "live": bool(m.get("live")), "minute": m.get("minute"),
                     "anpfiff": m.get("anpfiff"), "punkte": p, "signale": len(ev), "quellen": sorted({QUELLE.get(e.get("art")) for e in ev} - {None}),
                     "arten": [e.get("art") for e in ev][-8:], "geld": round(sum(je_art.values())), "seit": c.get("erst"), "zuletzt": c.get("letzt"),
                     "nah": bool(m.get("live") or (ko and (ko - jetzt).total_seconds() <= NAH_H * 3600)),
                     # 30.11. (Lucas: „die Töpfe … Details dazu wären auch noch cool"): woraus die Punkte bestehen und welche
                     # Signale den Kandidaten gefüttert haben
                     "teile": dict(c.get("teile") or {}), "faktoren": {k: float(v) for k, v in (_topf_faktoren() or {}).items()},
                     "stake": stake(c, p),
                     "ereignisse": [{"art": e.get("art"), "zeit": e.get("zeit") or e.get("ts"), "eur": e.get("eur"), "n": e.get("n"),
                                     "quote": e.get("quote"), "faktor": e.get("faktor")} for e in ev][-10:]})
    kand.sort(key=lambda x: -x["punkte"])
    heute = [x for x in s.get("liste") or [] if x.get("zeit", "")[:10] == jetzt.strftime("%Y-%m-%d") and int((re.search(r"\d+", str(x.get("regel") or "")) or [0])[0] or 0) >= 4]
    return {"stand": jetzt.isoformat(), "regel": REGEL, "fenster": f"{v}–{b} Uhr", "gesendet": gesendet, "max": JE_FENSTER, "termine": termine,
            "faktoren": {k: float(v) for k, v in (_topf_faktoren() or {}).items()},
            "schwellen": {"termin": MIN_PUNKTE, "sofort": EXPRESS, "live": LIVE_VORZIEHEN, "kurzVorAnpfiff": LETZTE_CHANCE, "nahStunden": NAH_H},
            "kandidaten": kand[:15], "heute": [{"zeit": x.get("zeit"), "spiel": x.get("spiel"), "auswahl": x.get("auswahl"), "quote": x.get("quote"),
                                                 "punkte": x.get("punkte"), "grund": x.get("grund"), "gesendet": x.get("gesendet", True),
                                                 # 30.11. (Lucas: „Klicken und Details funktioniert nicht"): auch die Tagesliste antippbar
                                                 "liga": LIGA_KURZ.get(x.get("liga"), x.get("liga")), "live": bool(x.get("live")), "art": x.get("art"),
                                                 "sperre": x.get("sperre"), "stake": x.get("stake"), "signale": x.get("signale"),
                                                 "teile": dict(x.get("p") or {}), "ereignisse": x.get("ev") or []} for x in heute][-20:]}


def laden(jetzt):
    try:
        s = json.loads(STAND.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        s = {}
    tag = jetzt.astimezone(WIEN).strftime("%Y-%m-%d")
    if s.get("tag") != tag:
        s.update({"tag": tag, "fenster": {}, "spiele": [], "arten": {}})
    g24 = (jetzt - timedelta(hours=24)).isoformat()
    s["spieleZeit"] = {k: v for k, v in (s.get("spieleZeit") or {}).items() if v >= g24}
    grenze = (jetzt - timedelta(days=70)).isoformat()
    s["liste"] = [x for x in s.get("liste") or [] if x.get("zeit", "") >= grenze]
    import bilanz
    for x in s["liste"]:                          # 26.12.: von Hand berichtigte Quoten (bilanz.QUOTE_MANUELL)
        pp = x.get("poly") if isinstance(x.get("poly"), dict) else {}
        if bilanz.quote_manuell(x, pp.get("key"), str(x.get("zeit"))[:16] + ":00+00:00") and pp.get("quote"):
            pp["quote"], pp["ask"] = x["quote"], round(1 / x["quote"], 3)
    return s


def speichern(s):
    STAND.parent.mkdir(parents=True, exist_ok=True)
    STAND.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")


def platz(s, m, jetzt):
    """None = kein Platz / schon gesendet; sonst (Nr. im Fenster, Fenster-Index)."""
    if jetzt < _ts(AB):
        return None
    if not _norm(m.get("spiel")) or _schon(s, m.get("spiel")):
        return None
    f = _fenster(jetzt)
    # Regel 3: höchstens 1 Wal je Fenster — die übrigen Plätze bleiben für Betfair/Stake
    if m.get("art") == "wal" and ((s.get("arten") or {}).get(str(f)) or []).count("wal") >= WAL_JE_FENSTER:
        return None
    n = (s["fenster"].get(str(f)) or 0) + 1
    return (n, f) if n <= JE_FENSTER else None


def _ev_kurz(ev):
    """30.11.: die Signale eines Kandidaten kompakt für die Tagesliste (Details beim Antippen auf der Statistik-Seite)."""
    return [{"art": e.get("art"), "zeit": e.get("zeit") or e.get("ts"), "eur": e.get("eur"), "n": e.get("n"),
             "quote": e.get("quote"), "faktor": e.get("faktor")} for e in (ev or [])][-10:]


def buchen(s, m, nr_f, jetzt, punkte=None, grund=None):
    n, f = nr_f
    s["fenster"][str(f)] = n
    s.setdefault("arten", {}).setdefault(str(f), []).append(m.get("art"))
    _merken(s, m.get("spiel"))
    s["liste"].append({"zeit": jetzt.strftime("%Y-%m-%dT%H:%M"), "art": m.get("art"), "spiel": m.get("spiel"),
                       "auswahl": m.get("auswahlRoh") or m.get("auswahl"), "quote": m.get("quote"), "liga": m.get("liga"),
                       "live": bool(m.get("live")), "regel": REGEL, "faktor": m.get("faktor"),
                       "gesendet": True, "punkte": punkte, "grund": grund, "qInfo": m.get("qInfo"),
                       "stake": m.get("_stake"), "stakeRegel": STAKING_REGEL if m.get("_stake") else None,
                       "p": m.get("_teile"), "still": m.get("_still"), "vt": m.get("_vt"), "xnorm": m.get("_xnorm"),
                       "gegenWal": m.get("gegenWal"), "ev": m.get("_ev")})   # R39 (24.11.): Public-Pick mit bewährtem Geld dagegen


def _wann(iso, jetzt):
    k = _ts(iso)
    if not k:
        return ""
    mn = round((k - jetzt).total_seconds() / 60)
    if mn <= 0:
        return ""
    if mn < 60:
        return f"in {mn} Min"
    w, h = k.astimezone(WIEN), jetzt.astimezone(WIEN)
    tage = (w.date() - h.date()).days
    return (f"heute {w:%H:%M}" if tage == 0 else f"morgen {w:%H:%M}" if tage == 1
            else f"{['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'][w.weekday()]} {w:%d.%m.} {w:%H:%M}")


def _balken(pct):
    n = max(0, min(10, round((pct or 0) / 10)))
    return "▰" * n + "▱" * (10 - n)


def text(m, nr_f, erkannt, jetzt) -> str:
    n, f = nr_f
    emo, name = KOPF[m["art"]]
    kopf = f"{emo} <b>{name}</b>"
    if m.get("live"):
        lv = "⚡ <b>LIVE" + (f" {m['minute']}'" if m.get("minute") else "") + "</b>"
        st = m.get("stand")
        kopf += f" · {lv}" + (f" · {st[0]}:{st[1]}" if st and st[0] is not None else "")
    liga = LIGA_KURZ.get(m.get("liga"), m.get("liga") or "")
    wann = "" if m.get("live") else _wann(m.get("anpfiff"), jetzt)
    zeile2 = " · ".join(x for x in (f"{SPORT.get(m.get('sport') or 'Fußball', '⚽')} {e(liga)}".strip(), wann) if x)
    z = [kopf, zeile2, f"<b>{e(m['spiel'])}</b>", ""]
    auf = f"<b>{e(m['auswahl'])}</b>" + (f" <i>({e(m['markt'])})</i>" if m.get("markt") else "")
    if m.get("betrag"):
        z.append(f"💰 <b>{m['betrag']}</b> auf {auf} @ <b>{q2(m['quote'])}</b>")
    else:
        z.append(f"💰 Geld auf {auf} @ <b>{q2(m['quote'])}</b>")
    z += [x for x in m.get("gruende") or [] if x and ("▰" in x or "▱" in x)][:1]
    z.append("")
    bis = FENSTER[f][1]
    # 07.11. (Lucas: „bis 20 Uhr" + „Nächste ab 20:00" las sich wie ein Widerspruch) → beim letzten eine Zeile
    if n == JE_FENSTER and FENSTER[f][2]:
        z.append(f"📡 Signal {n} von {JE_FENSTER} · nächste ab {bis} Uhr")
    else:
        z.append(f"📡 Signal {n} von {JE_FENSTER} " + (f"bis {bis} Uhr" if bis < 24 else "heute Nacht"))
    return "\n".join(z)
