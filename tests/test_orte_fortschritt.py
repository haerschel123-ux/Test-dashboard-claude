"""Orte & Fortschritt: Zonen werden zu Orten, verknüpfte Spieler bekommen beim Betreten eine Rolle + privaten Channel."""
import asyncio
import types

import discord
import pytest

import bot
from test_spieler_dashboard import G_A, G_B, U, ANDERER, api, welt  # noqa: F401 - Fixtures
from test_airstrike import servers  # noqa: F401 - Fixture
from test_gluecksrad import _admin

ROLLE, ROLLE_HOCH, KANAL, KANAL2, KAT = 7001, 7002, 8001, 8002, 8100


class _R:
    status, reason = 403, "x"


class Rolle:
    def __init__(self, id_, pos=1, managed=False):
        self.id, self.position, self.managed, self.name = id_, pos, managed, f"R{id_}"

    def is_default(self):
        return False


class Kanal:
    def __init__(self, id_, kaputt=False, name=None):
        self.id, self.rechte, self.kaputt, self.name = id_, [], kaputt, name or f"kanal{id_}"
        self.type, self.overwrites, self.category = discord.ChannelType.text, {}, None

    async def set_permissions(self, ziel, reason=None, **kw):
        if self.kaputt:
            raise discord.Forbidden(_R(), "nein")
        self.rechte.append((ziel.id, kw))

    async def edit(self, category=None, sync_permissions=None, reason=None):
        if self.kaputt:
            raise discord.Forbidden(_R(), "nein")
        self.category = category
        self.verschoben = getattr(self, "verschoben", 0) + 1


class Kategorie:
    def __init__(self, id_, name):
        self.id, self.name, self.type, self.kaputt = id_, name, discord.ChannelType.category, False

    async def edit(self, name=None, reason=None):
        if self.kaputt:
            raise discord.Forbidden(_R(), "nein")
        self.name = name


class Mitglied:
    def __init__(self, uid):
        self.id, self.roles = uid, []
        self.guild_permissions = types.SimpleNamespace(manage_roles=True, manage_channels=True, administrator=False)
        self.top_role = Rolle(0, 100)

    async def add_roles(self, *rollen, reason=None):
        self.roles.extend(rollen)
        self.hinzu = getattr(self, "hinzu", 0) + 1

    async def remove_roles(self, *rollen, reason=None):
        weg = {r.id for r in rollen}
        self.roles = [r for r in self.roles if r.id not in weg]


class Gilde:
    def __init__(self, gid):
        self.id = gid
        self.rollen = {ROLLE: Rolle(ROLLE, 5), ROLLE_HOCH: Rolle(ROLLE_HOCH, 200)}
        self.channels = {KANAL: Kanal(KANAL), KANAL2: Kanal(KANAL2, kaputt=True)}
        self.kategorien = {KAT: Kategorie(KAT, "Story")}
        self.verboten, self.angelegt, self._n = set(), [], 9000
        self.members = {U: Mitglied(U), ANDERER: Mitglied(ANDERER)}
        self.me = Mitglied(1)
        self.default_role = Rolle(G_A, 0)

    @property
    def roles(self):
        return list(self.rollen.values())

    @property
    def text_channels(self):
        return list(self.channels.values())

    @property
    def categories(self):
        return list(self.kategorien.values())

    def get_role(self, rid):
        return self.rollen.get(int(rid))

    def get_channel(self, cid):
        return self.channels.get(int(cid)) or self.kategorien.get(int(cid))

    def _neu(self, art):
        self._n += 1
        if art in self.verboten:
            raise discord.Forbidden(_R(), "nein")
        return self._n

    async def create_role(self, name, permissions=None, reason=None):
        r = Rolle(self._neu("rolle"), 1)
        r.name, r.permissions = name, permissions
        self.rollen[r.id] = r
        self.angelegt.append(("rolle", name))
        return r

    async def create_category(self, name, reason=None):
        k = Kategorie(self._neu("kategorie"), name)
        self.kategorien[k.id] = k
        self.angelegt.append(("kategorie", name))
        return k

    async def create_text_channel(self, name, overwrites=None, category=None, reason=None):
        k = Kanal(self._neu("channel"), name=name)
        k.overwrites, k.category = overwrites or {}, category
        self.channels[k.id] = k
        self.angelegt.append(("channel", name))
        return k

    def get_member(self, uid):
        return self.members.get(int(uid))

    async def fetch_member(self, uid):
        raise discord.NotFound(_R(), "weg")


