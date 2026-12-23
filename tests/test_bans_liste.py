"""Bans und Whitelist im Dashboard: Zusatzangaben je Bann und keine Altlasten nach dem Entbannen.

    python3 -m pytest tests/test_bans_liste.py -q
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from test_airstrike import servers  # noqa: F401
from test_gluecksrad import _admin, slash  # noqa: F401
from test_spieler_dashboard import api, welt  # noqa: F401

SID = "1000"


@pytest.fixture
def liste(welt, monkeypatch):
    stand = {"bans": ["Alt", "Nitrado_Nur"], "wl": ["Anna"], "log": []}

    async def lesen_b(conn): return list(stand["bans"]), "general", "bans"
    async def lesen_w(conn): return list(stand["wl"]), "general", "whitelist"
    async def schreiben_b(conn, n, c, k): stand["bans"] = list(n); return True, ""
    async def melden(conn, art, namen, *a, **kw): stand["log"].append((art, list(namen))); return True
    monkeypatch.setattr(bot, "_read_banlist", lesen_b)
    monkeypatch.setattr(bot, "_read_whitelist", lesen_w)
    monkeypatch.setattr(bot, "_write_banlist", schreiben_b)
    monkeypatch.setattr(bot, "_ban_log_senden", melden)
    monkeypatch.setattr(bot, "_dash_rate_limited", lambda *a, **kw: None)
    monkeypatch.setattr(bot, "_audit_log", bot.deque(maxlen=100))
    monkeypatch.setattr(bot.cfg, "save_bans", lambda: None)
    monkeypatch.setattr(bot.cfg, "bans", {SID: {
        "alt": {"name": "alt", "reason": "Cheating", "banned_by": "Admin", "banned_at": "2026-12-01T10:00:00+00:00", "expires_at": time.time() + 60}},
        "2000": {"Nitrado_Nur": {"reason": "fremder Server"}}})
    stand["sid"] = _admin(welt, admin=False)
    return stand


def test_angaben_stehen_dabei_und_bleiben_je_server_getrennt(liste):
    st, d = api("GET", "/api/bans", liste["sid"])
    assert st == 200 and d["data"]["names"] == ["Alt", "Nitrado_Nur"]
    assert d["data"]["info"]["Alt"]["reason"] == "Cheating" and "Nitrado_Nur" not in d["data"]["info"]
    assert "info" not in api("GET", "/api/whitelist", liste["sid"])[1]["data"]


def test_neuer_bann_merkt_sich_grund_und_zeit(liste):
    assert api("POST", "/api/bans", liste["sid"], {"player": "Neu", "reason": "Duping"})[0] == 200
    i = api("GET", "/api/bans", liste["sid"])[1]["data"]["info"]["Neu"]
    assert i["reason"] == "Duping" and i["banned_by"].startswith("Dashboard") and i["banned_at"] and "expires_at" not in i


def test_altes_ablaufdatum_hebt_einen_neuen_dauerbann_nicht_auf(liste):
    """Zeitbann im Dashboard aufgehoben, danach dauerhaft gebannt: das alte Ende darf nicht mehr gelten."""
    assert api("DELETE", "/api/bans/Alt", liste["sid"])[0] == 200
    assert not any(k.lower() == "alt" for k in bot.cfg.bans[SID])
    assert api("POST", "/api/bans", liste["sid"], {"player": "Alt"})[0] == 200
    assert "expires_at" not in bot.cfg.bans[SID]["Alt"] and bot.cfg.bans["2000"]
    assert liste["log"] == [("unban", ["Alt"]), ("perm", ["Alt"])]
