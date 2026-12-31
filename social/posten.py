#!/usr/bin/env python3
"""posten.py — Instagram-Posts für @cocobet89 (Lucas 04.11.2026).

  morgen  ~9:25  „Gestern im Kanal": alle Public-Signale des Vortags (Wiener Kalendertag) mit ✓/✗
  abend   ~17:10 „Wo das Geld liegt": die Top 3 „Geld über der Quote" (ueber_quote.py schreibt site/ig_top3.json)

Bild → Zweig „bilder" (öffentlich über raw.githubusercontent.com, Meta holt es dort ab) → Graph API.
Je Art höchstens ein Post am Tag (gemerkt in bilder/gepostet.json). TROCKEN=1: nur Bild bauen, nichts posten.
"""
from __future__ import annotations

import json
import os
import random
import re
import string
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grafik  # noqa: E402

SEITE = "https://blummabet.github.io/money-radar/"
RAW = "https://raw.githubusercontent.com/{repo}/bilder/{datei}"
WIEN = ZoneInfo("Europe/Vienna")
JETZT = datetime.now(timezone.utc)
W = JETZT.astimezone(WIEN)
REPO = os.environ.get("GITHUB_REPOSITORY", "blummabet/money-radar")
ARBEIT = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "bilder"
# 31.12. (Lucas: „dort passiert gar nichts, da werd ich laufend gesperrt" → „Ja kannst du machen"): Instagram ist aus. Alles andere
# im selben Lauf (Wochenbild in Telegram, Reddit-Text, X-Grafiken) läuft weiter; Wal des Tages + Auflösung gehen auf X.
IG_AN = False
TAGS = "#fussball #sportwetten #betfair #polymarket #wetten #fußball #championsleague #esports"


def hol(url, text=False):
    req = urllib.request.Request(url, headers={"User-Agent": "geldradar-instagram", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=30) as r:
        b = r.read()
    return b.decode("utf-8") if text else json.loads(b)


def statistik():
    """Über den Zeiger (404.html mit data-stand), damit der CDN-Cache nicht stört."""
    zufall = "".join(random.choices(string.ascii_lowercase, k=10))
    try:
        z = hol(f"{SEITE}z/{zufall}", text=True)
    except urllib.error.HTTPError as e:
        z = e.read().decode("utf-8", "ignore")
    m = re.search(r'data-stand="(d/\d+)\.json"', z)
    if m:
        try:
            return hol(f"{SEITE}{m.group(1)}-s.json")
        except Exception:  # noqa: BLE001
            pass
    return hol(f"{SEITE}statistik.json?t={int(time.time())}")


def _uhr(iso):
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(WIEN).strftime("%H:%M")


def daten():
    """Die ganze Seiten-Datei (d/<stand>.json) über den Zeiger."""
    zufall = "".join(random.choices(string.ascii_lowercase, k=10))
    try:
        z = hol(f"{SEITE}z/{zufall}", text=True)
    except urllib.error.HTTPError as e:
        z = e.read().decode("utf-8", "ignore")
    m = re.search(r'data-stand="(d/\d+)\.json"', z)
    d = hol(f"{SEITE}{m.group(1)}.json") if m else hol(f"{SEITE}data.json?t={int(time.time())}")
    try:                                        # 06.11.: hängt GitHub Pages, ist der Zweig „live" neuer
        s = hol(f"https://raw.githubusercontent.com/{REPO}/live/stand.json?t={int(time.time())}")
        if s.get("generatedAt", "") > d.get("generatedAt", ""):
            return hol(f"https://raw.githubusercontent.com/{REPO}/live/{s['datei']}?t={int(time.time())}")
    except Exception:  # noqa: BLE001
        pass
    return d


def bilder_zweig():
    ARBEIT.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["git", "fetch", "-q", "--depth=1", "origin", "bilder"], capture_output=True)
    if r.returncode == 0:
        subprocess.run(["git", f"--work-tree={ARBEIT}", "checkout", "origin/bilder", "--", "."], capture_output=True)
        subprocess.run(["git", "reset", "-q"], capture_output=True)
    p = ARBEIT / "gepostet.json"
    return json.loads(p.read_text()) if p.exists() else {}


def bilder_sichern(gepostet):
    (ARBEIT / "gepostet.json").write_text(json.dumps(gepostet, indent=1))
    # 09.11.: nach Alter, nicht nach Name — sonst flog das frische „abend-…" (alphabetisch vorn) sofort wieder raus,
    # Meta bekam eine 404 („Only photo or video can be accepted")
    jpgs = sorted(ARBEIT.glob("*.jpg"), key=lambda f: f.stat().st_mtime)
    for alt in jpgs[:-20]:
        alt.unlink()
    import shutil
    shutil.rmtree(ARBEIT / ".git", ignore_errors=True)   # 04.11.: zweiter Aufruf im selben Lauf scheiterte an „branch bilder already exists"
    tok = os.environ["GH_TOKEN"]
    cmds = [["git", "init", "-q"], ["git", "checkout", "-q", "--orphan", "bilder"], ["git", "add", "-A"],
            ["git", "-c", "user.name=geldradar-bot", "-c", "user.email=geldradar-bot@users.noreply.github.com", "commit", "-qm", f"Bilder {W:%F %H:%M}"],
            ["git", "push", "-qf", f"https://x-access-token:{tok}@github.com/{REPO}.git", "HEAD:bilder"]]
    for c in cmds:
        subprocess.run(c, cwd=ARBEIT, check=True)


