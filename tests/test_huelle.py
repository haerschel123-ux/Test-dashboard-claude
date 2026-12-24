"""Das Grundgerüst des Dashboards: Kein Bereich darf beim Umbau verloren gehen.

    python3 -m pytest tests/test_huelle.py -q
"""
import base64
import os
import re
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from embedded_assets import _EMBEDDED_ASSETS

BEREICHE = {"overview", "feeds", "events", "diagnose", "zones", "factions", "discord_mgmt", "autotasks", "shop", "roleshop",
            "coupons", "tools", "map", "bans", "whitelist", "players", "economy", "announce", "server", "permissions",
            "payment", "options", "community", "setup", "serverfiles", "backup", "serverlist", "logs", "guildids", "modulmanager"}
KENNUNGEN = {"brand-avatar", "brand-name", "status-pill", "status-map", "status-players", "btn-refresh-status", "btn-lang",
             "btn-home", "me-avatar", "me-name", "me-status", "btn-logout", "bug-fab", "content", "toast",
             "footer-impressum", "footer-nutzungsbedingungen", "footer-datenschutz", "footer-avv"}


def _text(name):
    return zlib.decompress(base64.b64decode(_EMBEDDED_ASSETS[name])).decode("utf-8")


def test_jeder_bereich_genau_einmal_im_menue_und_mit_seite():
    html = _text("index.html")
    menue = re.findall(r'class="nav[^"]*"[^>]*data-view="(\w+)"', html)
    assert sorted(menue) == sorted(BEREICHE)
    assert set(re.findall(r'data-section="(\w+)"', html)) == BEREICHE
    js = _text("app.js")
    for bereich in BEREICHE:
        # Bans und Whitelist teilen sich einen Baukasten: nameList("bans", …)
        assert re.search(r"renderers\." + bereich + r"\s*=|\w+\(\"" + bereich + r"\", \"", js), bereich


def test_admin_bereiche_starten_verborgen():
    html = _text("index.html")
    for bereich in ("serverlist", "logs", "guildids", "modulmanager"):
        assert re.search(r'class="nav admin-only hidden"[^>]*data-view="' + bereich + '"', html), bereich


def test_alle_kennungen_genau_einmal():
    ids = re.findall(r'\bid="([^"]+)"', _text("index.html"))
    assert len(ids) == len(set(ids))
    assert KENNUNGEN <= set(ids)


def test_symbole_sind_vorhanden():
    js = _text("app.js")
    block = js[js.index("var ICO = {"):js.index("};", js.index("var ICO = {"))]
    vorhanden = set(re.findall(r'\b(\w+): "M', block))
    benutzt = set(re.findall(r'data-ico="(\w+)"', _text("index.html"))) | set(re.findall(r'\bico\("(\w+)"[,)] ?[^ ]', js)) - {"name"}
    assert benutzt <= vorhanden, benutzt - vorhanden


def test_schriften_kommen_vom_eigenen_server():
    """Kein Aufruf bei Google (Datenschutz); jede Schriftdatei ist eingebettet, samt Lizenz."""
    css = _text("styles.css")
    assert "fonts.googleapis" not in css and "fonts.gstatic" not in css and "fonts.g" not in _text("index.html")
    dateien = re.findall(r"url\(/(vendor/[^)]+\.woff2)\)", css)
    assert len(dateien) == 9
    for datei in dateien:
        assert zlib.decompress(base64.b64decode(_EMBEDDED_ASSETS[datei]))[:4] == b"wOF2"
    for lizenz in ("vendor/plex-LICENSE.txt", "vendor/barlow-saira-LICENSE.txt"):
        assert "SIL OPEN FONT LICENSE" in _text(lizenz).upper()


def _js_tabelle(js, name):
    block = js[js.index(f"var {name} = {{"):]
    return dict(re.findall(r'\b(\w+): "(\w+)"', block[:block.index("};")]))


def test_jedes_tool_und_jeder_feed_hat_ein_eigenes_symbol():
    import bot
    js = _text("app.js")
    block = js[js.index("var ICO = {"):js.index("};", js.index("var ICO = {"))]
    vorhanden = set(re.findall(r'\b(\w+): "M', block))
    tools, feeds, kacheln = (_js_tabelle(js, n) for n in ("TOOL_ICO", "FEED_ICO", "MGMT_ICO"))
    oeffner = js[js.index("var TOOL_OEFFNER = {"):]
    assert set(re.findall(r"^\s+(\w+):", oeffner[:oeffner.index("\n  };")], re.M)) <= set(tools)
    assert len(tools) == 46 and len(set(tools.values())) == 46          # keine zwei Tools mit demselben Zeichen
    assert set(bot.FEED_TYPES) <= set(feeds)
    assert set(tools.values()) | set(feeds.values()) | set(kacheln.values()) <= vorhanden


def test_aussehen_auswahl_passt_zum_server():
    """Was der Browser anbietet, muss der Server annehmen - sonst speichert der Knopf ins Leere."""
    import bot
    js = _text("app.js")
    grund = js[js.index("var DESIGN_GRUND = {"):]
    assert set(re.findall(r"^\s+(\w+): \[", grund[:grund.index("\n  };")], re.M)) | {"standard"} == set(bot._DESIGN_WAHL["grund"])
    layouts = js[js.index("var DESIGN_LAYOUTS = {"):]
    assert set(re.findall(r"^    (\w+): \{", layouts[:layouts.index("\n  };")], re.M)) == set(bot._DESIGN_WAHL["layout"])
