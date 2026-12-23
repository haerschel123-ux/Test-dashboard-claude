"""Liefer-Nachricht, Angebote, Shop-Auswertung, Geschenke, Tagesaufgaben, Wochenrückblick, Sicherung vor dem Zurückspielen
und der Kunden-Überblick in der Serverliste.

    python3 -m pytest tests/test_ideen.py -q
"""
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
import test_backup as tb
from test_airstrike import servers  # noqa: F401
from test_gluecksrad import _admin, slash  # noqa: F401
from test_spieler_dashboard import ANDERER, G_A, G_B, ROLLE_VIP, U, _Mitglied, _session, api, welt  # noqa: F401
from test_warenkorb import geld, kaeufe, laden, wagen  # noqa: F401


@pytest.fixture
def dms(laden, monkeypatch):  # noqa: F811
    """Discord-Nachrichten abfangen; Mitglieder wie in discord.py mit bot/name und durchsuchbarer Liste."""
    raus = []

    class Nutzer:
        def __init__(self, uid): self.id = uid

        async def send(self, embed): raus.append((self.id, embed))
    monkeypatch.setattr(bot.bot, "get_user", lambda uid: Nutzer(int(uid)), raising=False)
    monkeypatch.setattr(bot, "_mit_symbolen", lambda e: e)
    for m in laden["guilds"][G_A]._m.values():
        m.bot, m.name = False, f"konto{m.id}"
    monkeypatch.setattr(type(laden["guilds"][G_A]), "members", property(lambda g: list(g._m.values())), raising=False)
    async def feed(gid, key, embed, **kw):
        laden["embeds"].append(embed)
        return True, "sent"
    monkeypatch.setattr(bot, "_post_feed", feed)
    laden["a"].catalog.save = lambda: True
    laden["dms"] = raus
    laden["sa"] = _admin(laden, admin=False)
    return laden


def text(e): return " | ".join([str(e.title), str(e.description)] + [f"{f.name}: {f.value}" for f in e.fields] + [str(e.footer.text)])


# ── 1. Nachricht bei Lieferung ──
def liefern(w):
    async def lauf():
        w["a"].shop._last_restart_at = time.time() + 3600        # Neustart lange nach dem Kauf
        await w["a"].shop.on_restart_detected()
        await asyncio.gather(*list(bot._HINTERGRUND))
    asyncio.run(lauf())


def test_eine_nachricht_je_spieler_mit_allem(dms):
    assert wagen(dms, ("Kiste", 2), ("Paket", 1))[0] == 200
    liefern(dms)
    (uid, e), = dms["dms"]
    assert uid == U and "2× Kiste\n1× Paket" in text(e) and "6000 / 5000" in text(e) and "](http" in text(e)
    assert kaeufe() and all(r["status"] == "delivered" for r in bot.db.purchases_of_user("1000", G_A, U, 9))


def test_abgestellt_oder_geschlossen_stoert_nichts(dms, monkeypatch):
    assert api("GET", "/api/me/einstellungen", dms["s"])[1]["data"] == {"liefer_dm": True}
    assert api("POST", "/api/me/einstellungen", dms["s"], {"liefer_dm": "nein"})[0] == 400
    assert api("POST", "/api/me/einstellungen", dms["s"], {"liefer_dm": False})[1]["data"] == {"liefer_dm": False}
    wagen(dms, ("Kiste", 1)); liefern(dms)
    assert dms["dms"] == []
    bot.db.liefer_dm_setzen(U, True)

    def kaputt(_uid): raise RuntimeError("Discord weg")
    monkeypatch.setattr(bot.bot, "get_user", kaputt)
    wagen(dms, ("Kiste", 1)); liefern(dms)
    assert all(r["status"] == "delivered" for r in bot.db.purchases_of_user("1000", G_A, U, 9))


# ── 4. Angebote ──
def angebot(w, name="Kiste", methode="POST", **kw):
    return api(methode, f"/api/shop/items/{name}/angebot", w["sa"], dict({"prozent": 30, "stunden": 24}, **kw))


def test_angebot_gilt_fuer_alle_und_laeuft_ab(dms):
    st, d = angebot(dms)
    assert st == 200 and d["data"]["item"]["angebot"]["prozent"] == 30
    assert "−30 %" in text(dms["embeds"][-1]) and "Kiste" in text(dms["embeds"][-1])
    kiste = next(i for i in api("GET", "/api/me/shop", dms["s"])[1]["data"]["items"] if i["name"] == "Kiste")
    assert kiste["angebot"]["prozent"] == 30 and kiste["rabatt_preis_text"] and "70" in kiste["rabatt_preis_text"]
    st, d = wagen(dms, ("Kiste", 2))
    assert st == 200 and geld() == 1000 - 140 and "Angebot" in d["data"]["preis_zeile"]
    dms["a"].catalog.find("Kiste")["angebot"]["bis"] = time.time() - 1
    assert wagen(dms, ("Kiste", 1))[0] == 200 and geld() == 1000 - 240                     # abgelaufen: voller Preis
    kiste = next(i for i in api("GET", "/api/me/shop", dms["s"])[1]["data"]["items"] if i["name"] == "Kiste")
    assert "angebot" not in kiste and kiste["rabatt_preis_text"] is None


