"""Aussehen des Dashboards je Discord-Konto (/api/design): nur feste Werte, je Konto getrennt.

    python3 -m pytest tests/test_design.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from test_airstrike import servers  # noqa: F401
from test_spieler_dashboard import _session, api, welt  # noqa: F401


@pytest.fixture(autouse=True)
def _leer(monkeypatch):
    monkeypatch.setattr(bot.cfg, "design", {})
    gespeichert = []
    echt = bot.cfg.save
    monkeypatch.setattr(bot.cfg, "save", lambda name, wert: gespeichert.append(name) if name == bot.DESIGN_FILE else echt(name, wert))
    return gespeichert


GUT = {"layout": "ausruestung", "grund": "marine", "akzent": "#83C5FF", "text": "standard", "hell": -50, "groesse": 130,
       "schrift": "klar", "ecken": "rund"}


def test_speichern_kommt_mit_der_sitzung_zurueck(welt, _leer):
    sid = _session(501)
    st, d = api("POST", "/api/design", sid, {"design": GUT})
    assert st == 200 and d["data"]["design"] == dict(GUT, akzent="#83c5ff")
    assert _leer == [bot.DESIGN_FILE]
    assert api("GET", "/api/session", sid)[1]["data"]["design"] == dict(GUT, akzent="#83c5ff")


def test_jedes_konto_hat_sein_eigenes_aussehen(welt):
    a, b = _session(501), _session(502)
    api("POST", "/api/design", a, {"design": {"layout": "feldkarte"}})
    assert api("GET", "/api/session", b)[1]["data"]["design"] is None
    api("POST", "/api/design", b, {"design": {"groesse": 110}})
    assert api("GET", "/api/session", a)[1]["data"]["design"] == {"layout": "feldkarte"}


def test_leer_setzt_auf_standard_zurueck(welt):
    sid = _session(501)
    api("POST", "/api/design", sid, {"design": GUT})
    assert api("POST", "/api/design", sid, {"design": {}})[0] == 200
    assert "501" not in bot.cfg.design
    assert api("GET", "/api/session", sid)[1]["data"]["design"] is None


@pytest.mark.parametrize("roh", [
    None, [], "x", {"layout": "fremd"}, {"layout": ["feldkarte"]}, {"akzent": "red"}, {"akzent": "#12345"},
    {"akzent": "#ffffff;background:url(//x)"}, {"text": "#ffffff\n"}, {"hell": 101}, {"hell": "10"}, {"hell": True}, {"groesse": 500},
    {"groesse": 1.5}, {"grund": 3}])
def test_ungueltige_werte_werden_abgelehnt(welt, roh):
    sid = _session(501)
    assert api("POST", "/api/design", sid, {"design": roh})[0] == 400
    assert bot.cfg.design == {}


def test_unbekannte_schluessel_fallen_weg_und_kaputte_datei_schadet_nicht(welt):
    sid = _session(501)
    assert api("POST", "/api/design", sid, {"design": {"layout": "feldkarte", "css": "body{}"}})[1]["data"]["design"] == {"layout": "feldkarte"}
    bot.cfg.design["501"] = {"layout": "kaputt"}
    st, d = api("GET", "/api/session", sid)
    assert st == 200 and d["data"]["design"] is None


def test_ohne_anmeldung_abgelehnt(welt):
    assert api("POST", "/api/design", None, {"design": GUT})[0] == 401
