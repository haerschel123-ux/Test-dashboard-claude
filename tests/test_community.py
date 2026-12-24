"""Community: Saison, Abzeichen, Turniere, Auktionen, Abstimmungen, Spieler-Meldungen und der Einrichtungs-Assistent.

    python3 -m pytest tests/test_community.py -q
"""
import asyncio
import json
import os
import sys
import threading
import time
from types import SimpleNamespace as NS

import discord
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
from test_airstrike import servers  # noqa: F401
from test_gluecksrad import _admin  # noqa: F401
from test_ideen import dms, text, utc  # noqa: F401
from test_spieler_dashboard import ANDERER, G_A, G_B, ROLLE_VIP, U, _session, api, welt  # noqa: F401
from test_warenkorb import geld, laden  # noqa: F401

SID = "1000"


@pytest.fixture
def com(dms, monkeypatch):  # noqa: F811
    dms["rollen"] = []

    async def geben(guild, uid, rolle, grund): dms["rollen"].append(("+", uid, rolle)); return None

    async def nehmen(guild, uid, rolle, grund): dms["rollen"].append(("-", uid, rolle)); return "ok"
    monkeypatch.setattr(bot, "_rolle_geben", geben)
    monkeypatch.setattr(bot, "_rolle_nehmen", nehmen)
    monkeypatch.setattr(bot, "_rolle_vergebbar", lambda g, r: None if r is not None else ("Die Rolle gibt es nicht.", "x"))
    dms["feed"] = []

    async def feed(gid, key, embed, **kw): dms["feed"].append((key, embed)); return True, "sent"
    monkeypatch.setattr(bot, "_post_feed", feed)
    for uid, name in ((U, "Falke"), (ANDERER, "Rabe")):
        link(uid, name)
    bot.db.add_wallet(G_A, ANDERER, 1000 - geld(ANDERER))
    dms["s2"] = _session(ANDERER, gid=G_A, sid_=SID)
    bot._COM_LETZTE_NACHRICHT.clear()
    return dms


def link(uid, name):
    bot.db._conn.execute("INSERT INTO links (guild_id, user_id, ingame_name, created_at) VALUES (?,?,?,1)", (G_A, uid, name)); bot.db._conn.commit()


def kill(k, v, ts=None, weite="50", waffe="M4-A1", ort=None, sid=SID):
    bot.db.record_kill(sid, k, "a", v, "b", waffe, weite, ort)
    if ts:
        bot.db._conn.execute("UPDATE kills SET created_at=? WHERE id=(SELECT MAX(id) FROM kills)", (ts,)); bot.db._conn.commit()


def takt(w, jetzt, abzeichen=False, conn="a"):
    async def lauf():
        await bot._community_takt(w[conn], jetzt, abzeichen)
        await asyncio.gather(*list(bot._HINTERGRUND))
    asyncio.run(lauf())


# ── Zugang ──
def test_nur_mit_recht_und_nur_der_eigene_server(com):
    for m, p in (("GET", "/api/community"), ("POST", "/api/community/saison"), ("POST", "/api/community/turniere"), ("DELETE", "/api/community/auktionen/1"),
                 ("POST", "/api/community/meldungen/1"), ("GET", "/api/einrichtung"), ("POST", "/api/einrichtung")):
        assert api(m, p, com["s"], {} if m == "POST" else None)[0] in (401, 403, 409), p
        assert api(m, p, None, {} if m == "POST" else None)[0] == 401, p
    for p in ("wettbewerb", "auktionen", "abstimmungen", "spielernamen?q=abc"):
        assert api("GET", "/api/me/" + p)[0] == 401 and api("GET", "/api/me/" + p, com["s"])[0] == 200, p
    fremd = bot.db.auktion_anlegen("2000", G_B, "X", ["A"], 1, 10, 1, time.time() + 999, time.time())
    assert api("POST", f"/api/me/auktionen/{fremd}/gebot", com["s"], {"betrag": 50})[0] == 409
    assert api("DELETE", f"/api/community/auktionen/{fremd}", com["sa"])[0] == 404
    f2 = bot.db.abstimmung_anlegen("2000", G_B, "?", ["a", "b"], time.time() + 999, None, "frei", 0)
    assert api("POST", f"/api/me/abstimmungen/{f2}", com["s"], {"wahl": 0})[0] == 409 and bot.db.stimmen_stand(f2)[0] == {}
    assert api("GET", "/api/community", com["sa"])[1]["data"]["auktionen"] == []


# ── Saison ──
def saison(w, **kw):
    return api("POST", "/api/community/saison", w["sa"], {**{"enabled": True, "punkte": {"kills": 10, "stunden": 6, "aufgaben": 5}, "preise": [
        {"geld": 500, "role_id": str(ROLLE_VIP)}, {"geld": 200, "role_id": None}]}, **kw})


@pytest.fixture
def november(com):
    """Zwei Spieler im November 2026, Abrechnung am 1. Dezember."""
    assert saison(com)[0] == 200
    com["a"].data["saison"]["ab"] = "2026-11"
    t = utc(2026, 11, 10, 12)
    for v in ("X", "x", "Y"):
        kill("Falke", v, t)
    kill("Falke", "Falke", t); kill("Rabe", "Z", t); kill("Niemand", "Z", t); kill("Falke", "Alt", utc(2026, 10, 31)); kill("Falke", "Neu", utc(2026, 12, 1, 0, 30))
    bot.db._conn.execute("INSERT INTO playtime_days VALUES (?,?,?,?,?)", (G_A, SID, "rabe", "2026-11-12", 5400))
    bot.db._conn.execute("INSERT INTO playtime_days VALUES (?,?,?,?,?)", (G_A, SID, "rabe", "2026-12-01", 600))
    bot.db.aufgabe_abholen(SID, "2026-11-10", "a1", [f"u:{ANDERER}", "n:rabe"], t)
    return com


def test_saison_rechnet_und_zahlt_genau_einmal(november):
    w, v1, v2 = november, geld(), geld(ANDERER)
    r = bot._saison_rangliste(w["a"], G_A, utc(2026, 11, 1), utc(2026, 12, 1))
    assert [(z["uid"], z["punkte"], z["kills"], z["aufgaben"]) for z in r] == [(ANDERER, 10 + 9 + 5, 1, 1), (U, 20, 2, 0)]
    takt(w, utc(2026, 12, 1, 0, 59)); assert w["feed"] == []                              # erst eine Stunde nach Mitternacht
    takt(w, utc(2026, 12, 1, 1, 1)); takt(w, utc(2026, 12, 1, 1, 2)); takt(w, utc(2026, 12, 20))
    assert (geld() - v1, geld(ANDERER) - v2) == (200, 500) and w["rollen"] == [("+", ANDERER, ROLLE_VIP)] and len(w["feed"]) == 1
    assert w["feed"][0][0] == "community" and f"<@{ANDERER}>" in text(w["feed"][0][1])
    # Naechste Saison: die Platz-Rolle wandert weiter.
    for v in "ABCDEFG":
        kill("Falke", v, utc(2026, 12, 5))
    takt(w, utc(2027, 1, 1, 2))
    assert w["rollen"][1:] == [("-", ANDERER, ROLLE_VIP), ("+", U, ROLLE_VIP)]


def test_saison_zahlt_nicht_rueckwirkend(november):
    november["a"].data["saison"]["ab"] = "2026-12"
    takt(november, utc(2026, 12, 2)); assert november["feed"] == []
    saison(november, ab="2020-01")
    assert november["a"].data["saison"]["ab"] == "2026-12"                                # der Browser kann das nicht verschieben


def test_saison_ohne_teilnehmer_ist_still_und_erledigt(com):
    saison(com); com["a"].data["saison"]["ab"] = "2026-11"
    takt(com, utc(2026, 12, 2))
    assert com["feed"] == [] and bot.db.saison_fertig(G_A, SID, "2026-11")


@pytest.mark.parametrize("kw", [{"punkte": {"kills": -1, "stunden": 1, "aufgaben": 1}}, {"punkte": {}}, {"preise": []}, {"preise": [{"geld": -5}]}, {"preise": [{"geld": True}]},
                                {"preise": [{"geld": 1, "role_id": "abc"}]}, {"preise": [{"geld": 1, "role_id": "999"}]}, {"enabled": "ja"}])
def test_unsinnige_saison(com, kw):
    assert saison(com, **kw)[0] == 400 and "saison" not in com["a"].data


