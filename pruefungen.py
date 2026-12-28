"""Offene Prüfungen (24.11., Lucas: „vergiss das alles nicht auszuwerten, wenn wir genug Fälle haben").

EIN Register aller vorab festgelegten Prüfungen mit Ziel. push.py meldet einmal im Money-Kanal, wenn eine reif ist;
der Montags-Check wertet die reifen aus (python3 pruefungen.py <statistik.json> zeigt den Stand).
Gezählt wird aus der Statistik (site/statistik.json bzw. d/<zeit>-s.json im Zweig live): abgerechnete, nicht annullierte
Zeilen der genannten Arten ab dem Startzeitpunkt. Datums-Prüfungen werden am Datum reif.

Neue Regel mit Prüfung → hier eintragen. Ausgewertet → Eintrag löschen (das Ergebnis steht in der Regel auf der Seite).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

# id, Frage (vorab festgelegt), Arten, ab (UTC, wie die Statistik-Zeit), Ziel (abgerechnet) oder Datum, Vergleich-Arten
REGISTER = [
    {"id": "T10", "frage": "Top 3 (nach den drei Filtern) mehr Rendite als die herausgefilterten (top3Aus) und über null?",
     "arten": ["top3", "top3p"], "ab": "2026-11-24T12:20", "ziel": 100, "vergleich": ["top3Aus", "top3pAus"]},
    {"id": "W7", "frage": "Wal-Pushes ab $5k/$10k besser als die still gebuchten darunter (walUnter)?",
     "arten": ["wal"], "ab": "2026-11-24T09:00", "ziel": 50, "vergleich": ["walUnter"]},
    {"id": "W8", "frage": "Wal mit Gegen-Wal (walStreit) wirklich ±0 — also zu Recht kein Push?",
     "arten": ["walStreit"], "ab": "2026-11-24T10:00", "ziel": 50, "vergleich": ["wal"]},
    {"id": "W9", "frage": "Profis unter der Top-Grenze (walProfiB) schlechter als die gepushten Wal-Einstiege?",
     "arten": ["walProfiB"], "ab": "2026-11-24T12:00", "ziel": 50, "vergleich": ["wal"]},
    {"id": "R41", "frage": "Dauerzufluss, dessen Quote seit Serienbeginn > 5 % stieg (über dem Uhr-Anteil): schlechter als normale Dauerzuflüsse? Dann bleibt die Public-Sperre; sonst Grenze lockern.",
     "arten": ["serieLay41"], "ab": "2026-11-26T14:20", "ziel": 60, "vergleich": ["serie"]},
    {"id": "R40", "frage": "Live-Dauerzufluss auf Tor-Linie, Quote stieg stärker als die Uhr (Lay-Verdacht): schlechter als normale Dauerzuflüsse? Dann bleibt die Public-Sperre.",
     "arten": ["serieLayUhr"], "ab": "2026-11-25T12:40", "ziel": 40, "vergleich": ["serie"]},
    {"id": "W12", "frage": "Profi-Einstiege (Top-Profi ≥ 3× Schnitt, unter $5k) so gut wie Wal-Einstiege? Dann in den Public; sonst Schwelle rauf.",
     "arten": ["profiEin"], "ab": "2026-11-24T17:30", "ziel": 40, "vergleich": ["wal", "profiWal"]},
    {"id": "R39", "frage": "Polymarket-Dauerzufluss mit bewährtem Geld dagegen im Minus? Dann wieder sperren.",
     "arten": ["pserieGegen"], "ab": "2026-11-24T10:00", "ziel": 30, "vergleich": ["pserie"]},
    {"id": "PK1", "frage": "Konsens bewährter Wallets: Ø-CLV > +1 % und ROI > 0?",
     "arten": ["pk1"], "ab": "2026-11-20T18:00", "ziel": 100, "vergleich": ["pk1Streit"]},
    {"id": "PK1-Profi", "frage": "Konsens, der erst mit Sport-Profis entsteht — besser als PK1?",
     "arten": ["pk1Profi"], "ab": "2026-11-24T09:00", "ziel": 100, "vergleich": ["pk1"]},
    {"id": "CM1", "frage": "Claude-Master: Ø-CLV > +2 % und ROI > 0?",
     "arten": ["cm1"], "ab": "2026-11-20T18:00", "ziel": 60, "vergleich": ["wal"]},
    {"id": "CM1-Profi", "frage": "Claude-Master-Lage nur durch Sport-Profis — besser als CM1?",
     "arten": ["cm1Profi"], "ab": "2026-11-24T09:00", "ziel": 60, "vergleich": ["cm1"]},
    {"id": "D8D9", "frage": "Druck-Radar seit D8 (hinten mit einem Tor: kein Abkühlen) und D9 (xG ohne Schuss halb): Rendite mindestens so gut wie davor (D6: +4,9 %)?",
     "arten": ["druck"], "ab": "2026-11-26T20:30", "ziel": 100},
    {"id": "EW-Tor", "frage": "Ecken-Welle (Team hinten/gleich): macht das Welle-Team öfter das nächste Tor als der Gegner? Dann Ecken im Druck-Index stärker gewichten.",
     "arten": [], "ab": "2026-11-26T20:30", "datum": "2026-12-14"},
    {"id": "T3-vorn", "frage": "Top 3 live auf das führende Team (Feld lage = vorn): bleibt die Rendite über 0, wenn die Untergrenze bei 200 Tipps feststeht? Sonst aus den Top 3 nehmen (mindestens Top-5-Ligen).",
     "arten": ["top3"], "ab": "2026-10-31T00:00", "datum": "2026-12-20"},
    {"id": "R43", "frage": "Polymarket-Dauerzufluss in den Top-5 (live, Team-Sieg): trägt er ab einer Betragsschwelle doch (Betrag seit 28.11. in der Statistik)? Wenn ja, ab dieser Schwelle wieder ins Public.",
     "arten": ["pserie"], "ab": "2026-11-28T19:00", "datum": "2026-12-28"},
    {"id": "ECHT1", "frage": "Polymarket-Test ($5 je Public-Tipp): echte Rendite vs. Papier (publicPoly) bei denselben Tipps — wie groß ist die Preis-Lücke, wie viele Käufe wurden ausgelassen? Danach: weiter, mehr Einsatz oder stoppen.",
     "arten": ["polyEcht"], "ab": "2026-11-30T23:00", "ziel": 100, "vergleich": ["publicPoly"]},
    {"id": "GD1", "frage": "Betfair-Live-Push auf Sieg, wenn die gespielte Seite gleichzeitig drückt (Druck-Index ≥ 70 im Moment des Pushes): schlechter als Sieg-Pushes ohne Druck? Rückblick 30.11. (grob, Buch): mit Druck 233 Tipps −11 %, ohne 1.272 +5,4 %. Ja → Hinweis bleibt, ggf. Punktabzug im Topf; nein → Hinweis weg.",
     "arten": ["serie", "live", "zufluss"], "filter": {"live": True, "druckMin": 70}, "ab": "2026-11-30T11:10", "ziel": 60, "vergleich": ["serie", "live", "zufluss"]},
    {"id": "LV1", "frage": "Live-Vorzug im Topf (Regel R4: ein Live-Kandidat zieht den nächsten Termin vor): schlechter als die zum Termin gesendeten Public-Tipps? Rückblick 30.11.: live vorgezogen 54 Tipps −6,7 % ±12,7, zum Termin 78 Tipps +11,8 % ±10,9. Wenn ja: Live-Vorzug abschaffen oder höhere Punkte-Schwelle.",
     "arten": ["public"], "filter": {"weg": ["live"]}, "ab": "2026-11-30T10:55", "ziel": 60, "vergleich": ["public"]},
    {"id": "SP1", "frage": "Verteilungs-Sperren R34/R35 (Seite braucht ≥ 70 % des Geldes im Markt): laufen die gesperrten Kandidaten schlechter als die gesendeten? Rückblick 30.11.: gesperrt R34 25 Tipps +7 %, R35 10 Tipps +28 % — kein erkennbarer Schutz. Wenn nicht schlechter: Sperren lockern oder zu Punktabzug machen.",
     "arten": ["publicNL"], "filter": {"weg": ["R34", "R35"]}, "ab": "2026-11-30T10:55", "ziel": 50, "vergleich": ["public"]},
    {"id": "T3P", "frage": "Top 3 · Polymarket live („Spielbar“): über 100 neue Tipps Rendite über null mit Untergrenze über null (Rückblick 30.11.: 157 Tipps, 70 % bei 63 % erwartet, +15 %, beide Hälften +15 %)? Dann Topf-Punkte oder eigener Public-Weg; sonst Markierung weg.",
     "arten": ["top3p"], "filter": {"live": True}, "ab": "2026-11-30T10:50", "ziel": 100, "vergleich": ["top3"]},
    {"id": "PS1", "frage": "Polymarket-Dauerzufluss live ohne Top-5 („Spielbar“): über 100 neue Tipps Rendite über null mit Untergrenze über null (Rückblick 30.11.: 381 Tipps, Fußball +29 %, E-Sport +13 %)? Dann eigener Public-Weg ohne die Verteilungs-Regeln R34/R35; sonst Markierung wieder weg. Seit 02.12. (R47) zählen E-Sport-Spiele mit Tier-1-Team als Top-5 und damit nicht mehr hier mit; frühere Tipps behalten ihre Einordnung.",
     "arten": ["pserie"], "filter": {"live": True, "top5": False}, "ab": "2026-11-30T10:00", "ziel": 100, "vergleich": ["pserie"]},
    {"id": "PG1", "frage": "Wal- und CM1-Pushes, bei denen Pinnacle gegen die Seite lief (Buch-Feld pinPp ≤ −2 pp): schlechter als die übrigen? Wenn klar ja: Warnung zur Sperre machen.",
     "arten": ["wal", "cm1"], "ab": "2026-11-30T09:00", "datum": "2027-01-04"},
    {"id": "TP1", "frage": "Torprofil „torreich – erst ≤ 1 Tor“: Treffer über Quote und Rendite über Druck-Radar allein?",
     "arten": ["torHinweis"], "ab": "2026-11-22T18:00", "ziel": 100, "vergleich": ["druck"]},
    {"id": "CPO1", "frage": "CPO (Cash · Pressure · Odds): Rendite über Druck-Radar allein?",
     "arten": ["cpo"], "ab": "2026-11-22T09:30", "ziel": 100, "vergleich": ["druck"]},
    {"id": "MM2", "frage": "Angriffs-Bild ≥ 3 Märkte besser als Frischer Zufluss/Live-Zufluss im selben Zeitraum?",
     "arten": ["mmA"], "ab": "2026-11-20T22:55", "ziel": 100, "vergleich": ["zufluss", "live"]},
    {"id": "MM3", "frage": "Angriffs-Bild, gebuchtes Über-Bein aufs ganze Spiel (Über 2,5, sonst 1,5): Rendite über null mit Untergrenze (− 1 Standardfehler) über null? Rückblick 05.12. (nachträglich gefunden): Über 2,5 98 Tipps +16 % ± 8, Über 1,5 73 Tipps +10 % ± 5. Ja → Tipp-Zeile bleibt, ggf. eigener Push; nein → wieder weg.",
     "arten": ["mmAU"], "ab": "2026-12-05T09:45", "ziel": 60, "vergleich": ["mmA"]},
    {"id": "PS2", "frage": "Polymarket-Dauerzufluss VOR Anpfiff auf den Außenseiter (Quote 2,20–2,99), still: über 60 neue Tipps Rendite über null mit Untergrenze (− 1 Standardfehler) über null? Montags-Check 07.12. (nachträglich gefunden): vor Anpfiff 74 Tipps +21 %, alle Lagen 121 Tipps 52 % bei 40 % erwartet, +29 % ± 11, 79 davon E-Sport. Ja → Money-Markierung; nein → nichts.",
     "arten": ["pserie"], "filter": {"live": False, "quote": [2.2, 3.0]}, "ab": "2026-12-07T10:35", "ziel": 60, "vergleich": ["pserie"]},
    {"id": "A5", "frage": "KI-Modell auf Über ohne Top-5 als Test-Push (kiUeber): über 100 Tipps Rendite über null mit Untergrenze (− 1 Standardfehler) über null, und zur 5-Min-Nachquote (kiModell, Feld nach) nicht schlechter? Rückblick 07.12. (nachträglich gefunden): zur Nachquote 112 Tipps +31 % ± 17. Ja → bleibt; nein → Push wieder aus.",
     "arten": ["kiUeber"], "ab": "2026-12-07T10:35", "ziel": 100, "vergleich": ["kiModell"]},
    {"id": "A6", "frage": "Zum A5-Push die Über-Linie darunter (Lucas 07.12.: „oft ne line darunter mit 2er Quote“), still gebucht zur selben Zeit (kiUeberU): über 60 Tipps besser oder schlechter als der A5-Tipp selbst (kiUeber, gleiche Spiele)? Rendite mit Untergrenze (− 1 Standardfehler). Besser und Untergrenze über null → Linie darunter als Tipp; sonst bleibt der A5-Tipp.",
     "arten": ["kiUeberU"], "ab": "2026-12-07T21:30", "ziel": 60, "vergleich": ["kiUeber"]},
    {"id": "ZQ1", "frage": "KI-Über ohne Top-5 zur Buchmacher-Quote (API-Football live) 5 Min nach dem Pick, still (kiUeberZ): über 100 Tipps Rendite über null mit Untergrenze (− 1 Standardfehler) über null? Rückblick 22.12. zur Betfair-Quote nach 5 Min: 239 Tipps +34,5 % ± 11, aber im Mittel nur ~€220 im Markt. Ja → der Vorteil ist spielbar; nein → er steckt nur in dünnen Betfair-Quoten, A5 fällt. Dazu getrennt: Wert beim Buchmacher schon beim Pick ≥ 8 % (kiModell.wertZ) gegen darunter.",
     "arten": ["kiUeberZ"], "ab": "2026-12-22T09:00", "ziel": 100, "vergleich": ["kiUeber"]},
    {"id": "T12", "frage": "Top 3 neu (Lucas 08.12.: nur KI-Über ohne Top-5 und Polymarket-Dauerzufluss live ohne Top-5, Druck-Radar als Zusatzpunkt): über 60 abgerechnete Einzüge (t12 + t12p) besser als das alte Top 3 (top3 + top3p, gleicher Zeitraum) und Untergrenze (− 1 Standardfehler) über null? Dann bleibt T12 auf der Startseite; sonst kommt der Kasten weg. Dazu: mit Druck-Zusatz gegen ohne.",
     "arten": ["t12", "t12p"], "ab": "2026-12-08T13:00", "ziel": 60, "vergleich": ["top3", "top3p"]},
    {"id": "LU1", "frage": "Quote steigt gegen die Uhr (Lucas 09.12., Garhwal – Hindustan): trifft die Auswahl über 60 Fälle SELTENER, als ihre Quote sagt (Treffer unter erwartet, Rendite der Auswahl mit Obergrenze + 1 Standardfehler unter null)? Dann taugt die Abweichung als Warnung gegen diese Seite. Märkte unter und über €10k getrennt; dazu nach Abstand zur Uhr (15–20 %, 20–30 %, 30–60 %).",
     "arten": ["bfUhrHoch"], "ab": "2026-12-09T09:00", "ziel": 60, "vergleich": ["bfUhr"]},
    {"id": "LM1", "frage": "Live-Zufluss in Minute 45–60 (Lucas 21.12. „hätte ich erwartet — live ist mehr zu lesen“; rückblickend 179 Tipps, 68 % bei 56 % erwartet, +19 % ± 6, beide Zeithälften im Plus, nachträglich gefunden; Dauerzufluss live in derselben Phase −5 %): trägt es über 80 neue Tipps (Rendite ± Standardfehler, Treffer vs. erwartet, getrennt Unter/Über/Sieg) besser als Live-Zufluss in den anderen Minuten? Ja → Topf-Bonus vorschlagen.",
     "arten": ["live"], "filter": {"live": True, "minVon": 45, "minBis": 60}, "ab": "2026-12-21T17:00", "ziel": 80, "vergleich": ["live"]},
    {"id": "FV1", "frage": "Favorit live (Lucas 13.12., Viking 1,17 vor Anpfiff, zur Pause 1,44): Live-Public-Tipps in Spielen mit klarem Favoriten (Siegquote vor Anpfiff ≤ 1,40), gesendet zu Quote ≥ 1,50 — über 40 Tipps besser als die übrigen Live-Public-Tipps (Rendite ± Standardfehler, Treffer vs. erwartet)? Getrennt: Auswahl = der Favorit (startB ≤ 1,40) vs. andere Märkte. Ja → Topf-Bonus vorschlagen; nein → bleibt Messung.",
     "arten": ["public"], "filter": {"live": True, "startFavMax": 1.40, "quoteMin": 1.50}, "ab": "2026-12-13T17:00", "ziel": 40, "vergleich": ["public"]},
    {"id": "UL1", "frage": "Live ≥ 80 % des neuen Geldes (≥ €3k, 15 Min) auf Unter X,5 (Lucas 10.12., Shashemene – NIB): Bringt Über (X−1),5 (Quote 1,40–5,00) über 100 Tipps Rendite über null mit Untergrenze (− 1 Standardfehler) über null? Vergleich: Über X,5 selbst (Lucas' These, das Unter-Geld sei Over-Lay). Ja → Push in Money; nein → bleibt still.",
     "arten": ["ulDarunter"], "ab": "2026-12-10T12:00", "ziel": 100, "vergleich": ["ulGleich"]},
    {"id": "KS2", "frage": "Große Stake-Einzelwette im kleinen Spiel (Lucas 09.12., Kuching – Borneo Samarinda; KS2: live höchstens 12 Min alt, kein Tor seit der Wette): ab $10.000, Quote ab 1,35, auf Betfair liegen auf dem Spiel unter €30k und der Einsatz ist mindestens halb so groß. Über 100 Tipps Rendite über null mit Untergrenze (− 1 Standardfehler) über null? Vergleich: dieselben Großwetten in größeren Spielen (stakeKSaus). Ja → bleibt, ggf. Public; nein → Push aus.",
     "arten": ["stakeKS"], "ab": "2026-12-09T13:00", "ziel": 100, "vergleich": ["stakeKSaus"]},
    {"id": "P25", "frage": "Gegenwind-Sperre: laufen die gesperrten schlechter als die gesendeten Public-Picks?",
     "arten": ["publicGegenwind"], "ab": "2026-11-14T00:00", "ziel": 30, "vergleich": ["public"]},
    {"id": "P28", "frage": "Quote läuft gegen das Geld: laufen die gesperrten schlechter als die gesendeten Public-Picks?",
     "arten": ["publicQuote"], "ab": "2026-11-15T00:00", "ziel": 30, "vergleich": ["public"]},
    {"id": "S8", "frage": "Live-Dauerzufluss ab 5× (serieWdh, live) weiter im Plus? Sonst Public zurück auf 3×.",
     "arten": ["serieWdh"], "ab": "2026-11-24T12:40", "ziel": 150, "vergleich": ["serie"]},
    {"id": "S8-lang", "frage": "Erster Live-Dauerzufluss schon ≥ 5× (serieLang): so gut wie spätere Stufen (serieWdh)? Sonst erst ab dem zweiten Push.",
     "arten": ["serieLang"], "ab": "2026-11-24T12:55", "ziel": 30, "vergleich": ["serieWdh"]},
    {"id": "LD7", "frage": "Nachhaltiger Quoten-Drop live: Rendite über null, und mit Druck (dropDruck) besser als ohne (dropNachh)?",
     "arten": ["dropNachh", "dropDruck"], "ab": "2026-11-24T13:30", "ziel": 100, "vergleich": ["dropDruck"]},
    {"id": "VK", "frage": "Public-Tipps nach Abstand zum Anpfiff (Feld vorKo): laufen frühe (> 4 h vorher) schlechter als knappe (< 1 h)? Dann frühe aufs nächste Zeitfenster schieben.",
     "arten": ["public"], "ab": "2026-11-26T14:20", "datum": "2026-12-14"},
    {"id": "UEB", "frage": "Top-5/CL/EL: treffen Signale mit großem Überschuss (Feld ueb: pp mehr Geld als die Quote erwarten lässt) besser als blinder Fluss (≈ 0 pp)? Nach Überschuss-Stufen und Favorit/Außenseiter aufschlüsseln.",
     "arten": ["serie", "zufluss", "live", "public", "top3"], "ab": "2026-11-26T10:00", "datum": "2026-12-14"},
    {"id": "S7", "frage": "Stake unter 5 % des Betfair-Volumens: ist 5 % die richtige Grenze?",
     "arten": ["stake", "stakeKlein"], "ab": "2026-11-22T17:00", "datum": "2026-11-29"},
    {"id": "D4", "frage": "Druck-Team in Überzahl: neu prüfen bei 40 Fällen (Seitendaten pushBilanz.druck.gruppen).",
     "arten": [], "ab": "2026-11-01T00:00", "datum": "2026-12-08"},
    {"id": "R55", "frage": "Abzug für Betfair-Zufluss vor Anpfiff ohne Bestätigung (Lucas 28.12.): laufen die gebremsten Kandidaten (public.json liste, Teil p.r55, nicht gesendet) schlechter als die gesendeten Public-Tipps im selben Zeitraum, und Public vor Anpfiff seit R55 nicht mehr klar im Minus? Rückblick 30 Tage: 33 Tipps ohne Pinnacle −42 %. Ja → bleibt; gebremste nicht schlechter → Abzug wieder weg.",
     "arten": [], "ab": "2026-12-28T12:00", "datum": "2027-01-25"},
    {"id": "LW3", "frage": "Liga-Stufen: „gut“ in ≥ 4 von 6 Wochen vor „schwach“ und zusammen besser? (Seite Ligen)",
     "arten": [], "ab": "2026-11-24T00:00", "datum": "2027-01-05"},
]


def _void(z):
    return z[2] == 0 and z[3] != 1


def stand(zeilen, jetzt=None):
    """→ [{id, frage, n, ziel|datum, reif, vergleichN}] aus Statistik-Zeilen. REIN."""
    jetzt = jetzt or datetime.now(timezone.utc)
    heute = jetzt.strftime("%Y-%m-%d")
    aus = []
    for p in REGISTER:
        f = p.get("filter") or {}            # 30.11. PS1: nur live / nur ohne Top-5 (Statistik-Felder live, top5) · 07.12. PS2: quote [von, bis)
        weg = f.get("weg")                  # 30.11. LV1/SP1: Feld „weg" (Index 20) beginnt mit einem dieser Texte
        ok = lambda z: (("live" not in f or bool(z[8]) == f["live"]) and ("top5" not in f or bool(z[7]) == f["top5"])  # noqa: E731
                        and (not weg or (len(z) > 20 and any(str(z[20] or "").startswith(w) for w in weg)))
                        and ("quote" not in f or (isinstance(z[4], (int, float)) and f["quote"][0] <= z[4] < f["quote"][1]))
                        and ("druckMin" not in f or (len(z) > 22 and z[22] is not None and (z[21] or 0) >= f["druckMin"]))
                        # 21.12. LM1: Spielminute beim Push (Index 25) von–bis
                        and ("minVon" not in f or (len(z) > 25 and isinstance(z[25], (int, float))
                                                   and f["minVon"] <= z[25] < f.get("minBis", 999)))
                        # 13.12. FV1: Favorit vor Anpfiff ≤ startFavMax (Index 24), Quote jetzt ≥ quoteMin
                        and ("startFavMax" not in f or (len(z) > 24 and isinstance(z[24], (int, float)) and z[24] <= f["startFavMax"]
                                                         and isinstance(z[4], (int, float)) and z[4] >= f.get("quoteMin", 1))))
        zahl = lambda arten, mit_f=False: sum(1 for z in zeilen if z[1] in arten and z[0] >= p["ab"] and z[2] is not None  # noqa: E731
                                              and not _void(z) and (not mit_f or ok(z)))
        n = zahl(p["arten"], True) if p["arten"] else None
        reif = (n is not None and "ziel" in p and n >= p["ziel"]) or ("datum" in p and heute >= p["datum"])
        aus.append({"id": p["id"], "frage": p["frage"], "n": n, "ziel": p.get("ziel"), "datum": p.get("datum"), "reif": bool(reif),
                    "vergleichN": zahl(p["vergleich"]) if p.get("vergleich") else None})
    return aus


if __name__ == "__main__":
    d = json.loads(open(sys.argv[1], encoding="utf-8").read())
    for x in stand(d["zeilen"]):
        print(("REIF  " if x["reif"] else "      ") + f"{x['id']:10} {x['n'] if x['n'] is not None else '–':>4} / "
              f"{x['ziel'] or x['datum']}  {x['frage']}")
