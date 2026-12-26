"""Auto-Aufgabe „Online-Liste posten“: bleibt nicht mehr stumm, wenn Namen fehlen, der Channel wechselt oder Rechte fehlen.

    python3 -m pytest tests/test_online_liste_aufgabe.py -q
"""
import asyncio
import json
import os
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from aiohttp.test_utils import make_mocked_request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot


class Kanal:
    def __init__(self, rechte=True):
        self.rechte, self.posts, self.guild = rechte, {}, NS(me=1)

    def permissions_for(self, _m):
        return NS(view_channel=True, send_messages=self.rechte, embed_links=True)

    async def send(self, embed=None, **_k):
        if not self.rechte:
            raise bot.discord.Forbidden(MagicMock(status=403, reason="x"), "Missing Access")
        m = NS(id=len(self.posts) + 1, embed=embed)

        async def edit(embed=None):
            m.embed = embed
        m.edit = edit
        self.posts[m.id] = m
        return m

    async def fetch_message(self, i):
        if i not in self.posts:
            raise bot.discord.NotFound(MagicMock(status=404, reason="x"), "x")
        return self.posts[i]


@pytest.fixture
def welt(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "connections.json").write_text(json.dumps({"1000": {
        "service_id": "1000", "nitrado_token": "x", "owner_discord_id": "1", "name": "S"}}))
    reg = bot.ConnectionRegistry()
    reg.load()
    monkeypatch.setattr(bot, "connections", reg)
    monkeypatch.setattr(bot, "_SESS_STORE", {})
    monkeypatch.setattr(bot, "_DASH_RATE_LIMIT_MAX_SECONDS", 0)
    w = NS(conn=reg._conns["1000"], kanaele={8: Kanal(), 9: Kanal()}, online=3, namen=[])
    w.botti = bot.DayZBot.__new__(bot.DayZBot)

    async def kanal(i):
        return w.kanaele.get(i)

    async def nichts(_c):
        return None

    async def zahl(_c):
        return w.online
    w.botti._resolve_channel, w.botti._rehydrate_versuch = kanal, nichts
    monkeypatch.setattr(bot, "_a2s_spielerzahl", zahl)
    monkeypatch.setattr(bot, "_online_spieler_namen", lambda _p: list(w.namen))
    start = time.time() - 8 * 900 - 5
    w.task = {"id": 1, "task": "online_list", "initial_execution": start, "next_execution": start + 8 * 900, "interval_seconds": 900,
              "note": "", "channel_ignore": False, "channel_id": "9", "post_wenn_leer": True, "nachricht_ersetzen": True}
    w.conn.set("scheduled_tasks", [w.task])

    def runde(frei=True):
        if frei:
            w.task["next_execution"] = min(w.task["next_execution"], time.time() - 1)
        asyncio.run(w.botti._scheduled_tasks_conn(w.conn))
    w.runde = runde
    w.im_raster = lambda: abs((w.task["next_execution"] - start) / 900 - round((w.task["next_execution"] - start) / 900)) < 1e-6
    return w


def test_erste_nachricht_kommt_sofort_und_bekommt_die_namen_nachgetragen(welt):
    welt.runde(False)
    posts = welt.kanaele[9].posts
    assert len(posts) == 1 and "3" in posts[1].embed.title
    assert welt.task["next_execution"] < time.time() + 60                     # bleibt dran
    welt.namen = ["A", "B", "C"]
    welt.runde()
    assert len(posts) == 1 and "**C**" in posts[1].embed.description
    assert "_online_faellig_seit" not in welt.task and welt.im_raster() and welt.task["next_execution"] <= time.time() + 900


def test_ohne_ersetzen_wird_weiter_kurz_gewartet(welt):
    welt.task["nachricht_ersetzen"] = False
    welt.runde(False)
    assert not welt.kanaele[9].posts and bot._scheduled_task_payload(welt.task)["wartet_auf_namen"] is True


@pytest.mark.parametrize("fall", ["geloescht", "anderer_channel"])
def test_fehlende_nachricht_wird_trotz_gleicher_liste_neu_gepostet(welt, fall):
    welt.online, welt.namen = 1, ["A"]
    welt.runde(False)
    welt.runde()
    assert len(welt.kanaele[9].posts) == 1                                    # unveraendert: nichts Neues
    if fall == "geloescht":
        welt.kanaele[9].posts.clear()
    else:
        welt.task["channel_id"] = "8"
    welt.runde()
    assert len(welt.kanaele[8 if fall != "geloescht" else 9].posts) == 1


def test_fehlende_rechte_halten_andere_aufgaben_nicht_auf(welt):
    welt.online, welt.namen, welt.kanaele[9] = 1, ["A"], Kanal(rechte=False)
    zweite = {**welt.task, "id": 2, "channel_id": "8"}
    welt.conn.set("scheduled_tasks", [welt.task, zweite])
    welt.runde(False)
    assert len(welt.kanaele[8].posts) == 1 and welt.task["next_execution"] > time.time() + 60


@pytest.mark.parametrize("kanal,bereit,erwartet", [(Kanal(), True, None), (Kanal(False), True, "rechte"), (None, True, "fehlt"), (None, False, None)])
def test_dashboard_nennt_das_channel_problem(monkeypatch, welt, kanal, bereit, erwartet):
    monkeypatch.setattr(bot.bot, "get_channel", lambda i: kanal, raising=False)
    monkeypatch.setattr(bot.bot, "is_ready", lambda: bereit, raising=False)
    assert bot._scheduled_task_payload(welt.task)["kanal_problem"] == erwartet
    assert bot._scheduled_task_payload({**welt.task, "channel_ignore": True})["kanal_problem"] is None


def _aendern(monkeypatch, welt, **neu):
    bot._SESS_STORE["s"] = {"token": "x", "discord": {"id": "1"}, "is_admin": True, "service_id": "1000", "seen": time.time()}
    req = make_mocked_request("PUT", "/api/scheduled-tasks/1", headers={"Cookie": f"{bot._SESS_COOKIE}=s"}, match_info={"id": "1"})

    async def body(_r):
        return neu
    monkeypatch.setattr(bot, "body", body)
    r = asyncio.run(bot.update_scheduled_task(req))
    assert r.status == 200, r.text


def test_neuer_channel_postet_gleich_und_bleibt_im_zeitraster(monkeypatch, welt):
    welt.online, welt.namen = 1, ["A"]
    welt.runde(False)
    _aendern(monkeypatch, welt, note="nur Text")
    assert welt.task["next_execution"] > time.time() + 60                     # sonst nichts vorziehen
    _aendern(monkeypatch, welt, channel_id="8")
    assert welt.task["next_execution"] <= time.time() and welt.im_raster()
    welt.runde(False)
    assert len(welt.kanaele[8].posts) == 1 and welt.im_raster() and welt.task["next_execution"] > time.time()