# ── Abzeichen ──
def test_abzeichen_einmal_mit_rolle_und_nachricht(com):
    assert api("POST", "/api/community/abzeichen", com["sa"], {"enabled": True, "rollen": {"kills10": str(ROLLE_VIP), "quatsch": "1"}})[1]["data"]["rollen"] == {"kills10": str(ROLLE_VIP)}
    for i in range(10):
        kill("falke", f"O{i}", weite="310")
    kill("falke", "O1")                                                                    # dasselbe Opfer am selben Tag zaehlt nicht
    takt(com, time.time(), True); takt(com, time.time(), True)
    assert set(bot.db.abzeichen_von(G_A, SID, U)) == {"kills10", "weit300"} and com["rollen"] == [("+", U, ROLLE_VIP)]
    (uid, e), = com["dms"]
    assert uid == U and "Erste Beute" in text(e) and "Scharfschütze" in text(e)
    d = {a["key"]: a for a in api("GET", "/api/me/wettbewerb", com["s"])[1]["data"]["abzeichen"]}
    assert d["kills10"]["seit"] and d["kills100"]["stand"] == 10 and not d["kills100"]["seit"]


# ── Turniere ──
def turnier(w, **kw):
    j = int(time.time())
    return api("POST", "/api/community/turniere", w["sa"], {**{"name": "Abendrunde", "wertung": "kills", "start": j, "ende": j + 3600,
                                                               "preise": [{"geld": 300, "role_id": str(ROLLE_VIP)}, {"geld": 100, "role_id": None}]}, **kw})


def test_turnier_ablauf(com):
    j = time.time()
    assert turnier(com, ort="Brena", start=int(j) + 60)[0] == 200
    v1, v2 = geld(), geld(ANDERER)
    kill("Falke", "X", j + 10, ort="Brena")                                                # vor dem Beginn
    takt(com, j + 30); assert bot.db.community_zeilen("turniere", SID, G_A)[0]["status"] == "geplant"
    for k, v, t, o in (("Falke", "X", 100, "Brena"), ("Rabe", "X", 110, "Brena"), ("Rabe", "Y", 120, "Brena"), ("Falke", "Y", 130, "Lukow"),
                       ("Falke", "Z", 140, "Brena"), ("Falke", "Falke", 150, "Brena"), ("Fremd", "Q", 160, "Brena"), ("Falke", "W", 3700, "Brena")):
        kill(k, v, j + t, ort=o)
    takt(com, j + 200)
    t = bot.db.community_zeilen("turniere", SID, G_A)[0]
    assert t["status"] == "laeuft" and geld() == v1
    takt(com, j + 3661); takt(com, j + 3720)
    t = bot.db.community_zeilen("turniere", SID, G_A)[0]
    assert t["status"] == "beendet" and [(int(z["uid"]), z["wert"]) for z in json.loads(t["ergebnis"])] == [(ANDERER, 2), (U, 2)]   # Gleichstand: wer zuerst da war
    assert (geld() - v1, geld(ANDERER) - v2) == (100, 300) and com["rollen"] == [("+", ANDERER, ROLLE_VIP)] and len(com["feed"]) == 1
    assert "Die meisten Kills nahe Brena" in text(com["feed"][0][1])
    assert bot.db.abzeichen_werte(G_A, SID, ANDERER, ["Rabe"])["siege"] == 1


@pytest.mark.parametrize("wertung,erwartet", [("opfer", [(U, 2), (ANDERER, 1)]), ("weit", [(ANDERER, 400), (U, 90)]), ("kills", [(U, 3), (ANDERER, 1)])])
def test_wertungen(com, wertung, erwartet):
    j = time.time()
    t = {"id": 1, "service_id": SID, "guild_id": G_A, "start": j - 100, "ende": j + 100, "daten": json.dumps({"wertung": wertung, "preise": []})}
    for k, v, w in (("Falke", "X", "50"), ("Falke", "X", "90"), ("Falke", "Y", "10"), ("Rabe", "X", "400.7"), ("Rabe", "Rabe", "999")):
        kill(k, v, j - 10, w)
    assert [(int(z["uid"]), z["wert"]) for z in bot._turnier_stand(com["a"], t, j)] == erwartet


def test_turnier_abbrechen_zahlt_nichts(com):
    turnier(com); id_ = bot.db.community_zeilen("turniere", SID, G_A)[0]["id"]
    v = geld(); kill("Falke", "X"); takt(com, time.time())
    assert api("DELETE", f"/api/community/turniere/{id_}", com["sa"])[0] == 200 and api("DELETE", f"/api/community/turniere/{id_}", com["sa"])[0] == 404
    takt(com, time.time() + 9999); assert geld() == v and com["feed"] == []


def test_turnier_nachricht_wird_bearbeitet_statt_neu_gepostet(com, monkeypatch):
    log = []

    class Kanal:
        async def send(self, embed): log.append("neu"); return NS(id=77)

        def get_partial_message(self, id_):
            async def edit(embed): log.append(id_)
            return NS(edit=edit)

    async def kanal(_id): return Kanal()
    monkeypatch.setattr(bot.bot, "_resolve_channel", kanal, raising=False)
    monkeypatch.setattr(bot, "_com_kanal_pruefen", lambda g, k: None)
    turnier(com, channel_id="5"); j = time.time()
    takt(com, j + 1); takt(com, j + 2); assert log == ["neu"]                                # unveraendert: kein Aufruf
    kill("Falke", "X"); takt(com, j + 3); assert log == ["neu", 77]


@pytest.mark.parametrize("kw", [{"name": "x"}, {"wertung": "zombies"}, {"ende": 0}, {"start": True}, {"start": "1"}, {"ort": "Atlantis"}, {"meter": 5}, {"preise": "x"}, {"channel_id": "abc"},
                                {"ende": 10 ** 11}])
def test_unsinnige_turniere(com, kw):
    assert turnier(com, **kw)[0] == 400 and bot.db.community_zeilen("turniere", SID, G_A) == []


# ── Auktionen ──
def auktion(w, **kw):
    return api("POST", "/api/community/auktionen", w["sa"], {**{"item": "Paket", "menge": 2, "startgebot": 100, "schritt": 10, "ende": int(time.time()) + 3600}, **kw})


def bieten(w, betrag, s="s"): return api("POST", "/api/me/auktionen/1/gebot", w[s], {"betrag": betrag})


def test_auktion_geld_stimmt_immer(com):
    assert auktion(com)[0] == 200 and com["feed"][0][0] == "community"
    assert bieten(com, 99)[1]["code"] == "zu_wenig" and bieten(com, 5000)[1]["code"] == "guthaben" and geld() == 1000
    assert bieten(com, 100)[0] == 200 and geld() == 900
    assert bieten(com, 105, "s2")[1]["code"] == "zu_wenig"
    assert bieten(com, 300, "s2")[0] == 200 and (geld(), geld(ANDERER)) == (1000, 700)       # Ueberbotener hat sein Geld zurueck
    assert com["dms"][-1][0] == U and "überboten" in text(com["dms"][-1][1])
    assert bieten(com, 1000, "s2")[0] == 200 and geld(ANDERER) == 0                          # sich selbst ueberbieten: nur die Differenz
    a = api("GET", "/api/me/auktionen", com["s"])[1]["data"]["auktionen"][0]
    assert a["ich"] is False and a["gebot"] == 1000 and a["inhalt"][1] == {"classname": "Ammo_762x54", "qty": 2} and "bieter" not in a
    takt(com, time.time() + 3700); takt(com, time.time() + 3800)
    assert (geld(), geld(ANDERER)) == (1000, 0) and len(com["feed"]) == 2
    g, = bot.db.rad_gewinne_offen(G_A, SID, ANDERER)
    assert json.loads(g["daten"])["klassen"] == ["Mosin9130", "Ammo_762x54", "Ammo_762x54"] and json.loads(g["daten"])["menge"] == 2
    assert api("POST", "/api/me/rad/einloesen", com["s2"], {"id": g["id"], "x": 5, "z": 6})[0] == 200
    assert bieten(com, 2000)[1]["code"] == "weg"


def test_auktion_abbrechen_gibt_geld_zurueck_auch_ueber_dem_deckel(com, monkeypatch):
    auktion(com); bieten(com, 400)
    monkeypatch.setattr(bot.db, "_max_balances", lambda g: (700, 700))
    assert api("DELETE", "/api/community/auktionen/1", com["sa"])[0] == 200 and geld() == 1000
    assert api("DELETE", "/api/community/auktionen/1", com["sa"])[0] == 404 and geld() == 1000
    assert bot.db.rad_gewinne_offen(G_A, SID, U) == []


