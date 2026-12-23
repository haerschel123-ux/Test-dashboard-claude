"""Warenkorb im Spielerbereich: ein Ort, eine Abbuchung, ganz oder gar nicht – mit denselben Regeln wie ein Einzelkauf.

    python3 -m pytest tests/test_warenkorb.py -q
"""
import asyncio
import json
import os
import sys

import pytest
from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from test_airstrike import servers  # noqa: F401
from test_spieler_dashboard import ANDERER, G_A, U, _session, api, welt  # noqa: F401


class Datei:
    """cfgEffectArea.json im Speicher, damit der echte ShopManager laeuft."""
    def __init__(self):
        self.text, self.schreibt, self.geht = '{"Areas":[{"AreaName":"Vanilla"}],"SafePositions":[]}', 0, True

    def read_file_ex(self, _p): return self.text, "ok"

    def write_file(self, _p, t):
        self.schreibt += 1
        if self.geht:
            self.text = t
        return self.geht

    def __getattr__(self, _n): return lambda *a, **k: None

    @property
    def namen(self): return [a.get("Type") or a["AreaName"] for a in json.loads(self.text)["Areas"]]


@pytest.fixture
def laden(welt, monkeypatch):
    a = welt["a"]
    a.ftp = Datei()
    a.shop = bot.ShopManager(object(), a)
    monkeypatch.setattr(a.shop, "effect_area_path", lambda: "/m/cfgEffectArea.json")
    a.catalog.items += [
        {"name": "Paket", "classnames": ["Mosin9130", "Ammo_762x54", "Ammo_762x54"], "price": 300, "enabled": True, "max_amount_per_buy": 5},
        {"name": "Selten", "classname": "NVGoggles", "price": 10, "enabled": True, "max_amount_per_buy": 9,
         "purchase_limit": {"max": 2, "per_seconds": 3600, "shared": False, "exceptions": []}},
        {"name": "Gratis", "classname": "Apple", "price": 0, "enabled": True, "max_amount_per_buy": 9}]
    embeds = []

    async def feed(gid, key, embed, **kw): embeds.append(embed)
    monkeypatch.setattr(bot, "_post_feed", feed)
    bot.db.add_wallet(G_A, U, 1000 - bot.db.get_balance(G_A, U)[0])
    welt.update(datei=a.ftp, embeds=embeds, s=_session(gid=G_A, sid_="1000"))
    return welt


def wagen(w, *pos, pfad="/api/me/shop/cart", **kw):
    ort = {} if pfad.endswith("quote") else {"x": 6000, "z": 5000}
    return api("POST", pfad, w["s"], dict({"lang": "de", "items": [{"item": n, "amount": m} for n, m in pos]}, **{**ort, **kw}))


def geld(uid=U): return bot.db.get_balance(G_A, uid)[0]
def kaeufe(): return [(r["item_name"], r["amount"], r["total_price"]) for r in reversed(bot.db.purchases_of_user("1000", G_A, U, 50))]


def test_alles_in_einem_schreibvorgang_eine_abbuchung_eine_meldung(laden):
    st, d = wagen(laden, ("Kiste", 2), ("Paket", 1))
    assert st == 200, d
    assert laden["datei"].schreibt == 1 and laden["datei"].namen == ["Vanilla", "WoodenCrate", "WoodenCrate", "Mosin9130", "Ammo_762x54", "Ammo_762x54"]
    assert geld() == 500 and kaeufe() == [("Kiste", 2, 200), ("Paket", 1, 300)]
    assert [(p["item"], p["amount"]) for p in d["data"]["positionen"]] == [("Kiste", 2), ("Paket", 1)]
    e, = laden["embeds"]
    assert "3× Artikel" in e.description.replace("*", "") and "2× Kiste\n1× Paket" in [f.value for f in e.fields]
    # Jede Position traegt nur ihre eigenen Eintraege, sonst raeumte die Auslieferung die falschen weg.
    zeilen = bot.db.pending_purchases(guild_id=G_A, service_id="1000")
    assert sorted(len(json.loads(r["area_names"])) for r in zeilen) == [2, 3]


@pytest.mark.parametrize("pos,code", [
    ([("Kiste", 1), ("Vip-Kiste", 1)], "rolle"), ([("Kiste", 1), ("Aus", 1)], "item"), ([("Kiste", 1), ("Gibtsnicht", 1)], "item"),
    ([("Kiste", 2), ("kiste", 2)], "menge"), ([("Selten", 2), ("SELTEN", 1)], "limit"), ([("Paket", 4)], "guthaben"),
    ([("Kiste", 3), ("Paket", 3)], "guthaben"), ([], "leer")])
def test_eine_falsche_position_stoppt_alles(laden, pos, code):
    st, d = wagen(laden, *pos)
    assert st in (400, 402) and d["code"] == code, d
    assert geld() == 1000 and kaeufe() == [] and laden["datei"].schreibt == 0 and laden["embeds"] == []


@pytest.mark.parametrize("menge", [0, -1, 1.5, "2", True, None, 10 ** 9])
def test_unsinnige_mengen(laden, menge):
    st, _ = api("POST", "/api/me/shop/cart", laden["s"], {"items": [{"item": "Kiste", "amount": menge}], "x": 1, "z": 1})
    assert st == 400 and geld() == 1000 and laden["datei"].schreibt == 0


