#!/usr/bin/env python3
"""wallet_folgen.py — REGEL WF1 (22.12.2026, vorab festgelegt, STILL: kein Push, nichts auf der Seite, kein Public).

Lucas 22.12.: „es müssen Wallets sein, die nachweislich einen positiven Yield haben, bei einer gewissen Anzahl an Bets —
und die gilt es einfach zu finden." Gefunden über 3.853 Wallets und ein Jahr Einzelwetten (wallet_forschung.py):
  · Wer je WETTE gerechnet (flach, nicht nach Geld) klar im Plus war, blieb es danach in allen Zeitfenstern (+7 bis +10 %).
    Die bisherige Auswahl nach Geld-Rendite in 90 Tagen (W4–W6) brachte danach ~0 %, die Top 200 nach Gewinn −2 %.
  · Nachgespielt zum Kurs 5 Min später: gute Wallets +5,2 % ± 1,3, mittlere −0,1 %, schlechte −0,9 %. Nach Gebühr
    (0,05 × p × (1 − p) je Stück) und 1 Cent Aufschlag bleiben +0,5 % ± 1,2.
Offen ist, was davon zum wirklich kaufbaren Preis übrig bleibt. Darum:

  Liste (wallet_liste.json): ≥ 50 Spiele, Rendite je Wette „bis zum Ende gehalten" UND „wie gehandelt" je mehr als 2
    Standardfehler über null (nach Spiel gebündelt), Einstieg 10–90 ¢, aktiv in den letzten 14 Tagen.
  Eintrag: die Wallet kauft in den letzten 60 Min zusammen ≥ $100 auf eine Auswahl in unseren Sportarten, jüngster Kauf
    ≤ 10 Min alt. Gebucht zum besten Ask, den das Orderbuch in dem Moment zeigt (10–90 ¢), einmal je Wallet und Auswahl.
  Prüfung ab 400 abgerechneten Einträgen: Rendite nach Gebühr, nach Spiel gebündelt, Untergrenze (− 1 Standardfehler)
    über null? Ja → Push vorschlagen. Nein → nur mit Limit-Order (ohne Gebühr) weiterdenken. Dazu getrennt: Ask höchstens
    1 Cent über dem Preis der Wallet gegen teurer.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import poly_profis as P
import poly_v2

BASIS = Path(__file__).resolve().parent
LISTE = BASIS / "wallet_liste.json"
BUCH = BASIS / ".pm" / "wallet_folgen.json"
MIN_USD, FENSTER_S, FRISCH_S = 100, 3600, 600
ABRECHNEN_AB_S, FEST_S = 3 * 3600, 2 * 3600       # Ergebnis erst nach 3 h, und nur wenn der Preis 2 h fest steht
ZEIT_S = 45


def einstiege(zeilen, fuss, jetzt):
    """Käufe einer Wallet → [{tok, slug, spiel, seite, titel, sport, usd, preis, t}] nach WF1. REIN."""
    je = {}
    for z in zeilen or []:
        t, usd, n = z.get("timestamp"), z.get("usdc_size", z.get("usdcSize")), z.get("size")
        spiel = z.get("event_slug") or z.get("eventSlug") or z.get("slug")
        if z.get("side") != "BUY" or not all(isinstance(x, (int, float)) for x in (t, usd, n)) or not 0 <= jetzt - t <= FENSTER_S:
            continue
        sp = P.sportart(spiel, fuss)
        if not sp or not P.spiel_slug(spiel) or n <= 0:
            continue
        e = je.setdefault(str(z.get("token_id") or z.get("asset")), {"slug": z.get("slug"), "spiel": spiel, "seite": z.get("outcome"),
                                                                     "titel": z.get("title"), "sport": sp, "usd": 0.0, "n": 0.0, "t": 0})
        e["usd"] += usd
        e["n"] += n
        e["t"] = max(e["t"], t)
    return [{"tok": k, "slug": e["slug"], "spiel": e["spiel"], "seite": e["seite"], "titel": e["titel"], "sport": e["sport"],
             "usd": round(e["usd"]), "preis": round(e["usd"] / e["n"], 4), "t": int(e["t"])}
            for k, e in je.items() if e["usd"] >= MIN_USD and jetzt - e["t"] <= FRISCH_S]


def bester_ask(b):
    """Orderbuch → (Ask, Dollar bis 2 Cent darüber) oder None. REIN."""
    try:
        a = sorted((float(x["price"]), float(x["size"])) for x in (b or {}).get("asks") or [])
    except (KeyError, TypeError, ValueError):
        return None
    return (a[0][0], round(sum(p * n for p, n in a if p <= a[0][0] + 0.02 + 1e-9))) if a else None


def rendite(ask, sieg):
    """Je eingesetztem Dollar nach Taker-Gebühr. REIN."""
    return round((1.0 if sieg else 0.0) / (ask + 0.05 * ask * (1 - ask)) - 1, 4)


def stand_setzen(e, preis, jetzt):
    """Offener Eintrag + letzter Preis → abgerechnet, sobald der Preis 2 h lang am selben Ende steht. REIN bis auf e."""
    ende = 1 if preis >= 0.985 else 0 if preis <= 0.015 else None
    if ende is None:
        e.pop("fest", None)
        return False
    if not e.get("fest") or e["fest"][0] != ende:
        e["fest"] = [ende, jetzt]
        return False
    if jetzt - e["fest"][1] < FEST_S:
        return False
    e["win"], e["r"] = bool(ende), rendite(e["ask"], bool(ende))
    e.pop("fest", None)
    return True


def bilanz(eintraege):
    f = [e for e in eintraege if e.get("r") is not None]
    if not f:
        return {"n": 0}
    m, je = sum(e["r"] for e in f) / len(f), {}
    for e in f:
        s = str(e["spiel"])[:60]
        je[s] = je.get(s, 0) + e["r"] - m
    return {"n": len(f), "spiele": len(je), "treffer": round(100 * sum(e["win"] for e in f) / len(f), 1),
            "erwartet": round(100 * sum(e["ask"] for e in f) / len(f), 1), "rendite": round(100 * m, 1),
            "se": round(100 * sum(v * v for v in je.values()) ** 0.5 / len(f), 1)}


def main():
    import poly_markt as M
    t0, jetzt = time.time(), int(time.time())
    liste = json.loads(LISTE.read_text(encoding="utf-8"))["wallets"]
    try:
        d = json.loads(BUCH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        d = {"regel": "WF1", "seit": datetime.now(timezone.utc).isoformat(), "eintraege": []}
    fuss = {p: "Fußball" for p in P.FUSS_FEST}
    try:
        fuss.update(json.loads(P.DATEI.read_text(encoding="utf-8")).get("praefixe") or {})
    except Exception:  # noqa: BLE001
        pass
    da = {(e["w"], e["tok"]) for e in d["eintraege"]}
    zeit = lambda: time.time() - t0 < ZEIT_S   # noqa: E731

    def hole(w):
        if not zeit():
            return w, None
        r = M._get(poly_v2.url("activity", user=w, type="TRADE", side="BUY", limit=100))
        return w, poly_v2.nutzlast(r)[0] if r is not None else None

    with ThreadPoolExecutor(10) as ex:
        roh = list(ex.map(hole, liste))
    neu = [{"w": w, "name": liste[w]["name"], **e} for w, z in roh for e in einstiege(z, fuss, jetzt) if (w, e["tok"]) not in da]
    toks = sorted({e["tok"] for e in neu})
    buch = {}
    for i in range(0, len(toks), 100):
        for b in M._post(M.CLOB_BUECHER, [{"token_id": t} for t in toks[i:i + 100]]) or []:
            if isinstance(b, dict):
                buch[str(b.get("asset_id"))] = bester_ask(b)
    n_neu, warum = 0, []
    for e in neu:
        a = buch.get(e["tok"])
        warum.append(f"{e['preis']}→{a[0] if a else ('leer' if e['tok'] in buch else 'kein Buch')}")
        if a and 0.10 <= a[0] <= 0.90:
            d["eintraege"].append({**e, "ask": round(a[0], 4), "tiefe": a[1], "ts": jetzt})
            n_neu += 1
    offen = sorted((e for e in d["eintraege"] if e.get("r") is None and jetzt - e["ts"] > ABRECHNEN_AB_S), key=lambda e: e.get("gp") or 0)[:60]
    fertig = 0

    def schau(e):
        if not zeit():
            return None
        r = M._get(poly_v2.url("prices-history", token_id=e["tok"], as_of=jetzt))
        z = r.get("data") if isinstance(r, dict) else None
        return z[-1].get("price") if z else None

    with ThreadPoolExecutor(10) as ex:
        for e, p in zip(offen, ex.map(schau, offen)):
            e["gp"] = jetzt
            if isinstance(p, (int, float)):
                fertig += stand_setzen(e, p, jetzt)
    d["stand"], d["bilanz"] = datetime.now(timezone.utc).isoformat(), bilanz(d["eintraege"])
    tmp = BUCH.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(BUCH)
    print(f"wallet_folgen: {sum(z is not None for _, z in roh)}/{len(liste)} Wallets · {len(neu)} Einstiege, {n_neu} gebucht {warum[:12]} · "
          f"offen geprüft {len(offen)}, abgerechnet {fertig} · {d['bilanz']} · {time.time() - t0:.0f}s")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 — Messung, darf den Polymarket-Lauf nie aufhalten
        print("wallet_folgen: Fehler", type(exc).__name__, exc)
