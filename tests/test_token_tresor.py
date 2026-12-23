"""Zugangsdaten verschlüsselt auf der Platte, Klartext nur im Speicher und nur auf Anforderung.

    python3 -m pytest tests/test_token_tresor.py -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from test_airstrike import servers  # noqa: F401
from test_gluecksrad import _admin, slash  # noqa: F401
from test_spieler_dashboard import api, welt  # noqa: F401

KEY, KEY2 = "nur-ein-testschluessel-1234567", "ein-anderer-testschluessel-7654321"
TOK, PW = "test-token-AAAA1111", "test-passwort-BBBB"
STAND = {"1000": {"service_id": "1000", "name": "A", "nitrado_token": TOK, "ftp_password": PW, "ftp_user": "u", "ftp_host": "h", "zones": [{"name": "Ä"}]},
         "2000": {"service_id": "2000", "name": "B", "nitrado_token": "zweiter-token"}}


@pytest.fixture
def platte(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bot, "_tresor", bot._Tresor())
    for n in ("TOKEN_SCHLUESSEL", "TOKEN_SCHLUESSEL_ALT"):
        monkeypatch.delenv(n, raising=False)
    (tmp_path / "connections.json").write_text(json.dumps(STAND), encoding="utf-8")

    def laden(key=None, alt=None, datei=None):
        for n, w in (("TOKEN_SCHLUESSEL", key), ("TOKEN_SCHLUESSEL_ALT", alt)):
            monkeypatch.setenv(n, w) if w else monkeypatch.delenv(n, raising=False)
        if datei is not None:
            (tmp_path / "token_schluessel.txt").write_text(datei, encoding="utf-8")
        bot._tresor.laden()
        r = bot.ConnectionRegistry()
        r.load()
        return r
    laden.text = lambda n="connections.json": (tmp_path / n).read_text(encoding="utf-8")
    return laden


def test_ohne_schluessel_bleibt_alles_wie_es_war(platte):
    r = platte()
    r.save()
    assert json.loads(platte.text()) == STAND and r.for_service("1000").token == TOK
    assert bot._tresor.fernet is None and "kein Schluessel" in bot._tresor.hinweis


@pytest.mark.parametrize("weg", ["umgebung", "datei"])
def test_vorhandene_token_werden_beim_ersten_start_verschluesselt(platte, weg):
    r = platte(KEY) if weg == "umgebung" else platte(datei=KEY + "\n")
    for name in ("connections.json", "connections.json.bak"):
        t = platte.text(name)
        assert TOK not in t and PW not in t and "zweiter-token" not in t and t.count("enc1:") == 3, name
    a = r.for_service("1000")
    assert a.token == TOK and a.get("ftp_password") == PW and a.get("zones") == [{"name": "Ä"}]
    assert KEY not in bot._tresor.hinweis
    assert platte(KEY, datei=KEY).for_service("2000").token == "zweiter-token"      # naechster Start


def test_fehlender_oder_falscher_schluessel_verliert_nichts(platte):
    platte(KEY)
    for falsch in (None, KEY2):
        r = platte(falsch)
        a = r.for_service("1000")
        assert a.token == "" and a.token_gesperrt and a.get("ftp_password", "") == "" and a.masked_token() == ""
        r.save()                                                                 # der Bot speichert laufend
        assert TOK not in platte.text() and platte.text().count("enc1:") == 3
    assert platte(KEY).for_service("1000").token == TOK


def test_schluesselwechsel(platte):
    platte(KEY)
    platte(KEY2, alt=KEY).save()
    r = platte(KEY2)
    assert r.for_service("1000").token == TOK and r.for_service("1000").get("ftp_password") == PW


@pytest.mark.parametrize("key", ["kurz", "x" * 23])
def test_zu_kurzer_schluessel_wird_abgelehnt(platte, key):
    platte(key)
    assert bot._tresor.fernet is None and "zu kurz" in bot._tresor.hinweis and TOK in platte.text()


def test_config_json(platte, monkeypatch, tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"nitrado_token": TOK, "ftp_password": PW, "bot_token": "x"}), encoding="utf-8")
    platte(KEY)
    monkeypatch.setattr(bot, "connections", bot.ConnectionRegistry())
    c = bot.ConfigManager()
    monkeypatch.setattr(bot, "cfg", c)
    c.load_all()
    assert c.config["nitrado_token"] == TOK and c.has_nitrado_token()
    assert TOK not in platte.text("config.json") and PW not in platte.text("config.json")
    assert c.reload_config() and c.config["ftp_password"] == PW
    monkeypatch.delenv("TOKEN_SCHLUESSEL")
    c2 = bot.ConfigManager()
    monkeypatch.setattr(bot, "cfg", c2)
    c2.load_all()
    assert not c2.has_nitrado_token()


def test_optionen_zeigen_nur_die_bestaetigung(welt, monkeypatch):
    c = welt["a"]
    monkeypatch.setitem(c.data, "nitrado_token", TOK)
    monkeypatch.setitem(c.data, "owner_discord_id", "")
    sid = _admin(welt)
    st, d = api("GET", "/api/options", sid)
    assert st == 200 and d["data"]["token_da"] is True and TOK not in json.dumps(d) and TOK[-4:] not in json.dumps(d)
    assert api("GET", "/api/options/token", sid)[1]["data"]["token"] == TOK
    monkeypatch.setitem(c.data, "nitrado_token", "enc1:abc")
    d = api("GET", "/api/options", sid)[1]["data"]
    assert d["token_da"] is False and d["token_gesperrt"] is True
    st, d = api("GET", "/api/options/token", sid)
    assert st == 409 and "enc1" not in json.dumps(d)


def test_neuer_token_ersetzt_den_alten_nur_wenn_er_den_server_kennt(welt, monkeypatch):
    c = welt["a"]
    monkeypatch.setitem(c.data, "nitrado_token", TOK)
    monkeypatch.setitem(c.data, "owner_discord_id", "")
    kennt = []

    class Api:
        def __init__(self, **kw): pass
        async def list_services(self): return [{"id": k} for k in kennt]
        async def close(self): pass

    async def neu(**kw): return None
    monkeypatch.setattr(bot, "NitradoAPI", Api)
    monkeypatch.setattr(bot.connections, "save", lambda **kw: None)
    monkeypatch.setattr(bot.cfg, "save_config", lambda: None)
    monkeypatch.setattr(bot.bot, "init_nitrado", neu, raising=False)
    sid = _admin(welt)
    assert api("POST", "/api/options/token", sid, {"token": "fremder-token"})[0] == 400 and c.token == TOK
    kennt.append(c.service_id)
    st, d = api("POST", "/api/options/token", sid, {"token": "neuer-token-9999"})
    assert st == 200 and c.token == "neuer-token-9999" and "9999" not in json.dumps(d)


@pytest.mark.parametrize("weg", ["guild", "status"])
@pytest.mark.parametrize("nitrado_da", [True, False])
def test_kunde_traegt_token_ein_und_wird_freigeschaltet(welt, platte, monkeypatch, nitrado_da, weg):
    """Der Token ist sofort nach der Eingabe registriert und verschluesselt; das Freischalten braucht keine zweite Eingabe."""
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    platte(KEY)
    reg = bot.ConnectionRegistry()
    monkeypatch.setattr(bot, "connections", reg)
    monkeypatch.setattr(bot.cfg, "save_config", lambda: None)
    monkeypatch.setitem(bot.cfg.config, "guild_ids", [])
    info = {"ftp": 1} if nitrado_da else None
    stand = {"info": info, "init": []}

    class Api:
        def __init__(self, token, **kw): self.token = token
        async def list_services(self): return [{"id": "3000", "type": "gameserver", "details": {"name": "Kunde", "game": "DayZ"}}]
        async def get_info(self): return stand["info"] if self.token == "kunden-token-7777" else None
        async def close(self): pass
        extract_ftp_credentials = staticmethod(lambda i: {"host": "h", "port": 21, "user": "u", "password": "kunden-ftp-pw"})
        extract_map = staticmethod(lambda i: "Livonia")

    async def init(force=False, only=None):
        stand["init"].append(only.service_id)
        if only.get("ftp_host"):
            only.api, only.ftp, only.discovered = object(), object(), True

    async def nichts(*a, **kw): return {}
    monkeypatch.setattr(bot, "NitradoAPI", Api)
    monkeypatch.setattr(bot.bot, "init_nitrado", init, raising=False)
    for n in ("_betreiber_alarm", "_register_guild_commands", "_rollen_fuer_kunden_stufe"):
        monkeypatch.setattr(bot, n, nichts)
    monkeypatch.setattr(bot, "_panel_view_registrieren", lambda c: None)
    monkeypatch.setattr(bot, "_apply_gameserver_info", lambda i, c: c.data.update(ftp_host="h", ftp_user="u", ftp_password="kunden-ftp-pw", map_name="Livonia"))
    gid = "900000000000000123"
    kunde = bot._sess_create("kunden-token-7777", [{"id": "3000", "details": {"name": "Kunde"}}], discord_user={"id": "555", "name": "K"})
    bot._SESS_STORE[kunde].update(guild_id=gid, owned_guilds=[{"id": gid, "name": "G"}])
    bot.cfg.consent["555"] = {"version": bot._CONSENT_VERSION, "ts": 1}
    chef = _admin(welt)

    async def lauf():
        async with TestClient(TestServer(bot.build_app())) as c:
            r = await c.post("/api/auth/select-server", json={"service_id": "3000"}, cookies={bot._SESS_COOKIE: kunde})
            assert r.status == 200, await r.text()
            conn, text = reg.for_service("3000"), platte.text()
            assert conn.token == "kunden-token-7777" and not conn.guild_ids and conn.guild_ids_requested == [int(gid)]
            assert "kunden-token-7777" not in text and "kunden-ftp-pw" not in text and "enc1:" in text
            stand["info"] = {"ftp": 1}                                          # Nitrado ist spaetestens jetzt wieder da
            vorher = len(stand["init"])
            pfad, daten = f"/api/admin/servers/3000/{weg}", {"guild_id": gid, "status": "premium"}
            r = await c.post(pfad, json=daten, cookies={bot._SESS_COOKIE: chef})
            assert r.status == 200, await r.text()
            await asyncio.gather(*bot._FREISCHALT_TASKS)
            assert conn.guild_ids == [int(gid)] and conn.ftp is not None and conn.get("map_name") == "Livonia"
            assert len(stand["init"]) - vorher == (0 if nitrado_da else 1)      # laeuft schon alles, wird nichts neu aufgebaut
            assert conn.token == "kunden-token-7777" and "kunden-ftp-pw" not in platte.text()
    asyncio.run(lauf())