def test_letzte_sekunde_verlaengert(com):
    j = time.time(); id_ = bot.db.auktion_anlegen(SID, G_A, "X", ["A"], 1, 10, 1, j + 30, j)
    assert bot.db.auktion_bieten(id_, SID, G_A, U, "x", 10, j)[1]["ende"] == j + 120
    assert bot.db.auktion_schliessen(id_, j + 60) is None and bot.db.auktion_schliessen(id_, j + 121)["bieter"] == U


def test_viele_gebote_zugleich_erzeugen_und_vernichten_kein_geld(com):
    j = time.time(); id_ = bot.db.auktion_anlegen(SID, G_A, "X", ["A"], 1, 1, 1, j + 999, j)
    def los(uid, start):
        for b in range(start, 400, 7):
            bot.db.auktion_bieten(id_, SID, G_A, uid, "x", b, j)
    ts = [threading.Thread(target=los, args=(u, s)) for u in (U, ANDERER) for s in (1, 3, 5)]
    [t.start() for t in ts]; [t.join() for t in ts]
    a = bot.db.community_zeile("auktionen", id_, SID, G_A)
    assert geld() + geld(ANDERER) + a["gebot"] == 2000 and a["gebot"] > 380


@pytest.mark.parametrize("kw", [{"item": "Nix"}, {"menge": 0}, {"menge": 51}, {"startgebot": 0}, {"schritt": -1}, {"ende": 5}, {"startgebot": "5"}])
def test_unsinnige_auktionen(com, kw):
    assert auktion(com, **kw)[0] == 400 and bot.db.community_zeilen("auktionen", SID, G_A) == []


# ── Abstimmungen ──
def abstimmung(w, **kw):
    return api("POST", "/api/community/abstimmungen", w["sa"], {**{"frage": "Nächster Wipe?", "optionen": ["Freitag", "Samstag"], "ende": int(time.time()) + 3600}, **kw})


def stimme(w, wahl, s="s"): return api("POST", "/api/me/abstimmungen/1", w[s], {"wahl": wahl})


def test_eine_stimme_pro_konto_und_aenderbar(com):
    assert abstimmung(com)[0] == 200
    assert stimme(com, 0)[0] == 200 and stimme(com, 1)[0] == 200 and stimme(com, 1, "s2")[0] == 200
    assert bot.db.stimmen_stand(1, U) == ({1: 2}, 1)
    for x in (2, -1, "0", True, None):
        assert stimme(com, x)[0] == 409
    takt(com, time.time() + 3601)
    a = bot.db.community_zeilen("abstimmungen", SID, G_A)[0]
    assert (a["status"], a["sieger"]) == ("beendet", 1) and stimme(com, 0)[0] == 409


def test_karten_abstimmung_plant_den_wechsel(com):
    assert abstimmung(com, karte=True, optionen=["Livonia", "Sakhal"], wechsel=30)[0] == 200
    stimme(com, 1); j = time.time() + 3601; takt(com, j)
    t, = bot._scheduled_tasks(com["a"])
    assert t["task"] == "map_rotation" and t["steps"][0]["map"] == "Sakhal" and t["quelle"] == "abstimmung" and abs(t["next_execution"] - j - 1800) < 2
    assert bot._scheduled_tasks(com["b"]) == []


def test_gleichstand_oder_dieselbe_karte_wechselt_nicht(com):
    abstimmung(com, karte=True, optionen=["Livonia", "Sakhal"], wechsel=30)
    stimme(com, 0); stimme(com, 1, "s2"); takt(com, time.time() + 3601)
    assert bot.db.community_zeilen("abstimmungen", SID, G_A)[0]["sieger"] is None and bot._scheduled_tasks(com["a"]) == []
    abstimmung(com, karte=True, optionen=["Livonia", "Sakhal"], wechsel=30)
    bot.db.abstimmen(2, G_A, U, 0, time.time()); takt(com, time.time() + 3601)
    assert bot._scheduled_tasks(com["a"]) == []                                              # Livonia laeuft schon


def test_vorhandener_kartenplan_geht_vor(com):
    bot._scheduled_tasks(com["a"]).append({"id": 1, "task": "map_rotation"})
    assert abstimmung(com, karte=True, optionen=["Livonia", "Sakhal"], wechsel=30)[0] == 409
    assert abstimmung(com, karte=True, optionen=["Livonia", "Sakhal"])[0] == 200


@pytest.mark.parametrize("kw", [{"frage": "x"}, {"optionen": ["a"]}, {"optionen": ["a", "A"]}, {"optionen": ["a", ""]}, {"optionen": list("abcdefghijk")},
                                {"karte": True}, {"ende": 1}, {"karte": True, "optionen": ["Livonia", "Sakhal"], "wechsel": -5}])
def test_unsinnige_abstimmungen(com, kw):
    assert abstimmung(com, **kw)[0] == 400


def test_knopf_in_discord(com, monkeypatch):
    abstimmung(com); monkeypatch.setattr(bot, "_t", lambda i, de, en: de)
    raus = []

    async def lauf(gid, nr):
        async def senden(t, ephemeral): raus.append(t)
        async def bearbeiten(embed): raus.append(embed)
        i = NS(guild_id=gid, user=NS(id=U), response=NS(send_message=senden, edit_message=bearbeiten), followup=NS(send=senden))
        k = await bot.AbstimmungKnopf.from_custom_id(i, discord.ui.Button(label="Samstag"), bot.AbstimmungKnopf.__discord_ui_compiled_template__.fullmatch(f"abst:1:{nr}"))
        await k.callback(i)
    asyncio.run(lauf(G_B, 1)); assert "beendet" in raus.pop() and bot.db.stimmen_stand(1)[0] == {}   # aus einer fremden Guild
    asyncio.run(lauf(G_A, 1)); assert "zählt" in raus[-1] and "Samstag" in text(raus[0]) and bot.db.stimmen_stand(1)[0] == {1: 1}


# ── Meldungen ──
def melden(w, **kw):
    return api("POST", "/api/me/meldung", w["s"], {**{"spieler": "rabe", "grund": "cheating", "text": "Trifft durch @everyone **Wände**"}, **kw})


def test_meldung_mit_kontext_nur_fuers_team(com, monkeypatch):
    bot.db.roster_upsert_login(G_A, SID, "Rabe")
    com["a"].parser = NS(player_positions={"Rabe": {"position": "6600.0, 11200.0, 200.0", "last_seen": "x"}})
    kill("Rabe", "Falke")
    st, d = melden(com)
    assert st == 200 and d["data"] == {"id": 1, "fall": 1} and com["feed"] == []                        # ohne eigenen Feed wird nichts gepostet
    monkeypatch.setattr(bot.cfg, "feed_settings", lambda *a: {"enabled": True})
    melden(com)
    (key, e), = com["feed"]
    assert key == "player_report" and "Brena" in text(e) and "Rabe → Falke" in text(e) and "@everyone" not in text(e) and "**Wände**" not in text(e)
    m = api("GET", "/api/community", com["sa"])[1]["data"]["meldungen"]
    assert len(m) == 2 and m[0]["kontext"]["position"]["ort"] == "Brena" and m[0]["status"] == "offen"
    assert api("POST", "/api/community/meldungen/1", com["sa"], {"status": "keine_aktion", "notiz": "ok"})[0] == 200
    assert bot.db.community_zeile("meldungen", 1, SID, G_A)["status"] == "keine_aktion" and bot.db.community_zeile("meldungen", 1, "2000", G_A) is None


def test_meldung_grenzen(com):
    bot.db.roster_upsert_login(G_A, SID, "Rabe")
    assert melden(com, spieler="Niemand")[0] == 404 and melden(com, text="kurz")[0] == 400 and melden(com, grund="x")[0] == 400 and melden(com, text="x" * 1001)[0] == 400
    assert [melden(com)[0] for _ in range(6)] == [200] * 5 + [429]
    assert api("GET", "/api/me/spielernamen", com["s"])[1]["data"]["namen"] == ["Rabe"] and api("GET", "/api/me/spielernamen?q=RAB", com["s"])[1]["data"]["namen"] == ["Rabe"]
    assert api("GET", "/api/me/spielernamen?q=%25%25%25", com["s"])[1]["data"]["namen"] == []


# ── Einrichtungs-Assistent ──
class Kanal:
    def __init__(self, id_, name, kat=None, offen=True):
        self.id, self.name, self.category_id, self.offen = id_, name, kat, offen

    def permissions_for(self, _r): return NS(view_channel=self.offen)


