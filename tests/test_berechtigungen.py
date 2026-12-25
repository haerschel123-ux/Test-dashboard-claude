"""Berechtigungen: jeder geprüfte Befehl ist vergebbar, wirkungslose Einträge werden erkannt.

    python3 -m pytest tests/test_berechtigungen.py -q
"""
import asyncio
import os
import re
import sys
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import bot

NICHT_DA = bot.discord.NotFound(MagicMock(status=404, reason="x"), "x")


def test_jeder_gepruefte_befehl_ist_vergebbar():
    with open(os.path.join(REPO, "bot.py"), encoding="utf-8") as f:
        src = f.read()
    geprueft = set(re.findall(r'_subcmd_allowed\(interaction, "(\w+)"', src))
    assert len(geprueft) > 50 and geprueft <= bot._SUBCMD_KEYS


def _guild(mitglieder=(), rollen=(), nachfrage=NICHT_DA):
    async def fetch_member(uid):
        if isinstance(nachfrage, Exception):
            raise nachfrage
        return nachfrage
    return NS(get_member=lambda i: "anna" if i in mitglieder else None, fetch_member=fetch_member,
              get_role=lambda i: NS(name="Admins") if i in rollen else None)


@pytest.mark.parametrize("guilds,ziel,erwartet", [
    ({1: _guild([7])}, "user:7", ("anna", False)),
    ({1: _guild(), 2: _guild([7])}, "user:7", ("anna", False)),               # nur auf dem zweiten Discord-Server
    ({1: _guild(nachfrage="anna")}, "user:7", ("anna", False)),               # nur der Zwischenspeicher war lueckenhaft
    ({1: _guild()}, "user:7", ("altes_konto", True)),
    ({1: _guild(nachfrage=OSError())}, "user:7", (None, False)),              # Discord weg: keine falsche Warnung
    ({1: _guild(), 2: None}, "user:7", (None, False)),                        # ein Discord-Server unbekannt: dito
    ({1: _guild(rollen=[9])}, "role:9", ("Admins", False)),
    ({1: _guild()}, "role:9", (None, True)),
])
def test_wirkungslose_eintraege(monkeypatch, guilds, ziel, erwartet):
    async def fetch_user(uid):
        return "altes_konto"
    monkeypatch.setattr(bot.bot, "get_guild", lambda i: guilds.get(i), raising=False)
    monkeypatch.setattr(bot.bot, "fetch_user", fetch_user, raising=False)
    r = asyncio.run(bot._perm_ziel(NS(guild_ids=list(guilds)), ziel))
    assert (r["name"], r["fehlt"]) == erwartet