class Bot:
    """Der echte Zonen-/Entdeckungs-Code läuft auf der DayZBot-Klasse - hier mit Gilden-Doubles."""
    def __init__(self, gilden):
        self.gilden = gilden
        self._ort_fertig, self._ort_retry = set(), {}
        self._zone_drin, self._zone_last_ping, self._zone_pos_seen = {}, {}, {}
        self._zone_bestaetigt, self._zone_ev_ping, self._zone_ban_zuletzt = set(), {}, {}

    def get_guild(self, gid):
        return self.gilden.get(int(gid))

    _zone_entdeckung = bot.DayZBot._zone_entdeckung
    _check_zones = bot.DayZBot._check_zones

    async def _zone_ereignis_verarbeiten(self, *a, **kw):
        return None


@pytest.fixture
def ort(welt, monkeypatch):
    gilde = Gilde(G_A)
    fake = Bot({G_A: gilde, G_B: Gilde(G_B)})
    monkeypatch.setattr(bot, "bot", fake)
    monkeypatch.setitem(bot.cfg.config, "module_tiers", {})
    conn = welt["a"]
    conn.data["zones"] = [{"name": "Relay", "type": "circular", "x": 1000.0, "z": 2000.0, "radius": 100.0,
                           "channel_id": 5, "guild_id": G_A, "active": True, "ping_on_detect": False}]
    return types.SimpleNamespace(welt=welt, conn=conn, gilde=gilde, bot=fake)


def _speichern(ort, sid=None, **kw):
    daten = {"zone": "Relay", "aktiv": True, "role_id": str(ROLLE), "channel_id": str(KANAL), "y_min": None, "y_max": None}
    daten.update(kw)
    return api("POST", "/api/discord-management/orte", sid or _admin(ort.welt), daten)


def _stehen(ort, name="Spieler1", pos="1010.0, 2010.0, 50.0", n=1):
    ort.conn.parser = types.SimpleNamespace(player_positions={name: {"id": "x", "position": pos, "last_seen": f"t{n}", "quelle": "playerlist"}})
    asyncio.run(ort.bot._check_zones(ort.conn))


# ── Einstellungen speichern ─────────────────────────────────────────────
def test_speichern_und_lesen(ort):
    st, d = _speichern(ort, y_min=40, y_max=60)
    assert st == 200, d
    o = d["data"]["orte"][0]
    assert (o["zone"], o["aktiv"], o["role_id"], o["channel_id"], o["y_min"], o["y_max"]) == ("Relay", True, str(ROLLE), str(KANAL), 40.0, 60.0)
    assert d["data"]["kanal"] == "ok"
    assert ort.gilde.channels[KANAL].rechte == [                      # Bot zuerst, dann @everyone sperren, dann die Rolle freischalten
        (1, {"view_channel": True, "send_messages": True, "read_message_history": True}),
        (G_A, {"view_channel": False}), (ROLLE, {"view_channel": True, "read_message_history": True})]
    e = ort.conn.data["zones"][0]["entdeckung"]
    assert len(e["id"]) == 8
    _speichern(ort, y_min=None)                                     # erneut speichern: Kennung bleibt stabil
    assert ort.conn.data["zones"][0]["entdeckung"]["id"] == e["id"]


@pytest.mark.parametrize("kw,text", [
    ({"role_id": None}, "Rolle"), ({"role_id": str(ROLLE_HOCH)}, "Rollen-Reihenfolge|Reihenfolge|Rollen"),
    ({"role_id": "999"}, "nicht"), ({"channel_id": "12345"}, "Channel"),
    ({"y_min": 100, "y_max": 50}, "Höhe"), ({"y_min": 99999}, "Höhe"), ({"zone": "Gibtsnicht"}, "Zone"),
])
def test_ungueltiges_wird_abgelehnt(ort, kw, text):
    st, d = _speichern(ort, **kw)
    assert st in (400, 404), d
    assert "entdeckung" not in ort.conn.data["zones"][0]


def test_aus_braucht_keine_rolle_und_channel_ohne_rechte_meldet_es(ort):
    assert _speichern(ort, aktiv=False, role_id=None)[0] == 200
    st, d = _speichern(ort, channel_id=str(KANAL2))
    assert st == 200 and d["data"]["kanal"] == "keine_rechte"       # gespeichert, aber der Bot darf den Channel nicht ändern