class Ding(NS):
    __hash__ = object.__hash__              # wie discord.Role/Member als Schluessel der Rechte benutzbar


class Guild:
    def __init__(self):
        self.id, self.name = G_A, "G"
        self.text_channels, self.categories, self.log = [Kanal(10, "alt")], [], []
        self.default_role = Ding(id=1, name="@everyone", is_default=lambda: True, position=0)
        self.roles = [self.default_role, Ding(id=20, name="Mod", is_default=lambda: False, position=2, managed=False)]
        self.me = Ding(guild_permissions=NS(manage_channels=True, manage_roles=True), top_role=NS(position=9))
        self.fehler, self.neue = None, []

    def get_channel(self, i): return next((c for c in self.text_channels if c.id == int(i)), None)
    def get_role(self, i): return next((r for r in self.roles if r.id == int(i)), None)
    def get_member(self, i): return None

    async def create_category(self, name, reason): self.categories.append(NS(id=50, name=name)); return self.categories[-1]

    async def create_role(self, name, permissions, reason):                 # wie discord.py: erst spaeter in guild.roles
        assert permissions.value == 0
        r = Ding(id=300 + len(self.neue), name=name, is_default=lambda: False, position=1, managed=False); self.neue.append(r); return r

    async def create_text_channel(self, name, category, overwrites, reason):
        if self.fehler == name:
            raise discord.Forbidden(NS(status=403, reason="x"), "x")
        self.text_channels.append(Kanal(100 + len(self.text_channels), name, category.id, overwrites[self.default_role].view_channel is not False)); self.log.append((name, overwrites))
        return self.text_channels[-1]


@pytest.fixture
def einr(com, monkeypatch):
    g = Guild(); com["guilds"][G_A] = com["g"] = g
    monkeypatch.setattr(bot.cfg, "save_guilds", lambda: None)
    for m in ("_restart_announced", "_task_restart_announced"):
        monkeypatch.setattr(bot.bot, m, set(), raising=False)
    monkeypatch.setattr(bot, "_dash_perm_owner_only", lambda r: bot._session_conn(r))

    async def zone(_c): return "Europe/Berlin", "standard"
    monkeypatch.setattr(bot, "_server_zeitzone", zone)

    async def frei(k, s, c): return k != "alt_account"
    monkeypatch.setattr(bot, "_module_erlaubt", frei)
    return com


def einrichten(w, **kw): return api("POST", "/api/einrichtung", w["sa"], kw)


def test_einrichtung_in_einem_durchgang(einr):
    st, d = api("GET", "/api/einrichtung", einr["sa"])
    assert st == 200 and len(d["data"]["gruppen"]) == 7 and all(g["kanal"] == "" for g in d["data"]["gruppen"])
    assert all(f["key"] in bot.FEED_TYPES for g in d["data"]["gruppen"] for f in g["feeds"])
    st, d = einrichten(einr, stil="pvp", kategorie="Nord", gruppen={"kills": {"feeds": ["kill", "killstreak"], "kanal": "neu"}, "bau": {"feeds": ["build"], "kanal": "10"},
                       "team": {"feeds": ["admin_action", "alt_account"], "kanal": "neu"}, "shop": {"feeds": ["shop_log"], "kanal": ""}},
                       economy={"symbol": "€", "start": 500, "stunde": 100}, aufgaben=True, neustart={"zeit": "04:00", "stunden": 4}, team={"mods": ["20"], "admins": []})
    assert st == 200 and all(e["ok"] for e in d["data"]["ergebnisse"]), d
    a, f = einr["a"], bot.cfg.server_feeds(G_A, SID)
    assert set(f) == {"kill", "killstreak", "build", "admin_action"} and f["build"]["channel_id"] == 10 and f["kill"]["channel_id"] == f["killstreak"]["channel_id"]
    assert [n for n, _r in einr["g"].log] == ["killfeed", "team-log"] and len(einr["g"].categories) == 1
    rechte = einr["g"].log[1][1]
    assert rechte[einr["g"].default_role].view_channel is False and rechte[einr["g"].get_role(20)].view_channel is True
    assert (a.get("currency_symbol"), a.get("starting_balance"), a.get("action_economy")["playtime_per_hour"], a.get("long_range_kill_meter"), a.get("kill_reward")) == ("€", 500, 100, 400, 250)
    assert bot._aufgaben_einstellungen(a)["enabled"] and a.get("dashboard_perms")["role:20"]["bans"] == ["view", "create", "delete"] and "permissions" not in a.get("dashboard_perms")["role:20"]
    t, = bot._restart_tasks(a)
    assert t["interval_seconds"] == 14400 and 0 < t["next_execution"] - time.time() <= 14400 and time.strftime("%M", time.gmtime(t["next_execution"])) == "00"
    # Noch einmal: nichts doppelt.
    einrichten(einr, kategorie="nord", gruppen={"kills": {"feeds": ["kill"], "kanal": "neu"}, "team": {"feeds": ["admin_action"], "kanal": "neu"}}, neustart={"zeit": "05:00", "stunden": 6})
    assert len(einr["g"].log) == 2 and len(bot._restart_tasks(a)) == 1


def test_ein_kaputter_teil_haelt_die_anderen_nicht_auf(einr):
    einr["g"].fehler = "killfeed"
    e = {x["teil"]: x for x in einrichten(einr, gruppen={"kills": {"feeds": ["kill"], "kanal": "neu"}, "bau": {"feeds": ["build"], "kanal": "10"}}, aufgaben=True)[1]["data"]["ergebnisse"]}
    assert e["feeds:kills"]["ok"] is False and "Berechtigung" in e["feeds:kills"]["fehler"] and e["feeds:bau"]["ok"] and e["aufgaben"]["ok"]


def test_team_channel_nimmt_nie_einen_oeffentlichen(einr):
    einr["g"].categories.append(NS(id=50, name="Killfeed")); einr["g"].text_channels.append(Kanal(60, "team-log", 50, True))
    einrichten(einr, gruppen={"team": {"feeds": ["admin_action"], "kanal": "neu"}})
    assert bot.cfg.server_feeds(G_A, SID)["admin_action"]["channel_id"] != 60


@pytest.mark.parametrize("kw", [{"stil": "x"}, {"gruppen": {"x": {}}}, {"gruppen": {"kills": {"feeds": ["build"], "kanal": "neu"}}}, {"gruppen": {"kills": {"feeds": ["kill"], "kanal": "999"}}},
                                {"economy": {"symbol": "", "start": 0, "stunde": 0}}, {"economy": {"symbol": "€", "start": -1, "stunde": 0}}, {"neustart": {"zeit": "25:00", "stunden": 4}},
                                {"neustart": {"zeit": "04:00", "stunden": 5}}, {"team": {"mods": ["777"]}}, {"team": {"admins": ["1"]}}, {"aufgaben": "ja"}])
def test_ein_fehler_und_nichts_wird_gespeichert(einr, kw):
    vorher = json.dumps(einr["a"].data, sort_keys=True, default=str)
    assert einrichten(einr, **{**{"aufgaben": True, "gruppen": {"bau": {"feeds": ["build"], "kanal": "10"}}}, **kw})[0] == 400
    assert json.dumps(einr["a"].data, sort_keys=True, default=str) == vorher and not bot.cfg.server_feeds(G_A, SID) and einr["g"].log == []


def test_checkliste(einr):
    stand = lambda: {c["key"]: c["ok"] for c in api("GET", "/api/einrichtung", einr["sa"])[1]["data"]["checkliste"]}  # noqa: E731
    assert stand()["feeds"] is False
    einrichten(einr, gruppen={"bau": {"feeds": ["build"], "kanal": "10"}})
    assert stand()["feeds"] is True


# ── Funde aus der Gegenpruefung ──
@pytest.fixture
def gast(com, monkeypatch):
    """Gast mit frei waehlbaren Dashboard-Rechten."""
    com["darf"] = {}
    monkeypatch.setattr(bot, "_nur_besitzer", lambda r, c, t: bot.err(t or "nein", 403))

    async def gate(request, conn, kat, recht): return None if recht in com["darf"].get(kat, ()) else bot.err("nein", 403)
    monkeypatch.setattr(bot, "_dash_gate", gate)
    return com