def test_angebot_und_rollenrabatt_addieren_sich_nicht(dms):
    dms["a"].catalog.find("Kiste")["discounts"] = [{"role_id": ROLLE_VIP, "typ": "percent", "betrag": 50}]
    angebot(dms)
    regeln = bot._item_regeln(dms["a"].catalog.find("Kiste"))
    assert bot._bester_rabatt(G_A, {ROLLE_VIP}, 100, regeln)[0] == 50 and bot._bester_rabatt(G_A, set(), 100, regeln)[0] == 30


@pytest.mark.parametrize("kw", [{"prozent": 0}, {"prozent": 96}, {"prozent": True}, {"prozent": "30"}, {"stunden": 0}, {"stunden": 721}, {"stunden": 1.5}])
def test_unsinnige_angebote(dms, kw):
    assert angebot(dms, **kw)[0] == 400 and "angebot" not in dms["a"].catalog.find("Kiste")


def test_angebot_beenden_und_grenzen(dms):
    angebot(dms, melden=False)
    assert dms["embeds"] == []
    assert angebot(dms, methode="DELETE")[1]["data"]["item"]["angebot"] is None
    assert angebot(dms, "Gibtsnicht")[0] == 404 and angebot(dms, "Aus")[0] == 400 and angebot(dms, "Gratis")[0] == 400
    assert api("POST", "/api/shop/items/Kiste/angebot", dms["s"], {"prozent": 5, "stunden": 1})[0] in (401, 403, 409)


# ── 2. Auswertung ──
def test_statistik_zaehlt_nur_echte_verkaeufe_dieses_servers(dms):
    wagen(dms, ("Kiste", 2), ("Paket", 1))
    db, jetzt = bot.db, time.time()
    db.create_purchase("1000", G_A, U, "x", "🎡 Mosin", "Mosin9130", 1, 0, 1, 0, 1, [])
    db.create_purchase("2000", G_B, U, "x", "Fremd", "A", 1, 9999, 1, 0, 1, [])
    alt = db.create_purchase("1000", G_A, ANDERER, "y", "Kiste", "WoodenCrate", 5, 400, 1, 0, 1, [])
    db._conn.execute("UPDATE purchases SET created_at=? WHERE id=?", (jetzt - 40 * 86400, alt)); db._conn.commit()
    d = api("GET", "/api/shop/statistik?tage=30", dms["sa"])[1]["data"]
    assert (d["kaeufe"], d["stueck"], d["kaeufer"], d["umsatz"], d["umsatz_vorher"]) == (2, 3, 1, 500, 400)
    assert [(a["name"], a["stueck"]) for a in d["artikel"]] == [("Kiste", 2), ("Paket", 1)]
    assert len(d["verlauf"]) == 30 and d["verlauf"][-1]["geld"] == 500 and "Selten" in d["ohne_verkauf"] and "Aus" not in d["ohne_verkauf"]
    assert api("GET", "/api/shop/statistik?tage=90", dms["sa"])[1]["data"]["umsatz"] == 900
    assert api("GET", "/api/shop/statistik", dms["s"])[0] in (401, 403, 409)


# ── 6. Geschenke ──
def schenken(w, *pos, an=ANDERER, **kw): return wagen(w, *pos, geschenk_an=str(an), **kw)


def offen(uid=ANDERER): return bot.db.rad_gewinne_offen(G_A, "1000", uid)


def test_geschenk_zahlt_der_kaeufer_und_der_beschenkte_loest_ein(dms):
    st, d = schenken(dms, ("Kiste", 2), ("Paket", 1), nachricht="  Viel   **Spaß** @everyone ")
    assert st == 200 and geld() == 500 and dms["datei"].schreibt == 0, d
    assert [r["name"] for r in offen()] == ["Paket", "Kiste"] or [r["name"] for r in offen()] == ["Kiste", "Paket"]
    assert [r["status"] for r in bot.db.purchases_of_user("1000", G_A, U, 9)] == ["gift", "gift"]
    assert bot.db.pending_purchases(guild_id=G_A, service_id="1000") == []                 # nichts zu liefern, bis eingeloest wird
    asyncio.run(asyncio.sleep(0))
    s2 = _session(ANDERER, gid=G_A, sid_="1000")
    g = [x for x in api("GET", "/api/me/rad", s2)[1]["data"]["gewinne"] if x["name"] == "Paket"][0]
    assert g["geschenk"] == {"von": f"User{U}", "nachricht": "Viel **Spaß** @everyone"}
    st, d = api("POST", "/api/me/rad/einloesen", s2, {"id": g["id"], "x": 100, "z": 200})
    assert st == 200 and dms["datei"].namen == ["Vanilla", "Mosin9130", "Ammo_762x54", "Ammo_762x54"], d
    assert bot.db.purchases_of_user("1000", G_A, ANDERER, 9)[0]["item_name"] == "🎁 Paket"
    assert api("POST", "/api/me/rad/einloesen", s2, {"id": g["id"], "x": 1, "z": 2})[0] == 404
    # In der Auswertung zaehlt der Kauf einmal, das Einloesen nicht.
    assert api("GET", "/api/shop/statistik", dms["sa"])[1]["data"]["umsatz"] == 500