# ── Automatische Entdeckung ─────────────────────────────────────────────
def test_verknuepfter_spieler_bekommt_rolle_einmal(ort):
    _speichern(ort)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    m = ort.gilde.members[U]
    assert [r.id for r in m.roles] == [ROLLE] and m.hinzu == 1
    assert ort.gilde.channels[KANAL].rechte[-1][0] == ROLLE
    _stehen(ort, n=2); _stehen(ort, n=3)
    assert m.hinzu == 1                                              # keine doppelte Vergabe
    eintraege = bot.db.ort_entdeckung_liste([G_A])
    assert len(eintraege) == 1 and eintraege[0]["user_id"] == U and eintraege[0]["ort_name"] == "Relay"


def test_nicht_verknuepft_oder_ausserhalb_nichts(ort):
    _speichern(ort)
    _stehen(ort, "Fremder")                                          # nicht verknüpft
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort, "Spieler1", "5000.0, 5000.0, 50.0")                 # verknüpft, aber weit weg
    assert ort.gilde.members[U].roles == [] and bot.db.ort_entdeckung_liste([G_A]) == []


def test_unverknuepft_wird_spaeter_nachgeholt(ort):
    _speichern(ort)
    _stehen(ort)
    assert ort.gilde.members[U].roles == []
    bot.db.link_user(G_A, U, "Spieler1")
    ort.bot._ort_retry.clear()                                       # die Minute Wartezeit überspringen
    _stehen(ort, n=2)
    assert [r.id for r in ort.gilde.members[U].roles] == [ROLLE]


def test_hoehe_zaehlt(ort):
    _speichern(ort, y_min=40, y_max=60)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort, pos="1010.0, 2010.0, 120.0")                        # richtige Stelle, falsche Etage
    assert ort.gilde.members[U].roles == []
    _stehen(ort, pos="1010.0, 2010.0, 50.0", n=2)
    assert [r.id for r in ort.gilde.members[U].roles] == [ROLLE]


def test_aus_geschaltet_vergibt_nichts(ort):
    _speichern(ort, aktiv=False, role_id=None)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    assert ort.gilde.members[U].roles == [] and bot.db.ort_entdeckung_liste([G_A]) == []


def test_rolle_bleibt_nach_dem_verlassen(ort):
    _speichern(ort)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    _stehen(ort, pos="9000.0, 9000.0, 50.0", n=2)
    assert [r.id for r in ort.gilde.members[U].roles] == [ROLLE]


def test_fehlgeschlagene_vergabe_wird_wiederholt(ort):
    _speichern(ort)
    bot.db.link_user(G_A, U, "Spieler1")
    ort.gilde.rollen[ROLLE].position = 500                           # Bot darf die Rolle (noch) nicht vergeben
    _stehen(ort)
    assert ort.gilde.members[U].roles == []
    ort.gilde.rollen[ROLLE].position = 5
    ort.bot._ort_retry.clear()
    _stehen(ort, n=2)
    assert [r.id for r in ort.gilde.members[U].roles] == [ROLLE]


# ── Verlauf und manuelle Steuerung ──────────────────────────────────────
def test_manuell_entziehen_geben_zuruecksetzen(ort):
    sid = _admin(ort.welt)
    _speichern(ort, sid)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    m = ort.gilde.members[U]
    st, d = api("POST", "/api/discord-management/orte/entziehen", sid, {"zone": "Relay", "user_id": str(U)})
    assert st == 200 and m.roles == []
    ort.bot._ort_fertig.clear(); ort.bot._ort_retry.clear()
    _stehen(ort, n=2)
    assert m.roles == []                                             # entzogen = bleibt weg, auch wenn er wieder dort steht
    assert api("GET", "/api/discord-management/orte/verlauf", sid)[1]["data"]["eintraege"][0]["status"] == "entzogen"
    st, d = api("POST", "/api/discord-management/orte/geben", sid, {"zone": "Relay", "user_id": str(U)})
    assert st == 200 and [r.id for r in m.roles] == [ROLLE]
    st, d = api("POST", "/api/discord-management/orte/reset", sid, {"user_id": str(U)})
    assert st == 200 and d["data"]["anzahl"] == 1 and m.roles == []
    assert bot.db.ort_entdeckung_liste([G_A]) == []
    _stehen(ort, n=3)                                                # nach dem Zurücksetzen wieder entdeckbar
    assert [r.id for r in m.roles] == [ROLLE]