def test_moderator_kann_sich_keine_rechte_holen(gast):
    ab = {"enabled": True, "rollen": {"kills10": str(ROLLE_VIP)}}
    gast["darf"] = {"community": ["view", "edit"]}                                          # genau das, was der Assistent Moderatoren gibt
    assert saison(gast)[0] == 403 and api("POST", "/api/community/abzeichen", gast["sa"], ab)[0] == 403 and "abzeichen" not in gast["a"].data
    gast["darf"] = {"community": ["view", "create", "edit"], "economy": ["edit"]}
    assert api("POST", "/api/community/abzeichen", gast["sa"], ab)[0] == 200                 # gewoehnliche Rolle: erlaubt
    for feld, wert in (("dashboard_perms", {f"role:{ROLLE_VIP}": {"bans": ["view"]}}), ("subcommand_perms", {f"role:{ROLLE_VIP}": ["x"]}), ("admin_role_ids", [ROLLE_VIP])):
        gast["a"].data[feld] = wert
        assert api("POST", "/api/community/abzeichen", gast["sa"], ab)[0] == 400, feld
        assert turnier(gast, preise=[{"geld": 0, "role_id": str(ROLLE_VIP)}])[0] == 400, feld
        del gast["a"].data[feld]
    assert bot._rolle_mit_macht(gast["a"], NS(id=1, permissions=discord.Permissions(ban_members=True))) and not bot._rolle_mit_macht(gast["a"], NS(id=1, permissions=discord.Permissions(send_messages=True)))


def test_kartenabstimmung_vorzeitig_beenden_braucht_auto_aufgaben(gast):
    i = bot.db.abstimmung_anlegen(SID, G_A, "Karte?", ["Livonia", "Sakhal"], time.time() + 999, None, "karte", 5)
    bot.db.abstimmen(i, G_A, U, 1, time.time())
    gast["darf"] = {"community": ["view", "delete"]}
    assert api("DELETE", f"/api/community/abstimmungen/{i}", gast["sa"])[0] == 403 and bot._scheduled_tasks(gast["a"]) == []
    gast["darf"]["autotasks"] = ["create"]
    assert api("DELETE", f"/api/community/abstimmungen/{i}", gast["sa"])[0] == 200 and len(bot._scheduled_tasks(gast["a"])) == 1


def test_rolle_und_meldung_werden_nach_netzfehler_nachgeholt(november, monkeypatch):
    w, gut = november, bot._rolle_geben
    v = geld(ANDERER)

    async def kaputt(*a): raise ConnectionResetError(104, "weg")
    monkeypatch.setattr(bot, "_rolle_geben", kaputt)
    feed = bot._post_feed

    async def kein_feed(*a, **k): return False, "discord_http_error"
    monkeypatch.setattr(bot, "_post_feed", kein_feed)
    j = utc(2026, 12, 1, 2)
    takt(w, j); assert w["rollen"] == [] and w["feed"] == [] and geld(ANDERER) - v == 500
    monkeypatch.setattr(bot, "_rolle_geben", gut); monkeypatch.setattr(bot, "_post_feed", feed)
    takt(w, j + 30); assert w["rollen"] == []                                                # Wartezeit laeuft noch
    takt(w, j + 61); takt(w, j + 999)
    assert w["rollen"] == [("+", ANDERER, ROLLE_VIP)] and len(w["feed"]) == 1 and geld(ANDERER) - v == 500
    assert bot.db._conn.execute("SELECT COUNT(*) FROM com_nachlauf").fetchone()[0] == 0


def test_nachlauf_gibt_irgendwann_auf(com, monkeypatch):
    async def nein(*a): return ("nein", "no")
    monkeypatch.setattr(bot, "_rolle_geben", nein)
    bot.db.abzeichen_geben(G_A, SID, U, "kills10", 0, ROLLE_VIP)
    for i in range(12):
        takt(com, 100000 * (i + 1))
    assert bot.db._conn.execute("SELECT COUNT(*) FROM com_nachlauf").fetchone()[0] == 0


def test_gleiche_rolle_auf_zwei_plaetzen_bleibt_bei_beiden(november):
    w = november
    w["a"].data["saison"]["preise"] = [{"geld": 0, "role_id": str(ROLLE_VIP)}, {"geld": 0, "role_id": str(ROLLE_VIP)}]
    hat = lambda: {u for u in (U, ANDERER) if [a for a, x, _r in w["rollen"] if x == u][-1:] == ["+"]}  # noqa: E731
    takt(w, utc(2026, 12, 1, 2)); assert hat() == {U, ANDERER}
    for v in "ABCDEFG":
        kill("Falke", v, utc(2026, 12, 5))
    kill("Rabe", "Q", utc(2026, 12, 5))                                                      # Plaetze getauscht
    takt(w, utc(2027, 1, 1, 2)); assert hat() == {U, ANDERER}


def test_location_privacy_gilt_auch_fuer_meldungen(com):
    bot.db.roster_upsert_login(G_A, SID, "Rabe"); com["a"].data["location_privacy_names"] = ["rabe"]
    com["a"].parser = NS(player_positions={"Rabe": {"position": "6600.0, 11200.0, 200.0"}})
    kill("Rabe", "Falke", ort="Brena"); melden(com)
    k = json.loads(bot.db.community_zeile("meldungen", 1, SID, G_A)["kontext"])
    assert k["position"] is None and k["kills"][0]["ort"] is None


def test_position_nur_mit_karten_recht(gast):
    bot.db.roster_upsert_login(G_A, SID, "Rabe")
    gast["a"].parser = NS(player_positions={"Rabe": {"position": "6600.0, 11200.0, 200.0"}}); melden(gast)
    pos = lambda: api("GET", "/api/community", gast["sa"])[1]["data"]["meldungen"][0]["kontext"]["position"]  # noqa: E731
    gast["darf"] = {"community": ["view"]}; assert pos() is None
    gast["darf"]["map"] = ["view"]; assert pos()["ort"] == "Brena"


def test_ein_kaputtes_turnier_haelt_die_anderen_nicht_auf(com, monkeypatch):
    turnier(com); turnier(com); j = time.time()
    kill("Falke", "X"); echt = bot._turnier_stand
    monkeypatch.setattr(bot, "_turnier_stand", lambda c, t, x: 1 / 0 if t["id"] == 2 else echt(c, t, x))
    v = geld(); takt(com, j + 90000)
    assert bot.db.community_zeile("turniere", 1, SID, G_A)["status"] == "beendet" and geld() > v


def test_kanal_ohne_schreiben_wird_abgelehnt(com, monkeypatch):
    monkeypatch.setattr(bot, "_kanal_gehoert_guild", lambda g, k, f="": None)
    monkeypatch.setattr(bot.bot, "get_guild", lambda g: NS(id=g, get_channel=lambda i: NS(id=i)), raising=False)
    assert bot._com_kanal_pruefen(G_A, "5").status == 400


def test_verwaiste_auktion_wird_erstattet_auch_ohne_konto(com):
    auktion(com); bieten(com, 400); assert geld() == 600
    bot._auktionen_verwaist_erstatten(time.time() + 99999); assert geld() == 600              # noch zugeordnet: nichts tun
    com["a"].data["guild_id"] = None; com["a"].data["guild_ids"] = []; assert G_A not in com["a"].guild_ids
    bot.db.wipe_balance(G_A, U)
    bot._auktionen_verwaist_erstatten(time.time() + 99999); bot._auktionen_verwaist_erstatten(time.time() + 99999)
    assert geld() == 400


def test_beendete_abstimmung_ohne_knoepfe_und_gebremste_bearbeitung(com, monkeypatch):
    log = []

    class K:
        async def send(self, **kw): log.append(kw); return NS(id=7)

    async def kanal(_i): return K()
    monkeypatch.setattr(bot.bot, "_resolve_channel", kanal, raising=False)
    a = {"id": 1, "channel_id": 5, "message_id": None, "status": "beendet", "optionen": '["a","b"]', "art": "frei", "frage": "Frage", "ende": 1, "sieger": 0}
    assert asyncio.run(bot._abstimmung_nachricht(com["a"], a)) and "view" not in log[0]
    n = []

    async def zaehlen(c, x): n.append(1); return True

    async def sofort(_s): await echt(0)
    echt = asyncio.sleep
    monkeypatch.setattr(bot, "_abstimmung_nachricht", zaehlen); monkeypatch.setattr(bot.asyncio, "sleep", sofort)
    i = bot.db.abstimmung_anlegen(SID, G_A, "F?", ["a", "b"], time.time() + 999, None, "frei", 0)

    async def viele(): await asyncio.gather(*(bot._abstimmung_auffrischen(com["a"], i, G_A) for _ in range(100)))
    asyncio.run(viele()); assert n == [1]


