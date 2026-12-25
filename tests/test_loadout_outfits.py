"""Loadout Generator: Spawn-Outfits ein- und ausschalten, eigene Gebäude bleiben außen vor.

    python3 -m pytest tests/test_loadout_outfits.py -q
"""
import asyncio
import json
import os
import sys
import time

import pytest
from aiohttp.test_utils import make_mocked_request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from ftp_attrappe import FtpAttrappe


def _outfit(name, teil="Hoodie_Black"):
    return {"name": name, "spawnWeight": 1, "characterTypes": [], "discreteUnsortedItemSets": [],
            "attachmentSlotItemSets": [{"slotName": "Body", "discreteItemSets": [{"itemType": teil, "spawnWeight": 1}]}]}


BUNKER = {"Objects": [{"name": "Land_Mil_Barracks1", "pos": [1, 2, 3], "ypr": [0, 0, 0]}]}
CFG = {"version": 123, "GeneralData": {"disableBaseDamage": False},
       "PlayerData": {"disablePersonalLight": True, "spawnGearPresetFiles": ["custom/jaeger.json", "./custom/Fehlt.json", "outfits/arzt.json"]},
       "WorldsData": {"objectSpawnersArr": ["custom/bunker.json"], "playerRestrictedAreaFiles": ["custom/zone.json"]}}
DATEIEN = {"cfggameplay.json": CFG, "custom/jaeger.json": _outfit("Jäger"), "custom/camper.json": _outfit("Camper"),
           "custom/bunker.json": BUNKER, "custom/burg_unbenutzt.json": BUNKER, "custom/zone.json": {"areaName": "x", "PRABoxes": []},
           "custom/kaputt.json": "{", "outfits/arzt.json": _outfit("Arzt"), "outfits/polizei.json": _outfit("Polizei"),
           "cfgeffectarea.json": {"Areas": []}}


@pytest.fixture
def srv(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "connections.json").write_text(json.dumps({"1000": {
        "service_id": "1000", "nitrado_token": "fake", "owner_discord_id": "1", "map_name": "Livonia", "ftp_mission_dir": "/m"}}))
    reg = bot.ConnectionRegistry()
    reg.load()
    monkeypatch.setattr(bot, "connections", reg)
    monkeypatch.setattr(bot.cfg, "config", {"service_id": "1000"})
    monkeypatch.setattr(bot, "_SESS_STORE", {})
    monkeypatch.setattr(bot, "_DASH_RATE_LIMIT_MAX_SECONDS", 0)
    monkeypatch.setattr(bot.FTPManager, "_lese_cache", bot._LeseCache())
    s = FtpAttrappe({"/m/" + n: d if isinstance(d, str) else json.dumps(d, ensure_ascii=False) for n, d in DATEIEN.items()})
    c = reg._conns["1000"]
    c.ftp = bot.FTPManager("127.0.0.1", s.port, "u", "p")

    def ruf(handler, daten=None):
        sid = str(time.time_ns())
        bot._SESS_STORE[sid] = {"token": "fake", "discord": {"id": sid}, "is_admin": True, "service_id": "1000", "seen": time.time()}
        req = make_mocked_request("POST" if daten is not None else "GET", "/api/tools/loadout", headers={"Cookie": f"{bot._SESS_COOKIE}={sid}"})

        async def body(_r):
            return daten
        monkeypatch.setattr(bot, "body", body)
        r = asyncio.run(handler(req))
        j = json.loads(r.body)
        return r.status, j.get("data", j)
    s.ruf, s.conn = ruf, c
    s.cfg = lambda: json.loads(s.dateien["/m/cfggameplay.json"][0])
    s.liste = lambda: s.cfg()["PlayerData"]["spawnGearPresetFiles"]
    yield s
    s.zu()


START = CFG["PlayerData"]["spawnGearPresetFiles"]


def test_uebersicht_trennt_outfits_von_gebaeuden(srv):
    _, an = srv.ruf(bot.api_tools_loadout_get)
    assert an["files"] == START and set(an["presets"]) == {"custom/jaeger.json", "outfits/arzt.json"} and an["gameplay"] == "ok"
    assert an["zustand"] == {"custom/jaeger.json": "ok", "./custom/Fehlt.json": "missing", "outfits/arzt.json": "ok"}
    _, aus = srv.ruf(bot.api_tools_loadout_aus)
    # weder benutzte noch unbenutzte Gebaeude, Sperrzonen, kaputte Dateien oder schon eingeschaltete Outfits
    assert sorted(aus["files"]) == ["custom/camper.json", "outfits/polizei.json"] and aus["uebersprungen"] == 0