def test_verlauf_filter_und_zaehler(ort):
    sid = _admin(ort.welt)
    _speichern(ort, sid)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    d = api("GET", "/api/discord-management/orte/verlauf?q=spieler", sid)[1]["data"]
    assert [e["name"] for e in d["eintraege"]] == ["Spieler1"] and d["eintraege"][0]["zone_da"] is True
    assert api("GET", "/api/discord-management/orte/verlauf?q=niemand", sid)[1]["data"]["eintraege"] == []
    assert api("GET", "/api/discord-management/orte/verlauf?zone=Relay", sid)[1]["data"]["eintraege"][0]["user_id"] == str(U)
    assert api("GET", "/api/discord-management/orte", sid)[1]["data"]["orte"][0]["anzahl"] == 1
    assert bot._discord_mgmt_payload(ort.conn)["orte_fortschritt"]["enabled"] is True


def test_manuell_ungueltige_eingaben(ort):
    sid = _admin(ort.welt)
    _speichern(ort, sid)
    for pfad, daten in (("geben", {"zone": "Relay"}), ("geben", {"zone": "Relay", "user_id": "abc"}),
                        ("geben", {"zone": "Nix", "user_id": str(U)}), ("entziehen", {"zone": "Relay", "user_id": True})):
        assert api("POST", "/api/discord-management/orte/" + pfad, sid, daten)[0] in (400, 404), (pfad, daten)


# ── Trennung der Kunden und Modul Manager ───────────────────────────────
def test_kunde_b_sieht_und_aendert_nichts_von_a(ort):
    _speichern(ort)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    b = ort.welt["b"]
    sid_b = _admin(ort.welt, gid=G_B, conn="b", admin=False)
    assert api("GET", "/api/discord-management/orte", sid_b)[1]["data"]["orte"] == []
    assert api("GET", "/api/discord-management/orte/verlauf", sid_b)[1]["data"]["eintraege"] == []
    assert api("POST", "/api/discord-management/orte", sid_b, {"zone": "Relay", "aktiv": True, "role_id": str(ROLLE)})[0] == 404
    assert api("POST", "/api/discord-management/orte/reset", sid_b, {"user_id": str(U)})[1]["data"]["anzahl"] == 0
    assert len(bot.db.ort_entdeckung_liste([G_A])) == 1 and b.data.get("zones") in (None, [])


def test_ohne_session_gesperrt(ort):
    assert api("GET", "/api/discord-management/orte")[0] in (401, 403)
    assert api("POST", "/api/discord-management/orte/reset", None, {"user_id": "1"})[0] in (401, 403)


def test_modul_manager_sperrt_die_kachel(ort):
    bot.cfg.config["module_tiers"] = {"discord_mgmt.orte_fortschritt": "under_review"}
    kunde = _admin(ort.welt, admin=False)
    for methode, pfad in (("GET", "/api/discord-management/orte"), ("POST", "/api/discord-management/orte/geben"),
                          ("GET", "/api/discord-management/orte/verlauf")):
        st, d = api(methode, pfad, kunde, {})
        assert st == 403 and d.get("code") == "under_review", (pfad, st, d)
    assert "discord_mgmt.orte_fortschritt" in bot.FEATURE_MODULES


# ── Eigene Orte: anlegen, umbenennen, verschieben, löschen ──────────────
def _neu(sid, **kw):
    daten = {"name": "BLACK VAULT", "x": 9100, "z": 2200, "radius": 60}
    daten.update(kw)
    return api("POST", "/api/discord-management/orte/neu", sid, daten)


def test_neuer_ort_mit_eigenem_namen(ort):
    sid = _admin(ort.welt)
    st, d = _neu(sid)
    assert st == 200, d
    z = next(z for z in ort.conn.data["zones"] if z["name"] == "BLACK VAULT")
    assert (z["x"], z["z"], z["radius"], z["ping_on_detect"], z["active"], z["guild_id"]) == (9100.0, 2200.0, 60.0, False, True, G_A)
    assert z["id"] and [o["zone"] for o in d["data"]["orte"]] == ["Relay", "BLACK VAULT"]
    st, d = _speichern(ort, sid, zone="BLACK VAULT")               # läuft danach wie jeder andere Ort
    assert st == 200 and d["data"]["orte"][1]["aktiv"] is True


