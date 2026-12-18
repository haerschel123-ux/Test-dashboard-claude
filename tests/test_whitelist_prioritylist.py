"""/whitelist enable|disable und /prioritylist add|remove|show.

Der interne Nitrado-Key von Whitelist-Schalter und Prioritaetsliste ist nicht
dokumentiert: getestet wird deshalb die Erkennung (Auto + Config-Override), das
Schreiben im Stil des bisherigen Werts, und dass NIE in ein geratenes Feld
geschrieben wird, wenn nichts gefunden wurde.
"""
import asyncio
import os
import sys
from types import SimpleNamespace

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

bot = pytest.importorskip("bot", reason="bot.py-Abhaengigkeiten nicht installiert")


class _Api:
    def __init__(self, settings, ok=True):
        self.settings, self.ok, self.geschrieben = settings, ok, []

    async def get_settings(self):
        return self.settings

    async def set_setting(self, category, key, value):
        self.geschrieben.append((category, key, value))
        if self.ok:
            self.settings.setdefault(category, {})[key] = value
        return self.ok, "" if self.ok else "boom"


def _conn(settings, ov=None, ok=True):
    ov = ov or {}
    return SimpleNamespace(api=_Api(settings, ok), get=lambda k, d=None: ov.get(k, d),
                           service_id="1")


def _itx(antworten):
    async def senden(*a, **k):
        antworten.append((a, k))

    async def defer(*a, **k):
        pass
    return SimpleNamespace(response=SimpleNamespace(defer=defer, send_message=senden),
                           followup=SimpleNamespace(send=senden), locale="de",
                           user=SimpleNamespace(id=1), guild_id=1, guild=None)


def _lauf(monkeypatch, cmd, conn, **kw):
    antworten = []

    async def rc(interaction, need_ftp=False, server=None):
        return conn
    monkeypatch.setattr(bot, "_require_conn", rc)
    monkeypatch.setattr(bot, "_subcmd_allowed", lambda i, k: True)
    asyncio.run(cmd.callback(_itx(antworten), **kw))
    return antworten


def _text(antw):
    a, k = antw[-1]
    emb = k.get("embed")
    if emb is not None:
        return emb.title + " " + " ".join(str(f.value) for f in emb.fields)
    return a[0]


# ── Erkennung ──────────────────────────────────────────────────────────
def test_schalter_wird_erkannt_und_liste_nicht_verwechselt():
    s = {"general": {"whitelist": "Anna\r\nBob", "whitelistEnabled": "false", "x": "true"}}
    c = _conn(s)
    assert bot._find_whitelist_schalter(c, s) == ("general", "whitelistEnabled", "false")


def test_schalter_nicht_gefunden_liefert_none():
    s = {"general": {"whitelist": "Anna", "motd": "true"}}
    assert bot._find_whitelist_schalter(_conn(s), s) is None


def test_schalter_override_hat_vorrang():
    s = {"a": {"whitelist_on": "false", "mein_key": "0"}}
    c = _conn(s, {"nitrado_whitelist_schalter_category": "a",
                  "nitrado_whitelist_schalter_key": "mein_key"})
    assert bot._find_whitelist_schalter(c, s) == ("a", "mein_key", "0")


@pytest.mark.parametrize("alt,an,neu", [
    ("false", True, "true"), ("true", False, "false"), ("False", True, "True"),
    ("0", True, "1"), ("1", False, "0"), ("off", True, "on"), ("yes", False, "no")])
def test_schalterwert_im_stil_des_alten_werts(alt, an, neu):
    assert bot._bool_wert_schreiben(alt, an) == neu


def test_prioritylist_erkennung_und_kein_geratener_key():
    s = {"general": {"prioritylist": "A\r\nB", "priorityEnabled": "true"}}
    assert bot._find_prioritylist_setting(_conn(s), s) == ("general", "prioritylist", "A\r\nB")
    assert bot._find_prioritylist_setting(_conn({"g": {"x": "1"}}), {"g": {"x": "1"}}) is None


# ── /whitelist enable | disable ────────────────────────────────────────
def test_enable_schaltet_ein_und_zweites_mal_nichts(monkeypatch):
    c = _conn({"general": {"whitelist": "Anna", "whitelistEnabled": "false"}})
    a = _lauf(monkeypatch, bot.whitelist_enable, c, server=None)
    assert c.api.geschrieben == [("general", "whitelistEnabled", "true")]
    assert "eingeschaltet" in _text(a)
    a = _lauf(monkeypatch, bot.whitelist_enable, c, server=None)
    assert len(c.api.geschrieben) == 1 and "bereits" in _text(a)


