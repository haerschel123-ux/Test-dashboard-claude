"""Feeds-Seite: mehrere Feeds auf einmal, Vorschau vor dem Speichern. Tools: Favoriten je Konto.

    python3 -m pytest tests/test_feeds_seite.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from test_airstrike import servers  # noqa: F401
from test_gluecksrad import _admin, slash  # noqa: F401
from test_spieler_dashboard import G_A, G_B, _session, api, welt  # noqa: F401
from test_sprueche import _kanal_ok, _set_feed


@pytest.fixture(autouse=True)
def _frisch(monkeypatch):
    monkeypatch.setattr(bot, "_audit_log", bot.deque(maxlen=100))
    monkeypatch.setattr(bot, "_SYMBOL_IDS", {})


def mehrere(welt, daten, gid=G_A, **kw):
    return api("POST", f"/api/feeds/{gid}", _admin(welt, admin=False, **kw), daten)


def feed(key):
    return bot.cfg.feed_settings(G_A, key, "1000")


def test_neue_feeds_bekommen_dieselben_vorgaben_wie_im_dialog(welt, monkeypatch):
    _kanal_ok(monkeypatch)
    st, d = mehrere(welt, {"keys": ["kill", "connect", "kill"], "channel_id": "123"})
    assert st == 200 and d["data"] == {"geaendert": ["kill", "connect"], "uebersprungen": []}
    _set_feed(welt, "build", {"channel_id": "123"})
    for key in ("kill", "connect"):
        assert feed(key) == dict(feed("build"), colour=bot.FEED_TYPES[key]["farbe"])


def test_vorhandene_einstellungen_bleiben_erhalten(welt, monkeypatch):
    _kanal_ok(monkeypatch)
    _set_feed(welt, "kill", {"channel_id": "123", "colour": "#112233", "note": "N", "location": False, "footer_ts": True,
                             "enabled": False, "sprueche": ["{killer}!"]})
    vorher = feed("kill")
    assert mehrere(welt, {"keys": ["kill"], "channel_id": "456"})[0] == 200
    assert feed("kill") == dict(vorher, channel_id=456)                 # auch pausiert bleibt pausiert
    assert mehrere(welt, {"keys": ["kill"], "enabled": True})[0] == 200
    assert feed("kill") == dict(vorher, channel_id=456, enabled=True)


def test_was_nicht_geht_wird_uebersprungen_und_genannt(welt, monkeypatch):
    _kanal_ok(monkeypatch)

    async def erlaubt(key, sess, conn):
        return key != "emote"
    monkeypatch.setattr(bot, "_module_erlaubt", erlaubt)
    _set_feed(welt, "kill", {"channel_id": "123"})
    st, d = mehrere(welt, {"keys": ["kill", "connect", "emote"], "enabled": False})
    assert st == 200 and d["data"]["geaendert"] == ["kill"]
    assert [x["key"] for x in d["data"]["uebersprungen"]] == ["connect", "emote"]
    assert feed("kill")["enabled"] is False and feed("connect") is None and feed("emote") is None


def test_ce_events_nur_mit_log_schaltern(welt, monkeypatch):
    _kanal_ok(monkeypatch)

    async def absage(conn):
        return bot.err("nein", 409)
    monkeypatch.setattr(bot, "_ce_aktivierung_pruefen", absage)
    st, d = mehrere(welt, {"keys": ["ce_events", "kill"], "channel_id": "123"})
    assert st == 200 and d["data"]["geaendert"] == ["kill"] and feed("ce_events") is None


@pytest.mark.parametrize("daten", [
    {}, {"keys": []}, {"keys": "kill", "channel_id": "1"}, {"keys": ["quatsch"], "channel_id": "1"}, {"keys": [5], "channel_id": "1"},
    {"keys": ["kill"]}, {"keys": ["kill"], "channel_id": "x"}, {"keys": ["kill"], "enabled": "ja"}])
def test_ungueltige_eingaben(welt, monkeypatch, daten):
    _kanal_ok(monkeypatch)
    assert mehrere(welt, daten)[0] == 400
    assert feed("kill") is None


def test_rechte_und_fremde_guild(welt, monkeypatch):
    _kanal_ok(monkeypatch)
    daten = {"keys": ["kill"], "channel_id": "123"}
    assert api("POST", f"/api/feeds/{G_A}", None, daten)[0] == 401
    assert api("POST", f"/api/feeds/{G_A}", _session(), daten)[0] in (401, 403)
    assert mehrere(welt, daten, gid=G_B)[0] == 403
    assert api("POST", "/api/feeds/abc", _admin(welt, admin=False), daten)[0] == 403
    assert feed("kill") is None


def test_gast_ohne_bearbeiten_darf_nicht(welt, monkeypatch):
    _kanal_ok(monkeypatch)
    sid = _admin(welt, admin=False)

    async def gate(request, conn, kat, aktion):
        return None if aktion == "view" else bot.err("nein", 403)
    monkeypatch.setattr(bot, "_dash_gate", gate)
    assert api("POST", f"/api/feeds/{G_A}", sid, {"keys": ["kill"], "channel_id": "1"})[0] == 403
    assert api("POST", f"/api/feeds/{G_A}/kill/vorschau", sid, {})[0] == 200


# ── Vorschau ────────────────────────────────────────────────────────────────
def vorschau(welt, key, daten=None):
    return api("POST", f"/api/feeds/{G_A}/{key}/vorschau", _admin(welt, admin=False), daten or {})


OHNE = {"adm_download", "rpt_download", "alt_account", "abandoned_bases", "ce_events"}


def test_jeder_feed_hat_eine_vorschau_oder_sagt_dass_nicht(welt):
    for key in bot.FEED_TYPES:
        st, d = vorschau(welt, key)
        assert st == 200, (key, d)
        e = d["data"]["embed"]
        assert (e is None) == (key in OHNE), key
        if e:
            assert e["title"] and "{" not in (e.get("description") or "") and "None" not in str(e), (key, e)


def test_vorschau_zeigt_die_ungespeicherten_einstellungen(welt):
    st, d = vorschau(welt, "kill", {"colour": "#102030", "location": True, "sprueche": ["{kiler} > {victim} bei {location}"]})
    e = d["data"]["embed"]
    assert e["color"] == 0x102030 and e["description"].startswith("Falke_21 > Nordwind bei ")
    assert sum("Standort" in f["name"] for f in e["fields"]) == 2
    e = vorschau(welt, "kill", {"location": False, "sprueche": ["{killer} bei {coords}"]})[1]["data"]["embed"]
    assert not any("Standort" in f["name"] for f in e["fields"]) and " / " not in e["description"]
    assert vorschau(welt, "kill", {"sprueche": ["{quatsch}"]})[0] == 400
    assert vorschau(welt, "gibtsnicht")[0] == 400
    assert feed("kill") is None                                          # nichts gespeichert


def test_vorschau_der_bot_feeds_je_meldungsart(welt):
    kauf = vorschau(welt, "shop_log", {"unter": "kauf", "sprueche": {"kauf": ["{player}: {item} für {preis}"]}})[1]["data"]["embed"]
    assert kauf["description"].startswith("**Falke_21**: Holzkiste für ")
    assert "MIET" in vorschau(welt, "shop_log", {"unter": "miete"})[1]["data"]["embed"]["title"]


# ── Tool-Favoriten ──────────────────────────────────────────────────────────
@pytest.fixture
def konto(welt, monkeypatch):
    monkeypatch.setattr(bot.cfg, "design", {})
    echt = bot.cfg.save
    monkeypatch.setattr(bot.cfg, "save", lambda n, w: None if n == bot.DESIGN_FILE else echt(n, w))
    return _session(501)


def test_favoriten_und_aussehen_stoeren_sich_nicht(konto):
    assert api("POST", "/api/design", konto, {"design": {"layout": "feldkarte"}})[0] == 200
    st, d = api("POST", "/api/tool-favoriten", konto, {"tools": ["weather", "airdrop", "weather"]})
    assert st == 200 and d["data"]["tools"] == ["weather", "airdrop"]
    s = api("GET", "/api/session", konto)[1]["data"]
    assert s["design"] == {"layout": "feldkarte"} and s["tool_favoriten"] == ["weather", "airdrop"]
    api("POST", "/api/design", konto, {"design": {}})                    # „Alles auf Standard“ löscht keine Favoriten
    s = api("GET", "/api/session", konto)[1]["data"]
    assert s["design"] is None and s["tool_favoriten"] == ["weather", "airdrop"]
    api("POST", "/api/tool-favoriten", konto, {"tools": []})
    assert bot.cfg.design == {}


@pytest.mark.parametrize("roh", [None, "weather", ["quatsch"], [5], [["weather"]]])
def test_favoriten_nur_bekannte_tools(konto, roh):
    assert api("POST", "/api/tool-favoriten", konto, {"tools": roh})[0] == 400
    assert api("POST", "/api/tool-favoriten", None, {"tools": []})[0] == 401


def test_datenschutz_nennt_die_neuen_daten():
    for text, worte in ((bot._DATENSCHUTZ_DE, ("Aussehen des", "Favoriten", "maps.izurvive.com", "nasdaramap.com", "cdn.discordapp.com", "24. Dezember 2026", "Spieler-Meldungen:", "Auktionen:", "Abstimmungen:", "180 Tage")),
                        (bot._DATENSCHUTZ_EN, ("appearance of the dashboard", "favourites", "maps.izurvive.com", "nasdaramap.com", "cdn.discordapp.com", "24 December 2026", "Player reports:", "Auctions:", "Polls:", "180 days"))):
        for wort in worte:
            assert wort in text, wort


def test_avv_nennt_die_neuen_daten_und_verlangt_neue_zustimmung(monkeypatch):
    for text, worte in ((bot._AVV_DE, ("24. Dezember 2026", "Auktionsgebote", "Stimmen in Abstimmungen", "Ranglisten", "Spieler-Meldungen", "180 Tagen")),
                        (bot._AVV_EN, ("24 December 2026", "auction bids", "votes in polls", "rankings", "player reports", "180\ndays"))):
        for wort in worte:
            assert wort in text, wort
    monkeypatch.setattr(bot.cfg, "consent", {"1": {"version": "2026-11-15", "ts": 1}, "2": {"version": bot._CONSENT_VERSION, "ts": 1}})
    assert not bot._consent_ok({"id": "1"}) and bot._consent_ok({"id": "2"})