def test_nachricht_an_den_beschenkten_ist_entschaerft(dms):
    async def lauf():
        g = bot._Geschenk(ANDERER, "x", "@everyone **fett** [a](http://b)")
        w = bot._wagen_pruefen(dms["a"], G_A, U, [("Kiste", 1)], set(), None, 0.0, 0.0, None, False)
        assert (await bot._wagen_ausfuehren(dms["a"], G_A, U, "Ich", w, g)).ok
        await asyncio.gather(*list(bot._HINTERGRUND))
    asyncio.run(lauf())
    (uid, e), = dms["dms"]
    assert uid == ANDERER and "**fett**" not in text(e) and "@everyone" not in text(e) and "1× Kiste" in text(e)


def test_grenzen_beim_schenken(dms):
    assert schenken(dms, ("Kiste", 1), an=U)[0] == 400                                     # nicht sich selbst
    assert schenken(dms, ("Kiste", 1), an=999)[0] == 404 and schenken(dms, ("Kiste", 1), an="abc")[0] == 404
    assert schenken(dms, ("Kiste", 1), nachricht="x" * 201)[0] == 400
    dms["guilds"][G_A]._m[ANDERER].bot = True
    assert schenken(dms, ("Kiste", 1))[0] == 400
    dms["guilds"][G_A]._m[ANDERER].bot = False
    assert schenken(dms, ("Vip-Kiste", 1))[0] == 400                                       # Kaeufer ohne Rolle
    dms["guilds"][G_A]._m[U].roles, dms["guilds"][G_A]._m[ANDERER].roles = _Mitglied(U, [ROLLE_VIP]).roles, []
    st, d = schenken(dms, ("Vip-Kiste", 1))
    assert st == 400 and d["code"] == "geschenk"                                           # Beschenkter ohne Rolle
    assert schenken(dms, ("Paket", 4))[1]["code"] == "guthaben"
    assert geld() == 1000 and offen() == []


def test_schenken_umgeht_kauf_und_tageslimit_nicht(dms):
    assert schenken(dms, ("Selten", 2))[0] == 200
    assert schenken(dms, ("Selten", 1))[1]["code"] == "limit" and wagen(dms, ("Selten", 1))[1]["code"] == "limit"
    for _ in range(9):
        assert schenken(dms, ("Gratis", 1))[0] == 200
    assert schenken(dms, ("Gratis", 1))[1]["code"] == "geschenk" and len(offen()) == 10


def test_geschenke_ausschalten(dms):
    assert api("POST", "/api/shop/geschenke", dms["s"], {"erlaubt": False})[0] in (401, 403, 409)
    assert api("POST", "/api/shop/geschenke", dms["sa"], {"erlaubt": False})[0] == 200
    assert api("GET", "/api/me/shop", dms["s"])[1]["data"]["geschenke"] is False
    assert schenken(dms, ("Kiste", 1))[0] == 409 and geld() == 1000 and wagen(dms, ("Kiste", 1))[0] == 200
    assert dms["b"].get("geschenke_aus", False) is False


def test_mitglieder_suche(dms):
    assert api("GET", "/api/me/mitglieder?q=u", dms["s"])[1]["data"]["mitglieder"] == []
    assert [m["id"] for m in api("GET", "/api/me/mitglieder?q=USER", dms["s"])[1]["data"]["mitglieder"]] == [str(ANDERER)]
    assert api("GET", "/api/me/mitglieder?q=user")[0] == 401


# ── 7. Tagesaufgaben ──
@pytest.fixture
def aufgaben(dms):
    def setzen(*liste, enabled=True, pro_tag=10, auto=False):
        return api("POST", "/api/economy/aufgaben", dms["sa"], {"enabled": enabled, "auto": auto, "pro_tag": pro_tag, "pro_woche": 5, "pro_monat": 5, "aufgaben": [
            dict({"id": f"a{i}", "belohnung": 50, "zeitraum": "tag"}, **a) for i, a in enumerate(liste)]})
    dms["setzen"] = setzen
    bot.db.create_link(G_A, U, "Falke") if hasattr(bot.db, "create_link") else bot.db._conn.execute(
        "INSERT INTO links (guild_id, user_id, ingame_name, created_at) VALUES (?,?,?,?)", (G_A, U, "Falke", time.time()))
    return dms


def holen(w, id_="a0", s=None): return api("POST", "/api/me/aufgaben/abholen", s or w["s"], {"id": id_})


def stand(w): return {a["id"]: a["stand"] for a in api("GET", "/api/me/aufgaben", w["s"])[1]["data"]["aufgaben"]}


def test_aufgaben_sind_erst_aus_und_dann_je_server(aufgaben):
    assert api("GET", "/api/me/aufgaben", aufgaben["s"])[1]["data"]["aktiv"] is False
    assert api("GET", "/api/economy/aufgaben", aufgaben["sa"])[1]["data"]["enabled"] is False
    assert aufgaben["setzen"]({"typ": "kills", "ziel": 1})[0] == 200
    assert api("GET", "/api/me/aufgaben", aufgaben["s"])[1]["data"]["aktiv"] is True
    assert bot._aufgaben_einstellungen(aufgaben["b"])["enabled"] is False