def test_einrichtung_meldet_ausgeschaltete_feeds_als_aus(einr):
    f = bot.cfg.server_feeds(G_A, SID, anlegen=True)
    f["kill"] = {"enabled": True, "channel_id": 10}; f["killstreak"] = {"enabled": False, "channel_id": 10}
    g = api("GET", "/api/einrichtung", einr["sa"])[1]["data"]["gruppen"][0]
    assert {x["key"]: x["da"] for x in g["feeds"]} == {"kill": True, "long_range_kill": False, "killstreak": False}
    vorher = json.dumps(f, sort_keys=True); einrichten(einr, gruppen={"kills": {"feeds": ["kill"], "kanal": ""}}, aufgaben=True)
    assert json.dumps(bot.cfg.server_feeds(G_A, SID), sort_keys=True) == vorher               # „Nichts ändern“


def test_pve_belohnt_nirgends_kills(einr):
    a = einr["a"]; a.data.update(kill_reward=250, long_range_kill_meter=350, killstreak_min=4)
    e = einrichten(einr, stil="pve", aufgaben=True)[1]["data"]["ergebnisse"]
    assert all(x["ok"] for x in e) and a.get("kill_reward") == 0 and (a.get("long_range_kill_meter"), a.get("killstreak_min")) == (350, 4)     # Schwellen bleiben
    t = bot._aufgaben_einstellungen(a)
    assert t["enabled"] and t["aufgaben"] == bot._AUFGABEN_PVE and not any(x["typ"] in ("kills", "opfer") for x in t["aufgaben"])
    assert bot._saison_einstellungen(a)["punkte"] == {"kills": 0, "stunden": 5, "aufgaben": 15} and not bot._saison_einstellungen(a)["enabled"]
    einrichten(einr, stil="pvp")                                                             # und wieder zurueck
    assert bot._aufgaben_einstellungen(a) == {**bot._AUFGABEN_STANDARD, "enabled": True} and bot._saison_einstellungen(a)["punkte"]["kills"] == 10 and a.get("kill_reward") == 250


def test_pve_laesst_eigene_aufgaben_in_ruhe(einr):
    eigene = [{"id": "x1", "zeitraum": "tag", "typ": "kills", "ziel": 1, "belohnung": 5}]
    einr["a"].data["tagesaufgaben"] = {"enabled": True, "aufgaben": eigene}
    e, = einrichten(einr, stil="pve")[1]["data"]["ergebnisse"]
    assert e["info"] == ["kill_aufgaben"] and bot._aufgaben_einstellungen(einr["a"])["aufgaben"] == eigene


def test_wunschname_und_neue_rolle(einr):
    g = einr["g"]
    st, d = einrichten(einr, gruppen={
        "kills": {"feeds": ["kill"], "kanal": "neu", "name": " Mein  Killfeed! ", "sicht": "rollen", "rollen": ["20"], "rolle_neu": "Killfeed Fan"},
        "tode": {"feeds": ["wolf_death"], "kanal": "neu", "name": "Wölfe", "sicht": "rollen", "rolle_neu": "killfeed fan"},
        "bau": {"feeds": ["build"], "kanal": "neu", "name": "", "sicht": "alle", "rollen": ["20"], "rolle_neu": "Unnötig"}})
    e = {x["teil"]: x for x in d["data"]["ergebnisse"]}
    assert st == 200 and all(x["ok"] for x in e.values()), d
    assert [n for n, _r in g.log] == ["mein-killfeed", "wölfe", "basenbau"] and [r.name for r in g.neue] == ["Killfeed Fan"]    # eine Rolle, nicht zwei
    assert e["feeds:kills"]["info"] == ["#mein-killfeed", "1", "@Mod, @Killfeed Fan"] and e["feeds:bau"]["info"][2] == ""
    r = g.log[0][1]
    assert r[g.default_role].view_channel is False and r[g.neue[0]].view_channel is True and r[g.neue[0]].send_messages is False and r[g.get_role(20)].view_channel is True and r[g.me].send_messages is True
    offen = g.log[2][1]; assert offen[g.default_role].view_channel is None and offen[g.default_role].send_messages is False and len(offen) == 2
    # Dieselben Einstellungen, die auch die Feeds-Seite liest.
    f = bot.cfg.feed_settings(G_A, "kill", SID); assert f["channel_id"] == g.text_channels[1].id and f["enabled"]


def test_vorhandener_name_wird_benutzt_aber_nie_ein_offener_fuer_rollen(einr):
    g = einr["g"]
    einrichten(einr, gruppen={"kills": {"feeds": ["kill"], "kanal": "neu", "name": "alt"}})
    assert g.log == [] and bot.cfg.feed_settings(G_A, "kill", SID)["channel_id"] == 10
    einrichten(einr, gruppen={"kills": {"feeds": ["kill"], "kanal": "neu", "name": "alt", "sicht": "rollen", "rollen": ["20"]}})
    assert len(g.log) == 1 and bot.cfg.feed_settings(G_A, "kill", SID)["channel_id"] != 10


@pytest.mark.parametrize("kw", [{"name": "!!!"}, {"name": 5}, {"name": "x" * 101}, {"sicht": "x"}, {"sicht": "rollen"}, {"sicht": "rollen", "rollen": ["1"]}, {"sicht": "rollen", "rollen": ["777"]},
                                {"sicht": "rollen", "rollen": "20"}, {"sicht": "rollen", "rolle_neu": "@everyone"}, {"sicht": "rollen", "rolle_neu": "y" * 101}, {"sicht": "rollen", "rolle_neu": 7}])
def test_unsinnige_channel_wuensche(einr, kw):
    assert einrichten(einr, aufgaben=True, gruppen={"kills": {"feeds": ["kill"], "kanal": "neu", **kw}})[0] == 400
    assert einr["g"].log == [] and einr["g"].neue == [] and "tagesaufgaben" not in einr["a"].data


def test_ohne_rollen_recht_keine_neue_rolle(einr):
    einr["g"].me.guild_permissions.manage_roles = False
    k = {"feeds": ["kill"], "kanal": "neu", "sicht": "rollen"}
    assert einrichten(einr, gruppen={"kills": {**k, "rolle_neu": "Neu"}})[0] == 400 and einrichten(einr, gruppen={"kills": {**k, "rollen": ["20"]}})[0] == 200


def test_pve_abzeichen_ersetzen_die_kills(com):
    ab = {"enabled": True, "pve": True, "rollen": {"bau50": str(ROLLE_VIP)}}
    assert api("POST", "/api/community/abzeichen", com["sa"], ab)[1]["data"]["pve"] is True
    for i in range(12):
        kill("Falke", f"X{i}", weite="700")
    for i in range(50):
        bot.db.aktion_zaehlen(SID, "falke", "build" if i % 2 else "place", ort="Brena" if i % 3 else "")
    bot.db.aktion_zaehlen(SID, "Falke", "flag_raise"); bot.db.aktion_zaehlen(SID, "Falke", "emote")
    bot.db.aktion_aufraeumen(time.time() + 90 * 86400)                                       # der Zaehler ueberlebt das Aufraeumen der Tage
    d = {a["key"]: a for a in api("GET", "/api/me/wettbewerb", com["s"])[1]["data"]["abzeichen"]}
    assert set(bot.db.abzeichen_von(G_A, SID, U)) == {"bau50", "flagge1"} and com["rollen"] == [("+", U, ROLLE_VIP)]
    assert len(d) == 12 and not any(a["art"] in ("kills", "weit") for a in d.values()) and d["bau500"]["stand"] == 50
    api("POST", "/api/community/abzeichen", com["sa"], {**ab, "pve": False})
    d = {a["art"] for a in api("GET", "/api/me/wettbewerb", com["s"])[1]["data"]["abzeichen"]}
    assert d == {"kills", "weit", "stunden", "einkaeufe", "siege"} and "kills10" in bot.db.abzeichen_von(G_A, SID, U)


def test_bauen_zaehlt_auch_ohne_aufgaben(com):
    lauf = lambda: asyncio.run(bot.DayZBot._aktion_auszahlen(bot.bot, com["a"], [G_A], "Falke", "build"))  # noqa: E731
    lauf(); assert bot.db.abzeichen_werte(G_A, SID, U, ["Falke"])["bauen"] == 0
    api("POST", "/api/community/abzeichen", com["sa"], {"enabled": True, "rollen": {}})
    lauf(); assert bot.db.abzeichen_werte(G_A, SID, U, ["Falke"])["bauen"] == 1