@pytest.mark.parametrize("kw", [{"name": ""}, {"name": "x" * 21}, {"name": "relay"}, {"x": "abc"}, {"radius": 0}, {"radius": 99999}, {"x": 9999999}])
def test_neuer_ort_ungueltig(ort, kw):
    st, d = _neu(_admin(ort.welt), **kw)
    assert st == 400 and len(ort.conn.data["zones"]) == 1, (kw, d)


def test_umbenennen_und_verschieben(ort):
    sid = _admin(ort.welt)
    _speichern(ort, sid)
    alt_id = ort.conn.data["zones"][0]["entdeckung"]["id"]
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    st, d = _speichern(ort, sid, name="THE LAST STOP", x=3000, z=4000, radius=250)
    assert st == 200, d
    z = ort.conn.data["zones"][0]
    assert (z["name"], z["x"], z["z"], z["radius"]) == ("THE LAST STOP", 3000.0, 4000.0, 250.0) and z["entdeckung"]["id"] == alt_id
    v = api("GET", "/api/discord-management/orte/verlauf", sid)[1]["data"]["eintraege"][0]
    assert v["zone"] == "THE LAST STOP" and v["zone_da"] is True     # der Verlauf folgt der Umbenennung
    assert api("GET", "/api/discord-management/orte", sid)[1]["data"]["orte"][0]["anzahl"] == 1
    for kw in ({"name": ""}, {"name": "y" * 21}, {"radius": -5}):
        assert _speichern(ort, sid, zone="THE LAST STOP", **kw)[0] == 400
    assert ort.conn.data["zones"][0]["name"] == "THE LAST STOP"


def test_umbenennen_auf_vorhandenen_namen_geht_nicht(ort):
    sid = _admin(ort.welt)
    _neu(sid, name="Shelter")
    assert _speichern(ort, sid, name="shelter")[0] == 400
    assert ort.conn.data["zones"][0]["name"] == "Relay"


def test_ort_loeschen_laesst_rollen_und_verlauf_stehen(ort):
    sid = _admin(ort.welt)
    _speichern(ort, sid)
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    st, d = api("POST", "/api/discord-management/orte/loeschen", sid, {"zone": "Relay"})
    assert st == 200 and d["data"]["orte"] == [] and ort.conn.data["zones"] == []
    assert [r.id for r in ort.gilde.members[U].roles] == [ROLLE]
    v = api("GET", "/api/discord-management/orte/verlauf", sid)[1]["data"]["eintraege"]
    assert v[0]["zone"] == "Relay" and v[0]["zone_da"] is False     # ohne Aktions-Knöpfe: den Ort gibt es nicht mehr
    assert api("POST", "/api/discord-management/orte/loeschen", sid, {"zone": "Relay"})[0] == 404


def test_zonen_recht_und_modul_gelten_auch_fuer_orte(ort):
    kunde = _admin(ort.welt, admin=False)
    bot.cfg.config["module_tiers"] = {"zones": "under_review"}
    for st, d in (_neu(kunde), api("POST", "/api/discord-management/orte/loeschen", kunde, {"zone": "Relay"}),
                  _speichern(ort, kunde, name="Neu")):
        assert st == 403 and d.get("code") == "under_review", d
    assert [z["name"] for z in ort.conn.data["zones"]] == ["Relay"]
    assert _speichern(ort, kunde)[0] == 200                         # nur Rolle/Channel ändern bleibt erlaubt


def test_kunde_b_kann_orte_von_a_nicht_loeschen_oder_anlegen_dort(ort):
    sid_b = _admin(ort.welt, gid=G_B, conn="b", admin=False)
    assert api("POST", "/api/discord-management/orte/loeschen", sid_b, {"zone": "Relay"})[0] == 404
    st, d = _neu(sid_b, name="Mein Ort")
    assert st == 200 and [z["name"] for z in ort.conn.data["zones"]] == ["Relay"]
    assert [z["name"] for z in ort.welt["b"].data["zones"]] == ["Mein Ort"]
    assert ort.welt["b"].data["zones"][0]["guild_id"] == G_B