def test_kills_zaehlen_je_opfer_einmal_und_nur_heute(aufgaben):
    aufgaben["setzen"]({"typ": "opfer", "ziel": 2}, {"typ": "opfer", "ziel": 1, "meter": 200}, {"typ": "kills", "ziel": 9})
    db = bot.db
    for opfer, weite in (("Rabe", "50"), ("rabe", "60"), ("Falke", "900")):
        db.record_kill("1000", "falke", "k", opfer, "v", "M4", weite)
    db.record_kill("2000", "Falke", "k", "Fremd", "v", "M4", "500")
    assert stand(aufgaben) == {"a0": 1, "a1": 0, "a2": 2} and holen(aufgaben)[0] == 409
    db.record_kill("1000", "Falke", "k", "Dachs", "v", "M4", "250.5")
    assert stand(aufgaben) == {"a0": 2, "a1": 1, "a2": 3}
    vorher = geld()
    assert holen(aufgaben)[0] == 200 and geld() == vorher + 50
    assert holen(aufgaben)[0] == 409 and geld() == vorher + 50                               # nur einmal
    db._conn.execute("UPDATE kills SET created_at=created_at-86400"); db._conn.commit()
    assert stand(aufgaben) == {"a0": 0, "a1": 0, "a2": 0}


def test_umgehaengter_name_bringt_keine_zweite_belohnung(aufgaben):
    aufgaben["setzen"]({"typ": "kills", "ziel": 1})
    bot.db.record_kill("1000", "Falke", "k", "Rabe", "v", "M4", "5")
    assert holen(aufgaben)[0] == 200
    bot.db._conn.execute("UPDATE links SET user_id=?", (ANDERER,)); bot.db._conn.commit()
    s2, vorher = _session(ANDERER, gid=G_A, sid_="1000"), geld(ANDERER)
    assert holen(aufgaben, s=s2)[0] == 409 and geld(ANDERER) == vorher


def test_aktionen_aus_dem_log_zaehlen_auch_ohne_belohnung(aufgaben):
    aufgaben["setzen"]({"typ": "bauen", "ziel": 3}, {"typ": "emote", "ziel": 1}, {"typ": "flagge", "ziel": 1}, {"typ": "login", "ziel": 1})

    async def lauf():
        for k in ("build", "place", "build", "emote", "flag_raise", "connect", "dismantle"):
            await bot.DayZBot._aktion_auszahlen(bot.bot, aufgaben["a"], [G_A], "FALKE", k)
        await bot.DayZBot._aktion_auszahlen(bot.bot, aufgaben["b"], [G_B], "Falke", "emote")
    asyncio.run(lauf())
    assert stand(aufgaben) == {"a0": 3, "a1": 1, "a2": 1, "a3": 1}
    assert bot.db._conn.execute("SELECT COUNT(*) FROM aktion_tage WHERE service_id='2000'").fetchone()[0] == 0     # dort aus
    bot.db.aktion_aufraeumen(time.time() + 30 * 86400)
    assert bot.db._conn.execute("SELECT COUNT(*) FROM aktion_tage").fetchone()[0] > 0       # der Monat braucht sie noch
    bot.db.aktion_aufraeumen(time.time() + 42 * 86400)
    assert bot.db._conn.execute("SELECT COUNT(*) FROM aktion_tage").fetchone()[0] == 0


def auszahlen(w, jetzt=None, conn="a"):
    async def lauf():
        n = await bot._aufgaben_auszahlen(w[conn], jetzt or time.time())
        await asyncio.gather(*list(bot._HINTERGRUND))
        return n
    return asyncio.run(lauf())


def test_belohnung_kommt_von_selbst_genau_einmal(aufgaben):
    aufgaben["setzen"]({"typ": "kills", "ziel": 1}, {"typ": "emote", "ziel": 2, "belohnung": 70}, auto=True)
    vorher = geld()
    assert auszahlen(aufgaben) == 0 and geld() == vorher
    bot.db.record_kill("1000", "FALKE", "k", "Rabe", "v", "M4", "5")
    bot.db.aktion_zaehlen("1000", "falke", "emote")
    assert auszahlen(aufgaben) == 1 and geld() == vorher + 50 and auszahlen(aufgaben) == 0
    (uid, e), = aufgaben["dms"]
    assert uid == U and "Einen Kill erzielen" in text(e) and "50" in text(e)
    assert holen(aufgaben)[0] == 409                                                        # auch von Hand nicht noch einmal
    bot.db.aktion_zaehlen("1000", "falke", "emote")
    assert auszahlen(aufgaben) == 1 and geld() == vorher + 120
    d = api("GET", "/api/me/aufgaben", aufgaben["s"])[1]["data"]
    assert d["auto"] is True and all(a["abgeholt"] for a in d["aufgaben"])


