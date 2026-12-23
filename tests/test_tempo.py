"""Tools schneller laden: Dateien nur bei Änderung neu holen, Ordner nicht jedes Mal listen, Antworten packen.

    python3 -m pytest tests/test_tempo.py -q
"""
import asyncio
import gzip
import json
import os
import sys
import threading
import types

import pytest
from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from ftp_attrappe import FtpAttrappe

GROSS = "<types>" + "".join(f'<type name="Item_{i}"/>' for i in range(9000)) + "</types>"


@pytest.fixture
def ftp(monkeypatch):
    monkeypatch.setattr(bot.FTPManager, "_lese_cache", bot._LeseCache())
    offen = []

    def bauen(dateien, **kw):
        s = FtpAttrappe(dateien, **kw)
        offen.append(s)
        return s, bot.FTPManager("127.0.0.1", s.port, "u", "p")
    yield bauen
    for s in offen:
        s.zu()


def test_grosse_datei_wird_nur_bei_aenderung_neu_geladen(ftp):
    s, m = ftp({"/m/db/types.xml": GROSS})
    for _ in range(4):
        assert m.read_file_ex("/m/db/types.xml") == (GROSS, "ok")
    assert s.zahl("RETR") == 1
    s.aendern("/m/db/types.xml", GROSS.replace("Item_1", "Item_X"))          # gleiche Laenge, neue Zeit
    assert "Item_X" in m.read_file("/m/db/types.xml") and s.zahl("RETR") == 2


def test_eigenes_schreiben_und_loeschen_gilt_sofort(ftp):
    s, m = ftp({"/m/db/types.xml": GROSS})
    m.read_file("/m/db/types.xml")
    neu = GROSS.replace("Item_5", "Item_Z")
    assert m.write_file("/m/db/types.xml", neu) and m.read_file("/m/db/types.xml") == neu
    assert m.delete_file("/m/db/types.xml") and m.read_file_ex("/m/db/types.xml") == (None, "missing")
    s.aendern("/m/db/types.xml", GROSS)
    assert m.read_file("/m/db/types.xml") == GROSS


def test_kleine_dateien_und_server_ohne_mdtm(ftp):
    s, m = ftp({"/m/k.xml": "<a/>", "/m/g.xml": GROSS, "/m/x.adm": "Zeile"}, mdtm=False)
    for _ in range(3):
        assert m.read_file("/m/k.xml") == "<a/>" and m.read_file("/m/g.xml") == GROSS and m.read_file("/m/x.adm") == "Zeile"
    assert s.zahl("RETR") == 9 and s.zahl("MDTM") <= 3 and m._mdtm_geht is False
    assert not any("x.adm" in b for b in s.befehle if b.startswith("MDTM"))


def test_andere_zugangsdaten_teilen_sich_nichts(ftp):
    s, m = ftp({"/m/g.xml": GROSS})
    m.read_file("/m/g.xml")
    zweiter = bot.FTPManager("127.0.0.1", s.port, "anderer", "p")
    zweiter.read_file("/m/g.xml")
    assert s.zahl("RETR") == 2


def test_speicher_bleibt_begrenzt(monkeypatch):
    c = bot._LeseCache()
    monkeypatch.setattr(bot._LeseCache, "MAX", 40_000)
    for i in range(30):
        c.merken(("h", "u", str(i)), ("1", 9000), os.urandom(9000))
    assert c._groesse <= 40_000 and 1 <= len(c._werte) <= 4 and c.holen(("h", "u", "0"), ("1", 9000)) is None


def _conn(m):
    return types.SimpleNamespace(ftp=m, get=lambda k, d=None: "/m" if k == "ftp_mission_dir" else d)


def test_ordner_wird_nicht_fuer_jede_datei_neu_gelistet(ftp):
    s, m = ftp({"/m/CfgEventSpawns.xml": "<e/>", "/m/globals.xml": "<g/>"})
    c = _conn(m)
    for n in ("cfgeventspawns.xml", "globals.xml", "cfgeventspawns.xml", "fehlt.xml", "fehlt.xml"):
        bot._tool_datei_lesen_sync(c, n)
    assert s.zahl("NLST") <= 3
    assert bot._tool_datei_lesen_sync(c, "cfgeventspawns.xml") == ("<e/>", "ok")


