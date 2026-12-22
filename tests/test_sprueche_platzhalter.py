"""Alle verfügbaren Platzhalter je Feed und der Schutz vor falsch geschriebenen Namen.

Zusage an den Betreiber: Ein Tippfehler in einem Spruch darf nie dazu führen, dass eine Angabe
im Feed fehlt oder "{kiler}" wörtlich in Discord steht.

    python3 -m pytest tests/test_sprueche_platzhalter.py -q
"""
import os
import re
import sys

import discord
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from log_parser import DayZLogParser
from test_airstrike import servers  # noqa: F401
from test_gluecksrad import slash  # noqa: F401
from test_spieler_dashboard import G_A, welt  # noqa: F401
from test_sprueche import _kanal_ok, _set_feed

KILL = {"type": "kill_pvp", "timestamp": "18:37:02", "killer": "Ozzie", "victim": "Marek", "weapon": "M4-A1",
        "distance": "182", "killer_id": "K1", "victim_id": "V1", "position": "7500.0, 7500.0, 200.0",
        "killer_position": None}


class Conn:
    service_id = "1000"
    name = "Mein Server"

    def __init__(self, privat=()):
        self.data = {"location_privacy_names": list(privat)}

    def get(self, key, default=None):
        return {"map_name": "ChernarusPlus"}.get(key, default)


def satz(zeilen, ev=None, feed_key="kill", sprache="de", conn=None, **feed):
    e = discord.Embed(title="t", description="alt")
    bot._spruch_embed_anwenden(e, dict(feed, sprueche=zeilen), feed_key, ev or KILL, sprache,
                               {"Ozzie": {"position": "7400.0, 7400.0, 190.0"}}, conn or Conn())
    return e.description


def test_jeder_angebotene_platzhalter_wird_gefuellt():
    ort = bot._nearest_location(7500, 7500, "ChernarusPlus")
    text = satz(["{killer}|{victim}|{weapon}|{distance}|{killer_id}|{victim_id}|{location}|{coords}|{killer_coords}"
                 "|{time}|{server}|{map}"])
    assert text == f"Ozzie|Marek|M4-A1|182 m|K1|V1|{ort or '7500 / 7500'}|7500 / 7500|7400 / 7400|18:37:02|Mein Server|ChernarusPlus"
    assert satz(["{map_link}"]).startswith("[Karte](https://")


def test_kein_feed_bietet_einen_namen_an_den_das_ereignis_nicht_kennt():
    """Jeder Name in der Auswahl muss auch einen Wert-Platz haben, sonst stünde immer 'unbekannt' da."""
    typ = {"suicide_death": "suicide", "connection_attempt": "connecting", "player_hit": "damage", "kill": "kill_pvp",
           "long_range_kill": "kill_pvp"}
    for key, s in bot._SPRUECHE.items():
        t = typ.get(key) or ("damage" if key.endswith("_hit") else "kill_env" if key.endswith("_death")
                             else key if key in ("connect", "disconnect", "unconscious", "conscious", "emote",
                                                 "combat_log", "rage_quit", "killstreak", "admin_action") else "basebuild")
        werte = {**bot._spruch_mehr_werte({"type": t}, "de", None, Conn()), **bot._spruch_werte({"type": t}, "de")}
        namen = s["platzhalter"] + s["mehr"]
        assert set(namen) <= set(werte), (key, set(namen) - set(werte))
        assert len(namen) == len(set(namen)), key


@pytest.mark.parametrize("getippt", [
    "{kiler}", "{Killer}", "{ killer }", "{KILLER}", "{mörder}", "{killer", "{killer)", "{killler}", "{killer_name}"])
def test_tippfehler_und_andere_schreibweisen_treffen_den_richtigen_namen(getippt):
    assert satz([getippt + " trifft"]) == "Ozzie trifft"


@pytest.mark.parametrize("feed_key,getippt,ziel", [
    ("kill", "{waffe}", "{weapon}"), ("kill", "{entfernung}", "{distance}"), ("kill", "{opfer}", "{victim}"),
    ("kill", "{killer-id}", "{killer_id}"), ("kill", "{ort}", "{location}"), ("kill", "{killerid}", "{killer_id}"),
    ("build", "{gegenstand}", "{object}"), ("build", "{item}", "{object}"), ("emote", "{gegenstand}", "{item}"),
    ("combat_log", "{seconds}", "{sekunden}"), ("player_hit", "{körperteil}", "{bodypart}")])
def test_schreibweise_haengt_am_feed(feed_key, getippt, ziel):
    s = bot._SPRUECHE[feed_key]
    assert bot._spruch_zeile_berichtigen(getippt, s["platzhalter"] + s["mehr"]) == (ziel, [])


def test_nicht_deutbarer_name_nimmt_eine_andere_zeile_statt_infos_zu_verlieren():
    for _ in range(20):
        assert satz(["{quatsch} weg", "{killer} > {victim}"]) == "Ozzie > Marek"
        text = satz(["{quatsch} weg"])                      # keine eigene Zeile brauchbar -> Standard
        assert "{" not in text and "Marek" in text and "Ozzie" in text
    ev = {"type": "emote", "player": "Ozzie", "emote": "wave"}
    assert satz(["{quatsch}"], ev, "emote") == "alt"        # nur_eigene: bisheriger Satz bleibt


