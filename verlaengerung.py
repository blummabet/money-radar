#!/usr/bin/env python3
"""
verlaengerung.py — Endstand nach 90 Minuten, wenn ein Spiel in die Verlängerung ging. 30.11.2026.

Lucas 30.11.: „aufpassen, du hast da Fehler in Stats — Boca Juniors war meiner Meinung nach falsch, die dürften in der
Verlängerung gewonnen haben und nicht nach 90 Min." Befund: Boca – Gimnasia (Play-off) stand nach 90 Min 0:0 (live
gesehen), der Ergebnisdienst lieferte 1:0 — mit Verlängerung. Betfair rechnet Sieg-, Tor- und die meisten anderen
Märkte nach 90 Minuten ab; der Public-Tipp Boca @ 1,51 war also verloren, nicht gewonnen.

API-Football kennzeichnet solche Spiele (Status AET / PEN) und liefert score.fulltime = Stand nach 90 Minuten.
Höchstens alle 30 Min: /fixtures?date=<heute/gestern>&status=AET-PEN (2 Abrufe). Gefundene Spiele werden im
Ergebnisbuch (.bf/ergebnisse.json) auf den 90-Minuten-Stand gesetzt (q = „apif90"); bilanz.aktualisieren korrigiert
damit abgerechnete Tipps der letzten 2 Tage (wie bei späten Toren). REIN bis auf lauf().
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASIS = Path(__file__).resolve().parent / ".bf"
ERG = BASIS / "ergebnisse.json"
STAND = BASIS / "verlaengerung.json"
TAKT = timedelta(minutes=30)


def _zeit(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def korrigieren(erg, fixtures, zuordnen, jetzt):
    """Setzt bei Spielen mit Verlängerung/Elfmeterschießen den 90-Minuten-Stand. Gibt die geänderten Ids zurück. REIN."""
    geaendert = []
    for mid, e in erg.items():
        ko = _zeit(e.get("ko"))
        if not ko or not e.get("h") or jetzt - ko > timedelta(days=3) or e.get("q") == "apif90":
            continue
        fx = zuordnen({"heim": e.get("h"), "gast": e.get("a"), "anpfiff": e.get("ko")}, fixtures)
        if not fx:
            continue
        st = ((fx.get("fixture") or {}).get("status") or {}).get("short")
        ft = (fx.get("score") or {}).get("fulltime") or {}
        if st not in ("AET", "PEN") or not all(isinstance(ft.get(k), (int, float)) for k in ("home", "away")):
            continue
        neu = [int(ft["home"]), int(ft["away"])]
        e["ftMitVerl"] = e.get("ft")
        e["ft"], e["q"], e["verl"] = neu, "apif90", st
        geaendert.append(mid)
    return geaendert


def lauf(get, zuordnen, jetzt=None):
    jetzt = jetzt or datetime.now(timezone.utc)
    try:
        st = json.loads(STAND.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        st = {}
    if jetzt - (_zeit(st.get("ts")) or jetzt - TAKT * 2) < TAKT:
        return 0
    fx = []
    for tag in ((jetzt - timedelta(days=1)).date(), jetzt.date()):
        fx += ((get(f"/fixtures?date={tag.isoformat()}&status=AET-PEN") or {}).get("response")) or []
    try:
        erg = json.loads(ERG.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        erg = {}
    neu = korrigieren(erg, fx, zuordnen, jetzt)
    if neu:
        ERG.write_text(json.dumps(erg, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    st = {"ts": jetzt.isoformat(), "spiele": len(fx), "korrigiert": (st.get("korrigiert") or [])[-50:]
          + [[jetzt.isoformat(), m, erg[m].get("h"), erg[m].get("a"), erg[m].get("ftMitVerl"), erg[m].get("ft")] for m in neu]}
    BASIS.mkdir(exist_ok=True)
    STAND.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    print(f"verlaengerung: {len(fx)} Spiele mit Verlängerung/Elfmeter bei API-Football · {len(neu)} im Ergebnisbuch korrigiert")
    return 2