def test_datei_in_anderer_schreibweise_wird_nie_doppelt_angelegt(ftp):
    s, m = ftp({"/m/a.xml": "<a/>"})
    c = _conn(m)
    assert bot._tool_datei_lesen_sync(c, "neu.xml")[1] == "missing"
    s.dateien["/m/NEU.xml"] = [b"<alt/>", 20260101000009]                     # das Spiel legt sie inzwischen an
    assert bot._tool_datei_schreiben_sync(c, "neu.xml", "<neu/>")
    assert s.dateien["/m/NEU.xml"][0] == b"<neu/>" and "/m/neu.xml" not in s.dateien


def test_umbenannte_datei_wird_wiedergefunden(ftp):
    s, m = ftp({"/m/a.xml": "<a/>"})
    c = _conn(m)
    assert bot._tool_datei_lesen_sync(c, "a.xml") == ("<a/>", "ok")
    s.dateien["/m/A.XML"] = s.dateien.pop("/m/a.xml")
    assert bot._tool_datei_lesen_sync(c, "a.xml") == ("<a/>", "ok")


def test_pfadsuche_haelt_den_event_loop_nicht_an():
    threads = []

    class Ftp:
        def list_dir(self, d): threads.append(threading.current_thread()); return ["/m/a.xml"]
        def read_file_ex(self, p): return "<a/>", "ok"
        def write_file(self, p, t): return True
        def delete_file(self, p): return True

    async def lauf():
        loop = asyncio.get_running_loop()
        assert await bot._tools_datei_lesen(_conn(Ftp()), "a.xml", loop) == ("<a/>", "ok")
        assert await bot._tools_datei_schreiben(_conn(Ftp()), "a.xml", "x", loop)
        assert await bot._tools_datei_loeschen(_conn(Ftp()), "a.xml", loop)
    asyncio.run(lauf())
    assert len(threads) == 3 and all(t is not threading.main_thread() for t in threads)


def test_antworten_gepackt_und_assets_dauerhaft_im_browser():
    async def lauf():
        async with TestClient(TestServer(bot.build_app()), auto_decompress=False) as c:
            r = await c.get("/static/app.js", headers={"Accept-Encoding": "gzip"})
            roh = await r.read()
            assert r.headers["Content-Encoding"] == "gzip" and gzip.decompress(roh) == bot._read_asset("app.js") and len(roh) < 600_000
            assert "no-cache" in r.headers["Cache-Control"]
            v = r.headers["ETag"].strip('"')[:12]
            assert "immutable" in (await c.get("/static/app.js?v=" + v)).headers["Cache-Control"]
            assert "no-cache" in (await c.get("/static/app.js?v=aaaaaaaaaaaa")).headers["Cache-Control"]
            r = await c.get("/static/app.js", headers={"Accept-Encoding": "identity"})
            assert "Content-Encoding" not in r.headers and await r.read() == bot._read_asset("app.js")
            assert (await c.get("/static/app.js", headers={"Accept-Encoding": "gzip", "If-None-Match": r.headers["ETag"]})).status == 304
            seite = await (await c.get("/", headers={"Accept-Encoding": "identity"})).read()
            assert b"app.js?v=" + v.encode() in seite
    asyncio.run(lauf())


@pytest.mark.parametrize("gefordert,gilt", [(2, 2), (5, 5), (10, 5), (15, 15), (20, 15)])
def test_cooldown(monkeypatch, gefordert, gilt):
    monkeypatch.setattr(bot, "_DASH_RATE_LIMIT_LAST", {})
    monkeypatch.setattr(bot, "_dash_rate_limit_key", lambda r: "1")
    assert bot._dash_rate_limited(None, "tools.x", gefordert) is None
    antwort = json.loads(bot._dash_rate_limited(None, "tools.x", gefordert).text)
    assert gilt - 1 < antwort["retry_after"] <= gilt and bot._DASH_RATE_LIMIT_ABBRUCH_SECONDS == 5