def test_einrichtung_schaltet_die_abzeichen_um(einr):
    einr["a"].data["abzeichen"] = {"enabled": True, "rollen": {"kills10": "20"}}
    einrichten(einr, stil="pve"); e = bot._abzeichen_einstellungen(einr["a"]); assert e == {"enabled": True, "pve": True, "rollen": {"kills10": "20"}}
    einrichten(einr, stil="hardcore"); assert bot._abzeichen_einstellungen(einr["a"])["pve"] is False


def test_meldungen_verschwinden_nach_180_tagen(com):
    j = time.time()
    for alter in (179, 181):
        bot.db.meldung_anlegen("2000", G_B, U, "x", "Rabe", "bug", "text", {}, j - alter * 86400, 99)
    bot.db.aktion_aufraeumen(j)
    assert [round((j - m["ts"]) / 86400) for m in bot.db.community_zeilen("meldungen", "2000", G_B)] == [179]


# ── Faelle: Entscheidung, Ticket, Nachtrag ──
class TKanal:
    def __init__(self, id_, name): self.id, self.name, self.post, self.mention = id_, name, [], f"<#{id_}>"

    async def send(self, **kw):
        if kw.get("file"): kw["inhalt"] = kw["file"].fp.read()
        self.post.append(kw)


class TGuild:
    """Discord-Server mit anlegbaren Ticket-Kanaelen."""
    def __init__(self):
        self.id, self.name, self.kanaele, self.rechte, self.fehler, self.filesize_limit = G_A, "G", {}, {}, None, 1000
        self.default_role = Ding(id=1, name="@everyone", is_default=lambda: True, managed=False, permissions=discord.Permissions.none())
        self.mod = Ding(id=20, name="Mod", is_default=lambda: False, managed=False, mention="<@&20>", permissions=discord.Permissions(manage_guild=True))
        self.sup = Ding(id=21, name="Support", is_default=lambda: False, managed=False, mention="<@&21>", permissions=discord.Permissions.none())
        self.roles, self.me = [self.default_role, self.mod, self.sup], Ding(id=9)

    def get_channel(self, i): return self.kanaele.get(int(i))
    def get_role(self, i): return next((r for r in self.roles if r.id == int(i)), None)
    def get_member(self, i): return Ding(id=int(i), roles=[], display_name=f"M{i}")

    async def create_text_channel(self, name, overwrites, reason):
        if self.fehler: raise self.fehler
        k = TKanal(700 + len(self.kanaele), name); self.kanaele[k.id], self.rechte[k.id] = k, overwrites; return k


@pytest.fixture
def fall(com, monkeypatch):
    com["guilds"][G_A] = com["g"] = TGuild()

    async def member(guild, uid): return guild.get_member(uid)
    monkeypatch.setattr(bot, "_member_von", member)
    com["liste"], com["banfehler"] = [], None

    async def lesen(_c): return list(com["liste"]), "c", "k"

    async def schreiben(_c, neu, *_a):
        if com["banfehler"]: return False, com["banfehler"]
        com["liste"][:] = neu; return True, ""
    monkeypatch.setattr(bot, "_read_banlist", lesen); monkeypatch.setattr(bot, "_write_banlist", schreiben)
    monkeypatch.setattr(bot.cfg, "bans", {}); monkeypatch.setattr(bot.cfg, "save_bans", lambda: None)
    com["a"].api = object(); com["a"].data["ban_log"] = None
    bot.db.roster_upsert_login(G_A, SID, "Rabe"); bot.db.roster_upsert_login(G_A, SID, "Kessel")
    return com


def entscheide(w, i, status, **kw): return api("POST", f"/api/community/meldungen/{i}", w["sa"], {"status": status, **kw})
def zeile(i): return bot.db.community_zeile("meldungen", i, SID, G_A)
def meine(w, s="s"): return api("GET", "/api/me/meldungen", w[s])[1]["data"]["meldungen"]


def datei(w, i, inhalt, s="s", feld="datei"):
    from aiohttp import FormData
    from aiohttp.test_utils import TestClient, TestServer
    bot._DASH_RATE_LIMIT_LAST.clear()

    async def lauf():
        f = FormData(); f.add_field(feld, inhalt, filename="../../x.exe", content_type="video/mp4")
        async with TestClient(TestServer(bot.build_app())) as c:
            r = await c.post(f"/api/me/meldungen/{i}/datei", data=f, cookies={bot._SESS_COOKIE: w[s]}); return r.status, await r.json()
    return asyncio.run(lauf())


def test_bannen_entscheidet_alle_offenen_meldungen_zum_spieler(fall):
    melden(fall); melden(fall, spieler="Kessel"); melden(fall)
    assert entscheide(fall, 1, "gebannt", notiz="Video gesehen")[1]["data"] == {"betroffen": 2} and fall["liste"] == ["Rabe"]            # gemeldet als „rabe“, gebannt wie der Server ihn kennt
    assert [zeile(i)["status"] for i in (1, 2, 3)] == ["gebannt", "offen", "gebannt"] and zeile(1)["notiz"] == "Video gesehen" and not zeile(3)["notiz"]
    assert "Fall 1" in bot._bans_of(fall["a"])["Rabe"]["reason"]
    m = {x["id"]: x for x in meine(fall)}
    assert m[1]["status"] == "gebannt" and "notiz" not in m[1] and "bearbeiter" not in m[1] and "kontext" not in m[1]            # Internes bleibt intern
    assert entscheide(fall, 1, "keine_aktion")[0] == 409 and entscheide(fall, 1, "offen")[0] == 409                              # erst den Bann aufheben
    assert entscheide(fall, 1, "entbannen")[0] == 200 and fall["liste"] == [] and zeile(1)["status"] == zeile(3)["status"] == "keine_aktion"
    assert entscheide(fall, 1, "entbannen")[0] == 409


def test_temporaerer_bann(fall):
    melden(fall); j = time.time()
    assert [entscheide(fall, 1, "temp_ban", stunden=h)[0] for h in (0, 8761, None, "3", True, 1.5)] == [400] * 6 and fall["liste"] == []
    assert entscheide(fall, 1, "temp_ban", stunden=48)[0] == 200 and abs(zeile(1)["bis"] - j - 48 * 3600) < 5
    assert abs(bot._bans_of(fall["a"])["Rabe"]["expires_at"] - zeile(1)["bis"]) < 1 and meine(fall)[0]["bis"] == zeile(1)["bis"]
    assert entscheide(fall, 1, "temp_ban", stunden=1)[0] == 200 and bot._bans_of(fall["a"])["Rabe"]["expires_at"] < j + 3700       # Dauer aendern
    assert entscheide(fall, 1, "gebannt")[0] == 200 and "expires_at" not in bot._bans_of(fall["a"])["Rabe"] and fall["liste"] == ["Rabe"]
    assert entscheide(fall, 1, "temp_ban", stunden=5)[0] == 409 and zeile(1)["status"] == "gebannt"                              # aus dauerhaft wird nie still zeitlich


def test_bann_fehler_aendert_den_status_nicht(fall):
    melden(fall); fall["banfehler"] = "Nitrado sagt nein"
    assert entscheide(fall, 1, "gebannt")[0] == 502 and zeile(1)["status"] == "offen"
    fall["a"].api = None; assert entscheide(fall, 1, "gebannt")[0] == 409 and zeile(1)["status"] == "offen"
    assert entscheide(fall, 1, "erledigt")[0] == 400 and entscheide(fall, 99, "beobachtung")[0] == 404


def test_bannen_braucht_das_ban_recht(gast, monkeypatch):
    bot.db.roster_upsert_login(G_A, SID, "Rabe"); melden(gast)
    gast["darf"] = {"community": ["view", "edit"]}
    assert entscheide(gast, 1, "gebannt")[0] == 403 and entscheide(gast, 1, "temp_ban", stunden=1)[0] == 403 and entscheide(gast, 1, "entbannen")[0] == 403
    assert entscheide(gast, 1, "beobachtung")[0] == 200 and zeile(1)["status"] == "beobachtung"
    assert api("DELETE", "/api/community/meldungen/1", gast["sa"])[0] == 403


def test_melder_bekommt_nachricht(fall):
    melden(fall); entscheide(fall, 1, "beobachtung")
    time.sleep(0.05)
    assert any(u == U and "Fall 1" in text(e) and "Unter Beobachtung" in text(e) for u, e in fall["dms"])