def test_automatisch_nur_wenn_eingeschaltet_und_nur_auf_diesem_server(aufgaben):
    aufgaben["setzen"]({"typ": "kills", "ziel": 1})
    bot.db.record_kill("1000", "Falke", "k", "Rabe", "v", "M4", "5")
    assert auszahlen(aufgaben) == 0 and auszahlen(aufgaben, conn="b") == 0
    aufgaben["setzen"]({"typ": "kills", "ziel": 1}, auto=True, enabled=False)
    assert auszahlen(aufgaben) == 0


def test_kurz_vor_mitternacht_geschafft_verfaellt_nicht(aufgaben):
    aufgaben["setzen"]({"typ": "kills", "ziel": 1}, auto=True)
    mitternacht = time.time() // 86400 * 86400
    bot.db.record_kill("1000", "Falke", "k", "Rabe", "v", "M4", "5")
    bot.db._conn.execute("UPDATE kills SET created_at=?", (mitternacht - 20,)); bot.db._conn.commit()
    assert auszahlen(aufgaben, mitternacht + 3600) == 0
    assert auszahlen(aufgaben, mitternacht + 60) == 1 and auszahlen(aufgaben, mitternacht + 120) == 0


def test_spielzeit_der_laufenden_sitzung_zaehlt(aufgaben):
    aufgaben["setzen"]({"typ": "spielzeit", "ziel": 5}, auto=True)
    mittag = time.time() // 86400 * 86400 + 43200
    bot.db._conn.execute("INSERT INTO sessions (service_id, ingame_name, connect_ts, last_seen_ts) VALUES ('1000','Falke',?,?)", (mittag - 240, mittag))
    bot.db._conn.commit()
    assert auszahlen(aufgaben, mittag) == 0 and auszahlen(aufgaben, mittag + 70) == 1


def utc(*a): return ts(*a, zone="UTC")


@pytest.mark.parametrize("art,jetzt,key,von,bis", [
    ("tag", (2026, 12, 23, 14, 5), "2026-12-23", (2026, 12, 23), (2026, 12, 24)), ("woche", (2026, 12, 23, 14), "W2026-12-21", (2026, 12, 21), (2026, 12, 28)),
    ("woche", (2026, 12, 21, 0), "W2026-12-21", (2026, 12, 21), (2026, 12, 28)), ("woche", (2027, 1, 3, 23, 59), "W2026-12-28", (2026, 12, 28), (2027, 1, 4)),
    ("monat", (2026, 12, 31, 23, 59), "2026-12", (2026, 12, 1), (2027, 1, 1)), ("monat", (2028, 2, 29, 1), "2028-02", (2028, 2, 1), (2028, 3, 1))])
def test_zeitraeume(art, jetzt, key, von, bis):
    assert bot._aufgaben_zeitraum(art, utc(*jetzt)) == (key, utc(*von), utc(*bis))


def test_tag_woche_und_monat_zaehlen_getrennt(aufgaben):
    aufgaben["setzen"]({"typ": "kills", "ziel": 9}, {"typ": "kills", "ziel": 9, "zeitraum": "woche"}, {"typ": "kills", "ziel": 9, "zeitraum": "monat"},
                       {"typ": "emote", "ziel": 9, "zeitraum": "woche"}, {"typ": "emote", "ziel": 9, "zeitraum": "monat"},
                       {"typ": "spielzeit", "ziel": 999, "zeitraum": "tag"}, {"typ": "spielzeit", "ziel": 999, "zeitraum": "woche"},
                       {"typ": "spielzeit", "ziel": 999, "zeitraum": "monat"})
    db, mi = bot.db, utc(2026, 12, 23, 12)                                          # Mittwoch
    for wann in (mi, mi - 60, mi - 86400, mi - 2 * 86400, mi - 3 * 86400, mi - 30 * 86400):    # 2x heute, Di, Mo, So (Vorwoche), Vormonat
        db.record_kill("1000", "Falke", "k", "Rabe", "v", "M4", "5")
        db._conn.execute("UPDATE kills SET created_at=? WHERE id=(SELECT MAX(id) FROM kills)", (wann,))
        db.aktion_zaehlen("1000", "Falke", "emote", wann)
        db._conn.execute("INSERT INTO playtime_days VALUES (?,?,?,?,600) ON CONFLICT DO NOTHING", (G_A, "1000", "Falke", time.strftime("%Y-%m-%d", time.gmtime(wann))))
    db._conn.commit()
    d = {a["id"]: a["stand"] for a in bot._aufgaben_mit_stand(aufgaben["a"], G_A, U, ["Falke"], bot._aufgaben_aktuell(aufgaben["a"], mi), mi)}
    assert d == {"a0": 2, "a1": 4, "a2": 5, "a3": 4, "a4": 5, "a5": 10, "a6": 30, "a7": 40}


def test_wochenaufgabe_zahlt_einmal_je_woche(aufgaben):
    aufgaben["setzen"]({"typ": "emote", "ziel": 3, "zeitraum": "woche"}, auto=True)
    di, vorher = utc(2026, 12, 22, 12), geld()
    for tag in (0, 1, 2):
        bot.db.aktion_zaehlen("1000", "Falke", "emote", di + tag * 86400)
    assert auszahlen(aufgaben, di + 86400) == 0 and auszahlen(aufgaben, di + 2 * 86400) == 1
    bot.db.aktion_zaehlen("1000", "Falke", "emote", di + 3 * 86400)
    assert auszahlen(aufgaben, di + 3 * 86400) == 0 and geld() == vorher + 50
    for _ in range(3):
        bot.db.aktion_zaehlen("1000", "Falke", "emote", di + 7 * 86400)
    assert auszahlen(aufgaben, di + 7 * 86400) == 1 and geld() == vorher + 100


