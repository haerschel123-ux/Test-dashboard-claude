"""Online-Namen: bleiben bis zum Abmelden, überleben einen Bot-Neustart und kommen auch ohne FTP über den Nitrado-Token.

Der Ablauf entspricht einem echten Konsolen-Log (Namen und Kennungen ersetzt).

    python3 -m pytest tests/test_online_namen.py -q
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot
from log_parser import DayZLogParser
from test_hydrate_api import KOPF, LOGDIR_API, VOLL, _conn

P = 'Player "{0}" (id={0}x= pos=<8675.3, 12807.4, 115.0>)'


def _z(zeit, name, was):
    return f"{zeit} | {P.format(name)}{was}\n"


VOR = KOPF + _z("20:15:22", "Anna", " is connected") + _z("20:16:39", "Ben", " is connected") + _z("20:17:00", "Weg", " is connected") \
    + _z("20:18:00", "Ben", "[HP: 80] hit by Fence with BarbedWireHit") + _z("20:19:00", "Weg", " has been disconnected")


def _altern(parser, minuten):
    for i in parser.player_positions.values():
        i["last_seen"] = (datetime.now(timezone.utc) - timedelta(minutes=minuten)).isoformat()


def test_wer_etwas_tut_faellt_nicht_nach_15_minuten_heraus():
    p = DayZLogParser()
    p.parse_lines(VOR)
    _altern(p, 60)
    assert bot._online_spieler_namen(p.player_positions) == ["Anna", "Ben"]
    p.parse_lines(_z("21:20:00", "Ben", " has been disconnected"))
    assert bot._online_spieler_namen(p.player_positions) == ["Anna"]


@pytest.mark.parametrize("gesamt,erwartet", [(None, ["Anna"]), (1, ["Anna"]), (2, ["Anna", "Spaet"]), (3, ["Anna", "Frueh", "Spaet"]), (9, ["Anna", "Frueh", "Spaet"])])
def test_spielerzahl_holt_zuletzt_gesehene_dazu(gesamt, erwartet):
    vor = lambda m: (datetime.now(timezone.utc) - timedelta(minutes=m)).isoformat()   # noqa: E731
    pos = {"Anna": {"quelle": "connect", "last_seen": vor(50)}, "Frueh": {"quelle": "position", "last_seen": vor(40)},
           "Spaet": {"quelle": "position", "last_seen": vor(20)}}
    assert bot._online_namen(pos, gesamt) == erwartet


@pytest.fixture
def server(monkeypatch, tmp_path):
    def bauen(text, ftp=True):
        c = _conn(monkeypatch, tmp_path, True, text)
        c.data["guild_ids"] = [5]
        monkeypatch.setattr(bot.bot, "_dispatch", _nichts, raising=False)
        monkeypatch.setattr(bot, "_poll_zustand_melden", _zustand)
        c.roster_backfill_done = True
        c.ftp.consecutive_failures, c.ftp.last_error = 0, ""
        c.api.last_error = ""
        if not ftp:
            c.ftp = None
        return c
    return bauen


async def _nichts(*_a, **_k):
    return None


async def _zustand(conn, text):
    conn.poll_zustand = text


def _poll(c, text=None):
    if text is not None:
        c.api.dateien[VOLL] = text
    asyncio.run(bot.bot._poll_connection_sicher(c))
    return sorted(c.parser.player_positions)


def _bot_neustart(c):
    """Alles, was nicht in connections.json steht, ist weg."""
    c.parser = DayZLogParser()
    c.roster_geladen = c.log_gelesen = c.parser_hydrated = False
    c.hydrated_file = c.roster_datei = c.roster_quelle_datei = None
    c.roster_quelle_ts = c.hydrate_versuch_ts = 0.0


def test_bot_neustart_ohne_lesbares_altes_log_behaelt_die_namen(server):
    c = server(VOR)
    _poll(c)
    assert _poll(c, VOR + _z("20:22:51", "Cem", " is connected")) == ["Anna", "Ben", "Cem"] and c.log_gelesen
    assert all("position" not in i for i in c.log_state["roster"]["spieler"].values())      # keine Positionen auf der Platte
    _bot_neustart(c)
    c.api.fehler_bei_aufruf = len(c.api.seeks) + 1                           # der Wiederaufbau aus dem Log scheitert
    neu = c.api.dateien[VOLL] + _z("20:30:48", "Ben", " has been disconnected") + _z("20:32:21", "Dora", " is connected")
    assert _poll(c, neu) == ["Anna", "Cem", "Dora"]


def test_nach_langer_pause_oder_anderer_datei_gilt_der_alte_stand_nicht(server):
    c = server(VOR)
    _poll(c)
    c.log_state["roster"] = {"datei": VOLL, "spieler": {"Geist": {"id": "g", "quelle": "connect", "last_seen": datetime.now(timezone.utc).isoformat()}}}
    c.log_state["last_poll_ts"] -= 3600
    _bot_neustart(c)
    assert "Geist" not in _poll(c)


def test_server_neustart_leert_die_liste_und_fuellt_sie_neu(server):
    c = server(VOR)
    _poll(c)
    assert _poll(c) == ["Anna", "Ben"]
    neu = f"{LOGDIR_API}/DayZServer_PS4_x64_2026-10-31_14-02-28.ADM"
    c.api.dateien[VOLL] += _z("21:14:29", "Anna", " has been disconnected") + _z("21:14:29", "Ben", " has been disconnected")
    c.api.dateien[neu] = KOPF
    assert _poll(c) == []
    c.api.dateien[neu] += _z("21:20:05", "Ben", " is connected")
    assert _poll(c) == ["Ben"]


def test_namen_kommen_auch_ohne_ftp(server):
    c = server(VOR, ftp=False)
    assert bot._log_zugang(c)
    _poll(c)
    assert _poll(c) == ["Anna", "Ben"] and not c.poll_zustand and bot._namen_problem(c) is None


def test_lesefehler_beim_wiederaufbau_wird_schnell_wiederholt(server):
    c = server(VOR)
    c.api.fehler_bei_aufruf = 1
    _poll(c)
    rest = c.hydrate_versuch_ts + bot._HYDRATE_WIEDERHOLUNG - bot.time.time()
    assert 0 < rest <= 31