# ── Alle Karten ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("karte,kante", [("ChernarusPlus", 15360), ("Livonia", 12800), ("Sakhal", 15360), ("Nasdara", 16384)])
def test_funktioniert_auf_jeder_karte(ort, karte, kante):
    ort.conn.data["map_name"] = karte
    sid = _admin(ort.welt)
    nah = kante - 200                                                # nahe am Kartenrand
    assert _neu(sid, name="RAND", x=nah, z=nah, radius=100)[0] == 200
    assert _neu(sid, name="DRAUSSEN", x=kante + 500, z=100, radius=100)[0] == 400   # jenseits der Karte
    assert _speichern(ort, sid, zone="RAND")[0] == 200
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort, pos=f"{nah + 20}.0, {nah - 20}.0, 80.0")           # die Positionen aus dem Log gelten karten-unabhängig
    assert [r.id for r in ort.gilde.members[U].roles] == [ROLLE]
    assert bot.db.ort_entdeckung_liste([G_A])[0]["ort_name"] == "RAND"


def test_everyone_sperren_ist_abschaltbar(ort):
    assert _speichern(ort, kanal_sperren=False)[0] == 200
    assert ort.gilde.channels[KANAL].rechte == [(ROLLE, {"view_channel": True, "read_message_history": True})]   # nur Freischalten, nichts gesperrt
    assert ort.conn.data["zones"][0]["entdeckung"]["kanal_sperren"] is False


def test_sperren_beim_entdecken_und_ohne_rechte(ort):
    _speichern(ort)
    ort.gilde.channels[KANAL].rechte.clear()
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    assert (G_A, {"view_channel": False}) in ort.gilde.channels[KANAL].rechte     # auch beim Entdecken sichergestellt
    st, d = _speichern(ort, channel_id=str(KANAL2))                                # Bot darf den Channel nicht ändern
    assert st == 200 and d["data"]["kanal"] == "keine_rechte"


# ── Rolle / Channel / Kategorie bei Bedarf anlegen ──────────────────────
def _neu_speichern(ort, sid=None, **kw):
    daten = {"zone": "Relay", "aktiv": True, "role_id": None, "channel_id": None}
    daten.update(kw)
    return api("POST", "/api/discord-management/orte", sid or _admin(ort.welt), daten)


def test_neue_rolle_wird_angelegt_und_gespeichert(ort):
    st, d = _neu_speichern(ort, role_neu="zonen Entdecker")
    assert st == 200, d
    assert ort.gilde.angelegt == [("rolle", "zonen Entdecker")] and d["data"]["erstellt"]["rolle"] == "zonen Entdecker"
    rid = ort.conn.data["zones"][0]["entdeckung"]["role_id"]
    assert ort.gilde.rollen[rid].name == "zonen Entdecker" and rid not in (ROLLE, ROLLE_HOCH)
    assert not ort.gilde.rollen[rid].permissions.value                                 # ohne irgendwelche Rechte
    assert d["data"]["orte"][0]["role_id"] == str(rid)
    ort.gilde.angelegt.clear()
    st, d = _neu_speichern(ort, role_neu="ZONEN entdecker")                            # gibt es schon -> nicht doppelt anlegen
    assert st == 200 and ort.gilde.angelegt == [] and ort.conn.data["zones"][0]["entdeckung"]["role_id"] == rid
    assert d["data"]["erstellt"]["rolle"] is None


def test_neue_rolle_wirkt_bei_der_entdeckung(ort):
    _neu_speichern(ort, role_neu="Entdecker")
    bot.db.link_user(G_A, U, "Spieler1")
    _stehen(ort)
    assert [r.name for r in ort.gilde.members[U].roles] == ["Entdecker"]


def test_neuer_channel_mit_neuer_kategorie_und_rechten(ort):
    st, d = _neu_speichern(ort, role_neu="Entdecker", channel_neu="Entdecker zone 1", kategorie_neu="Story Orte")
    assert st == 200, d
    assert ort.gilde.angelegt == [("rolle", "Entdecker"), ("kategorie", "Story Orte"), ("channel", "entdecker-zone-1")]
    e = ort.conn.data["zones"][0]["entdeckung"]
    kanal = ort.gilde.channels[e["channel_id"]]
    assert kanal.name == "entdecker-zone-1" and kanal.category.name == "Story Orte" and d["data"]["erstellt"]["channel"] == "#entdecker-zone-1"
    zugriff = {getattr(k, "id", k): v for k, v in kanal.overwrites.items()}
    assert zugriff[e["role_id"]].view_channel is True and zugriff[1].view_channel is True and zugriff[G_A].view_channel is False