def test_null_aufgaben_und_groessere_ziele(aufgaben):
    r = {"enabled": True, "auto": True, "pro_tag": 0, "pro_woche": 1, "pro_monat": 0, "aufgaben": [
        {"id": i, "zeitraum": z, "typ": "kills", "ziel": n, "belohnung": 1} for i, z, n in (("a", "tag", 200), ("b", "woche", 1400), ("c", "monat", 6200))]}
    assert api("POST", "/api/economy/aufgaben", aufgaben["sa"], r)[1]["data"]["laufend"] == ["b"]
    assert api("POST", "/api/economy/aufgaben", aufgaben["sa"], {**r, "pro_monat": 11})[0] == 400
    assert isinstance(bot._aufgaben_pruefen(bot._AUFGABEN_STANDARD), dict)


def test_ortsnamen_kommen_aus_der_genauen_liste():
    nah = bot._nearest_location
    assert nah(6780, 2320, "ChernarusPlus") == "Chernogorsk" and nah(10290, 1990, "ChernarusPlus") == "Elektrozavodsk"
    assert nah(6600, 11200, "Livonia") == "Brena" and nah(6600, 11200, "dayzOffline.enoch") == "Brena"
    assert nah(2946, 7693, "ChernarusPlus") != "Chernogorsk"                                # stand frueher faelschlich in der Liste
    for karte in ("ChernarusPlus", "Livonia", "Sakhal", "Nasdara"):
        namen = [o["name"] for o in bot._aufgaben_orte(karte)]
        assert len(namen) == len(set(namen)) > 40


def test_kombi_ort_waffe_entfernung_beim_selben_kill(aufgaben):
    assert aufgaben["a"].get("map_name") == "Livonia"
    st, d = aufgaben["setzen"]({"typ": "kills", "ziel": 1, "ort": "Brena"}, {"typ": "kills", "ziel": 5, "ort": "Brena", "waffe": "m4", "meter": 100},
                               {"typ": "kills", "ziel": 5}, {"typ": "bauen", "ziel": 5, "ort": "Brena"})
    assert st == 200 and d["data"]["aufgaben"][0]["ort"] == "Brena" and any(o["name"] == "Brena" for o in d["data"]["orte"])
    db = bot.db
    for waffe, weite, wo in (("M4-A1", "150", "Brena"), ("M4-A1", "50", "Brena"), ("SVD", "150", "Brena"), ("M4-A1", "150", "Lukow"), ("M4-A1", "150", None)):
        db.record_kill("1000", "Falke", "k", "Rabe", "v", waffe, weite, wo)
    db.aktion_zaehlen("1000", "Falke", "build", None, "Brena"); db.aktion_zaehlen("1000", "Falke", "place", None, "Lukow")
    assert stand(aufgaben) == {"a0": 1, "a1": 1, "a2": 5, "a3": 1}
    d = {a["id"]: a for a in bot._aufgaben_aktuell(aufgaben["a"], time.time())}
    assert bot._aufgabe_satz(d["a0"], False) == "Einen Kill nahe Brena erzielen" and bot._aufgabe_satz(d["a2"], False) == "5 Kills erzielen"
    assert bot._aufgabe_satz(d["a1"], False) == "5 Kills nahe Brena mit m4 aus mindestens 100 m erzielen"
    assert bot._aufgabe_satz(d["a1"], True) == "Get 5 kills from at least 100 m with m4 near Brena"


def test_der_ort_kommt_aus_dem_log_wie_im_feed(aufgaben):
    a = aufgaben["a"]
    a.parser = SimpleNamespace(player_positions={"Falke": {"position": "3530.0, 11960.0, 200.0"}})
    kill = {"type": "kill_pvp", "killer": "Falke", "victim": "Rabe", "position": "6600.0, 11200.0, 190.0", "killer_position": "3530.0, 11960.0, 200.0"}
    assert bot._ev_ort(a, kill) == "Brena"                                                 # wo das Opfer stand
    assert bot._spruch_ort_werte(kill["position"], "de", a)["location"] == "Brena"         # derselbe Name im Feed
    assert bot._ev_ort(a, {"type": "basebuild", "player": "Falke"}) == "Lukow" and bot._ev_ort(a, {"type": "emote", "player": "Weg"}) is None


def test_nach_kartenwechsel_pausiert_die_orts_aufgabe(aufgaben):
    aufgaben["setzen"]({"typ": "kills", "ziel": 1, "ort": "Brena"}, {"typ": "kills", "ziel": 1})
    aufgaben["a"].data["map_name"] = "Sakhal"
    assert [a["id"] for a in bot._aufgaben_aktuell(aufgaben["a"], time.time())] == ["a1"]
    assert bot._aufgaben_einstellungen(aufgaben["a"])["aufgaben"][0]["ort"] == "Brena"      # bleibt gespeichert


