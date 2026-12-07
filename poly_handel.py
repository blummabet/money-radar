#!/usr/bin/env python3
"""
poly_handel.py — Public-Tipps automatisch mit $5 auf Polymarket mitspielen. 30.11.2026.

Lucas 30.11.: „Soll ich Polymarket nochmals 200 aufbuchen und wir spielen jeden Pick mal mit 5 Dollar ab morgen mit?"
→ „nanan wenn dann automatisch". Die Regel „Trading/Auto-Bet bleibt aus" ist dafür bewusst und nur für DIESEN Test
aufgehoben. Vorher: Papierbilanz „publicPoly" seit 9.11. 74 Tipps, +5 % (±18) — kein Beleg, darum ein Test, der vor
allem misst, ob wir den gebuchten Preis live wirklich bekommen.

Regeln (Lucas 30.11.: $5, ≤ 2 % schlechter, kein Tageslimit — „wir haben ja eh einen Signal-Cap pro Tag"):
* Nur Public-Tipps, die tatsächlich im Kanal waren und zu denen poly_schatten einen Polymarket-Markt fand.
* Jeder solche Tipp, ohne Auswahl. Einsatz EINSATZ_USD.
* Preisgrenze: höchstens toleranz schlechter als der Polymarket-Ask im Moment des Posts (Quote ≥ gemeldet ÷ (1+toleranz));
  2 % bis 1.12., seit 1.12. 21:40 5 % (Lucas: „Hauptsache gespielt“), Wert in handel.json.
  Fill-and-kill: was zu diesem Preis nicht da ist, wird nicht gekauft (kein Hinterherlaufen); „ausgelassen" wird
  mitgeschrieben.
* Stopp: Kontostand unter STOPP_USD → kein Kauf mehr (einmal Meldung).
* Aus-Schalter: handel.json {"an": false} im Repo (auch im GitHub-Web änderbar) oder Umgebung POLY_HANDEL=aus.
* Ziel: 100 echte Käufe, dann auswerten (Prüfung ECHT1).
Buch: .push_state/poly_handel.json; jeder Kauf zusätzlich als „polyEcht" ins Push-Buch (Abrechnung wie publicErg).
Geheimnisse nur aus der Umgebung (POLY_PRIVATE_KEY, POLY_FUNDER_ADDRESS) — nie loggen.
"""
from __future__ import annotations

import json
import re
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASIS = Path(__file__).resolve().parent
SCHALTER = BASIS / "handel.json"
BUCH = BASIS / ".push_state" / "poly_handel.json"
CLOB = "https://clob.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com/events"
CHAIN_ID = 137
EINSATZ_USD = 5.0
TOLERANZ = 0.02
STOPP_USD = 100.0
ZIEL_N = 100