def test_fehlender_wert_bevorzugt_andere_zeile_und_nennt_sonst_unbekannt():
    ev = dict(KILL, position=None, victim="Niemand")
    for _ in range(20):
        assert satz(["{victim} bei {location}", "{killer} > {victim}"], ev) == "Ozzie > Niemand"
    assert satz(["{victim} bei {location}"], ev) == "Niemand bei unbekannt"
    assert satz(["{victim} at {location}"], ev, sprache="en") == "Niemand at unknown"


def test_ort_bleibt_geheim_wenn_location_aus_oder_spieler_geschuetzt():
    for _ in range(20):
        text = satz(["{victim} bei {coords}"], location=False)
        assert "7500" not in text and "Marek" in text
        assert "7400" not in satz(["{killer} von {killer_coords}"], location=False)
    assert satz(["{victim} bei {coords}"], conn=Conn(privat=["marek"])) == "Marek bei unbekannt"
    assert satz(["{killer} von {killer_coords}"], conn=Conn(privat=["Ozzie"])) == "Ozzie von unbekannt"


def test_klammern_im_spielernamen_bleiben_text():
    assert satz(["{killer} > {victim}"], dict(KILL, killer="{victim}")) == "{victim} > Marek"


def test_speichern_berichtigt_oder_nennt_den_falschen_namen(welt, monkeypatch):
    _kanal_ok(monkeypatch)
    assert _set_feed(welt, "kill", {"channel_id": "123", "sprueche": ["{kiler} mit {Waffe}"]})[0] == 200
    assert bot.cfg.feed_settings(G_A, "kill", "1000")["sprueche"] == ["{killer} mit {weapon}"]
    st, d = _set_feed(welt, "kill", {"channel_id": "123", "sprueche": ["{quatsch} x"]})
    assert st == 400 and "{quatsch}" in str(d) and "{killer}" in str(d)
    assert bot.cfg.feed_settings(G_A, "kill", "1000")["sprueche"] == ["{killer} mit {weapon}"]
    st, d = _set_feed(welt, "shop_log", {"channel_id": "123", "sprueche": {"kauf": ["{spieler} zahlt {price}"]}})
    assert st == 200
    assert bot.cfg.feed_settings(G_A, "shop_log", "1000")["sprueche"] == {"kauf": ["{player} zahlt {preis}"]}


def test_alte_zeile_mit_falschem_namen_blockiert_den_feed_nicht(welt, monkeypatch):
    """Vor dieser Fassung gespeicherte Zeilen dürfen das Ändern von Farbe/Channel nicht verhindern."""
    _kanal_ok(monkeypatch)
    _set_feed(welt, "kill", {"channel_id": "123", "sprueche": ["{killer}"]})
    bot.cfg.server_feeds(G_A, "1000", anlegen=True)["kill"]["sprueche"] = ["{quatsch} alt"]
    assert _set_feed(welt, "kill", {"channel_id": "124", "sprueche": ["{quatsch} alt"]})[0] == 200
    assert _set_feed(welt, "kill", {"channel_id": "124", "sprueche": ["{quatsch} neu"]})[0] == 400


def test_shop_zeile_mit_preis_und_ort():
    bot.cfg.server_feeds(778, "1000", anlegen=True)["shop_log"] = {
        "channel_id": 5, "sprueche": {"kauf": ["{player}: {menge}x {item} für {preis} bei {ort} auf {server}"]}}
    try:
        text = bot._spruch_bot_zeile(778, Conn(), "shop_log", "kauf", {
            "player": "<@1>", "menge": "2", "item": "Kiste", "preis": "500", "ort": "Vybor"})
        assert text == "<@1>: 2x Kiste für 500 bei Vybor auf Mein Server"
    finally:
        bot.cfg.guilds.pop("778", None)


def test_echte_logzeilen_fuellen_die_angebotenen_namen():
    """Mit den echten ADM-Dateien: kein Satz darf eine offene Klammer behalten."""
    ordner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "adm")
    geprueft = 0
    for datei in sorted(os.listdir(ordner)):
        parser = DayZLogParser()
        with open(os.path.join(ordner, datei), encoding="utf-8", errors="replace") as f:
            for zeile in f:
                ev = parser.parse_line(zeile.rstrip("\n"))
                if not ev or bot._spruch_werte(ev, "de") is None:
                    continue
                t = ev["type"]
                key = {"kill_pvp": "kill", "damage": "player_hit", "kill_env": "unknown_death", "suicide": "suicide_death",
                       "connecting": "connection_attempt", "basebuild": "build"}.get(t, t)
                s = bot._SPRUECHE[key]
                zeile_alle = " ".join("{" + n + "}" for n in s["platzhalter"] + s["mehr"])
                text = satz([zeile_alle], ev, key)
                assert not re.search(r"\{[a-z_]+\}", text), (t, text)
                geprueft += 1
    assert geprueft > 50