def test_alte_datenbank_bekommt_die_ort_spalte(tmp_path):
    p = str(tmp_path / "alt.db")
    db = bot.EconomyDB(p); db.record_kill("1000", "A", "1", "B", "2", "M4", "5")
    db._conn.execute("ALTER TABLE kills DROP COLUMN ort"); db._conn.commit(); db._conn.close()
    db = bot.EconomyDB(p); db.record_kill("1000", "A", "1", "C", "2", "M4", "5", "Brena")
    assert [r["ort"] for r in db._conn.execute("SELECT ort FROM kills ORDER BY id")] == [None, "Brena"]


def test_ohne_verknuepfung_gibt_es_nichts(aufgaben):
    aufgaben["setzen"]({"typ": "kills", "ziel": 1})
    bot.db._conn.execute("DELETE FROM links"); bot.db._conn.commit()
    assert api("GET", "/api/me/aufgaben", aufgaben["s"])[1]["data"]["verknuepft"] is False and holen(aufgaben)[0] == 409


def test_tagesauswahl_ist_fest_und_wechselt(aufgaben):
    aufgaben["setzen"](*[{"typ": "emote", "ziel": i + 1} for i in range(12)], pro_tag=3)
    tage = [tuple(a["id"] for a in bot._aufgaben_aktuell(aufgaben["a"], 1.8e9 + i * 86400)) for i in range(10)]
    assert all(len(t) == 3 for t in tage) and len(set(tage)) > 3 and tage[0] == tuple(a["id"] for a in bot._aufgaben_aktuell(aufgaben["a"], 1.8e9))


@pytest.mark.parametrize("a", [{"typ": "zombies", "ziel": 1}, {"typ": "kills", "ziel": 0}, {"typ": "kills", "ziel": True}, {"typ": "kills", "ziel": 1, "belohnung": 0},
                               {"typ": "kills", "ziel": 1, "belohnung": -5}, {"typ": "kills", "ziel": 1, "meter": 5}, {"typ": "kills", "ziel": 1, "ort": "Atlantis"}, {"typ": "kills", "ziel": 1, "ort": ["Brena"]},
                               {"typ": "kills", "ziel": 1, "waffe": "x" * 61}, {"typ": "kills", "ziel": 1, "meter": True}, {"typ": ["x"], "ziel": 1}, {"typ": "kills", "ziel": 1, "zeitraum": "jahr"}, {"typ": "kills", "ziel": 201}])
def test_unsinnige_aufgaben(aufgaben, a):
    assert aufgaben["setzen"](a)[0] == 400


# ── 8. Wochenrückblick ──
def ts(*a, zone="Europe/Berlin"): return datetime(*a, tzinfo=ZoneInfo(zone)).timestamp()


@pytest.mark.parametrize("jetzt,ende", [((2026, 12, 20, 18, 59), (2026, 12, 13, 19)), ((2026, 12, 20, 19, 0), (2026, 12, 20, 19)),
                                        ((2026, 12, 21, 8, 0), (2026, 12, 20, 19)), ((2026, 12, 19, 23, 0), (2026, 12, 13, 19)),
                                        ((2026, 3, 29, 20, 0), (2026, 3, 29, 19))])
def test_termin(jetzt, ende):
    von, bis, datum = bot._woche_termin(ts(*jetzt), "Europe/Berlin")
    assert bis == ts(*ende) and datum == "%d-%02d-%02d" % ende[:3] and 6.9 * 86400 < bis - von < 7.1 * 86400


@pytest.fixture
def woche(dms, monkeypatch):
    sonntag = ts(2026, 12, 20, 19, 5)
    monkeypatch.setattr(bot.cfg, "guilds", {str(G_A): {"channels": {}}})
    monkeypatch.setattr(bot.cfg, "feed_settings", lambda gid, key, sid=None: {"enabled": True} if (gid, key, sid) == (G_A, "weekly_recap", "1000") else None)

    async def zone(_c): return "Europe/Berlin", "standard"
    monkeypatch.setattr(bot, "_server_zeitzone", zone)
    for k, v, w, d, tage in (("Falke", "Rabe", "Mosin", "612", 1), ("Falke", "Dachs", "M4", "20", 2), ("Rabe", "Falke", "M4", "?", 3), ("Alt", "Rabe", "SVD", "999", 9)):
        bot.db.record_kill("1000", k, "a", v, "b", w, d)
        bot.db._conn.execute("UPDATE kills SET created_at=? WHERE id=(SELECT MAX(id) FROM kills)", (sonntag - tage * 86400,))
    bot.db._conn.commit()
    dms["t"] = sonntag
    return dms


def test_rueckblick_genau_einmal(woche):
    lauf = lambda t: asyncio.run(bot._wochenrueckblick_fuer(woche["a"], t))  # noqa: E731
    assert lauf(woche["t"] - 600) is False and lauf(woche["t"] + 30 * 3600) is False and woche["embeds"] == []
    assert lauf(woche["t"]) is True and lauf(woche["t"] + 600) is False
    e, = woche["embeds"]
    assert "**Falke** · 2 Kills" in text(e) and "612 m · Mosin" in text(e) and "999" not in text(e)
    assert asyncio.run(bot._wochenrueckblick_fuer(woche["b"], woche["t"])) is False