def test_neuer_channel_in_bestehender_kategorie_und_ohne_sperre(ort):
    st, d = _neu_speichern(ort, role_id=str(ROLLE), channel_neu="Fundort", kategorie_id=str(KAT), kanal_sperren=False)
    assert st == 200, d
    kanal = ort.gilde.channels[ort.conn.data["zones"][0]["entdeckung"]["channel_id"]]
    assert kanal.category.id == KAT and G_A not in {getattr(k, "id", k) for k in kanal.overwrites}
    assert [a for a in ort.gilde.angelegt] == [("channel", "fundort")]


def test_vorhandener_channel_wird_nicht_doppelt_angelegt(ort):
    ort.gilde.channels[KANAL].name = "entdecker-zone-1"
    st, d = _neu_speichern(ort, role_id=str(ROLLE), channel_neu="Entdecker Zone 1")
    assert st == 200 and ort.gilde.angelegt == [] and ort.conn.data["zones"][0]["entdeckung"]["channel_id"] == KANAL


@pytest.mark.parametrize("kw,verboten,text", [
    ({"role_neu": "X"}, {"rolle"}, "Rolle"),
    ({"role_id": str(ROLLE), "channel_neu": "x", "kategorie_id": "99999"}, set(), "Kategorie"),
    ({"channel_neu": "x"}, set(), "Rolle"),                                             # Channel braucht eine Rolle
    ({"role_id": str(ROLLE), "channel_neu": "!!!"}, set(), "Channel-Name"),
    ({"role_neu": "x" * 101}, set(), "100 Zeichen"),
    ({"role_neu": "a\nb"}, set(), "Zeilenumbr"),
])
def test_anlegen_ungueltig_oder_verboten(ort, kw, verboten, text):
    ort.gilde.verboten = verboten
    st, d = _neu_speichern(ort, **kw)
    assert st == 400 and text in d["error"], (st, d)
    assert ort.gilde.angelegt == [] and "entdeckung" not in ort.conn.data["zones"][0]


def test_ohne_bot_rechte_wird_nichts_angelegt(ort):
    ort.gilde.me.guild_permissions.manage_roles = False
    assert "Rollen verwalten" in _neu_speichern(ort, role_neu="X")[1]["error"]
    ort.gilde.me.guild_permissions.manage_roles, ort.gilde.me.guild_permissions.manage_channels = True, False
    assert "Kanäle verwalten" in _neu_speichern(ort, role_id=str(ROLLE), channel_neu="x")[1]["error"]
    assert ort.gilde.angelegt == [] and "entdeckung" not in ort.conn.data["zones"][0]


def test_channel_anlegen_scheitert_rolle_bleibt_erhalten(ort):
    ort.gilde.verboten = {"channel"}
    st, d = _neu_speichern(ort, role_neu="Entdecker", channel_neu="Neu")
    assert st == 200 and d["data"]["kanal"] == "keine_rechte" and d["data"]["erstellt"]["channel"] is None
    e = ort.conn.data["zones"][0]["entdeckung"]
    assert e["channel_id"] is None and ort.gilde.rollen[e["role_id"]].name == "Entdecker"      # die Rolle ging nicht verloren


def test_anlegen_nur_im_eigenen_discord(ort):
    _neu_speichern(ort, role_neu="Entdecker", channel_neu="Neu")
    assert ort.bot.gilden[G_B].angelegt == [] and len(ort.gilde.angelegt) == 2


def test_kategorien_im_payload(ort):
    d = api("GET", "/api/discord-management/orte", _admin(ort.welt))[1]["data"]
    assert d["kategorien"] == [{"id": str(KAT), "name": "Story"}]


# ── Kategorie bleibt sichtbar: anzeigen, verschieben, umbenennen ────────
def _mit_kategorie(ort):
    ort.gilde.channels[KANAL].category = ort.gilde.kategorien[KAT]
    return _speichern(ort)


