"""Top 3 jetzt — dieselbe Wertung wie auf der Startseite, für die Messung (Lucas 23.10.: „ja bitte").

Vorab festgelegt (23.10., 19:45 Wien):
  • Über ALLE Ligen gewertet (der Liga-Schalter ist nur Anzeige).
  • Ins Buch kommt jedes Spiel + Markt + Auswahl beim ERSTEN Einzug in die Top 3, zur Quote in diesem Moment,
    mit Platz und Punkten. Später erneut oben = kein zweiter Eintrag (nur „bestRang" wird nachgezogen).
  • Betfair-Spiele art „top3" (abgerechnet wie die Betfair-Pushes, 2 % Kommission, Schlussquote vor Anpfiff),
    Polymarket-Märkte ohne Betfair art „top3p" (abgerechnet wie der Polymarket-Dauerzufluss).
  • Ziel 60 abgerechnete. Bestanden = Rendite auch abzüglich Fehler über null UND Schlussquote/Kurs danach geschlagen.

Die Regeln müssen zu topDreiDaten() in site/index.html passen — ändert sich das eine, das andere mitziehen.
"""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone

STOP = {"al", "el", "fc", "sc", "cf", "ac", "as", "ud", "cd", "sk", "fk", "club", "de", "la", "le", "the", "real", "ca", "ss",
        "us", "sv", "vfb", "vfl", "tsg", "u19", "u21", "u23", "team", "esports", "gaming", "academy"}


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def team(n):
    t = unicodedata.normalize("NFD", str(n or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\(.*?\)", " ", t)
    w = [x for x in re.split(r"[^a-z0-9]+", t) if len(x) >= 3 and x not in STOP]
    return w[0] if w else str(n or "").lower().strip()


def schluessel(h, g):
    return "|".join(sorted([team(h), team(g)])) if h and g else None


def seite_von(heim, gast, name):
    n = str(name or "")
    if re.match(r"^(the )?draw$", n, re.I):
        return "remis"
    if n == heim:
        return "heim"
    if n == gast:
        return "gast"
    t, th, tg, nn = team(n), team(heim), team(gast), n.lower()
    if t and t == th:
        return "heim"
    if t and t == tg:
        return "gast"
    if th and th in nn:
        return "heim"
    if tg and tg in nn:
        return "gast"
    return None


def _ou(n):
    m = re.match(r"^(over|under)", str(n or ""), re.I)
    return m.group(1).lower() if m else None


def _burst(g, jetzt):
    arten = " ".join(g.get("arten") or [g.get("art") or ""])
    t = _ts(g.get("zeit"))
    return bool(re.search("burst", arten, re.I) and t and jetzt - t < timedelta(hours=3))


def _teams_aus_titel(titel):
    t = re.sub(r"^[A-Za-z0-9 .-]{2,24}: ", "", str(titel or ""))
    t = re.sub(r" - More Markets$| - Halftime Result$", "", t)
    t = re.sub(r" \(BO\d\).*$", "", t)
    teile = [x.strip() for x in re.split(r"\s+vs\.?\s+|\s+-\s+|\s+–\s+", t, flags=re.I) if x.strip()]
    return teile[:2] if len(teile) >= 2 else (None, None)


# Lucas 25.10.: „wenn parallel mehrere Märkte eines Spiels bespielt werden — Heimsieg, aber auch Über, HZ-Sieg, HZ-Über —
# ist das ein gutes Zeichen. Natürlich keine Kontramärkte." Gezählt werden FAMILIEN, nicht Linien: Über 2,5 + Über 3,5 ist
# eine Idee, nicht zwei. Ein Markt zählt, wenn sein neues Geld klar auf eine Seite geht (≥ 60 % des neuen Geldes dort,
# ≥ €2k in Top-5-Ligen, sonst ≥ €500). Geht Geld irgendwo GEGEN die Richtung (Heim + Auswärts, Über + Unter) → kein Signal.
FAMILIE = {"Match Odds": "sieg", "Draw no Bet": "sieg", "Half Time": "hz", "Both teams to Score?": "btts"}


def _richtung(heim, gast, markt, name):
    m = str(markt or "")
    fam = FAMILIE.get(m) or ("hzt" if m.startswith("First Half Goals") else "tore" if re.search(r"Over/Under .* Goals", m) else None)
    if fam in ("sieg", "hz"):
        k = seite_von(heim, gast, name)
        return (fam, "seite", k) if k else None
    if fam == "btts":
        return (fam, "tore", "over" if str(name) == "Yes" else "under")
    if fam:
        o = _ou(name)
        return (fam, "tore", o) if o else None
    return None


def mehrere_maerkte(s, fA, fM):
    """Familien mit gleichgerichtetem neuem Geld — [] wenn weniger als zwei oder etwas dagegen läuft."""
    schwelle = 2000 if s.get("top5") else 500
    fam, richt = {}, set()
    for m in s.get("maerkteDetail") or []:
        aa = [a for a in m.get("auswahl") or [] if a.get("name") != "Rest" and (a.get("neu") or 0) > 0]
        if not aa:
            continue
        a = max(aa, key=lambda x: x["neu"])
        r = _richtung(s.get("heim"), s.get("gast"), m.get("name"), a.get("name"))
        if not r or a["neu"] < schwelle or a["neu"] < 0.6 * sum(x["neu"] for x in aa) or (a.get("quote") and a["quote"] < 1.20):
            continue
        fam.setdefault(r[0], a.get("name"))
        richt.add(r[1:])
    f = _richtung(s.get("heim"), s.get("gast"), (fM or {}).get("name"), (fA or {}).get("name"))
    if f:
        richt.add(f[1:])
    gegen = any(len({w for t, w in richt if t == typ}) > 1 for typ in ("seite", "tore"))
    return [] if gegen or len(fam) < 2 else sorted(fam)


T10_BESTAETIGUNG = ("serie", "druck", "stake", "poly")


def t10_gruende(p, live, ko, jetzt, markt=None, lage=None):
    """Top-3-Regel 10 → Liste der Gründe, warum ein Kandidat NICHT in die Top 3 darf ([] = darf). REIN."""
    g = []
    if not any(k in p for k in T10_BESTAETIGUNG):
        g.append("nur Geld, keine Bestätigung")
    if not live and ko and timedelta(0) <= ko - jetzt < timedelta(hours=1):
        g.append("letzte Stunde vor Anpfiff")
    # Regel 11 (02.12., Lucas „bei Top 3 auf jeden Fall ausblenden"): auch bei Führung nicht — Geld auf den Führenden folgt
    # nur dem Spielstand (214 Tipps live Sieg vorn: ohne einen Quote-34-Ausreißer −0,9 %, Treffer 61 % bei 60,5 % laut Quote).
    # Die herausgefilterten laufen weiter als top3Aus mit.
    if live and markt in ("Match Odds", "Half Time") and lage in ("gleich", "hinten", "vorn"):
        g.append("live Sieg bei " + {"gleich": "Gleichstand", "vorn": "Führung (folgt dem Spielstand)"}.get(lage, "Rückstand"))
    return g


def faktoren():
    """Top-3-Regel 7 (17.11.): Gewichte je Signal aus t3_dynamik — nur wenn dort „aktiv" (Walk-Forward bestanden),
    sonst alle 1,0. Die Seite liest dieselbe Datei (D.t3Dyn)."""
    try:
        import t3_dynamik
        return t3_dynamik.aktive_faktoren()
    except Exception:  # noqa: BLE001
        return {}


def _summe(p, f):
    return sum(v * float(f.get(k, 1.0)) for k, v in p.items())


def rangliste(d, jetzt):
    F = faktoren()
    LB = (d.get("ligaBilanz") or {}).get("ligen") or {}
    serien = d.get("serien") or []
    pushes = (d.get("bfPushes") or {}).get("liste") or []
    toepfe = {str(t.get("id")): t for t in d.get("toepfe") or []}
    auch = d.get("auchWoanders") or {}
    gruppen = (d.get("stake") or {}).get("gruppen") or []
    druck = {str(x.get("id")): x for x in (d.get("druck") or {}).get("spiele") or []}
    # Lucas 05.11. 08:20 („wenn sich die Quote bei Pinnacle bewegt hat, war da Info — ich finde das als Signal gut, man sieht,
    # dass Pinnacle es so sieht wie dort, wo das Geld hinfließt"): still mitschreiben, ob Pinnacle sich in dieselbe Richtung
    # bewegt hat (vor Anpfiff seit dem ersten Abruf, live in den letzten 10–20 Min). Keine Punkte — erst messen (Regel 4).
    pd_ = d.get("pinnDrops") or {}
    pinn_mit = {(str(x.get("bfId")), x.get("ausgang")) for x in (pd_.get("vor") or []) + (pd_.get("live") or []) if x.get("bfId")}
    aus = []
    for s in (d.get("radar") or {}).get("spiele") or []:
        lv = s.get("live") or None
        if s.get("entschieden") or s.get("klarVorn") or (lv and isinstance(lv.get("min"), (int, float)) and lv["min"] >= 85):
            continue
        md, p = s.get("maerkteDetail") or [], {}
        se = next((x for x in serien if x.get("id") == s.get("id")), None)
        top = mk = None
        neu = 0
        for m in md:
            for a in m.get("auswahl") or []:
                q = a.get("quote")
                if a.get("name") == "Rest" or (q and q < 1.20) or not (a.get("neu") or 0) > 0:
                    continue
                neu += a["neu"]
                if not top or a["neu"] > top["neu"]:
                    top, mk = a, m
        if se and (se.get("quote") or 0) >= 1.20:
            p["serie"] = min(4, 2.5 + (se["n"] - 3) * 0.5)
        pz = [x for x in pushes if x.get("heim") == s.get("heim") and x.get("gast") == s.get("gast") and _ts(x.get("zeit"))
              and jetzt - _ts(x["zeit"]) < timedelta(hours=6) and re.search("Halbzeit|Fix", str(x.get("art") or ""), re.I)]
        if pz:
            p["push"] = min(2, 1 + 0.5 * (len(pz) - 1))
        if neu >= max(1000, 0.03 * (s.get("eur") or 0)):
            p["neu"] = min(3, math.log2(neu / 1000) + 1)
        # Top-3-Regel 6 (17.11., Lucas „wichtiges Element, muss man anpassen"): „über der Liga-Norm" gibt keine Punkte mehr.
        # Gemessen 05.–17.11., je erster Einzug: mit Norm-Punkt −11,9 % ±10,7 (253), ohne +7,0 % ±8,3 (597), in beiden
        # Hälften gleich (−11,6 / −12,1). Still mitgeschrieben bleibt es als „normStill".
        norm_still = (s.get("xnorm") or 0) >= 1.5
        fA, fM = top, mk
        if se:
            m = next((x for x in md if x.get("name") == se.get("markt")), None)
            a = m and next((x for x in m.get("auswahl") or [] if x.get("name") == se.get("auswahl")), None)
            if a:
                fA, fM = a, m
        if not fA:
            continue
        mm = mehrere_maerkte(s, fA, fM)
        # Top-3-Regel 9 (24.11., Lucas „T9 kannst"): „mehrere Märkte gleichgerichtet" und „Liga gut" bringen keine Punkte
        # mehr — beide zogen in beiden Hälften seit 17.11. nach unten (mit Märkten −10,1 % (411) / ohne +0,5 % (500);
        # Liga gut −13,3 % (190) / sonst −1,9 % (721)). Still mitgeschrieben in „still".
        still = {}
        if mm:
            still["maerkte"] = min(2, 1 + 0.5 * (len(mm) - 2))
        stand = (lv or {}).get("stand") or [0, 0]
        tore = (stand[0] or 0) + (stand[1] or 0) if lv else 0
        fk = seite_von(s.get("heim"), s.get("gast"), fA.get("name"))
        zeit_drop = fk == "remis" or str(fA.get("name") or "").lower().startswith("under")
        q, q60 = fA.get("quote"), fA.get("q60")
        if q60 and q and q < q60 * 0.97 and not (lv and (tore > 0 or zeit_drop)):
            p["quote"] = min(2, (q60 / q - 1) * 100 / 5)
        aw = auch.get(str(s.get("id"))) or {}
        wale = [w for w in (toepfe.get(str(s.get("id"))) or {}).get("wale") or [] if fk and w.get("bewiesen") and w.get("k") == fk]
        if wale:
            p["poly"] = 2
        elif ((aw.get("poly") or {}).get("usd") or 0) >= 1000 and fk and (aw.get("poly") or {}).get("k") == fk:
            p["poly"] = 1          # Regel 5 (10.11.): nur Geld auf DIESELBE Seite — vorher zählte jede Seite
        sk = schluessel(s.get("heim"), s.get("gast"))

        def gleich(g):
            if fk:
                return seite_von(s.get("heim"), s.get("gast"), g.get("auswahl")) == fk
            return bool(_ou(fA.get("name")) and _ou(fA.get("name")) == _ou(g.get("auswahl")))
        burst = next((g for g in gruppen if _burst(g, jetzt) and schluessel(*(str(g.get("spiel") or "").split(" - ", 1) + [""])[:2]) == sk
                      and gleich(g)), None)
        # Top-3-Regel 6 (17.11.): Stake zählt mehr — mit Stake-Punkt +18,8 % ±15,1 (142), ohne −2,1 % (708), beide Hälften +.
        if burst:
            p["stake"] = 3
        elif ((aw.get("stake") or {}).get("usd") or 0) >= 1000 and fk and (aw.get("stake") or {}).get("k") == fk:
            p["stake"] = 2         # Regel 5 (10.11.): nur Geld auf dieselbe Seite
        # Lucas 25.10. (Sturm – Ried, 23': xG 0,77 : 0, Schüsse 9 : 0, Geld auf Sturm): das Druck-Radar stützt die
        # Richtung des Geldes → Punkte. Druck-Team = Seite der Auswahl, oder Auswahl ist ein Über. Ab Index 40: 1, ab 70: 2.
        dr = druck.get(str(s.get("id")))
        # Druck-Regel 7 (16.11.): führt das Druck-Team, gibt der Druck keine Punkte mehr
        _st, _se = dr.get("stand") or [0, 0] if dr else [0, 0], (dr or {}).get("seite")
        _vorn = bool(dr) and None not in (_st[0], _st[1]) and ((_st[0] > _st[1]) if _se == "heim" else (_st[1] > _st[0]))
        if dr and not _vorn and (dr.get("index") or 0) >= 40 and (fk == dr.get("seite") or _ou(fA.get("name")) == "over"):
            p["druck"] = 2 if dr["index"] >= 70 else 1
        lb = LB.get(s.get("liga")) or {}
        # Liga-Regel LW2 (18.11.): Stufe aus dem geschrumpften Liga-Gewicht statt nur dem 99 %-Urteil
        _st = lb.get("stufe", 1 if lb.get("urteil") == "trägt" else -1 if lb.get("urteil") == "trägt nicht" else 0)
        if _st == 1:
            still["liga"] = 1
        summe = _summe(p, F) - (1 if _st == -1 else 0)
        # Top-3-Regel 10 (24.11., Lucas „ja"): drei Filter, nachgerechnet auf 908 Einträgen seit Regel 6 (beide Hälften +):
        # (1) neben dem Geld eine Bestätigung — Dauerzufluss, Druck, Stake oder belegter Wal (ohne −7,7 % (572), mit +2,1 % (336));
        # (2) nicht in der letzten Stunde vor Anpfiff (−13,5 %, 149); (3) live keine Sieg-Wette bei Gleichstand/Rückstand
        # (−7,0 % (182) / −35 % (17)). Zusammen 261 Fälle +6,7 % ±5,4, was rausfiel 647 −8,5 %. Rausgefiltert → still „top3Aus".
        _lage = (None if not lv or fk not in ("heim", "gast") else
                 "vorn" if (stand[0 if fk == "heim" else 1] or 0) > (stand[1 if fk == "heim" else 0] or 0) else
                 "hinten" if (stand[0 if fk == "heim" else 1] or 0) < (stand[1 if fk == "heim" else 0] or 0) else "gleich")
        _ko = _ts(s.get("anpfiff"))
        t10 = t10_gruende(p, live=bool(lv), ko=_ko, jetzt=jetzt, markt=(fM or {}).get("name"), lage=_lage)
        aus.append({"art": "top3", "t10": t10, "id": str(s.get("id")), "heim": s.get("heim"), "gast": s.get("gast"), "liga": s.get("liga"),
                    "anpfiff": s.get("anpfiff"), "live": bool(lv), "top5": bool(s.get("top5")), "normEur": s.get("normEur"), "ligaEur": s.get("ligaEur"), "markt": (fM or {}).get("name"),
                    "auswahl": fA.get("name"), "quote": q, "eur": s.get("eur"), "punkte": round(summe, 2),
                    "signale": sorted(p), "n": len(p), "familien": mm, "normStill": norm_still,
                    "p": {k: round(v, 2) for k, v in p.items()}, "still": still,
                    "pinnMit": (str(s.get("id")), fk) in pinn_mit if fk in ("heim", "remis", "gast") and (fM or {}).get("name") == "Match Odds" else None,
                    # 30.10. (Volendam 37' 1:0, Geld auf den Führenden): Stand beim Einzug + Lage der Auswahl-Seite mitschreiben
                    "stand": stand if lv else None,
                    "lage": (None if not lv or fk not in ("heim", "gast") else
                             "vorn" if (stand[0 if fk == "heim" else 1] or 0) > (stand[1 if fk == "heim" else 0] or 0) else
                             "hinten" if (stand[0 if fk == "heim" else 1] or 0) < (stand[1 if fk == "heim" else 0] or 0) else "gleich")})

    # Polymarket-Märkte ohne Betfair-Spiel (E-Sport, Tennis, Fußball, den Betfair nicht führt)
    bf_teams = [((team(s.get("heim")), team(s.get("gast"))), _ts(s.get("anpfiff"))) for s in (d.get("radar") or {}).get("spiele") or []]
    pm_maerkte = {m.get("key"): m for m in (d.get("poly") or {}).get("maerkte") or []}
    for m in (d.get("polyFluss") or {}).get("maerkte") or []:
        if re.search(r"\d{4}-\d{2}-\d{2}-.+$", str(m.get("key") or "")):   # jeder Nebenmarkt (29.10.: auch -total-corners)
            continue
        if m.get("entschieden"):            # 10.11. (Butterfly – Honvéd): eine Seite schon ≥ 92 ¢ → kein Kandidat
            continue
        heim, gast = _teams_aus_titel(m.get("titel"))
        if not heim:
            continue
        ko = _ts(m.get("anpfiff"))
        a_, b_ = team(heim), team(gast)
        if any((a_ in t or b_ in t) and (not ko or not k or abs((k - ko).total_seconds()) < 3 * 3600) for t, k in bf_teams):
            continue
        se = next((x for x in d.get("polySerien") or [] if x.get("id") == m.get("key")), None)
        w = (m.get("fenster") or {}).get("30") or {}
        fokus = se.get("auswahl") if se else (w.get("auf") if (w.get("anteil") or 0) >= 60 else None)
        if not fokus:
            continue
        zl = (m.get("zuletzt") or {}).get(fokus)                 # 11.11.: jüngster Kauf der letzten 10 Min zuerst
        preis = (zl[0] if zl and zl[1] <= 10 else None) or (m.get("jetzt") or {}).get(fokus) or (m.get("preise") or {}).get(fokus) or (se or {}).get("preis")
        sch = (m.get("preise") or {}).get(fokus)
        if preis and sch and abs(preis - sch) > 0.08:
            continue                                               # Markt hat seit dem Geld neu bewertet (GZG – Frank)
        quote = 1 / preis if preis else (se or {}).get("quote")
        if not quote or quote < 1.20:
            continue
        p = {}
        if se and (se.get("quote") or 0) >= 1.20:
            p["serie"] = min(4, 2.5 + (se["n"] - 3) * 0.5)
        sei = w.get("seiten") or {}
        neu = (sei.get(fokus) or 0) - (sei.get("gegen " + fokus) or 0)
        if neu >= max(2000, 0.03 * (m.get("usd") or 0)):
            p["neu"] = min(3, math.log2(neu / 1000) + 1)
        if [x for x in (pm_maerkte.get(m.get("key")) or {}).get("wale") or [] if x.get("bewiesen") and x.get("seite") == fokus]:
            p["poly"] = 2
        sk = schluessel(heim, gast)
        if any(_burst(g, jetzt) and schluessel(*(str(g.get("spiel") or "").split(" - ", 1) + [""])[:2]) == sk
               and team(g.get("auswahl")) == team(fokus) for g in gruppen):
            p["stake"] = 3   # Regel 6
        aus.append({"art": "top3p", "t10": t10_gruende(p, live=bool(m.get("live")), ko=ko, jetzt=jetzt), "id": m.get("key"), "heim": heim, "gast": gast, "titel": m.get("titel"), "liga": m.get("liga"),
                    "sport": m.get("sport") or "Fußball", "anpfiff": m.get("anpfiff"), "live": bool(m.get("live")),
                    "top5": bool(m.get("top5")), "markt": "Sieger", "auswahl": fokus, "quote": round(quote, 4),
                    "preis": round(1 / quote, 4), "usd": m.get("usd"), "punkte": round(_summe(p, F), 2), "signale": sorted(p), "n": len(p),
                    "p": {k: round(v, 2) for k, v in p.items()}})
    aus = [x for x in aus if x["n"] >= 2 and x["punkte"] >= 3]
    aus.sort(key=lambda x: -x["punkte"])
    return aus


def rangliste_t10(d, jetzt):
    """→ (Top-3-fähige Kandidaten, herausgefilterte) nach Regel 10."""
    alle = rangliste(d, jetzt)
    return [x for x in alle if not x.get("t10")], [x for x in alle if x.get("t10")]


def eintragen(d, buch, jetzt):
    """Neue Einzüge in die Top 3 ins Buch; bestehende bekommen nur ihren besten Platz nachgezogen."""
    neu = 0
    offen = {(b.get("id"), b.get("markt"), b.get("auswahl")): b for b in buch if b.get("art") in ("top3", "top3p")}
    gut, raus = rangliste_t10(d, jetzt)
    # T10: die drei besten Herausgefilterten still als „top3Aus" — derselbe erste Einzug je Spiel + Markt + Auswahl
    schon_aus = {(b.get("id"), b.get("markt"), b.get("auswahl")) for b in buch if b.get("art") in ("top3Aus", "top3pAus")}
    for x in raus[:3]:
        k = (x["id"], x["markt"], x["auswahl"])
        if k in schon_aus or k in offen:
            continue
        buch.append({**x, "art": "top3Aus" if x["art"] == "top3" else "top3pAus", "artT3": x["art"], "ts": jetzt.isoformat(), "status": "offen", "regel": 11})
        schon_aus.add(k)
    for rang, x in enumerate(gut[:3], 1):
        k = (x["id"], x["markt"], x["auswahl"])
        if k in offen:
            b = offen[k]
            b["bestRang"] = min(b.get("bestRang") or rang, rang)
            b["bestPunkte"] = max(b.get("bestPunkte") or 0, x["punkte"])
            continue
        b = {**x, "rang": rang, "bestRang": rang, "bestPunkte": x["punkte"], "ts": jetzt.isoformat(), "status": "offen",
             "regel": 11}   # Regel 11 ab 02.12. ~22 Uhr: live auch kein Sieg bei Führung · Regel 10 ab 24.11. ~13:20: nur mit Bestätigung, nicht in der letzten Stunde vor Anpfiff, live kein Sieg bei Gleichstand/Rückstand · Regel 9 ab 24.11. ~13 Uhr: Mehrere Märkte und Liga gut ohne Punkte (still) · Regel 6 ab 17.11. ~14 Uhr: Liga-Norm keine Punkte, Stake 3/2 statt 2/1; Regel 5 ab 10.11. ~9:30: Polymarket-/Stake-Punkt (1) nur bei Geld auf dieselbe Seite; Regel 4 ab 05.11.: + „pinnMit" (still); Regel 2 ab 25.10.: + „mehrere Märkte gleichgerichtet"; Regel 3 ab 25.10. 15 Uhr: + „Druck stützt"
        buch.append(b)
        offen[k] = b
        neu += 1
    return neu