def test_disable_laesst_namensliste_unberuehrt(monkeypatch):
    c = _conn({"general": {"whitelist": "Anna\r\nBob", "whitelistEnabled": "true"}})
    _lauf(monkeypatch, bot.whitelist_disable, c, server=None)
    assert c.api.geschrieben == [("general", "whitelistEnabled", "false")]
    assert c.api.settings["general"]["whitelist"] == "Anna\r\nBob"


def test_enable_ohne_schalter_schreibt_nichts_und_nennt_kandidaten(monkeypatch):
    c = _conn({"general": {"whitelist": "Anna", "whitelist_mode": "strict"}})
    a = _lauf(monkeypatch, bot.whitelist_enable, c, server=None)
    assert c.api.geschrieben == []
    t = _text(a)
    assert "nitrado_whitelist_schalter_key" in t and "whitelist_mode" in t


def test_enable_api_ausfall_schreibt_nichts(monkeypatch):
    c = _conn(None)
    a = _lauf(monkeypatch, bot.whitelist_enable, c, server=None)
    assert c.api.geschrieben == [] and "nichts geändert" in _text(a)


def test_enable_schreibfehler_wird_gemeldet(monkeypatch):
    c = _conn({"general": {"whitelistEnabled": "false"}}, ok=False)
    a = _lauf(monkeypatch, bot.whitelist_enable, c, server=None)
    assert "nichts geändert" in _text(a) and "boom" in _text(a)


# ── /prioritylist ──────────────────────────────────────────────────────
def test_prioritylist_add_remove_show(monkeypatch):
    c = _conn({"general": {"prioritylist": "Anna"}})
    a = _lauf(monkeypatch, bot.prioritylist_add, c, spieler="Bob, anna ,Cid", server=None)
    assert c.api.settings["general"]["prioritylist"] == "Anna\r\nBob\r\nCid"
    assert "anna" in _text(a)                       # steht schon auf der Liste (ohne Gross/Klein)
    a = _lauf(monkeypatch, bot.prioritylist_remove, c, spieler="ANNA, Zed", server=None)
    assert c.api.settings["general"]["prioritylist"] == "Bob\r\nCid"
    assert "Zed" in _text(a)
    a = _lauf(monkeypatch, bot.prioritylist_show, c, server=None)
    assert "2 Spieler" in _text(a) and "Bob" in _text(a)


def test_prioritylist_ohne_feld_schreibt_nichts(monkeypatch):
    c = _conn({"general": {"whitelist": "Anna", "priorityMode": "true"}})
    for cmd, kw in ((bot.prioritylist_add, {"spieler": "X"}),
                    (bot.prioritylist_remove, {"spieler": "X"}), (bot.prioritylist_show, {})):
        a = _lauf(monkeypatch, cmd, c, server=None, **kw)
        assert "nitrado_prioritylist_category" in _text(a)
    assert c.api.geschrieben == []


def test_prioritylist_leer_und_ungueltiger_name(monkeypatch):
    c = _conn({"general": {"prioritylist": ""}})
    assert "leer" in _text(_lauf(monkeypatch, bot.prioritylist_show, c, server=None))
    assert "Keinen gültigen" in _text(_lauf(monkeypatch, bot.prioritylist_add, c,
                                            spieler="  ,  ", server=None))
    assert c.api.geschrieben == []


# ── Registrierung: optionaler server-Parameter mit Auswahl ─────────────
def test_befehle_haben_optionalen_server_mit_autocomplete():
    cmds = {c.name: c for c in bot.bot.tree.get_commands()}
    for gruppe, subs in (("whitelist", {"enable", "disable", "add", "remove", "show"}),
                         ("prioritylist", {"add", "remove", "show"})):
        g = cmds[gruppe]
        assert {c.name for c in g.commands} == subs
        for sub in g.commands:
            par = {p.name: p for p in sub.parameters}
            assert "server" in par and par["server"].required is False
            assert par["server"].autocomplete is True


def test_neue_berechtigungsschluessel_und_englische_beschreibung():
    keys = {d[0] for d in bot._SUBCMD_DEFS}
    assert {"whitelist_enable", "whitelist_disable", "prioritylist_add",
            "prioritylist_remove", "prioritylist_show"} <= keys
    for gruppe in ("whitelist", "prioritylist"):
        g = next(c for c in bot.bot.tree.get_commands() if c.name == gruppe)
        for sub in g.commands:
            assert sub.description in bot._BEFEHL_BESCHREIBUNG_EN or \
                str(getattr(sub, "_locale_description", "")) in bot._BEFEHL_BESCHREIBUNG_EN, sub.name