def test_zurueckziehen_und_loeschen(fall):
    for _ in range(3): melden(fall)
    p = "/api/me/meldungen/"
    assert api("DELETE", p + "1", fall["s"])[0] == 409 and api("POST", p + "1/zurueck", fall["s2"])[0] == 404                     # nur die eigene
    assert api("POST", p + "1/zurueck", fall["s"])[0] == 200 and zeile(1)["status"] == "zurueckgezogen" and entscheide(fall, 1, "gebannt")[0] == 404
    assert api("DELETE", p + "1", fall["s"])[0] == 200 and [m["id"] for m in meine(fall)] == [3, 2] and zeile(1) is not None      # Team behaelt sie
    assert api("POST", p + "1/zurueck", fall["s"])[0] == 404 and meine(fall, "s2") == []
    entscheide(fall, 2, "keine_aktion"); assert api("POST", p + "2/zurueck", fall["s"])[0] == 409
    assert api("DELETE", "/api/community/meldungen/3", fall["sa"])[0] == 409 and api("DELETE", "/api/community/meldungen/2", fall["sa"])[0] == 200 and zeile(2) is None
    bot.db._conn.execute("DELETE FROM meldungen"); assert melden(fall)[1]["data"]["fall"] == 4                                    # Nummern kommen nie doppelt vor


def test_nachtrag_erstellt_genau_ein_ticket(fall):
    melden(fall); g = fall["g"]; n = lambda s="s", **kw: api("POST", "/api/me/meldungen/1/nachtrag", fall[s], {"text": "Um 20 Uhr am Funkturm in Brena", **kw})  # noqa: E731
    assert n()[0] == 409 and g.kanaele == {}                                                 # solange offen: noch nicht
    kill("Rabe", "Falke", ort="Brena"); entscheide(fall, 1, "keine_aktion")
    assert n("s2")[0] == 404 and n(text="kurz")[0] == 400 and n(link="javascript:alert(1)")[0] == 400 and n(link="http://x.de")[0] == 400 and g.kanaele == {}
    st, d = n(link="https://youtu.be/abc?t=1"); k = g.kanaele[700]
    assert st == 200 and k.name == "fall-0001-rabe" and d["data"]["ticket_url"].endswith("/700")
    r = g.rechte[700]; assert r[g.default_role].view_channel is False and r[g.mod].view_channel and g.sup not in r and len(r) == 4
    alles = " ".join(text(p["embed"]) for p in k.post); assert "Fall 1" in alles and "youtu.be" in alles and "Funkturm" in alles
    assert "Falke" not in alles and k.post[0]["content"] == "<@&20>"                             # Kills des anderen stehen nicht im Ticket
    n(text="", link="https://streamable.com/x"); assert len(g.kanaele) == 1 and len(k.post) == 3
    t, = bot._ticket_open(bot._ticket_sicht(SID, G_A)); assert t["fall"] == 1 and t["ki_aus"] and t["role_ids"] == ["20"] and bot._ticket_support_rollen(bot._ticket_sicht(SID, G_A), t) == [g.mod]
    del g.kanaele[700]; assert n()[0] == 429 and meine(fall)[0]["ticket_url"] is None         # geschlossen: nicht sofort wieder eins
    bot.db.community_setzen("meldungen", 1, nachtrag_ts=time.time() - 4000); assert n()[0] == 200 and len(g.kanaele) == 1


def test_ticket_kategorie_und_fehler(fall):
    sicht = bot._ticket_sicht(SID, G_A); melden(fall); entscheide(fall, 1, "beobachtung")
    bot._conn_store(sicht, "ticket_categories", [{"id": 1, "label": "Allgemein", "role_ids": ["20"]}, {"id": 2, "label": "Player Report", "role_ids": ["21"]}])
    assert bot._melde_kategorien(sicht)[0]["id"] == 2
    k = lambda w: api("POST", "/api/community/melde-kategorie", fall["sa"], {"kategorie": w})[0]  # noqa: E731
    assert k("9") == 400 and k("1") == 200 and bot._melde_kategorien(sicht)[1] == [fall["g"].mod] and k(None) == 200 and bot._melde_kategorien(sicht)[0]["id"] == 2
    fall["g"].fehler = discord.Forbidden(NS(status=403, reason="x"), "x")
    st, d = api("POST", "/api/me/meldungen/1/nachtrag", fall["s"], {"text": "Um 20 Uhr am Funkturm"})
    assert st == 502 and "Manage Channels" in d["error"] and bot._ticket_open(sicht) == [] and 1 not in bot._MELDE_LAEUFT


PNG, MP4 = b"\x89PNG\r\n\x1a\n" + b"0" * 50, b"\x00\x00\x00\x18ftypmp42" + b"1" * 400


def test_dateien_gehen_ins_ticket(fall):
    melden(fall); entscheide(fall, 1, "keine_aktion"); assert datei(fall, 1, PNG)[0] == 409   # erst das Ticket
    api("POST", "/api/me/meldungen/1/nachtrag", fall["s"], {"text": "Um 20 Uhr am Funkturm"}); k = fall["g"].kanaele[700]; k.post.clear()
    assert datei(fall, 1, PNG) == (200, {"ok": True, "data": {"dateien": 1}}) and datei(fall, 1, MP4)[0] == 200
    assert [p["file"].filename for p in k.post] == ["fall-0001-1.png", "fall-0001-2.mp4"] and k.post[1]["inhalt"] == MP4
    assert datei(fall, 1, b"MZ" + b"x" * 90)[0] == 415 and datei(fall, 1, b"<html><script>")[0] == 415 and datei(fall, 1, b"")[0] == 400
    assert datei(fall, 1, PNG + b"x" * 2000)[0] == 413 and datei(fall, 1, PNG + b"x" * 90000)[0] == 413 and datei(fall, 1, PNG, feld="x")[0] == 400
    assert datei(fall, 1, PNG, s="s2")[0] == 404 and len(k.post) == 2
    bot.db.community_setzen("meldungen", 1, dateien=10); assert datei(fall, 1, PNG)[0] == 409


@pytest.mark.parametrize("kopf,art", [(b"\xff\xd8\xff\xe0", "jpg"), (b"RIFF1234WEBP", "webp"), (b"GIF89a", "gif"), (b"0000ftypqt  ", "mov"), (b"0000ftypisom", "mp4"), (b"0000ftypheic", None),
                                      (b"\x1aE\xdf\xa3", "webm"), (b"%PDF-1.7", None), (b"", None), (b"PK\x03\x04", None)])
def test_dateiart(kopf, art): assert bot._melde_dateiart(kopf) == art


def test_kontext_drei_tage_und_hoechstens_fuenf_kills(fall):
    j = time.time()
    for i in range(7): kill("Rabe" if i % 2 else "X", "Y" if i % 2 else "Rabe", j - i * 3600)
    kill("Rabe", "Alt", j - 4 * 86400); melden(fall)
    k = json.loads(zeile(1)["kontext"])
    assert len(k["kills"]) == 5 and all(x["ts"] > j - 5 * 3600 for x in k["kills"]) and k["stand"]["online"] is False and k["stand"]["gesehen"] and k["stand"]["gebannt"] is False
    fall["a"].parser = NS(player_positions={"Rabe": {"position": "6600.0, 11200.0, 200.0", "last_seen": "2020-01-01T00:00:00+00:00"}})
    bot.db._conn.execute("UPDATE player_roster SET last_login=1"); melden(fall)
    assert json.loads(zeile(2)["kontext"])["position"] is None                                # uralte Position nicht als Stand ausgeben


def test_alte_meldungen_bekommen_fallnummern(tmp_path):
    import sqlite3
    p = str(tmp_path / "alt.db"); c = sqlite3.connect(p)
    c.execute("CREATE TABLE meldungen (id INTEGER PRIMARY KEY AUTOINCREMENT, service_id TEXT NOT NULL, guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, user_name TEXT, spieler TEXT NOT NULL, "
              "grund TEXT NOT NULL, text TEXT NOT NULL, kontext TEXT NOT NULL, ts REAL NOT NULL, status TEXT NOT NULL DEFAULT 'offen', bearbeiter TEXT, notiz TEXT)")
    for s in ("1", "2", "1"): c.execute("INSERT INTO meldungen (service_id, guild_id, user_id, spieler, grund, text, kontext, ts) VALUES (?,5,1,'A','bug','t','{}',1)", (s,))
    c.commit(); c.close()
    for _ in range(2):
        d = bot.EconomyDB(p); assert [r["fall"] for r in d._conn.execute("SELECT fall FROM meldungen ORDER BY id")] == [1, 1, 2]; d._conn.close()