def test_kaputte_koerbe_und_zu_viele_items(laden):
    for items in (None, "x", [1], [{}], [{"item": "Kiste", "amount": 1}] * 201):
        assert api("POST", "/api/me/shop/cart", laden["s"], {"items": items, "x": 1, "z": 1})[0] == 400
    assert wagen(laden, *[(f"I{i}", 1) for i in range(26)])[1]["code"] == "zu_viele"


def test_gutschein_gilt_einmal_fuer_den_ganzen_wagen(laden):
    bot.db.gutschein_speichern(G_A, "FEST100", "fixed", 100, True, None, None, None, True)
    st, q = wagen(laden, ("Kiste", 1), ("Paket", 1), ("Selten", 1), pfad="/api/me/quote", art="wagen", gutschein="FEST100")
    assert st == 200 and q["data"]["gutschein_abzug"] == 100 and q["data"]["reicht"] is True and geld() == 1000
    assert bot.db.gutschein_holen(G_A, "FEST100")["uses"] == 0                       # die Vorschau loest nichts ein
    st, d = wagen(laden, ("Kiste", 1), ("Paket", 1), ("Selten", 1), gutschein="FEST100")
    assert st == 200 and geld() == 1000 - 310 and bot.db.gutschein_holen(G_A, "FEST100")["uses"] == 1
    assert sum(k[2] for k in kaeufe()) == 310 and all(k[2] >= 0 for k in kaeufe())
    assert d["data"]["total_text"] == q["data"]["total_text"]


def test_kostenloser_wagen_verbraucht_keinen_gutschein(laden):
    bot.db.gutschein_speichern(G_A, "FEST100", "fixed", 100, True, None, None, None, True)
    assert wagen(laden, ("Gratis", 2), gutschein="FEST100")[0] == 200
    assert geld() == 1000 and bot.db.gutschein_holen(G_A, "FEST100")["uses"] == 0


def test_gratis_gewinn_aus_dem_gluecksrad(laden):
    bot.db.rad_gratis_add(G_A, "1000", U, "Kiste", 1, 0)
    assert wagen(laden, ("Kiste", 2), ("Paket", 1))[0] == 200
    assert geld() == 600 and bot.db.rad_gratis_stand(G_A, "1000", U) == {}


def test_abbruch_beim_bezahlen_gibt_alles_zurueck(laden, monkeypatch):
    bot.db.gutschein_speichern(G_A, "FEST100", "fixed", 100, True, None, None, None, True)
    bot.db.rad_gratis_add(G_A, "1000", U, "Kiste", 1, 0)
    monkeypatch.setattr(bot.db, "try_spend_wallet", lambda *a: False)                # Geld inzwischen woanders ausgegeben
    st, d = wagen(laden, ("Kiste", 2), ("Paket", 1), gutschein="FEST100")
    assert st == 402 and d["code"] == "guthaben"
    assert laden["datei"].namen == ["Vanilla"] and kaeufe() == [] and laden["embeds"] == []
    assert bot.db.gutschein_holen(G_A, "FEST100")["uses"] == 0 and bot.db.rad_gratis_stand(G_A, "1000", U)["kiste"]["menge"] == 1


def test_datei_nicht_schreibbar_kostet_nichts(laden):
    laden["datei"].geht = False
    assert wagen(laden, ("Kiste", 1), ("Paket", 1))[0] == 500 and geld() == 1000 and kaeufe() == []


def test_zwei_bestellungen_zugleich_umgehen_das_limit_nicht(laden, monkeypatch):
    monkeypatch.setattr(bot, "_dash_rate_limited", lambda *a, **k: None)
    daten = [{"items": [{"item": "Selten", "amount": 2}, {"item": "Kiste", "amount": 1}], "x": 1, "z": 1},
             {"items": [{"item": "Kiste", "amount": 1}, {"item": "Selten", "amount": 2}], "x": 1, "z": 1}]

    async def lauf():
        async with TestClient(TestServer(bot.build_app())) as c:
            r = await asyncio.gather(*(c.post("/api/me/shop/cart", json=d, cookies={bot._SESS_COOKIE: laden["s"]}) for d in daten))
            return sorted(x.status for x in r)
    assert asyncio.run(asyncio.wait_for(lauf(), 20)) == [200, 409]
    assert sum(k[1] for k in kaeufe() if k[0] == "Selten") == 2 and geld() == 1000 - 120


def test_nur_mitglieder_und_nur_der_eigene_server(laden):
    assert api("POST", "/api/me/shop/cart", None, {"items": []})[0] == 401
    vor = geld(ANDERER)
    wagen(laden, ("Kiste", 1), uid=ANDERER, user_id=str(ANDERER), service_id="2000")
    assert geld(ANDERER) == vor and geld() == 900 and laden["b"].shop.aufrufe == []


def test_einzelkauf_unveraendert(laden):
    assert api("POST", "/api/me/shop/buy", laden["s"], {"item": "Paket", "amount": 2, "x": 1, "z": 1})[0] == 200
    e, = laden["embeds"]
    assert geld() == 400 and "2× Paket" in e.description and len(laden["datei"].namen) == 7 and not any(f.name in ("Warenkorb", "Cart") for f in e.fields)
