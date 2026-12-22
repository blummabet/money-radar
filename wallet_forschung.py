#!/usr/bin/env python3
"""wallet_forschung.py — 22.12.2026 (Lucas: „es müssen Wallets sein, die nachweislich einen positiven Yield haben …
und die gilt es zu finden"). Einmalige Forschung, kein Teil der Seite: holt je Wallet JEDE abgeschlossene Position des
letzten Jahres in unseren Sportarten (öffentliche Polymarket-Daten) und legt sie kompakt ab. Läuft auf dem Mac in kurzen
Scheiben zwischen den Polymarket-Läufen; Rohdaten bleiben unter ~/walletforschung.

  sammeln <Sekunden>   nächste Wallets holen (setzt fort)
  paket <Zieldatei>    alles in eine .json.gz
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import poly_profis as P
import poly_v2

ZIEL = Path.home() / "walletforschung" / "pos"
TAGE = 365
SEITEN = 5
FELDER = ("t0", "t1", "status", "kosten", "gewinn", "preis", "kurs", "key", "slug", "seite", "sport", "token")


def zeile(z, status, fuss):
    slug = z.get("event_slug") or z.get("eventSlug") or z.get("slug")
    sp = P.sportart(slug, fuss)
    if not sp or not P.spiel_slug(slug):
        return None
    n, ap = z.get("total_size", z.get("totalSize")), z.get("avg_price", z.get("avgPrice"))
    g = z.get("total_pnl", z.get("realized_pnl"))
    if not all(isinstance(x, (int, float)) for x in (n, ap, g)) or n * ap < 5:
        return None
    geb = z.get("entry_fees_usdc") or 0
    return [z.get("first_entry_at"), z.get("last_event_at"), status, round(n * ap + geb, 1), round(g, 1), round(ap, 4),
            z.get("current_price", z.get("curPrice")), slug, z.get("slug"), z.get("outcome"), sp,
            z.get("asset") or z.get("token_id") or z.get("position_id") or z.get("condition_id")]


def hole(w, fuss, get, ab):
    aus, gesehen, voll = [], set(), False
    for st in ("CLOSED", "REDEEMABLE", "REDEEMABLE_LOST"):
        r = poly_v2.seiten(get, "positions", SEITEN, user=w, status=st, sort_by="TIMESTAMP", limit=1000, start=ab)
        if r is None:
            return None
        voll = voll or len(r) >= SEITEN * 1000
        for z in r:
            k = (z.get("condition_id") or z.get("conditionId"), z.get("outcome_index", z.get("outcomeIndex")))
            if k in gesehen:
                continue
            gesehen.add(k)
            x = zeile(z, st[:4] if st != "REDEEMABLE_LOST" else "LOST", fuss)
            if x:
                aus.append(x)
    return {"voll": voll, "pos": aus}


def sammeln(sek):
    import poly_markt
    d = json.loads(P.DATEI.read_text(encoding="utf-8"))
    fuss = {p: "Fußball" for p in P.FUSS_FEST}
    fuss.update(d.get("praefixe") or {})
    ZIEL.mkdir(parents=True, exist_ok=True)
    ws = [(w, v) for w, v in d["wallets"].items() if 40 <= (v.get("n") or 0) <= 2500]
    ws.sort(key=lambda x: (not x[1].get("gesichtet"), x[0]))   # Reihenfolge ohne Blick aufs Ergebnis
    offen = [w for w, _ in ws if not (ZIEL / f"{w}.gz").exists()]
    print("Wallets", len(ws), "offen", len(offen))
    ab, t0 = int(time.time()) - TAGE * 86400, time.time()
    if len(offen) == len(ws) and offen:
        r = poly_v2.seiten(poly_markt._get, "positions", 1, user=offen[0], status="CLOSED", sort_by="TIMESTAMP", limit=3, start=ab)
        print("Beispiel", json.dumps((r or [None])[0])[:1800])
    n = [0, 0]

    def eins(w):
        if time.time() - t0 > sek:
            return
        try:
            x = hole(w, fuss, poly_markt._get, ab)
        except Exception as exc:  # noqa: BLE001
            print(type(exc).__name__, exc)
            x = None
        if x is None:
            n[1] += 1
            time.sleep(1)
            return
        t = ZIEL / f"{w}.tmp"
        t.write_bytes(gzip.compress(json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode()))
        t.replace(ZIEL / f"{w}.gz")
        n[0] += 1

    with ThreadPoolExecutor(14) as ex:
        list(ex.map(eins, offen))
    print(f"geholt {n[0]} · Fehler {n[1]} · {time.time() - t0:.0f}s · {poly_markt._STAT}")


def paket(ziel):
    d = json.loads(P.DATEI.read_text(encoding="utf-8"))["wallets"]
    aus = {}
    for f in ZIEL.glob("*.gz"):
        v = d.get(f.stem) or {}
        aus[f.stem] = {**json.loads(gzip.decompress(f.read_bytes())), "name": v.get("name"), "board": bool(v.get("board")),
                       "gesichtet": bool(v.get("gesichtet"))}
    roh = gzip.compress(json.dumps({"felder": FELDER, "wallets": aus}, ensure_ascii=False, separators=(",", ":")).encode(), 9)
    teil = 45_000_000
    for i in range(0, len(roh), teil):
        Path(f"{ziel}.{i // teil:02d}").write_bytes(roh[i:i + teil])
    print("Wallets", len(aus), "Positionen", sum(len(x["pos"]) for x in aus.values()), "Bytes", len(roh))


if __name__ == "__main__":
    sammeln(float(sys.argv[2])) if sys.argv[1] == "sammeln" else paket(sys.argv[2])
