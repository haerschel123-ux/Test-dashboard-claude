"""Gaeste (Dashboard Permissions) duerfen sich nie selbst Rechte geben oder den
Server an einen anderen Discord haengen. Echte Handler, echte Middleware."""
import asyncio
import json
import os
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

bot = pytest.importorskip("bot", reason="bot.py-Abhaengigkeiten nicht installiert")

G_A, G_B = 500000000000000005, 600000000000000006      # Guild von Kunde A bzw. B
A, B, GAST, EXGAST = "42", "43", "77", "78"


@pytest.fixture
def reg(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    alles = {k: list(a) for k, _d, _e, a in bot._DASH_PERM_CATS}
    (tmp_path / "connections.json").write_text(json.dumps({
        "1000": {"service_id": "1000", "nitrado_token": "x", "owner_discord_id": A, "guild_ids": [G_A], "name": "A1",
                 "dashboard_perms": {f"user:{GAST}": alles, f"user:{B}": {"map": ["view"]}}},
        "1001": {"service_id": "1001", "nitrado_token": "x", "owner_discord_id": A, "guild_ids": [G_A], "name": "A2"},
        "2000": {"service_id": "2000", "nitrado_token": "x", "owner_discord_id": B, "guild_ids": [G_B], "name": "B"}}))
    r = bot.ConnectionRegistry()
    r.load()
    monkeypatch.setattr(bot, "connections", r)
    monkeypatch.setattr(bot, "_SESS_STORE", {})
    monkeypatch.setattr(bot, "_DASH_RATE_LIMIT_LAST", {})
    monkeypatch.setattr(bot, "_audit_persist", lambda: None)
    monkeypatch.setattr(bot.cfg, "config", {"guild_ids": []})
    guild = NS(id=G_A, name="GA", members=[NS(id=1, bot=False)], roles=[], text_channels=[],
               get_member=lambda i: None, get_role=lambda i: None)
    monkeypatch.setattr(bot.bot, "get_guild", lambda i: guild if int(i) == G_A else None, raising=False)

    async def still(*a, **k):
        return None
    monkeypatch.setattr(bot, "_betreiber_alarm", still)
    return r


def _sitzung(uid, gast=False, admin=False, service="1000"):
    sid = f"s{uid}{gast}{admin}"
    bot._SESS_STORE[sid] = {"token": "x", "discord": {"id": uid, "name": uid}, "is_admin": admin, "is_guest": gast,
                            "service_id": service, "owned_guilds": [], "seen": time.time()}
    return sid


def _ruf(sid, *anfragen):
    async def lauf():
        out = []
        async with TestClient(TestServer(bot.build_app())) as c:
            for m, pfad, daten in anfragen:
                bot._DASH_RATE_LIMIT_LAST.clear()
                r = await c.request(m, pfad, headers={"Cookie": f"{bot._SESS_COOKIE}={sid}"},
                                    **({"json": daten} if daten is not None else {}))
                out.append((r.status, await r.json()))
        return out
    return asyncio.run(lauf())


ALLES = {"op": "give_all", "target_type": "user", "target_id": GAST}


@pytest.mark.parametrize("gast_flag", [True, False])      # auch wenn das Sitzungs-Kennzeichen fehlt
def test_gast_kann_sich_keine_befehle_geben(reg, gast_flag):
    antw = _ruf(_sitzung(GAST, gast_flag), ("POST", "/api/permissions/subcommands", ALLES),
                ("GET", "/api/permissions/subcommands", None),
                ("POST", "/api/permissions/dashboard", ALLES), ("GET", "/api/permissions/dashboard", None))
    # 409: ohne Gast-Kennzeichen setzt _session_conn die Sitzung nach der ersten Ablehnung zurueck
    assert antw[0][0] == 403 and all(s in (403, 409) for s, _ in antw)
    conn = reg.for_service("1000")
    assert not conn.get("subcommand_perms")
    m = MagicMock(spec=bot.discord.Member)
    m.id, m.roles = int(GAST), []
    itx = NS(user=m, guild_id=G_A, guild=NS(id=G_A, owner_id=int(A)))
    assert not bot._subcmd_allowed(itx, "ban") and not bot._subcmd_allowed(itx, "neustart")


def test_gast_der_selbst_kunde_ist_kann_server_nicht_uebernehmen(reg):
    (st, _), = _ruf(_sitzung(B, True), ("POST", "/api/auth/guild", {"guild_id": str(G_B)}))
    conn = reg.for_service("1000")
    assert st == 403 and conn.guild_ids == [G_A] and conn.guild_ids_requested == []


def test_eigentuemer_und_betreiber_duerfen_weiterhin(reg):
    for sid in (_sitzung(A), _sitzung("1", admin=True)):
        antw = _ruf(sid, ("POST", "/api/permissions/subcommands", ALLES), ("GET", "/api/permissions/subcommands", None),
                    ("GET", "/api/permissions/dashboard", None))
        assert [s for s, _ in antw] == [200] * 3
    assert "ban" in reg.for_service("1000").get("subcommand_perms")[f"user:{GAST}"]
    (st, d), = _ruf(_sitzung(A), ("POST", "/api/auth/guild", {"guild_id": "700000000000000007"}))
    assert st == 200 and d["data"]["requested"] is True


@pytest.mark.parametrize("pfad", ["roles", "members", "channels", "seen-players"])
def test_mitgliederlisten_nur_mit_gueltigem_zugang(reg, pfad):
    u = f"/api/guild/{G_A}/{pfad}"
    assert _ruf(_sitzung(EXGAST, True), ("GET", u, None))[0][0] == 403       # Zugang entzogen
    assert _ruf(_sitzung("99"), ("GET", u, None))[0][0] == 403               # frueherer Besitzer
    assert _ruf(_sitzung(GAST, True), ("GET", u, None))[0][0] == 200         # aktiver Gast braucht die Auswahl
    assert _ruf(_sitzung(A), ("GET", u, None))[0][0] == 200


def test_gast_kopiert_einstellungen_nur_auf_erlaubte_server(reg):
    karte = next(iter(bot._GENERAL_KARTEN_SCHLUESSEL))
    anfrage = ("POST", "/api/server/general/copy", {"karte": karte})
    assert _ruf(_sitzung(GAST, True), anfrage)[0][0] == 409                  # auf A2 hat der Gast kein Recht
    st, d = _ruf(_sitzung(A), anfrage)[0]
    assert st == 200 and [e["service_id"] for e in d["data"]["ergebnis"]] == ["1001"]


# ── „Ich helfe im Team“ auf der Startseite ──
def _helfer(sid):
    return {s["service_id"]: s["helfer"] for s in _ruf(sid, ("GET", "/api/servers/mine", None))[0][1]["data"]["servers"]}


def test_startseite_kennt_die_server_auf_denen_man_hilft(reg):
    assert len(_helfer(_sitzung(GAST, True))["1000"]) == len(bot._DASH_PERM_CATS)
    assert _helfer(_sitzung(B, service="2000")) == {"1000": [{"de": "Karte", "en": "Map"}], "2000": None}     # am eigenen Server kein Helfer
    assert _helfer(_sitzung(EXGAST)) == {} and set(_helfer(_sitzung(A)).values()) == {None}
    assert all(v is None for v in _helfer(_sitzung("99", admin=True)).values())                               # Betreiber sieht alle, hilft aber nirgends


def test_helfer_oeffnet_server_und_kehrt_zum_eigenen_zurueck(reg):
    sid = _sitzung(B, service="2000"); s = bot._SESS_STORE[sid]
    s["owned_guilds"] = [{"id": str(G_B), "name": "GB"}]; s["guild_id"] = str(G_B)
    r = _ruf(sid, ("POST", "/api/servers/select", {"service_id": "1000"}), ("GET", "/api/session", None))
    d = r[1][1]["data"]
    assert r[0][0] == 200 and d["is_guest"] and d["guild_gewaehlt"] == str(G_A) and d["dash_perms"] == {"map": ["view"]} and not s["token"]
    r = _ruf(sid, ("POST", "/api/my-guilds/select", {"guild_id": str(G_B)}), ("GET", "/api/session", None), ("GET", "/api/permissions/dashboard", None))
    assert [x[0] for x in r] == [200, 200, 200] and not r[1][1]["data"]["is_guest"] and r[1][1]["data"]["service_id"] == "2000"
    assert _ruf(sid, ("POST", "/api/servers/select", {"service_id": "1001"}))[0][0] == 403                      # kein Zugang ohne Berechtigung