def morgen():
    gestern = (W - timedelta(days=1)).date()
    d = statistik()
    F = d["felder"]
    rows = [dict(zip(F, z)) for z in d["zeilen"] if z[1] == "public"]
    tag = [r for r in rows if datetime.fromisoformat(r["zeit"] + "+00:00").astimezone(WIEN).date() == gestern]
    if not tag:
        return None
    sig = [{"zeit": r["zeit"], "spiel": r["titel"], "auswahl": r["auswahl"], "quote": r["quote"], "r": r["r"], "w": r["w"]} for r in tag]
    ab = [s for s in sig if s["r"] is not None and not (s["r"] == 0 and s["w"] != 1)]
    gew = sum(1 for s in ab if s["w"] == 1)
    ein = sum(s["r"] for s in ab)
    html = grafik.bilanz(datetime.combine(gestern, datetime.min.time()), sig)
    text = (f"Gestern im Kanal: {gew}–{len(ab) - gew}, {'+' if ein >= 0 else '−'}{grafik.q2(abs(ein))} Einheiten bei {len(ab)} Signalen.\n\n"
            "Jedes Signal kommt aus echtem Geld: Betfair, Polymarket und Stake. Höchstens 3 pro Zeitfenster, "
            "jedes wird offen abgerechnet – auch die verlorenen.\n\n"
            "Die Signale kommen live im Telegram-Kanal: t.me/c0c0bet (Link in Bio)\n\n"
            "18+ · Keine Wettempfehlung · Glücksspiel kann süchtig machen.\n\n" + TAGS)
    return html, text