def test_aktuelle_kategorie_wird_angezeigt(ort):
    _speichern(ort)
    o = api("GET", "/api/discord-management/orte", _admin(ort.welt))[1]["data"]["orte"][0]
    assert o["kategorie_id"] is None and o["kategorie_name"] is None                  # Channel liegt lose
    _mit_kategorie(ort)
    o = api("GET", "/api/discord-management/orte", _admin(ort.welt))[1]["data"]["orte"][0]
    assert (o["kategorie_id"], o["kategorie_name"]) == (str(KAT), "Story")             # nach dem Neu-Öffnen wieder da


def test_unveraenderte_kategorie_macht_nichts(ort):
    _mit_kategorie(ort)
    st, d = _speichern(ort, kategorie_id=str(KAT))
    assert st == 200 and d["data"]["erstellt"]["verschoben"] is None and getattr(ort.gilde.channels[KANAL], "verschoben", 0) == 0
    assert ort.gilde.angelegt == []


def test_vorhandenen_channel_in_andere_kategorie_verschieben(ort):
    ort.gilde.kategorien[9101] = Kategorie(9101, "Neu")
    _mit_kategorie(ort)
    st, d = _speichern(ort, kategorie_id="9101")
    assert st == 200 and d["data"]["erstellt"]["verschoben"] == f"#kanal{KANAL}"
    assert ort.gilde.channels[KANAL].category.id == 9101
    st, d = _speichern(ort, kategorie_neu="Ganz neu")                                  # neuer Name: Kategorie anlegen + verschieben
    assert ort.gilde.channels[KANAL].category.name == "Ganz neu" and d["data"]["erstellt"]["kategorie"] == "Ganz neu"
    assert d["data"]["orte"][0]["kategorie_name"] == "Ganz neu"


def test_verschieben_ohne_rechte_meldet_es_und_speichert_trotzdem(ort):
    ort.gilde.kategorien[9101] = Kategorie(9101, "Neu")
    _mit_kategorie(ort)
    ort.gilde.channels[KANAL].kaputt = True
    st, d = _speichern(ort, kategorie_id="9101")
    assert st == 200 and d["data"]["kanal"] == "keine_rechte" and ort.gilde.channels[KANAL].category.id == KAT


def _umbenennen(ort, sid=None, **kw):
    daten = {"zone": "Relay", "name": "Neuer Name"}
    daten.update(kw)
    return api("POST", "/api/discord-management/orte/kategorie", sid or _admin(ort.welt), daten)


def test_kategorie_umbenennen(ort):
    _mit_kategorie(ort)
    st, d = _umbenennen(ort, name="  Story: Orte  ")
    assert st == 200 and ort.gilde.kategorien[KAT].name == "Story: Orte"
    assert d["data"]["orte"][0]["kategorie_name"] == "Story: Orte" and d["data"]["kategorien"][0]["name"] == "Story: Orte"


@pytest.mark.parametrize("kw", [{"name": ""}, {"name": "x" * 101}, {"name": "a\nb"}, {"zone": "Nix"}])
def test_umbenennen_ungueltig(ort, kw):
    _mit_kategorie(ort)
    st, d = _umbenennen(ort, **kw)
    assert st in (400, 404) and ort.gilde.kategorien[KAT].name == "Story", d


def test_umbenennen_ohne_kategorie_ohne_rechte_oder_verboten(ort):
    _speichern(ort)
    assert "keiner Kategorie" in _umbenennen(ort)[1]["error"]                          # Channel liegt lose
    _mit_kategorie(ort)
    ort.gilde.me.guild_permissions.manage_channels = False
    assert "Kanäle verwalten" in _umbenennen(ort)[1]["error"]
    ort.gilde.me.guild_permissions.manage_channels = True
    ort.gilde.kategorien[KAT].kaputt = True
    assert _umbenennen(ort)[0] == 400 and ort.gilde.kategorien[KAT].name == "Story"


def test_umbenennen_nur_die_kategorie_des_eigenen_ortes(ort):
    _mit_kategorie(ort)
    ort.gilde.kategorien[9200] = Kategorie(9200, "Fremd")
    _umbenennen(ort, kategorie_id="9200")                                              # ein mitgeschicktes Fremd-Ziel wird ignoriert
    assert ort.gilde.kategorien[9200].name == "Fremd" and ort.gilde.kategorien[KAT].name == "Neuer Name"
    sid_b = _admin(ort.welt, gid=G_B, conn="b", admin=False)
    assert _umbenennen(ort, sid_b)[0] == 404 and ort.bot.gilden[G_B].kategorien[KAT].name == "Story"
