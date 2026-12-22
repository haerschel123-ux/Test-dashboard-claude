"""Eigene Symbole statt Standard-Emojis in den Discord-Feeds. Kein Test spricht mit Discord.

    python3 -m pytest tests/test_feed_symbole.py -q
"""
import asyncio
import base64
import os
import re
import sys
import zlib

import discord
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from embedded_assets import _EMBEDDED_ASSETS, _FEED_SYMBOLE

KILL = {"type": "kill_pvp", "timestamp": "13:55:27", "killer": "A", "victim": "B", "weapon": "Hunting Knife", "distance": "?",
        "killer_id": "K", "victim_id": "V", "position": "11304.0, 12125.7, 181.2", "killer_position": "11292.2, 12139.8, 182.0"}


@pytest.fixture
def ids(monkeypatch):
    d = {n: 1000 + i for i, n in enumerate(_FEED_SYMBOLE)}
    monkeypatch.setattr(bot, "_SYMBOL_IDS", d)
    return d


def test_bilder_sind_gueltig_und_vollstaendig():
    assert set(bot._SYMBOL_EMOJI.values()) | set(bot._FEED_SYMBOL.values()) == set(_FEED_SYMBOLE)
    assert set(bot.FEED_TYPES) <= set(bot._FEED_SYMBOL)
    for name, b64 in _FEED_SYMBOLE.items():
        roh = base64.b64decode(b64)
        assert roh[:8] == b"\x89PNG\r\n\x1a\n" and len(roh) < 256 * 1024, name
        assert re.fullmatch(r"\w{2,32}", bot._SYMBOL_PRAEFIX + name)


def test_gleiche_zuordnung_wie_im_dashboard():
    js = zlib.decompress(base64.b64decode(_EMBEDDED_ASSETS["app.js"])).decode()
    block = js[js.index("var FEED_ICO = {"):]
    assert dict(re.findall(r'\b(\w+): "(\w+)"', block[:block.index("};")])) == bot._FEED_SYMBOL


def test_ohne_symbole_bleibt_alles_wie_bisher(monkeypatch):
    monkeypatch.setattr(bot, "_SYMBOL_IDS", {})
    e = bot.EmbedBuilder.build(KILL)
    assert bot._mit_symbolen(e, "kill") is e and e.title == "☠️ KILL"


def test_kill_wie_auf_dem_screenshot(ids):
    vorher = bot.EmbedBuilder.build(KILL, {"A": {"position": "11292.2, 12139.8, 182.0"}}, sprache="en")
    e = bot._mit_symbolen(vorher, "kill")
    assert e.title == f"<:bk_aim:{ids['aim']}> KILL"
    orte = [f for f in e.fields if "Location" in f.name]
    assert len(orte) == 2 and all(f.name == f"<:bk_pin:{ids['pin']}> • Location" for f in orte)
    assert e.footer.text == "13:55:27" and str(ids["clock"]) in e.footer.icon_url
    assert vorher.title == "☠️ KILL" and vorher.footer.text.startswith("🕐")          # Original unverändert
    assert [f.value for f in e.fields] == [f.value for f in vorher.fields]
    assert e.description == vorher.description


