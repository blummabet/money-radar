"""Top 3 neu (Regel T12) — nur aus Quellen mit Beleg, Druck-Radar als Zusatz.

Lucas 08.12.2026 12:47 Wien („Ja, probier's mal so … Druckradar ist mir am wichtigsten"). Vorab festgelegt:
  • Kandidaten NUR aus zwei Quellen, die vorwärts bzw. im Rückblick getragen haben:
      KI   – offener KI-Modell-Pick auf Über ohne Top-5 (Regel A5), höchstens 20 Min alt, seitdem kein Tor, vor der 85.
      POLY – Polymarket-Dauerzufluss live ohne Top-5 (Regel PS1: Quote ≥ 1,40, Preis < 0,90).
    Betfair-Geld allein bringt kein Spiel mehr nach oben (altes Top 3: −2,4 % bei 1.658 Einträgen).
  • Punkte: KI 2 + Modell-Wert × 10 (höchstens +2) · POLY 2 + 0,25 je Serien-Stufe über 3 + 0,5 je Verdopplung über
    $5k (zusammen höchstens +2).
  • Druck-Radar nur als Zusatz, nie allein: Index ≥ 40 → +1, ≥ 70 → +2. Bei Über zählt jeder Druck im Spiel, bei
    Team-Sieg nur Druck DIESES Teams, und nur wenn es nicht führt. So wird mitgemessen, ob Druck dort etwas dazugibt.
  • Gezeigt die drei mit den meisten Punkten. Ins Buch kommt jedes Spiel + Auswahl beim ERSTEN Einzug in die Top 3, zur
    Quote in diesem Moment: Betfair-Abrechnung „t12", Polymarket-Abrechnung „t12p".
  • Das alte Top 3 (top3.py) läuft still weiter. Prüfung T12 nach 60 abgerechneten: besser als das alte Top 3 und
    Untergrenze (− 1 Standardfehler) über null → bleibt. Sonst kommt der Kasten von der Startseite.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASIS = Path(__file__).resolve().parent
DATEN = BASIS / "site" / "data.json"
REGEL = "T12"
KI_MAX_MIN = 20


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _tore(st):
    return sum(x or 0 for x in st) if isinstance(st, (list, tuple)) and len(st) == 2 else None


def druck_punkte(dr, seite=None, stand=None) -> int:
    """dr = Eintrag aus d["druck"]["spiele"]. seite None = Über (jeder Druck zählt), sonst "heim"/"gast". REIN."""
    if not dr or not isinstance(dr.get("index"), (int, float)) or dr["index"] < 40:
        return 0
    if seite is not None:
        if dr.get("seite") != seite:
            return 0
        st = stand or dr.get("stand")
        if isinstance(st, (list, tuple)) and len(st) == 2 and st[0] is not None and st[1] is not None:
            i = 0 if seite == "heim" else 1
            if st[i] > st[1 - i]:
                return 0
    return 2 if dr["index"] >= 70 else 1


def kandidaten(d, buch, jetzt):
    """Alle T12-Kandidaten mit Punkten, beste zuerst. REIN (liest d und buch, ändert nichts)."""
    import ki_picks
    import top3
    radar = {str(s.get("id")): s for s in (d.get("radar") or {}).get("spiele") or []}
    druck = {str(x.get("id")): x for x in (d.get("druck") or {}).get("spiele") or []}
    druck_k = {top3.schluessel(x.get("heim"), x.get("gast")): x for x in druck.values() if x.get("heim") and x.get("gast")}
    aus = []
    for b in buch:
        if not ki_picks.ueber_a5(b) or b.get("status") != "offen":
            continue
        t = _ts(b.get("ts"))
        if not t or jetzt - t > timedelta(minutes=KI_MAX_MIN):
            continue
        sp = radar.get(str(b.get("id"))) or {}
        lv = sp.get("live") or {}
        if sp.get("entschieden") or (isinstance(lv.get("min"), (int, float)) and lv["min"] >= 85):
            continue
        if _tore(lv.get("stand")) is not None and _tore(b.get("stand")) is not None and _tore(lv["stand"]) != _tore(b["stand"]):
            continue                                   # seit dem Pick ein Tor → Quote überholt
        p = {"ki": round(2 + min(2.0, max(0.0, (b.get("wert") or 0) * 10)), 2)}
        dp = druck_punkte(druck.get(str(b.get("id"))))
        if dp:
            p["druck"] = dp
        aus.append({"quelle": "ki", "art": "t12", "key": f"bf|{b.get('id')}|{b.get('auswahl')}", "id": b.get("id"),
                    "heim": b.get("heim"), "gast": b.get("gast"), "liga": b.get("liga"), "land": b.get("land"),
                    "markt": b.get("markt"), "auswahl": b.get("auswahl"), "tipp": b.get("tipp") or b.get("auswahl"),
                    "quote": b.get("quote"), "fair": b.get("fair"), "wert": b.get("wert"), "anpfiff": b.get("anpfiff"),
                    "minute": lv.get("min") if isinstance(lv.get("min"), (int, float)) else b.get("minute"),
                    "stand": lv.get("stand") or b.get("stand"), "live": True, "top5": False, "p": p,
                    "punkte": round(sum(p.values()), 2)})
    for x in d.get("polySerien") or []:
        if not (x.get("live") and not x.get("top5") and (x.get("quote") or 0) >= 1.40 and (x.get("preis") or 1) < 0.90):
            continue
        heim, gast = top3._teams_aus_titel(x.get("titel"))
        st = min(1.0, max(0.0, ((x.get("n") or 3) - 3) * 0.25))
        gr = min(1.0, max(0.0, math.log2(max(x.get("usd") or 1, 1) / 5000) * 0.5))
        p = {"poly": round(2 + min(2.0, st + gr), 2)}
        auswahl = str(x.get("auswahl") or "")
        if not auswahl.lower().startswith("gegen ") and heim and gast:
            dr = druck_k.get(top3.schluessel(heim, gast))
            seite = top3.seite_von(dr.get("heim"), dr.get("gast"), auswahl) if dr else None
            dp = druck_punkte(dr, seite) if seite in ("heim", "gast") else 0
            if dp:
                p["druck"] = dp
        aus.append({"quelle": "poly", "art": "t12p", "key": f"pm|{x.get('id')}|{auswahl}", "id": x.get("id"),
                    "heim": heim, "gast": gast, "titel": x.get("titel"), "liga": x.get("liga"), "sport": x.get("sport"),
                    "markt": "Sieger", "auswahl": auswahl, "tipp": auswahl, "quote": x.get("quote"), "preis": x.get("preis"),
                    "usd": x.get("usd"), "n": x.get("n"), "dauerMin": x.get("dauerMin"), "anpfiff": x.get("anpfiff"),
                    "live": True, "top5": False, "p": p, "punkte": round(sum(p.values()), 2)})
    aus.sort(key=lambda x: -x["punkte"])
    return aus


def eintragen(buch, top, jetzt) -> int:
    """Erster Einzug je Spiel + Auswahl ins Buch (t12 / t12p). Gibt die Zahl neuer Einträge zurück."""
    da = {(b.get("art"), str(b.get("id")), b.get("auswahl")) for b in buch if b.get("art") in ("t12", "t12p")}
    neu = 0
    for rang, x in enumerate(top, 1):
        k = (x["art"], str(x["id"]), x["auswahl"])
        if k in da:
            continue
        felder = {f: x.get(f) for f in ("id", "heim", "gast", "titel", "liga", "land", "sport", "markt", "auswahl", "tipp",
                                         "quote", "preis", "usd", "anpfiff", "minute", "stand", "live", "top5") if x.get(f) is not None}
        buch.append({**felder, "art": x["art"], "quelle": x["quelle"], "rang": rang, "punkte": x["punkte"], "p": x["p"],
                     "druck": bool(x["p"].get("druck")), "ts": jetzt.isoformat(), "status": "offen", "regel": REGEL})
        da.add(k)
        neu += 1
    return neu


def lauf(jetzt=None):
    import bilanz
    jetzt = jetzt or datetime.now(timezone.utc)
    try:
        d = json.loads(DATEN.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        print("t12: keine data.json")
        return
    buch = bilanz.laden()
    alle = kandidaten(d, buch, jetzt)
    top = alle[:3]
    neu = eintragen(buch, top, jetzt)
    if neu:
        bilanz.schreiben(buch, jetzt)
    d["top3neu"] = {"stand": jetzt.isoformat(), "regel": REGEL, "liste": top, "kandidaten": len(alle)}
    DATEN.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"t12: {len(alle)} Kandidaten, {len(top)} gezeigt, {neu} neu im Buch")


if __name__ == "__main__":
    lauf()