def test_gebaeude_in_der_outfit_liste_wird_benannt(srv):
    cfg = srv.cfg()
    cfg["PlayerData"]["spawnGearPresetFiles"] = ["custom/burg_unbenutzt.json", "custom/kaputt.json"]
    srv.aendern("/m/cfggameplay.json", json.dumps(cfg))
    _, an = srv.ruf(bot.api_tools_loadout_get)
    assert an["zustand"] == {"custom/burg_unbenutzt.json": "gebaeude", "custom/kaputt.json": "kaputt"} and an["presets"] == {}


def test_ein_und_ausschalten_aendert_nur_die_liste(srv):
    vorher = {k: v[0] for k, v in srv.dateien.items()}
    st, j = srv.ruf(bot.api_tools_loadout_aktiv, {"stand": START, "aktiv": ["outfits/arzt.json", "custom/camper.json"]})
    assert st == 200 and j["files"] == srv.liste() == ["outfits/arzt.json", "custom/camper.json"]
    neu = srv.cfg()
    neu["PlayerData"]["spawnGearPresetFiles"] = START
    assert neu == CFG
    assert {k: v[0] for k, v in srv.dateien.items() if "cfggameplay" not in k} == {k: v for k, v in vorher.items() if "cfggameplay" not in k}
    _, aus = srv.ruf(bot.api_tools_loadout_aus)
    assert sorted(aus["files"]) == ["custom/jaeger.json", "outfits/polizei.json"]


def test_alle_aus_und_wieder_an_auch_in_eigenem_ordner(srv):
    assert srv.ruf(bot.api_tools_loadout_aktiv, {"stand": START, "aktiv": []})[0] == 200 and srv.liste() == []
    _, aus = srv.ruf(bot.api_tools_loadout_aus)
    assert "outfits/arzt.json" in aus["files"]                               # Ordner bleibt gemerkt
    assert srv.ruf(bot.api_tools_loadout_aktiv, {"stand": [], "aktiv": ["outfits/arzt.json"]})[0] == 200
    assert srv.liste() == ["outfits/arzt.json"] and "loadout_aus" not in bot.cfg.config


@pytest.mark.parametrize("datei", ["custom/bunker.json", "custom/burg_unbenutzt.json", "custom/zone.json", "custom/kaputt.json",
                                   "custom/gibtsnicht.json", "../geheim.json", "cfgeffectarea.json"])
def test_nur_echte_outfits_lassen_sich_einschalten(srv, datei):
    st, _ = srv.ruf(bot.api_tools_loadout_aktiv, {"stand": START, "aktiv": START + [datei]})
    assert st == 409 and srv.liste() == START


def test_zwischenzeitliche_aenderung_wird_nicht_ueberschrieben(srv):
    st, _ = srv.ruf(bot.api_tools_loadout_aktiv, {"stand": ["custom/jaeger.json"], "aktiv": []})
    assert st == 409 and srv.liste() == START
    assert srv.ruf(bot.api_tools_loadout_aktiv, {"aktiv": []})[0] == 400


def test_bearbeiten_laesst_ausgeschaltetes_aus(srv):
    d = {"name": "Camper", "file": "custom/camper.json", "preset": _outfit("Camper", "TShirt_Red"), "commit": True}
    assert srv.ruf(bot.api_tools_loadout_post, {**d, "aus": True})[0] == 200 and srv.liste() == START
    assert b"TShirt_Red" in srv.dateien["/m/custom/camper.json"][0]
    assert srv.ruf(bot.api_tools_loadout_post, {"name": "Neu", "preset": _outfit("Neu"), "aus": True, "commit": True})[0] == 200
    assert srv.liste() == START + ["custom/neu.json"]                         # neue Outfits sind immer an


@pytest.mark.parametrize("name,datei", [("Bunker", ""), ("Zone", ""), ("x", "custom/burg_unbenutzt.json"), ("x", "../a.json"), ("x", "db/types.xml")])
def test_outfit_ueberschreibt_kein_gebaeude(srv, name, datei):
    vorher = {k: v[0] for k, v in srv.dateien.items()}
    st, _ = srv.ruf(bot.api_tools_loadout_post, {"name": name, "file": datei, "preset": _outfit(name), "commit": True})
    assert st in (400, 409) and {k: v[0] for k, v in srv.dateien.items()} == vorher