def test_leere_woche_bleibt_still_und_stoerung_wird_wiederholt(woche, monkeypatch):
    async def stoerung(*a, **kw): return False, "discord_http_error"

    async def geht(gid, key, e, **kw): woche["embeds"].append(e); return True, "sent"
    monkeypatch.setattr(bot, "_post_feed", stoerung)
    assert asyncio.run(bot._wochenrueckblick_fuer(woche["a"], woche["t"])) is False
    monkeypatch.setattr(bot, "_post_feed", geht)
    assert asyncio.run(bot._wochenrueckblick_fuer(woche["a"], woche["t"])) is True
    bot.db._conn.execute("DELETE FROM kills"); woche["a"].data.pop("wochenrueckblick_zuletzt"); woche["embeds"].clear()
    assert asyncio.run(bot._wochenrueckblick_fuer(woche["a"], woche["t"])) is False and woche["embeds"] == []


# ── 3. Sicherung vor dem Zurückspielen ──
@pytest.fixture
def backup():
    conn = tb._FakeConn(); conn.api = tb._FakeNitrado(conn.ftp)
    alt = bot._BACKUP_STOP_INTERVALL; bot._BACKUP_STOP_INTERVALL = 0
    asyncio.run(bot._backup_erstellen_worker(conn))
    yield conn, bot._backup_liste(conn)[0]
    bot._BACKUP_STOP_INTERVALL = alt; bot._BACKUP_JOBS.clear()


def test_alter_stand_wird_vorher_gesichert(backup):
    conn, erste = backup
    pfad = f"{tb.MISSION}/init.c"
    conn.ftp.dateien[pfad] = b"mein neuer Stand"
    asyncio.run(bot._backup_wiederherstellen_worker(conn, erste, True))
    job, liste = bot._backup_job(conn), bot._backup_liste(conn)
    assert not job.get("fehler") and conn.ftp.dateien[pfad] == b"void main() {}" and "vorherige Stand" in job["ergebnis"]
    assert len(liste) == 2 and liste[0]["automatisch"] is True and "automatisch" not in erste
    asyncio.run(bot._backup_wiederherstellen_worker(conn, liste[0]))
    assert conn.ftp.dateien[pfad] == b"mein neuer Stand"


def test_ohne_vorherige_sicherung_wird_nichts_angefasst(backup):
    conn, erste = backup
    echt, conn.ftp.write_file_bytes = conn.ftp.write_file_bytes, lambda p, d: False
    asyncio.run(bot._backup_wiederherstellen_worker(conn, erste, True))
    assert "nichts geändert" in bot._backup_job(conn)["fehler"] and conn.api.aufrufe == []
    conn.ftp.write_file_bytes = echt


def test_leerer_ordner_laesst_sich_trotzdem_zurueckspielen(backup):
    conn, erste = backup
    for p in [p for p in conn.ftp.dateien if p.startswith(tb.MISSION + "/")]:
        del conn.ftp.dateien[p]
    asyncio.run(bot._backup_wiederherstellen_worker(conn, erste, True))
    assert not bot._backup_job(conn).get("fehler") and conn.ftp.dateien[f"{tb.MISSION}/init.c"] == b"void main() {}"


def test_aufraeumen_loescht_nie_die_sicherung_die_gerade_gebraucht_wird():
    liste = [{"id": str(i), "erstellt": f"2026-01-{i + 1:02d}"} for i in range(bot._BACKUP_MAX + 1)]
    assert [w["id"] for w in bot._backup_aufraeumen(liste)[1]] == ["0"] and [w["id"] for w in bot._backup_aufraeumen(liste, "0")[1]] == ["1"]


# ── 9. Kunden-Überblick ──
def codes(c): z = bot._server_zustand(c); return z["ampel"], [g["code"] for g in z["gruende"]]


def test_zustand(dms, monkeypatch):
    a = dms["a"]
    a.api, a.parser = SimpleNamespace(consecutive_failures=0), SimpleNamespace(zeilen_gelesen=5)
    a.ftp = SimpleNamespace(consecutive_failures=0)
    feeds = {"an": True}
    monkeypatch.setattr(bot.cfg, "feed_settings", lambda *x: {"channel": 1} if feeds["an"] else None)
    assert codes(a) == ("gruen", [])
    a.ftp.consecutive_failures, a.api.consecutive_failures = 3, 4
    assert codes(a) == ("rot", ["api_fehler", "ftp_fehler"])
    a.api.consecutive_failures, a.ftp, feeds["an"] = 0, None, False
    assert codes(a) == ("rot", ["kein_ftp", "keine_feeds"])
    a.ftp, a.poll_zustand = SimpleNamespace(consecutive_failures=0), "keine ADM-Datei"
    assert codes(a) == ("gelb", ["log", "keine_feeds"])
    a.data.update(guild_id=None, guild_ids=[])
    assert codes(a) == ("grau", ["nicht_frei"])
