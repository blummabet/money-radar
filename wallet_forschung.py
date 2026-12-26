#!/usr/bin/env python3
"""wallet_forschung.py — 22.12.2026 (Lucas: „es müssen Wallets sein, die nachweislich einen positiven Yield haben …
und die gilt es zu finden"). Einmalige Forschung, kein Teil der Seite: holt je Wallet JEDE abgeschlossene Position des
letzten Jahres in unseren Sportarten (öffentliche Polymarket-Daten) und legt sie kompakt ab. Läuft auf dem Mac in kurzen
Scheiben zwischen den Polymarket-Läufen; Rohdaten bleiben unter ~/walletforschung.

  sammeln <Sekunden>   nächste Wallets holen (setzt fort)
  paket <Zieldatei>    verdichtet je Wallet und Spiel (.jsonl.gz)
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


_EV = __import__("re").compile(r"^(.*?-20\d\d-\d\d-\d\d)")


def verdichten(pos):
    """Positionen einer Wallet → je Spiel eine Zeile [Spiel, Sport, t0 (Std.), t1 (Std.), n, Σ Rendite bis Ende gehalten,
    Σ echte Rendite, Einsatz, Gewinn, Σ Preis, Siege] — nur Einstieg 10–90 ¢ und klares Ergebnis. REIN."""
    aus = {}
    for t0, t1, _st, kosten, gewinn, preis, kurs, key, slug, _seite, sport, _tok in pos:
        m = _EV.match(str(slug or key))
        try:
            kurs = float(kurs)
        except (TypeError, ValueError):
            continue
        if not m or not 0.10 <= preis <= 0.90 or 0.03 <= kurs <= 0.97 or not t0 or not t1 or kosten <= 0:
            continue
        sieg = kurs > 0.5
        z = aus.setdefault(m.group(1), [m.group(1), sport[0], int(t0 // 3600), int(t1 // 3600), 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0])
        z[2], z[3] = min(z[2], int(t0 // 3600)), max(z[3], int(t1 // 3600))
        z[4] += 1
        z[5] += sieg / preis - 1
        z[6] += max(-1.0, min(9.0, gewinn / kosten))
        z[7] += kosten
        z[8] += gewinn
        z[9] += preis
        z[10] += sieg
    return [[round(x, 3) if isinstance(x, float) else x for x in z] for z in aus.values()]


def paket(ziel):
    d = json.loads(P.DATEI.read_text(encoding="utf-8"))["wallets"]
    n = 0
    with gzip.open(ziel, "wt", encoding="utf-8", compresslevel=9) as f:
        for p in sorted(ZIEL.glob("*.gz")):
            v, x = d.get(p.stem) or {}, json.loads(gzip.decompress(p.read_bytes()))
            z = verdichten(x["pos"])
            n += len(z)
            f.write(json.dumps([p.stem, v.get("name"), bool(v.get("board")), bool(v.get("gesichtet")), x["voll"], len(x["pos"]), z],
                               ensure_ascii=False, separators=(",", ":")) + "\n")
    print("Wallets-Zeilen", n, "Bytes", Path(ziel).stat().st_size)


def auszug(ziel, auswahl):
    """Einzelpositionen der ausgewählten Wallets, zuletzt bewegt ab 01.11."""
    ab, n = 1793491200, 0          # 01.11.2026 00:00 UTC
    with gzip.open(ziel, "wt", encoding="utf-8", compresslevel=9) as f:
        for w in json.loads(Path(auswahl).read_text()):
            p = ZIEL / f"{w}.gz"
            if p.exists():
                z = [x for x in json.loads(gzip.decompress(p.read_bytes()))["pos"] if (x[1] or 0) >= ab]
                n += len(z)
                f.write(json.dumps([w, z], ensure_ascii=False, separators=(",", ":")) + "\n")
    print("Wallets-Positionen", n, "Bytes", Path(ziel).stat().st_size)


def probe(auswahl):
    """Welche Wege liefern Preise NACH einem Einstieg? Drei Positionen, mehrere Abfragen — druckt Kurzform."""
    import poly_markt
    g, k = poly_markt._get, 0
    for w in json.loads(Path(auswahl).read_text())[:40]:
        z = json.loads(gzip.decompress((ZIEL / f"{w}.gz").read_bytes()))["pos"]
        x = next((x for x in z if x[3] > 500 and x[0] and x[0] > time.time() - 40 * 86400), None)
        if not x:
            continue
        t, a = x[0], x[11]
        for u in (f"https://clob.polymarket.com/prices-history?market={a}&startTs={t - 600}&endTs={t + 3600}&fidelity=1",
                  poly_v2.url("trades", asset=a, start=t, end=t + 3600, limit=100),
                  poly_v2.url("trades", token_id=a, start=t, end=t + 3600, limit=100),
                  poly_v2.url("trades", token=a, limit=100),
                  poly_v2.url("activity", user=w, token_id=a, limit=20)):
            r = g(u)
            print("Wallets-Probe", u[:75], "=>", json.dumps(r)[:420] if r is not None else poly_markt._STAT.pop("erster", None))
        k += 1
        if k >= 3:
            break


def probe2():
    """Felder von /activity (für wallet_folgen.py)."""
    import poly_markt
    for w in list(json.loads(Path("wallet_liste.json").read_text())["wallets"])[:3]:
        for u in (poly_v2.url("activity", user=w, limit=2), poly_v2.url("activity", user=w, limit=2, type="TRADE", side="BUY")):
            print("Wallets-Probe", json.dumps(poly_markt._get(u))[:1500], poly_markt._STAT.pop("erster", ""))


def kurs(auswahl):
    """Kursverlauf eines Markts nachschlagen (26.12., Lucas: „Kann sein, dass um 15 Uhr die Quote schon mieser war"):
    auswahl.json = {"slug", "start", "end"} (Unix) → druckt je Ausgang die 5-Min-Kurse und die Käufe je 5 Min."""
    import poly_markt
    a = json.loads(Path(auswahl).read_text())
    r = poly_markt._get(f"https://gamma-api.polymarket.com/events?slug={a['slug']}")
    for o in poly_markt.ausgaenge((r or [{}])[0]):
        h = poly_markt._get(poly_v2.url("prices-history", token_id=o.get("token"), start=a["start"], end=a["end"], bucket_seconds=300))
        print("Wallets-Kurs", o.get("label"), " ".join(f"{time.strftime('%H:%M', time.gmtime(p['timestamp']))}={p['price']}"
                                                        for p in ((h or {}).get("data") or [])))


def preise(ziel, auswahl, sek):
    """[[id, Token, Einstiegszeit]] → Preisreihe 10 Min vor bis 65 Min nach dem Einstieg (v2/prices-history, 5-Min-Raster).
    Was hätte ein Nachspieler bezahlt? Setzt mit ~/walletforschung/preise.json fort."""
    import poly_markt
    lager = ZIEL.parent / "preise.json"
    da = json.loads(lager.read_text()) if lager.exists() else {}
    offen = [x for x in json.loads(Path(auswahl).read_text()) if f"{x[1]}|{x[2]}" not in da]
    t0 = time.time()

    def eins(x):
        if time.time() - t0 > sek:
            return
        r = poly_markt._get(poly_v2.url("prices-history", token_id=x[1], start=x[2] - 600, end=x[2] + 3900, bucket_seconds=300))
        if isinstance(r, dict) and isinstance(r.get("data"), list):
            da[f"{x[1]}|{x[2]}"] = [[p.get("timestamp") - x[2], p.get("price")] for p in r["data"]]

    with ThreadPoolExecutor(14) as ex:
        list(ex.map(eins, offen))
    lager.write_text(json.dumps(da, separators=(",", ":")))
    with gzip.open(ziel, "wt") as f:
        f.write(json.dumps(da, separators=(",", ":")))
    print("Wallets-Preise", len(da), "offen vorher", len(offen), {k: v for k, v in poly_markt._STAT.items() if k != "wo"})


if __name__ == "__main__":
    art = sys.argv[1]
    if art == "sammeln":
        sammeln(float(sys.argv[2]))
    elif art == "paket":
        paket(sys.argv[2])
    elif art == "auszug":
        auszug(sys.argv[2], sys.argv[3])
    elif art == "probe":
        probe(sys.argv[3])
    elif art == "preise":
        preise(sys.argv[2], sys.argv[3], float(sys.argv[4]))
    elif art == "probe2":
        probe2()
    elif art == "kurs":
        kurs(sys.argv[3])