def test_kein_standard_emoji_bleibt_in_ereignis_feeds(ids):
    em = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FF]")
    basis = {"player": "A", "player_id": "1", "victim": "B", "victim_id": "2", "attacker": "C", "attacker_id": "3", "admin": "D",
             "admin_id": "4", "command": "x", "item": "Fence", "emote": "wave", "cause": "Wolf", "hit_zone": "Torso", "damage": "5",
             "weapon": "M4", "distance": "9", "timestamp": "10:00:00", "position": "1.0, 2.0, 3.0", "sekunden": 5, "gegner": "E",
             "killer": "F", "killer_id": "5", "streak": 3, "channel": "side", "message": "hi", "raw": "x"}
    for typ, key in (("kill_pvp", "kill"), ("suicide", "suicide_death"), ("kill_env", "wolf_death"), ("damage", "player_hit"),
                     ("connect", "connect"), ("disconnect", "disconnect"), ("connecting", "connection_attempt"), ("basebuild", "build"),
                     ("unconscious", "unconscious"), ("conscious", "conscious"), ("emote", "emote"), ("combat_log", "combat_log"),
                     ("rage_quit", "rage_quit"), ("killstreak", "killstreak"), ("admin_action", "admin_action"), ("server_restart", "server_restart")):
        for sprache in ("de", "en"):
            e = bot._mit_symbolen(bot.EmbedBuilder.build(dict(basis, type=typ), sprache=sprache), key)
            text = " ".join([e.title or "", e.footer.text or ""] + [f.name for f in e.fields])
            assert not em.search(text), (typ, text)
            assert e.title.startswith(f"<:bk_{bot._FEED_SYMBOL[key]}:"), typ
            assert not re.search(r"> [\u2190-\u2194]", e.title), e.title


def test_getippte_texte_bleiben(ids):
    e = discord.Embed(title="⚠️ Warnung", description="🔥 mein Spruch 🔥")
    e.add_field(name="Status", value="⏳ ausstehend 🔥")
    e.set_footer(text="📍 meine Notiz")
    n = bot._mit_symbolen(e)
    assert n.title.startswith("<:bk_warn:") and n.description == "🔥 mein Spruch 🔥"
    assert n.fields[0].value.startswith("<:bk_sanduhr:") and n.fields[0].value.endswith("ausstehend 🔥")
    assert n.footer.text == "📍 meine Notiz" and not n.footer.icon_url


def test_laengengrenzen_und_teilweise_geladen(monkeypatch):
    monkeypatch.setattr(bot, "_SYMBOL_IDS", {"pin": 7})
    e = discord.Embed(title="☠️ KILL")
    e.add_field(name="📍 " * 80, value="x")                       # ersetzt wären es weit über 256 Zeichen
    n = bot._mit_symbolen(e, "kill")
    assert n.title == "☠️ KILL" and len(n.fields[0].name) <= 256


class _Client:
    application_id = 42

    def __init__(self, vorhanden=(), fehler=None):
        self.da = [{"name": n, "id": str(i + 1)} for i, n in enumerate(vorhanden)]
        self.fehler, self.posts, self.http = fehler, [], self

    async def request(self, route, **kw):
        if route.method == "GET":
            return {"items": self.da}
        self.posts.append(kw["json"]["name"])
        if self.fehler:
            class R:
                status, reason = self.fehler, "x"
            raise discord.HTTPException(R(), "nein")
        assert kw["json"]["image"].startswith("data:image/png;base64,iVBOR")
        return {"id": str(9000 + len(self.posts))}


@pytest.fixture
def kein_warten(monkeypatch):
    async def sofort(_s):
        return None
    monkeypatch.setattr(bot.asyncio, "sleep", sofort)
    monkeypatch.setattr(bot, "_SYMBOL_IDS", {})


def test_hochladen_nur_was_fehlt(kein_warten):
    c = _Client(vorhanden=["bk_aim", "fremd"])
    assert asyncio.run(bot._symbole_laden(c)) == len(_FEED_SYMBOLE)
    assert len(c.posts) == len(_FEED_SYMBOLE) - 1 and "bk_aim" not in c.posts
    zweiter = _Client(vorhanden=["bk_" + n for n in _FEED_SYMBOLE])
    asyncio.run(bot._symbole_laden(zweiter))
    assert zweiter.posts == []


@pytest.mark.parametrize("status,versuche", [(403, 1), (400, len(_FEED_SYMBOLE))])
def test_fehler_beim_hochladen_kippt_nichts(kein_warten, status, versuche):
    c = _Client(fehler=status)
    asyncio.run(bot._symbole_starten(c))
    assert len(c.posts) == versuche and bot._SYMBOL_IDS == {}
    asyncio.run(bot._symbole_starten(object()))                   # völlig kaputter Client: nur eine Warnung
