"""esport_tier1.py — Tier-1-Teams im E-Sport zählen wie die Top-5-Ligen im Fußball (Regel R47, 02.12.2026).

Lucas 02.12.: „Furia gegen Ninjas in Pyjamas, Legacy gegen Natus Vincere, Vitality gegen G2, Spirit gegen Astralis —
das sind doch alles Top-Teams … wie wenn wir Champions League oder Premier League erfassen würden. Nicht rausnehmen,
aber in die Kategorie Top 5 geben." Statistik bis 02.12.: Poly-Dauerzufluss auf ein Tier-1-Team live +3,4 % (126)
gegen +17,7 % (160) auf andere Teams, vor Anpfiff −4,3 % (120) gegen +16,8 % (123) — wie im Fußball ist großes Geld
dort schon eingepreist.

Ein Spiel zählt als „Top-5", wenn MINDESTENS EIN Team auf der Liste steht. REIN.
"""
from __future__ import annotations

import re

ESPORT_PRAEFIX = {"cs2", "csgo", "dota2", "dota", "lol", "val", "valorant"}
TEAMS = [
    # CS2
    "vitality", "natus vincere", "navi", "spirit", "furia", "faze", "g2", "mouz", "falcons", "astralis", "the ?mongolz",
    "aurora", "heroic", "3dmax", "liquid", "virtus\\.?pro", "pain", "eternal fire", "complexity", "gamerlegion",
    "ninjas in pyjamas", "nip", "legacy", "fnatic", "ence", "big(?= vs | –|$)", "mibr", "tyloo",
    # Dota 2
    "tundra", "gaimin gladiators", "xtreme gaming", "parivision", "betboom", "og", "nigma", "talon", "heroic",
    # LoL
    "t1", "gen\\.?g", "hanwha life", "hle", "kt rolster", "dplus", "bilibili gaming", "blg", "jd ?gaming", "jdg",
    "anyone'?s legend", "top esports", "tes", "weibo gaming", "karmine corp", "movistar koi", "flyquest", "100 thieves", "cloud9",
    # Valorant
    "sentinels", "paper rex", "prx", "fut esports", "edward gaming", "edg", "drx", "team heretics", "nrg", "leviat[aá]n", "kr[uü] esports",
]
_RX = re.compile(r"(?<![a-z0-9])(?:team )?(?:" + "|".join(TEAMS) + r")(?: esports| gaming| club)?(?![a-z0-9])"
                 r"(?! ?(?:academy|junior|youth|young|rising|blue|fe|female|white|ac)\b)", re.I)   # Nachwuchs-/Zweitteams nicht


def ist_esport_key(key) -> bool:
    return str(key or "").split("-")[0].lower() in ESPORT_PRAEFIX


def tier1(*namen) -> bool:
    """True, wenn einer der Namen (Teams oder Titel wie „Vitality vs G2") ein Tier-1-Team enthält."""
    return any(_RX.search(str(n or "")) for n in namen)