def reddit_senden(gepostet):
    """Lucas 09.11.: gegen 17 Uhr ein englischer Text für die Reddit-Daily-Threads in den Push-Kanal (nicht Public)."""
    import reddit
    schl = f"reddit|{W:%Y-%m-%d}"
    if gepostet.get(schl) and not os.environ.get("ERZWINGEN"):
        return
    msg = reddit.nachricht(daten(), JETZT)
    if not msg:
        print("Reddit: heute Abend nichts mit genug Geld")
        return
    if os.environ.get("TROCKEN"):
        print(msg)
        return
    tok, chat = os.environ.get("TELEGRAM_TOKEN", "").strip(), os.environ.get("TELEGRAM_TEST_CHAT_ID", "").strip()
    if not (tok and chat):
        print("Reddit: Token/Chat fehlt")
        return
    body = urllib.parse.urlencode({"chat_id": chat, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": "true"}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", body, timeout=20) as r:
        if json.loads(r.read()).get("ok"):
            gepostet[schl] = {"zeit": W.isoformat()}
            bilder_sichern(gepostet)
            print("Reddit-Text gesendet")


def woche_signale(montag):
    """Lucas 08.11.: Wochenabrechnung Mo–So (Wiener Kalendertage) aller gesendeten Public-Signale."""
    d = statistik()
    F = d["felder"]
    rows = [dict(zip(F, z)) for z in d["zeilen"] if z[1] == "public"]
    bis = montag + timedelta(days=7)
    sig = [{"zeit": r["zeit"], "spiel": r["titel"], "auswahl": r["auswahl"], "quote": r["quote"], "r": r["r"], "w": r["w"]}
           for r in rows if montag <= datetime.fromisoformat(r["zeit"] + "+00:00").astimezone(WIEN).date() < bis]
    return sig


def woche():
    montag = (W - timedelta(days=7)).date()
    montag -= timedelta(days=montag.weekday())
    sig = woche_signale(montag)
    if not sig:
        return None
    ab = [s for s in sig if s["r"] is not None and not (s["r"] == 0 and s["w"] != 1)]
    gew = sum(1 for s in ab if s["w"] == 1)
    ein = sum(s["r"] for s in ab)
    so = montag + timedelta(days=6)
    yld = str(round(100 * abs(ein) / max(1, len(ab)), 1)).replace(".", ",")
    zeile = (f"{gew} von {len(ab)} Signalen getroffen, {'+' if ein >= 0 else '−'}{grafik.q2(abs(ein))} Einheiten, Yield {'+' if ein >= 0 else '−'}{yld} %. "
             "Jedes Signal mit 1 Einheit zur Quote im Moment des Posts – auch die verlorenen zählen.")
    tg = f"📊 <b>Die Woche im Kanal</b> · {montag.day}.–{so.day}. {grafik.MONATE[so.month - 1]}\n\n{zeile}"
    ig = (f"Die Woche im Kanal ({montag.day}.–{so.day}. {grafik.MONATE[so.month - 1]}): {zeile}\n\n"
          "Die Signale kommen live im Telegram-Kanal: t.me/c0c0bet (Link in Bio)\n\n"
          "18+ · Keine Wettempfehlung · Glücksspiel kann süchtig machen.\n\n" + TAGS)
    return grafik.woche(datetime.combine(montag, datetime.min.time()), sig), tg, ig, montag


def telegram_foto(bild: Path, text: str, chat: str) -> bool:
    """Bild mit Text an einen Telegram-Kanal (multipart, ohne Zusatzpakete)."""
    tok = os.environ.get("TELEGRAM_TOKEN", "").strip()
    if not tok or not chat:
        print("Telegram: Token/Chat fehlt — nichts gesendet")
        return False
    grenze = "----geldradar" + "".join(random.choices(string.ascii_lowercase, k=12))
    teile = []
    for k, v in (("chat_id", chat), ("caption", text), ("parse_mode", "HTML")):
        teile.append(f"--{grenze}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    teile.append(f"--{grenze}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{bild.name}\"\r\n"
                 "Content-Type: image/jpeg\r\n\r\n".encode() + bild.read_bytes() + b"\r\n")
    teile.append(f"--{grenze}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendPhoto", data=b"".join(teile),
                                 headers={"Content-Type": f"multipart/form-data; boundary={grenze}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            ok = json.loads(r.read()).get("ok")
    except urllib.error.HTTPError as ex:
        print("Telegram-Fehler:", ex.code, ex.read()[:300])
        return False
    print("Telegram:", "gesendet" if ok else "nicht ok")
    return bool(ok)


def woche_posten(gepostet, chat, nur_tg=False):
    w = woche()
    if not w:
        print("keine Signale in der Vorwoche")
        return None
    html, tg, ig, montag = w
    bild = ARBEIT / f"woche-{montag:%Y%m%d}.jpg"
    grafik.rendern(html, bild)
    schl = f"wocheTg|{montag}|{chat}"
    if gepostet.get(schl) and not os.environ.get("ERZWINGEN"):
        print("Woche schon im Kanal:", gepostet[schl])
    elif os.environ.get("TROCKEN"):
        print("TROCKEN — Woche:", tg)
    elif telegram_foto(bild, tg, chat):
        gepostet[schl] = {"zeit": W.isoformat()}
        bilder_sichern(gepostet)
    return None if nur_tg else (html, ig)


def abend():
    heute = W.strftime("%Y-%m-%d")
    for _ in range(12):                        # die Datei entsteht im ersten Seitenbau ab 17:00 — notfalls kurz warten
        try:
            t = hol(f"{SEITE}ig_top3.json?t={int(time.time())}")
            if t.get("tag") == heute:
                break
        except Exception:  # noqa: BLE001
            t = {}
        time.sleep(60)
    else:
        return None
    sp = t.get("spiele") or []
    if not sp:
        return False                           # 11.11.: Datei von heute, aber kein Spiel → bewusst nichts (Wächter hört auf)
    for s in sp:
        s["liga"] = re.sub(r"^UEFA |^English Sky Bet ", "", str(s.get("liga") or ""))
    html = grafik.geld_drei(sp, f"{grafik.TAGE[W.weekday()]}, {W.day}. {grafik.MONATE[W.month - 1]} · heute Abend")
    zeilen = "\n".join(f"{i}. {s['heim']} – {s['gast']}: {s['anteil']:.0f} % des Geldes auf "
                       f"{s['heim'] if s['seite'] == 'heim' else s['gast'] if s['seite'] == 'gast' else 'Remis'}, "
                       f"die Quote {grafik.q2(s['quote'])} erwartet {s['impl']:.0f} %" for i, s in enumerate(sp, 1))
    text = ("Wo das Geld heute Abend liegt – die drei Spiele, bei denen das Geld am weitesten über der Quote liegt:\n\n"
            f"{zeilen}\n\nZusammen aus Betfair, Polymarket und Stake. Ob das trägt, messen wir mit – Ergebnis gibt's hier.\n\n"
            "Live-Signale im Telegram-Kanal: t.me/c0c0bet (Link in Bio)\n\n"
            "18+ · Keine Wettempfehlung · Glücksspiel kann süchtig machen.\n\n" + TAGS)
    return html, text


def _veroeffentlichen(gepostet, schluessel, html, text, story=False):
    if not IG_AN:
        print("Instagram ist aus —", schluessel)
        if not os.environ.get("TROCKEN"):
            gepostet[schluessel] = {"zeit": W.isoformat(), "igAus": True}     # erledigt, damit der Wächter nicht nachhilft
            bilder_sichern(gepostet)
        return
    datei = f"{schluessel.split('|')[0]}-{W:%Y%m%d-%H%M}.jpg"
    grafik.rendern(html, ARBEIT / datei, 1920 if story else 1350)
    print(text)
    if os.environ.get("TROCKEN"):
        gepostet[f"trocken|{datei}"] = W.isoformat()
        bilder_sichern(gepostet)
        print("TROCKEN — Bild:", RAW.format(repo=REPO, datei=datei))
        return
    bilder_sichern(gepostet)
    url = RAW.format(repo=REPO, datei=datei)
    for _ in range(10):                        # bis raw.githubusercontent.com das Bild ausliefert
        try:
            urllib.request.urlopen(url, timeout=20).read(10)
            break
        except Exception:  # noqa: BLE001
            time.sleep(6)
    import ig_api
    host, _konto = ig_api.host_finden(os.environ["IG_USER_ID"])
    mid = ig_api.posten(host, os.environ["IG_USER_ID"], url, text, story=story)
    gepostet[schluessel] = {"zeit": W.isoformat(), "id": mid, "bild": datei}
    bilder_sichern(gepostet)


def _wal_x(w, ergebnis=None, endstand=None):
    """Karte + Text auf X (Entwurf: Testkanal). False bei Fehler → nächster Lauf versucht es wieder."""
    import x_grafik
    import x_post
    bild, t = ARBEIT.parent / "xwaltag.jpg", x_grafik.wal_tag_text(w, ergebnis, endstand)
    ARBEIT.parent.mkdir(parents=True, exist_ok=True)
    grafik.rendern(x_grafik.wal_tag(w, ergebnis, endstand), bild, 675, 1200, 2)
    print(t)
    if os.environ.get("TROCKEN"):
        return False
    return x_post.bild_posten(bild, t, lambda b, tx: telegram_foto(b, tx, os.environ.get("TELEGRAM_TEST_CHAT_ID", "").strip()))


def wal_abend(gepostet):
    import wal
    w = wal.auswahl(daten(), JETZT)
    if w and not IG_AN and w["k"] == "remis":
        w = None                               # RM1: nichts auf Remis
    if not w:
        print("kein Wal heute (ab $10k, Fußball, Anpfiff in 5 h, Betfair-Spiel)")
        alt = gepostet.get(f"wal|{W:%Y-%m-%d}") or {}
        gepostet[f"wal|{W:%Y-%m-%d}"] = {"zeit": W.isoformat(), "keiner": True, "versuche": int(alt.get("versuche") or 1) + (1 if alt else 0)}
        if not os.environ.get("TROCKEN"):
            bilder_sichern(gepostet)
        return
    print("Wal:", json.dumps(w, ensure_ascii=False))
    if not IG_AN:
        if _wal_x(w):
            gepostet[f"wal|{W:%Y-%m-%d}"] = {"zeit": W.isoformat(), "aufX": True, "wal": w}
            bilder_sichern(gepostet)
        return
    # 07.11.: der Wal ist jetzt ein Feed-Post (der Rückblick wurde zur Story) — mit Text
    plus = round(w["usd"] / w["preis"] - w["usd"])
    usd = lambda v: "$" + f"{round(v):,}".replace(",", ".")
    text = (f"🐋 Wal des Tages: {usd(w['usd'])} auf {w['seite']} – {w['spiel']}, heute {_uhr(w['anpfiff'])} Uhr ({w['liga']}).\n\n"
            f"Geht es auf, kommen {usd(plus)} dazu. Sonst sind {usd(w['usd'])} weg. Auflösung morgen früh in der Story.\n\n"
            + ("⭐ Das Wallet gehört zu den besten Fußball-Wallets auf Polymarket.\n\n" if w.get("bewiesen") else "")
            + f"Öffentlich einsehbar auf Polymarket (Wallet {w['wallet'][:6]}…{w['wallet'][-4:]}).\n\n"
            "Mehr Geldflüsse live im Telegram-Kanal: t.me/c0c0bet (Link in Bio)\n\n"
            "18+ · Keine Wettempfehlung · Glücksspiel kann süchtig machen.\n\n" + TAGS)
    _veroeffentlichen(gepostet, f"wal|{W:%Y-%m-%d}", grafik.wal_feed(w), text)
    if gepostet.get(f"wal|{W:%Y-%m-%d}"):
        gepostet[f"wal|{W:%Y-%m-%d}"]["wal"] = w
        bilder_sichern(gepostet)
    pr = wal.profi(daten(), JETZT, w)
    if pr and not gepostet.get(f"profi|{W:%Y-%m-%d}"):
        pr["profi"] = True
        print("Profi:", json.dumps(pr, ensure_ascii=False))
        _veroeffentlichen(gepostet, f"profi|{W:%Y-%m-%d}", grafik.wal_story(pr), f"Profi des Abends: ${pr['usd']:,} auf {pr['seite']}", story=True)
        if gepostet.get(f"profi|{W:%Y-%m-%d}"):
            gepostet[f"profi|{W:%Y-%m-%d}"]["wal"] = pr
            bilder_sichern(gepostet)


def wal_aufloesung(gepostet):
    import wal
    gestern = (W - timedelta(days=1)).strftime("%Y-%m-%d")
    for art in ("wal", "profi"):
        alt = (gepostet.get(f"{art}|{gestern}") or {}).get("wal")
        if not alt or gepostet.get(f"{art}Aufl|{gestern}"):
            continue
        er = wal.ergebnis(daten(), alt)
        if not er:
            print(f"{art} von gestern: noch kein Endstand")
            continue
        ergebnis, endstand = er
        if not IG_AN:                          # nur auflösen, was am Vorabend auch auf X stand
            if (gepostet.get(f"{art}|{gestern}") or {}).get("aufX") and _wal_x(alt, ergebnis, endstand):
                gepostet[f"{art}Aufl|{gestern}"] = {"zeit": W.isoformat(), "aufX": True}
                bilder_sichern(gepostet)
            continue
        _veroeffentlichen(gepostet, f"{art}Aufl|{gestern}", grafik.wal_story({**alt, "endstand": endstand}, ergebnis),
                          f"Auflösung {art}: {ergebnis} ({endstand})", story=True)


# ── Cocobet auf X: Bilder (Lucas 10.11. 12:48) ───────────────────────────────────────────────────────────────
# „How the money moved" (Phasenband eines beendeten Spiels, höchstens 2 am Tag) und „Smart money split" (eindeutiger
# Wal ab $20k, höchstens 1 am Tag). Entwurf: Foto in den Testkanal; mit X_LIVE=1 echt auf X.
def report_woche(gepostet):
    """Lucas 16.11.: montags der Wochen-Report „Where the money went" — X-Bild (englisch) + Instagram-Story (deutsch).
    Daten: site/report.json, Zeitraum 7t (Mo–So der Vorwoche). Je Kanal ein eigener Schlüssel, nichts doppelt."""
    import report_grafik as R
    import x_post
    tag = f"{W:%Y-%m-%d}"
    if W.weekday() != 0 or (f"xreport|{tag}" in gepostet and f"report|{tag}" in gepostet):
        return
    try:
        z = (hol(f"{SEITE}report.json?t={int(time.time())}").get("zeitraeume") or [{}])[0]
    except Exception as exc:  # noqa: BLE001
        print(f"report: report.json nicht lesbar ({exc})")
        return
    if z.get("id") != "7t" or z.get("bis") != f"{W - timedelta(days=1):%Y-%m-%d}" or not R.brauchbar(z):
        print("report: Zeitraum nicht aktuell oder leer —", z.get("id"), z.get("bis"))
        return
    if f"xreport|{tag}" not in gepostet:
        bild = ARBEIT.parent / "xreport.jpg"
        ARBEIT.parent.mkdir(parents=True, exist_ok=True)
        grafik.rendern(R.x_bild(z), bild, 675, 1200, 2)
        t = R.x_text(z)
        print(t)
        chat = os.environ.get("TELEGRAM_TEST_CHAT_ID", "").strip()
        if not os.environ.get("TROCKEN") and x_post.bild_posten(bild, t, lambda b, tx: telegram_foto(b, tx, chat)):
            gepostet[f"xreport|{tag}"] = W.isoformat()
            bilder_sichern(gepostet)
    if f"report|{tag}" not in gepostet:
        _veroeffentlichen(gepostet, f"report|{tag}", R.story(z), "Wohin das Geld letzte Woche floss", story=True)


def x_bilder(gepostet):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import x_grafik
    import x_post
    d = daten()
    tag = f"{W:%Y-%m-%d}"
    chat = os.environ.get("TELEGRAM_TEST_CHAT_ID", "").strip()
    foto = lambda bild, text: telegram_foto(bild, text, chat)  # noqa: E731
    n_band = sum(1 for k in gepostet if k.startswith("xband|") and str(gepostet[k]).startswith(tag))
    # 11.11. (Lucas: „das ist ja alles schon passiert — haben wir dazu ein Signal gepostet? Sonst ist das komisch"):
    # das Band nur für Spiele, zu denen vorher ein Signal auf X oder im Public-Kanal kam (site/x_signale.json aus push.py).
    # Datei nicht lesbar → kein Band (lieber nichts als ein Nachbericht ohne Vorbericht).
    try:
        signale = hol(f"{SEITE}x_signale.json?t={int(time.time())}").get("spiele") or {}
    except Exception as exc:  # noqa: BLE001
        print(f"x: x_signale nicht lesbar ({exc}) — kein Band")
        signale = None
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s or "").lower())[:14]  # noqa: E731  = public._norm
    if n_band < 2 and signale is not None:
        kand = []
        for sid, Z in (d.get("phasen") or {}).items():
            m = (d.get("phasenMeta") or {}).get(sid) or {}
            ko = m.get("anpfiff") and datetime.fromisoformat(str(m["anpfiff"]).replace("Z", "+00:00"))
            if not m.get("ft") or not ko or JETZT - ko > timedelta(hours=5) or f"xband|{sid}" in gepostet or len(Z) < 8:
                continue
            sig = signale.get(norm(f"{m.get('heim')} – {m.get('gast')}"))
            if not sig or not sig.get("zeit"):
                continue
            t = x_grafik.band_text_signal(m, Z, sig)
            if x_post._gewicht(t) > 280:
                t = t.split(" Not every signal")[0]
            kand.append((x_grafik.band_score(m, Z), sid, m, Z, t, sig))
        if kand:
            _, sid, m, Z, t, sig = max(kand, key=lambda k: k[0])
            bild = ARBEIT.parent / f"xband-{sid}.jpg"
            ARBEIT.parent.mkdir(parents=True, exist_ok=True)
            grafik.rendern(x_grafik.band(m, Z, sig), bild, 675, 1200, 2)
            print(t)
            if not os.environ.get("TROCKEN") and x_post.bild_posten(bild, t, foto):
                gepostet[f"xband|{sid}"] = W.isoformat()
        else:
            print("x: kein Spiel mit Signal und Geschichte fürs Band")
    # 11.11. (Lucas „Vorschau wie Insta-Abend"): einmal am Tag ab 17 Uhr „Where the money is tonight" — der Blick nach
    # vorn zu den Rückblicken. Daten = ig_top3.json (dieselben drei Spiele wie Instagram), nur Spiele vor Anpfiff.
    if W.hour >= 17 and f"xvor|{tag}" not in gepostet:
        try:
            v = hol(f"{SEITE}ig_top3.json?t={int(time.time())}")
        except Exception as exc:  # noqa: BLE001
            print(f"x: ig_top3 nicht lesbar ({exc})")
            v = {}
        sp = [x for x in (v.get("spiele") or []) if v.get("tag") == tag and x.get("anpfiff")
              and datetime.fromisoformat(str(x["anpfiff"]).replace("Z", "+00:00")) > JETZT]
        if len(sp) >= 2:
            for x in sp:
                x["liga"] = re.sub(r"^UEFA |^English Sky Bet ", "", str(x.get("liga") or ""))
            t = x_grafik.vorschau_text(sp)
            while x_post._gewicht(t) > 280 and len(sp) > 2:
                sp = sp[:-1]
                t = x_grafik.vorschau_text(sp)
            bild = ARBEIT.parent / "xvor.jpg"
            ARBEIT.parent.mkdir(parents=True, exist_ok=True)
            grafik.rendern(x_grafik.vorschau(sp, f"{W:%A, %d %B}"), bild, 675, 1200, 2)
            print(t)
            if not os.environ.get("TROCKEN") and x_post.bild_posten(bild, t, foto):
                gepostet[f"xvor|{tag}"] = W.isoformat()
        else:
            print("x: Vorschau — weniger als 2 Spiele vor Anpfiff in ig_top3")
    if not any(k.startswith("xwal|") and str(gepostet[k]).startswith(tag) for k in gepostet):
        G = {}
        for o in (d.get("poly") or {}).get("setzen") or []:
            g = G.setdefault(o["markt"], {"spiel": o.get("spiel"), "anpfiff": o.get("anpfiff"), "sport": o.get("sport"), "s": {}})
            x = g["s"].setdefault(o.get("seite"), {"name": o.get("seite"), "usd": 0, "wallets": []})
            x["usd"] += o.get("usd") or 0
            x["wallets"].append((str(o.get("wallet"))[2:6], o.get("usd") or 0, o.get("clv") or 0))
        best = None
        for key, g in G.items():
            S = sorted(g["s"].values(), key=lambda v: -v["usd"])
            ges = sum(v["usd"] for v in S) or 1
            gegen = max([w[1] for v in S[1:] for w in v["wallets"]] + [0])
            anteil = S[0]["usd"] / ges
            if S[0]["usd"] >= 20000 and anteil >= 0.75 and gegen < 5000 and f"xwal|{key}" not in gepostet:
                if not best or S[0]["usd"] > best[1]["seiten"][0]["usd"]:
                    best = (key, {**g, "seiten": S, "klar": True, "anteil": anteil})
        if best:
            key, g = best
            bild = ARBEIT.parent / "xwal.jpg"
            grafik.rendern(x_grafik.wal(g), bild, 675, 1200, 2)
            s0 = g["seiten"][0]
            t = (f"🐋 Smart money split: {g['spiel']}\n\nProven Polymarket wallets have ${s0['usd'] / 1000:.0f}k on {s0['name']} – "
                 f"{g['anteil'] * 100:.0f}% of all proven money in this market.")
            print(t)
            if not os.environ.get("TROCKEN") and x_post.bild_posten(bild, t, foto):
                gepostet[f"xwal|{key}"] = W.isoformat()
        else:
            print("x: kein eindeutiger Wal ab $20k")
    bilder_sichern(gepostet)


def main(modus):
    gepostet = bilder_zweig()
    if modus == "x_test":                       # 10.11.: Schlüssel prüfen, nur lesend
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import x_post
        return 0 if x_post.pruefen() else 1
    if modus == "x_bilder":
        try:
            report_woche(gepostet)
        except Exception as ex:  # noqa: BLE001 — der Report darf die X-Bilder nicht reißen
            print("Wochen-Report fehlgeschlagen:", ex)
        x_bilder(gepostet)
        # 11.11.: Zeitstempel für den Wächter (nachhilfe.py) — GitHub verschluckt geplante Läufe
        if not os.environ.get("TROCKEN"):
            gepostet["_xLauf"] = datetime.now(timezone.utc).isoformat()
            bilder_sichern(gepostet)
        return 0
    if modus == "woche_test":                   # Lucas 08.11.: Wochenabrechnung erst in den Testkanal
        global W
        if os.environ.get("WOCHE_AB"):
            W = datetime.fromisoformat(os.environ["WOCHE_AB"]).replace(tzinfo=WIEN)
        woche_posten(gepostet, os.environ.get("TELEGRAM_TEST_CHAT_ID", "").strip(), nur_tg=True)
        return 0
    if modus == "monat_x":
        # Lucas 03.12. 09:10: Monatsrückblick auch auf X — englische Grafik + MONAT_TEXT, je Monat einmal
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import x_post
        vor = (W.replace(day=1) - timedelta(days=1))
        d = statistik()
        F = d["felder"]
        sig = [{"zeit": r["zeit"], "spiel": r["titel"], "auswahl": r["auswahl"], "quote": r["quote"], "r": r["r"], "w": r["w"],
                "live": r.get("live")} for r in (dict(zip(F, z)) for z in d["zeilen"] if z[1] == "public")
               if (lambda t: (t.year, t.month) == (vor.year, vor.month))(datetime.fromisoformat(r["zeit"] + "+00:00").astimezone(WIEN))]
        bild = ARBEIT / f"monat-{vor:%Y%m}-en.jpg"
        bild.parent.mkdir(parents=True, exist_ok=True)
        grafik.rendern(grafik.monat(vor.year, vor.month, sig, en=True), bild)
        schl = f"monatX|{vor:%Y-%m}"
        if gepostet.get(schl) and not os.environ.get("ERZWINGEN"):
            print("Monat schon auf X:", gepostet[schl])
            return 0
        if os.environ.get("TROCKEN"):
            print(f"TROCKEN — X-Monat {vor:%Y-%m}: {len(sig)} Signale")
            return 0
        chat = os.environ.get("TELEGRAM_TEST_CHAT_ID", "").strip()
        ok = x_post.bild_posten(bild, os.environ.get("MONAT_TEXT", "").strip(), lambda b, t: telegram_foto(b, t, chat))
        print("X-Monat:", "gepostet" if ok and x_post._live() else "Entwurf" if ok else "Fehler")
        if ok and x_post._live():
            gepostet[schl] = {"zeit": W.isoformat()}
            bilder_sichern(gepostet)
        return 0 if ok else 1
    if modus == "monat_ig":
        # Lucas 01.12. 09:44: derselbe Monatsrückblick auf Instagram — Feed-Post mit Text (MONAT_TEXT, ohne HTML) + Story
        vor = (W.replace(day=1) - timedelta(days=1))
        d = statistik()
        F = d["felder"]
        sig = [{"zeit": r["zeit"], "spiel": r["titel"], "auswahl": r["auswahl"], "quote": r["quote"], "r": r["r"], "w": r["w"],
                "live": r.get("live")} for r in (dict(zip(F, z)) for z in d["zeilen"] if z[1] == "public")
               if (lambda t: (t.year, t.month) == (vor.year, vor.month))(datetime.fromisoformat(r["zeit"] + "+00:00").astimezone(WIEN))]
        html_m = grafik.monat(vor.year, vor.month, sig)
        text = re.sub(r"<[^>]+>", "", os.environ.get("MONAT_TEXT", "")).strip()
        text = (text + "\n\nDie Signale kommen live im Telegram-Kanal: t.me/c0c0bet (Link in Bio)\n\n"
                "18+ · Keine Wettempfehlung · Glücksspiel kann süchtig machen.\n\n" + TAGS)
        k_feed, k_story = f"monatIg|{vor:%Y-%m}", f"monatStory|{vor:%Y-%m}"
        erz = os.environ.get("ERZWINGEN")
        if not gepostet.get(k_feed) or erz:
            _veroeffentlichen(gepostet, k_feed, html_m, text)
        else:
            print("Monat schon im Feed:", gepostet[k_feed])
        if not gepostet.get(k_story) or erz:
            roh = ARBEIT.parent / "monat-feed.jpg"
            roh.parent.mkdir(parents=True, exist_ok=True)
            grafik.rendern(html_m, roh)
            _veroeffentlichen(gepostet, k_story, grafik.story_huelle(roh), "", story=True)
        else:
            print("Monat schon in der Story:", gepostet[k_story])
        return 0
    if modus in ("monat", "monat_test"):
        # Lucas 01.12. 09:39: Monatsrückblick in den Public-Kanal — erst das Bild, danach der Text (MONAT_TEXT, von Lucas
        # freigegeben). monat_test → Testkanal. Je Monat und Kanal nur einmal.
        vor = (W.replace(day=1) - timedelta(days=1))
        d = statistik()
        F = d["felder"]
        rows = [dict(zip(F, z)) for z in d["zeilen"] if z[1] == "public"]
        sig = [{"zeit": r["zeit"], "spiel": r["titel"], "auswahl": r["auswahl"], "quote": r["quote"], "r": r["r"], "w": r["w"],
                "live": r.get("live")} for r in rows
               if (lambda t: (t.year, t.month) == (vor.year, vor.month))(datetime.fromisoformat(r["zeit"] + "+00:00").astimezone(WIEN))]
        bild = ARBEIT / f"monat-{vor:%Y%m}.jpg"
        bild.parent.mkdir(parents=True, exist_ok=True)
        grafik.rendern(grafik.monat(vor.year, vor.month, sig), bild)
        chat = os.environ.get("TELEGRAM_TEST_CHAT_ID" if modus == "monat_test" else "PUBLIC_CHAT_ID", "").strip()
        text = os.environ.get("MONAT_TEXT", "").strip()
        schl = f"monatTg|{vor:%Y-%m}|{chat}"
        if gepostet.get(schl) and not os.environ.get("ERZWINGEN"):
            print("Monat schon im Kanal:", gepostet[schl])
            return 0
        if os.environ.get("TROCKEN"):
            print(f"TROCKEN — Monat {vor:%Y-%m}: {len(sig)} Signale, Text {len(text)} Zeichen")
            return 0
        if not telegram_foto(bild, "", chat):
            return 1
        if text:
            tok = os.environ.get("TELEGRAM_TOKEN", "").strip()
            body = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}).encode()
            with urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", body, timeout=20) as r:
                print("Text:", "gesendet" if json.loads(r.read()).get("ok") else "nicht ok")
        gepostet[schl] = {"zeit": W.isoformat()}
        bilder_sichern(gepostet)
        return 0
    if modus == "reddit":                       # nur der Reddit-Text, ohne Instagram
        reddit_senden(gepostet)
        return 0
    if modus == "wal":
        if W.hour < 17 and not os.environ.get("TROCKEN"):
            # 31.12.: verspätete GitHub-Läufe (0:28, 2:42) verbrauchten beide Versuche des Tages — am 22. und 29.12. kein Wal
            print("Wal: erst ab 17 Uhr")
            return 0
        # 07.11. (Lucas „Ja"): kein Wal um 18:13 → zweiter Versuch ab 19:00; erst nach zwei leeren Läufen ist der Tag erledigt
        g = gepostet.get(f"wal|{W:%Y-%m-%d}") or {}
        if g and not (g.get("keiner") and int(g.get("versuche") or 1) < 2) and not os.environ.get("ERZWINGEN"):
            print("Wal heute schon erledigt")
            return 0
        wal_abend(gepostet)
        return 0
    schluessel = f"{modus}|{W:%Y-%m-%d}"
    if not (gepostet.get(schluessel) and not os.environ.get("ERZWINGEN")):
        r = morgen() if modus == "morgen" else abend()
        if modus == "morgen" and W.weekday() == 0:
            # Lucas 08.11.: montags statt „Gestern im Kanal" die Wochenabrechnung — Public-Kanal + Instagram-Story
            wk = woche_posten(gepostet, os.environ.get("PUBLIC_CHAT_ID", "").strip())
            if wk:
                _veroeffentlichen(gepostet, schluessel, wk[0], wk[1], story=True)
                r = None
        if r and modus == "morgen":
            # 07.11. (Instagram stufte die Rückblicke vom 04./05.11. als „anzüglich" ein): Rückblick als Story
            roh = ARBEIT.parent / "rueckblick-feed.jpg"
            grafik.rendern(r[0], roh)
            _veroeffentlichen(gepostet, schluessel, grafik.story_huelle(roh), r[1], story=True)
        elif r:
            _veroeffentlichen(gepostet, schluessel, *r)
        else:
            print("nichts zu posten")
            if r is False and not os.environ.get("TROCKEN"):
                gepostet[schluessel] = {"keiner": True, "zeit": datetime.now(timezone.utc).isoformat()}
                bilder_sichern(gepostet)
    else:
        print("heute schon gepostet:", gepostet[schluessel])
    if modus in ("abend", "reddit"):
        try:
            reddit_senden(gepostet)
        except Exception as ex:  # noqa: BLE001 — darf den Abendpost nicht reißen
            print("Reddit-Text fehlgeschlagen:", ex)
    if modus == "morgen":
        try:
            wal_aufloesung(gepostet)
        except Exception as ex:  # noqa: BLE001 — die Story darf den Morgenpost nicht reißen
            print("Wal-Auflösung fehlgeschlagen:", ex)
            raise
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "morgen"))