def einstellungen() -> dict:
    try:
        s = json.loads(SCHALTER.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        s = {}
    return {"an": bool(s.get("an")) and os.environ.get("POLY_HANDEL", "").lower() != "aus",
            "einsatz": float(s.get("einsatz") or EINSATZ_USD), "toleranz": float(s.get("toleranz") or TOLERANZ),
            "stopp": float(s.get("stopp") if s.get("stopp") is not None else STOPP_USD),
            "ab": s.get("ab")}


def preisgrenze(ask_signal: float, toleranz: float, tick: float = 0.01) -> float | None:
    """Höchster Preis, der noch ≤ toleranz schlechter ist (Quote ≥ Quote ÷ (1+toleranz)), abgerundet auf den Tick. REIN."""
    if not isinstance(ask_signal, (int, float)) or not 0 < ask_signal < 1:
        return None
    roh = min(0.99, ask_signal * (1 + toleranz))
    g = math.floor(roh / tick + 1e-9) * tick
    return round(g, 4) if g >= ask_signal - 1e-9 else round(ask_signal, 4)


def token_fuer(ev: dict, label: str) -> str | None:
    """Ereignis (Gamma) + Seiten-Label aus poly_buch → CLOB-Token der JA-Seite. REIN."""
    import poly_markt
    for o in poly_markt.ausgaenge(ev or {}):
        if str(o.get("label") or "").strip().lower() == str(label or "").strip().lower() and o.get("token"):
            return str(o["token"])
    return None


def ou_token(ev: dict, linie: float, seite: str) -> str | None:
    """„More Markets"-Ereignis → CLOB-Token für Über/Unter aufs ganze Spiel (Markt „O/U 2.5", nicht Halbzeit/Team). REIN."""
    ziel = f"O/U {linie:g}"
    for mk in (ev or {}).get("markets") or []:
        if str(mk.get("groupItemTitle") or "").strip() != ziel or mk.get("closed"):
            continue
        try:
            namen = [str(x).lower() for x in json.loads(mk.get("outcomes") or "[]")]
            toks = json.loads(mk.get("clobTokenIds") or "[]")
        except Exception:  # noqa: BLE001
            continue
        if seite in namen and len(toks) == len(namen):
            return str(toks[namen.index(seite)])
    return None


def _json_liste(x) -> list:
    if isinstance(x, list):
        return x
    try:
        v = json.loads(x or "[]")
    except Exception:  # noqa: BLE001
        return []
    return v if isinstance(v, list) else []


def v2_position(ev: dict, tok: str) -> str | None:
    """07.12. (Lucas: „Wisla Plock und Córdoba nicht gespielt, waren 100 % auf Polymarket"): Märkte mit Gamma-Feld
    version „v2" handeln über ExchangeV3 und brauchen die position_id statt der CTF-Token-ID — mit der alten Signatur
    antwortet Polymarket „invalid POLY_PROXY signature". Gibt die position_id zurück (gleicher Index wie das Token),
    sonst None (alter Markt → wie bisher). REIN."""
    for mk in (ev or {}).get("markets") or []:
        if str(mk.get("version") or "").lower() != "v2":
            continue
        toks = [str(t) for t in _json_liste(mk.get("clobTokenIds"))]
        pos = [str(p) for p in _json_liste(mk.get("positionIds"))]
        if str(tok) in pos:
            return str(tok)
        if str(tok) in toks and len(pos) == len(toks):
            return pos[toks.index(str(tok))]
    return None


def bester_ask(c, tok) -> float | None:
    """Niedrigster Verkaufspreis im Orderbuch (für Über/Unter, wo es keinen Preis aus poly_buch gibt)."""
    try:
        b = c.get_order_book(tok)
    except Exception:  # noqa: BLE001
        return None
    asks = b.get("asks") if isinstance(b, dict) else getattr(b, "asks", None)
    preise = []
    for a in asks or []:
        p_ = a.get("price") if isinstance(a, dict) else getattr(a, "price", None)
        try:
            preise.append(float(p_))
        except (TypeError, ValueError):
            pass
    return min(preise) if preise else None


def _laden():
    try:
        return json.loads(BUCH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def _schreiben(b):
    BUCH.parent.mkdir(parents=True, exist_ok=True)
    BUCH.write_text(json.dumps(b[-500:], ensure_ascii=False), encoding="utf-8")


def _gamma(slug):
    req = urllib.request.Request(f"{GAMMA}?slug={urllib.parse.quote(str(slug))}", headers={"User-Agent": "geldradar"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read())
    return d[0] if isinstance(d, list) and d else None


def _client():
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2 import SignatureTypeV2
    kw = dict(host=CLOB, key=os.environ["POLY_PRIVATE_KEY"].strip(), chain_id=CHAIN_ID, signature_type=SignatureTypeV2.POLY_PROXY)
    f = os.environ.get("POLY_FUNDER_ADDRESS", "").strip()
    if f:
        kw["funder"] = f
    c = ClobClient(**kw)
    c.set_api_creds(c.create_or_derive_api_key())
    return c


def _order_senden(c, tok, betrag, grenze, v2=False):
    """Fill-and-kill-Kauf: bis `betrag` USDC zu höchstens `grenze`, der Rest verfällt.
    v2=True: Markt mit version „v2" → tok ist die position_id, signiert wird für ExchangeV3."""
    from py_clob_client_v2 import MarketOrderArgs, OrderType, Side
    if v2:
        args = MarketOrderArgs(position_id=tok, amount=betrag, side=Side.BUY, price=grenze)
        return c.create_and_post_market_order(order_args=args, order_type=OrderType.FAK)
    args = MarketOrderArgs(token_id=tok, amount=betrag, side=Side.BUY, price=grenze)
    try:
        return c.create_and_post_market_order(order_args=args, order_type=OrderType.FAK)
    except Exception as ex:
        # 06.12. Chile-Picks, 07.12. Córdoba + Wisla Plock → 400 „invalid POLY_PROXY signature". Erster Verdacht
        # (falsche neg-risk-Börse) hat sich nicht bestätigt (07.12.: auch der zweite Versuch abgelehnt). Ursache laut
        # Polymarket-Doku: V2-Märkte verlangen ExchangeV3-Signatur. Erkennung läuft vorher über Gamma (v2_position);
        # fehlt das Feld dort, hier einmal als V3-Order mit derselben ID nachfassen. Abgelehnte Orders kommen nie an,
        # doppelt gekauft werden kann nichts.
        if "POLY_PROXY signature" not in str(ex):
            raise
        print("Polymarket: Signatur abgelehnt, zweiter Versuch als V2-Markt (ExchangeV3)")
        try:
            args3 = MarketOrderArgs(position_id=tok, amount=betrag, side=Side.BUY, price=grenze)
        except TypeError:
            raise ex
        r = c.create_and_post_market_order(order_args=args3, order_type=OrderType.FAK)
        print("Polymarket: zweiter Versuch angenommen")
        return r


def _fill_holen(c, order_id, warten_s: float = 20.0):
    """01.12. (Lucas: „wir kriegen fast keine Quote"): Live-Sportmärkte antworten auf eine Order mit status „delayed" —
    sie wird ein paar Sekunden zurückgehalten und dann ausgeführt. makingAmount ist in der ersten Antwort 0, das Konto
    war danach trotzdem $5 leichter. Darum die Order nachschlagen, bis sie entschieden ist.
    → (usd, anteile, status) — (0, 0, status) wenn nichts gefüllt, None wenn noch offen/nicht lesbar."""
    import time
    ende = time.monotonic() + warten_s
    while True:
        try:
            o = c.get_order(order_id) or {}
        except Exception as exc:  # noqa: BLE001
            print("  poly_handel: get_order", type(exc).__name__)
            o = {}
        st = str(o.get("status") or "").lower()
        if st and st not in ("delayed", "live", "unmatched_delayed"):
            anteile, usd = 0.0, 0.0
            try:
                from py_clob_client_v2.clob_types import TradeParams
            except ImportError:                       # Selbstprüfung ohne Bibliothek (03.12.)
                TradeParams = lambda **k: k  # noqa: E731
            for tid in o.get("associate_trades") or []:
                try:
                    for t in c.get_trades(TradeParams(id=tid), only_first_page=True) or []:
                        if t.get("id") == tid:
                            anteile += float(t.get("size") or 0)
                            usd += float(t.get("size") or 0) * float(t.get("price") or 0)
                except Exception:  # noqa: BLE001
                    pass
            if anteile <= 0:
                anteile = float(o.get("size_matched") or 0)
                usd = anteile * float(o.get("price") or 0)
            return round(usd, 4), round(anteile, 4), st
        if time.monotonic() >= ende:
            return None
        time.sleep(2)


def _aktivitaet(token, ab_iso, minuten=15):
    """Rückfallweg (01.12.: get_order lieferte nichts): Data API v2 des eigenen Kontos — erst „trades" (Käufe dieses
    Tokens bis `minuten` nach dem Versuch), sonst „positions" (Menge + Einstandswert; wir kaufen je Token nur einmal).
    v1 (/activity) ist seit 02.11. abgeschaltet. Adresse nur aus der Umgebung, nie loggen. → (usd, anteile) oder None."""
    import gzip
    import poly_v2
    adr = os.environ.get("POLY_FUNDER_ADDRESS", "").strip()

    def _get(u):                                  # eigener Abruf: die URL enthält die Adresse — nie loggen
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Geldradar/1.0", "Accept": "application/json",
                                                     "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
                return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        except urllib.error.HTTPError as exc:
            print("  poly_handel: Data API HTTP", exc.code)
        except Exception as exc:  # noqa: BLE001
            print("  poly_handel: Data API", type(exc).__name__)
        return None
    if not adr or not token:
        return None
    t0 = datetime.fromisoformat(ab_iso).timestamp()
    tr = poly_v2.seiten(_get, "trades", 2, user=adr, limit=200)
    if tr:
        usd = anteile = 0.0
        for a in tr:
            ts = float(a.get("timestamp") or 0)
            ts = ts / 1000 if ts > 1e12 else ts
            if str(a.get("asset")) == str(token) and str(a.get("side") or "").upper() == "BUY" and t0 - 60 <= ts <= t0 + minuten * 60:
                anteile += float(a.get("size") or 0)
                usd += float(a.get("size") or 0) * float(a.get("price") or 0)
        if anteile > 0:
            return round(usd, 4), round(anteile, 4)
    pos = poly_v2.seiten(_get, "positions", 2, user=adr, limit=500)
    if pos is None and tr is None:
        print("  poly_handel: Aktivität nicht lesbar")
        return None
    for p_ in pos or []:
        if str(p_.get("asset")) == str(token) and float(p_.get("size") or 0) > 0:
            return round(float(p_.get("initialValue") or 0), 4), round(float(p_.get("size") or 0), 4)
    return (0.0, 0.0) if tr is not None else None


def _als_kauf(e, usd, anteile):
    e.update({"status": "gekauft", "usd": round(usd, 4), "anteile": round(anteile, 4),
              "preis": round(usd / anteile, 4), "quote": round(anteile / usd, 3)})
    e.pop("fehler", None)


def nachholen(c=None, buch_eintragen=None, melden=None):
    """Einträge „ausgelassen" mit Antwort „delayed" nachschlagen und, falls doch gefüllt, als Kauf nachtragen (inkl.
    polyEcht im Push-Buch). Läuft im Konto-Check (build.yml, halbstündlich) und vor jedem Kauf."""
    buch = _laden()
    jetzt = datetime.now(timezone.utc)
    jung = lambda e: (jetzt - datetime.fromisoformat(e["ts"])).total_seconds() < 3 * 3600  # noqa: E731
    offen = [e for e in buch if e.get("status") == "ausgelassen" and e.get("antwort") == "delayed" and e.get("orderId")
             and (not e.get("nachgeprueft") or (str(e.get("orderStatus") or "").endswith("aktivitaet") and jung(e)))]
    if not offen:
        return 0
    c = c or _client()
    n = 0
    for e in offen:
        f = _fill_holen(c, e["orderId"], warten_s=0)
        if f is None or not f[1]:
            a = _aktivitaet(e.get("token"), e["ts"])
            if a is None:
                continue
            f = (a[0], a[1], (f[2] if f else "") + "|aktivitaet")
        usd, anteile, st = f
        e["orderStatus"] = st
        # „nichts gefunden" ist erst nach 3 h endgültig — die Aktivitätsliste hinkt nach
        e["nachgeprueft"] = bool(usd > 0 and anteile > 0) or not jung(e)
        if usd > 0 and anteile > 0:
            _als_kauf(e, usd, anteile)
            e["nachgeholt"] = True
            n += 1
            beleg = {"art": "polyEcht", "id": e["key"], "auswahl": e["label"], "quote": e["quote"], "usd": e["usd"],
                     "anpfiff": e.get("anpfiff"), "spiel": e.get("spiel"), "liga": e.get("liga"),
                     "faktor": round(e["quote"] * e["askSignal"], 4) if e.get("askSignal") else None}
            if e.get("ouLinie"):
                hg = re.split(r"\s+[–-]\s+", str(e.get("spiel") or ""), maxsplit=1)
                beleg.update({"ouLinie": e["ouLinie"], "ouSeite": e.get("ouSeite"),
                              "heim": hg[0] if len(hg) == 2 else None, "gast": hg[1] if len(hg) == 2 else None})
            if buch_eintragen:
                buch_eintragen(beleg)
            else:
                import bilanz
                b_ = bilanz.laden()
                bilanz.eintragen(b_, beleg, datetime.fromisoformat(e["ts"]))
                bilanz.schreiben(b_, datetime.now(timezone.utc))
            if melden:
                melden(f"💵 <b>Polymarket doch gekauft</b> (verzögert ausgeführt) · {e.get('spiel')}\n{e['label']} · "
                       f"${e['usd']:.2f} @ {e['quote']:.2f}".replace(".", ","))
    _schreiben(buch)
    return n


KONTO = BASIS / ".push_state" / "poly_konto.json"


def konto_merken(konto, jetzt=None):
    """Kontostand mit Zeit für die Seite (Statistik → Polymarket echt); Verlauf höchstens alle 30 Min ein Punkt."""
    if konto is None:
        return
    jetzt = jetzt or datetime.now(timezone.utc)
    try:
        k = json.loads(KONTO.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        k = {}
    v = k.get("verlauf") or []
    if not v or (jetzt - datetime.fromisoformat(v[-1][0])).total_seconds() >= 1800 or abs(v[-1][1] - konto) >= 0.01:
        v.append([jetzt.isoformat(), round(konto, 2)])
    KONTO.parent.mkdir(parents=True, exist_ok=True)
    KONTO.write_text(json.dumps({"ts": jetzt.isoformat(), "konto": round(konto, 2), "verlauf": v[-600:]}), encoding="utf-8")


def konto_pruefen():
    """Für den Workflow: anmelden, Kontostand ins Log und merken (nie einen Schlüssel ausgeben)."""
    c = _client()
    try:
        n = nachholen(c)
        if n:
            print(f"Polymarket: {n} verzögerte Käufe nachgetragen")
    except Exception as exc:  # noqa: BLE001
        print("  poly_handel: nachholen", type(exc).__name__)
    k = kontostand(c)
    konto_merken(k)
    print("Polymarket-Konto: " + (f"${k:.2f}" if k is not None else "nicht lesbar"))


def kontostand(c) -> float | None:
    from py_clob_client_v2 import AssetType, BalanceAllowanceParams
    try:
        r = c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=1))
        return float(r.get("balance")) / 1e6
    except Exception as exc:  # noqa: BLE001
        print("  poly_handel: Kontostand", type(exc).__name__)
        return None


def kaufen(pp: dict, m: dict, jetzt: datetime, melden=None, buch_eintragen=None) -> dict | None:
    """Ein Public-Tipp mit Polymarket-Markt (pp aus push.poly_schatten). Gibt den Bucheintrag zurück oder None."""
    s = einstellungen()
    if not s["an"] or not os.environ.get("POLY_PRIVATE_KEY") or not pp or not pp.get("key") or not pp.get("label"):
        return None
    if s["ab"] and jetzt.isoformat() < str(s["ab"]):
        return None
    buch = _laden()
    kennung = f"{pp['key']}|{pp.get('seite')}"
    if any(e.get("kennung") == kennung for e in buch):
        return None
    e = {"ts": jetzt.isoformat(), "kennung": kennung, "spiel": m.get("spiel"), "auswahl": m.get("auswahl"),
         "label": pp.get("label"), "key": pp["key"], "askSignal": pp.get("ask"), "quoteGemeldet": m.get("quote"),
         "live": bool(m.get("live")), "liga": m.get("liga"), "anpfiff": pp.get("anpfiff") or m.get("anpfiff")}
    try:
        stopp = [x for x in buch if x.get("status") == "stopp"]
        c = _client()
        konto = kontostand(c)
        e["konto"] = konto
        konto_merken(konto, jetzt)
        if konto is not None and konto < s["stopp"] + s["einsatz"]:
            e["status"] = "stopp"
            if not stopp and melden:
                melden(f"🛑 <b>Polymarket-Test pausiert</b> — Kontostand ${konto:.2f} reicht nicht für ${s['einsatz']:.0f}"
                       + (f" über der Grenze von ${s['stopp']:.0f}" if s["stopp"] else "") + ". Kein weiterer Kauf.")
            buch.append(e)
            _schreiben(buch)
            return e
        if pp.get("ou"):                                  # 04.12.: Über/Unter über „More Markets"
            ev = _gamma(f"{pp['key']}-more-markets")
            tok = ou_token(ev, pp["ou"], pp.get("ouSeite"))
            if tok and not pp.get("ask"):
                pp["ask"] = bester_ask(c, tok)
                e["askSignal"] = pp["ask"]
            e.update({"ouLinie": pp["ou"], "ouSeite": pp.get("ouSeite")})
        else:
            ev = _gamma(pp["key"])
            tok = token_fuer(ev, pp["label"])
        pos = v2_position(ev, tok) if tok else None
        if pos:
            tok, e["v2"] = pos, True
        if not tok:
            e["status"], e["fehler"] = "ausgelassen", "Token nicht gefunden" if not pp.get("ou") else f"O/U {pp['ou']:g} nicht auf Polymarket"
        elif not pp.get("ask"):
            e["status"], e["fehler"], e["token"] = "ausgelassen", "kein Verkaufsangebot im Orderbuch", tok
        else:
            tick = float(c.get_tick_size(tok) or 0.01)
            grenze = preisgrenze(pp.get("ask"), s["toleranz"], tick)
            e.update({"token": tok, "grenze": grenze})
            r = _order_senden(c, tok, s["einsatz"], grenze, v2=bool(e.get("v2")))
            usdc = float(r.get("makingAmount") or 0) if isinstance(r, dict) else 0.0
            anteile = float(r.get("takingAmount") or 0) if isinstance(r, dict) else 0.0
            e.update({"orderId": (r or {}).get("orderID"), "antwort": (r or {}).get("status"),
                      "fehler": (r or {}).get("errorMsg") or None})
            if not (usdc > 0 and anteile > 0) and str((r or {}).get("status") or "").lower() == "delayed" and e.get("orderId"):
                f = _fill_holen(c, e["orderId"])          # Live-Sport: Order kommt verzögert durch
                if not f or not f[1]:
                    a = _aktivitaet(tok, e["ts"])
                    f = (a[0], a[1], "aktivitaet") if a else f
                if f:
                    usdc, anteile, e["orderStatus"] = f
                    # nur endgültig, wenn wirklich gefüllt — die Aktivitätsliste hinkt ein paar Minuten nach,
                    # „nichts gefunden" direkt nach dem Kauf prüft der Konto-Check später noch einmal
                    e["nachgeprueft"] = bool(usdc > 0 and anteile > 0)
            if usdc > 0 and anteile > 0:
                _als_kauf(e, usdc, anteile)
            else:
                e["status"] = "ausgelassen"
                e["fehler"] = e.get("fehler") or "zum Grenzpreis nichts zu haben"
    except Exception as exc:  # noqa: BLE001
        e["status"], e["fehler"] = "fehler", f"{type(exc).__name__}: {str(exc)[:160]}"
    buch.append(e)
    _schreiben(buch)
    if e.get("status") == "gekauft":
        if buch_eintragen:
            beleg = {"art": "polyEcht", "id": e["key"], "auswahl": e["label"], "quote": e["quote"], "usd": e["usd"],
                     "anpfiff": e["anpfiff"], "spiel": e["spiel"], "liga": e.get("liga"),
                     "faktor": round(e["quote"] / (1 / pp["ask"]), 4) if pp.get("ask") else None}
            if pp.get("ou"):        # Abrechnung über den eigenen Endstand (bilanz.ou_abrechnen), nicht übers Ereignis
                beleg.update({"ouLinie": pp["ou"], "ouSeite": pp.get("ouSeite"), "heim": pp.get("heim"), "gast": pp.get("gast")})
            buch_eintragen(beleg)
        if melden:
            n = sum(1 for x in buch if x.get("status") == "gekauft")
            melden(f"💵 <b>Polymarket gekauft</b> {n}/{ZIEL_N} · {m.get('spiel')}\n{e['label']} · ${e['usd']:.2f} @ "
                   f"{e['quote']:.2f} (gemeldet {1 / pp['ask']:.2f})".replace(".", ","))
    elif e.get("status") in ("ausgelassen", "fehler") and melden:
        melden(f"⏭ Polymarket nicht gekauft · {m.get('spiel')} · {e.get('fehler')}")
    return e
