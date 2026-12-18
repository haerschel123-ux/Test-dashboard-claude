"""Auto-Aufgabe "Kartenwechsel" (map_rotation): mehrere Schritte mit Dauer, Zyklus,
Zeitzone aus dem Serverstandort, Ankuendigung, Erinnerung an den Besitzer.
Nitrado-API und Discord sind gestubbt - der Scheduler laeuft als echter Code."""
import asyncio
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import make_mocked_request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

bot = pytest.importorskip("bot", reason="bot.py-Abhaengigkeiten nicht installiert")

TAG = 86400


class _Api:
    def __init__(self, settings=None, info=None):
        self.settings = settings if settings is not None else {
            "config": {"mission": "dayzOffline.chernarusplus", "whitelist": "x"}}
        self.info = info or {}
        self.restarts, self.geschrieben = 0, []
        self.set_ok, self.restart_ok, self.uebernehmen = True, True, True

    async def get_settings(self):
        return self.settings

    async def get_info(self):
        return self.info

    async def set_setting(self, cat, key, val):
        self.geschrieben.append((cat, key, val))
        if not self.set_ok:
            return False, "boom"
        if self.uebernehmen:
            self.settings[cat][key] = val
        return True, ""

    async def restart(self):
        self.restarts += 1
        return self.restart_ok, "ok" if self.restart_ok else "neustart kaputt"


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "connections.json").write_text(json.dumps(
        {"1000": {"service_id": "1000", "nitrado_token": "fake", "owner_discord_id": "42",
                  "map_name": "ChernarusPlus", "ftp_mission_dir": "/dayzps/mpmissions/dayzOffline.chernarusplus"}}))
    reg = bot.ConnectionRegistry()
    reg.load()
    monkeypatch.setattr(bot, "connections", reg)
    monkeypatch.setattr(bot.cfg, "config", {"service_id": "1000"})
    monkeypatch.setattr(bot, "_SESS_STORE", {})
    monkeypatch.setattr(bot, "_DASH_RATE_LIMIT_LAST", {})
    monkeypatch.setattr(bot, "_KARTE_NITRADO_GEPRUEFT", {})
    c = reg._conns["1000"]
    c.api = _Api()
    return c


def _aufgabe(conn, start, steps=None, **extra):
    steps = steps or [{"map": "Livonia", "dauer": 30 * TAG}, {"map": "ChernarusPlus", "dauer": 90 * TAG}]
    t = {"id": 1, "task": "map_rotation", "initial_execution": start, "next_execution": start,
         "interval_seconds": sum(s["dauer"] for s in steps), "note": "", "channel_ignore": True,
         "channel_id": None, "steps": steps, "step_index": 0, "ankuendigung": True}
    t.update(extra)
    bot._scheduled_tasks(conn).append(t)
    bot._scheduled_tasks_save(conn)
    return t


def _tick(conn):
    asyncio.run(bot.bot._scheduled_tasks_conn(conn))


@pytest.fixture(autouse=True)
def _kein_discord(monkeypatch):
    dms = []

    async def fetch_user(uid):
        async def send(**k):
            dms.append(k)
        return SimpleNamespace(send=send)
    monkeypatch.setattr(bot.bot, "fetch_user", fetch_user, raising=False)
    monkeypatch.setattr(bot.bot, "_task_restart_announced", set(), raising=False)
    return dms


# ── Schritte pruefen ───────────────────────────────────────────────────
def test_schritte_gueltig_und_alias():
    s, f = bot._rotation_schritte_pruefen([{"map": "enoch", "dauer": "604800"}, {"map": "Chernarus", "dauer": 600}])
    assert f is None and s == [{"map": "Livonia", "dauer": 604800}, {"map": "ChernarusPlus", "dauer": 600}]


@pytest.mark.parametrize("roh", [None, [], "x", [1], [{"map": "Mars", "dauer": 700}],
                                 [{"map": "Livonia"}], [{"map": "Livonia", "dauer": 599}],
                                 [{"map": "Livonia", "dauer": 10 ** 12}],
                                 [{"map": "Livonia", "dauer": 700}] * 21])
def test_schritte_ungueltig(roh):
    assert bot._rotation_schritte_pruefen(roh)[1]


# ── Aufholen / Zyklus ──────────────────────────────────────────────────
def test_aufholen_normal_und_verpasst():
    st = [{"map": "A", "dauer": 100}, {"map": "B", "dauer": 300}]
    assert bot._rotation_aufholen(st, 0, 1000, 1000) == (0, 1100)
    assert bot._rotation_aufholen(st, 0, 1000, 1150) == (1, 1400)       # Schritt 0 verpasst
    assert bot._rotation_aufholen(st, 0, 1000, 1400 + 400 * 5 + 50) == (0, 1400 + 400 * 5 + 100)
    assert bot._rotation_aufholen(st, 1, 1000, 5000)[1] > 5000          # nie in der Vergangenheit
    assert bot._rotation_aufholen([{"map": "A", "dauer": 100}], 0, 0, 10 ** 9)[1] > 10 ** 9


def test_aufholen_unsinnige_werte_terminieren():
    st = [{"map": "A", "dauer": 600}, {"map": "B", "dauer": 600}]
    for start in (float("nan"), float("inf"), -1e300, 1e300):
        idx, ende = bot._rotation_aufholen(st, 7, start, 5000.0)
        assert idx in (0, 1)


# ── Karten-Feld in Nitrado ─────────────────────────────────────────────
@pytest.mark.parametrize("alt,karte,neu", [
    ("dayzOffline.chernarusplus", "Livonia", "dayzOffline.enoch"),
    ("dayzOffline.enoch", "Sakhal", "dayzOffline.sakhal"),
    ("dayzOffline.sakhal", "ChernarusPlus", "dayzOffline.chernarusplus"),
    ("chernarusplus", "Livonia", "enoch"),
    ("Enoch", "Nasdara", "Nasdara"),
    ("zufall", "Livonia", None), ("7", "Livonia", None)])
def test_karte_wert_im_stil_des_alten_werts(alt, karte, neu):
    assert bot._karte_wert_schreiben(alt, karte) == neu


def test_karte_setzen_ok_unveraendert_und_fehlerfaelle(conn):
    def lauf(karte):
        return asyncio.run(bot._karte_in_nitrado_setzen(conn, karte))
    assert lauf("Livonia")[0] == "ok"
    assert conn.api.settings["config"]["mission"] == "dayzOffline.enoch"
    assert lauf("Livonia")[0] == "unveraendert" and len(conn.api.geschrieben) == 1
    conn.api.uebernehmen = False
    assert lauf("Sakhal")[0] == "pruefung"
    conn.api.set_ok = False
    assert lauf("Nasdara")[0] == "schreibfehler"
    conn.api.settings = {"config": {"motd": "hi"}}
    assert lauf("Livonia")[0] == "kein_feld"
    conn.api.settings = {"config": {"mission": "ganz-anders"}}
    assert lauf("Livonia")[0] == "kein_feld"     # unbekannter Wert → Feld wird gar nicht erkannt
    conn.api.settings = None
    assert lauf("Livonia")[0] == "api"


def test_karten_feld_override(conn):
    conn.set("nitrado_map_category", "extra")
    conn.set("nitrado_map_key", "welt")
    conn.api.settings = {"extra": {"welt": "dayzOffline.enoch"}, "config": {"mission": "dayzOffline.sakhal"}}
    assert asyncio.run(bot._karte_in_nitrado_setzen(conn, "Nasdara"))[0] == "ok"
    assert conn.api.geschrieben == [("extra", "welt", "dayzOffline.nasdara")]


# ── Zeitzone ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,zone", [
    ("Frankfurt", "Europe/Berlin"), ("DE-FRA", "Europe/Berlin"), ("London, UK", "Europe/London"),
    ("US-East Ashburn", "America/New_York"), ("Los Angeles", "America/Los_Angeles"),
    ("Sydney", "Australia/Sydney"), ("Singapore", "Asia/Singapore"), ("Dallas", "America/Chicago"),
    ("", None), ("Mars Basis", None), ("desert", None)])
def test_zeitzone_aus_standort(text, zone):
    assert bot._zeitzone_aus_standort(text) == zone


def test_standort_text_aus_nitrado_info():
    assert "Frankfurt" in bot._standort_text({"location": "Frankfurt", "slots": 20})
    assert "Dallas" in bot._standort_text({"location": {"name": "Dallas"}})
    assert bot._standort_text(None) == ""


def test_server_zeitzone_erkannt_gespeichert_und_override(conn):
    conn.api = _Api(info={"location": "Dallas"})
    assert asyncio.run(bot._server_zeitzone(conn)) == ("America/Chicago", "standort")
    conn.api = None                                              # jetzt aus dem Speicher
    assert asyncio.run(bot._server_zeitzone(conn)) == ("America/Chicago", "standort")
    conn.set("zeitzone", "Asia/Tokyo")
    assert asyncio.run(bot._server_zeitzone(conn)) == ("Asia/Tokyo", "einstellung")


def test_server_zeitzone_ohne_standort_ist_berlin(conn):
    conn.api = _Api(info={"slots": 20})
    assert asyncio.run(bot._server_zeitzone(conn)) == ("Europe/Berlin", "standard")


def test_startzeit_in_serverzeitzone_mit_sommerzeit():
    winter = bot._start_lokal_zu_epoch("2026-12-20T20:00", "Europe/Berlin")
    sommer = bot._start_lokal_zu_epoch("2026-07-20T20:00", "Europe/Berlin")
    from datetime import datetime, timezone
    assert datetime.fromtimestamp(winter, timezone.utc).hour == 19
    assert datetime.fromtimestamp(sommer, timezone.utc).hour == 18
    assert bot._epoch_zu_lokal(winter, "Europe/Berlin") == "2026-12-20T20:00"
    assert bot._start_lokal_zu_epoch("kaputt", "Europe/Berlin") is None


# ── Scheduler: Wechsel, Zyklus, Fehler ─────────────────────────────────
def test_wechsel_setzt_karte_startet_neu_und_plant_naechsten_schritt(conn, _kein_discord):
    start = time.time() - 5
    t = _aufgabe(conn, start)
    _tick(conn)
    assert conn.api.settings["config"]["mission"] == "dayzOffline.enoch"
    assert conn.api.restarts == 1 and conn.get("map_name") == "Livonia"
    assert conn.get("ftp_mission_dir").endswith("dayzOffline.enoch")
    assert t["step_index"] == 1 and t["next_execution"] == pytest.approx(start + 30 * TAG)
    _tick(conn)
    assert conn.api.restarts == 1                                # nicht doppelt
    assert len(_kein_discord) == 1                               # Erinnerung an den Besitzer (DM)
    assert "Zonen" in _kein_discord[0]["embed"].description


def test_voller_zyklus_und_zurueck_zur_ersten_karte(conn):
    start = time.time() - 5
    t = _aufgabe(conn, start)
    _tick(conn)                                                  # → Livonia
    t["next_execution"] = time.time() - 1
    _tick(conn)                                                  # → Chernarus
    assert conn.api.settings["config"]["mission"] == "dayzOffline.chernarusplus" and t["step_index"] == 0
    t["next_execution"] = time.time() - 1
    _tick(conn)                                                  # Zyklus beginnt von vorn
    assert conn.api.settings["config"]["mission"] == "dayzOffline.enoch" and t["step_index"] == 1
    assert conn.api.restarts == 3


def test_gleiche_karte_kein_neustart(conn):
    t = _aufgabe(conn, time.time() - 5, steps=[{"map": "ChernarusPlus", "dauer": 7 * TAG},
                                               {"map": "Livonia", "dauer": 7 * TAG}])
    _tick(conn)
    assert conn.api.restarts == 0 and conn.api.geschrieben == [] and t["step_index"] == 1


def test_fehler_wird_in_5_minuten_wiederholt_und_nach_6_versuchen_uebersprungen(conn):
    t = _aufgabe(conn, time.time() - 5)
    conn.api.set_ok = False
    jetzt = time.time()
    _tick(conn)
    assert t["step_index"] == 0 and t["fehlversuche"] == 1
    assert jetzt + 290 < t["next_execution"] < jetzt + 310
    assert conn.api.restarts == 0
    for _ in range(5):
        t["next_execution"] = time.time() - 1
        _tick(conn)
    assert t["step_index"] == 1 and t["fehlversuche"] == 0       # übersprungen, geht weiter
    assert conn.api.restarts == 0 and conn.get("map_name") == "ChernarusPlus"


def test_neustart_fehler_meldet_warnung_schaltet_aber_weiter(conn):
    t = _aufgabe(conn, time.time() - 5)
    conn.api.restart_ok = False
    _tick(conn)
    assert conn.api.settings["config"]["mission"] == "dayzOffline.enoch" and t["step_index"] == 1


def test_ausnahme_stoppt_nicht_die_runde(conn, monkeypatch):
    t = _aufgabe(conn, time.time() - 5)

    async def kaputt(c, k):
        raise RuntimeError("zack")
    monkeypatch.setattr(bot, "_karte_in_nitrado_setzen", kaputt)
    _tick(conn)
    assert t["next_execution"] > time.time() + 200 and t["step_index"] == 0


def test_verpasster_schritt_wird_uebersprungen(conn):
    start = time.time() - 40 * TAG                              # Livonia (30 Tage) ist schon vorbei
    t = _aufgabe(conn, start)
    _tick(conn)
    assert conn.api.settings["config"]["mission"] == "dayzOffline.chernarusplus"
    assert t["step_index"] == 0 and t["next_execution"] == pytest.approx(start + 120 * TAG)


def test_zukuenftiger_start_loest_nichts_aus(conn):
    t = _aufgabe(conn, time.time() + 3 * TAG)
    _tick(conn)
    assert conn.api.restarts == 0 and conn.api.geschrieben == [] and t["step_index"] == 0


# ── Ankuendigung ───────────────────────────────────────────────────────
def _ch_stub(monkeypatch):
    gepostet = []

    class Ch:
        async def send(self, **k):
            gepostet.append(k)

    async def resolve(cid):
        return Ch() if cid else None
    monkeypatch.setattr(bot.bot, "_resolve_channel", resolve, raising=False)
    return gepostet


def test_ankuendigung_im_eigenen_channel_nur_einmal(conn, monkeypatch):
    gepostet = _ch_stub(monkeypatch)
    _aufgabe(conn, time.time() + 29 * 60 + 20, steps=[{"map": "Livonia", "dauer": 7 * TAG},
                                                      {"map": "ChernarusPlus", "dauer": 7 * TAG}],
             ankuendigung_channel_id="555")
    _tick(conn)
    _tick(conn)
    assert len(gepostet) == 1
    e = gepostet[0]["embed"]
    assert "30 Minuten" in e.title and "Livonia" in e.description and "Chernarus" in e.description


def test_ankuendigung_aus_oder_ohne_channel_oder_gleiche_karte(conn, monkeypatch):
    gepostet = _ch_stub(monkeypatch)
    bis = time.time() + 29 * 60 + 20
    _aufgabe(conn, bis, ankuendigung=False, ankuendigung_channel_id="555")
    _tick(conn)
    bot._scheduled_tasks(conn).clear()
    _aufgabe(conn, bis)                                          # kein Channel
    _tick(conn)
    bot._scheduled_tasks(conn).clear()
    _aufgabe(conn, bis, steps=[{"map": "ChernarusPlus", "dauer": 7 * TAG}] * 2, ankuendigung_channel_id="555")
    _tick(conn)                                                  # Ziel = aktuelle Karte → kein Neustart
    assert gepostet == []


def test_ankuendigung_faellt_auf_melde_channel_zurueck(conn, monkeypatch):
    gepostet = _ch_stub(monkeypatch)
    _aufgabe(conn, time.time() + 9 * 60 + 20, channel_ignore=False, channel_id="777")
    _tick(conn)
    assert len(gepostet) == 1 and "10 Minuten" in gepostet[0]["embed"].title


# ── Validierung / API ──────────────────────────────────────────────────
def _form(**k):
    d = {"task": "map_rotation", "start_lokal": "2026-12-20T20:00", "channel_ignore": True,
         "steps": [{"map": "Livonia", "dauer": 90 * TAG}, {"map": "ChernarusPlus", "dauer": 90 * TAG}]}
    d.update(k)
    return d


def test_formular_leitet_intervall_ab_und_nutzt_serverzeit():
    w, f = bot._scheduled_task_aus_anfrage(_form(), None, "America/Chicago")
    assert f is None and w["interval_seconds"] == 180 * TAG
    assert bot._epoch_zu_lokal(w["initial_execution"], "America/Chicago") == "2026-12-20T20:00"
    assert w["zeitzone"] == "auto" and w["zeitzone_wirksam"] == "America/Chicago" and w["ankuendigung"] is True
    w2, _ = bot._scheduled_task_aus_anfrage(_form(zeitzone="Asia/Tokyo"), None, "America/Chicago")
    assert bot._epoch_zu_lokal(w2["initial_execution"], "Asia/Tokyo") == "2026-12-20T20:00"


@pytest.mark.parametrize("aenderung", [
    {"steps": []}, {"steps": [{"map": "Livonia", "dauer": 5}]}, {"zeitzone": "Mars/Basis"},
    {"start_lokal": "gestern"}, {"ankuendigung_channel_id": "abc"}, {"channel_ignore": False}])
def test_formular_lehnt_ungueltiges_ab(aenderung):
    w, f = bot._scheduled_task_aus_anfrage(_form(**aenderung), None, "Europe/Berlin")
    assert w is None and f


def _dash(monkeypatch, c, handler, methode, daten=None, id_=None):
    sid = str(time.time_ns())
    bot._SESS_STORE[sid] = {"token": "fake", "discord": {"id": sid}, "is_admin": True,
                            "service_id": c.service_id, "seen": time.time()}
    req = make_mocked_request(methode, "/api/scheduled-tasks", headers={"Cookie": f"{bot._SESS_COOKIE}={sid}"},
                              match_info={"id": str(id_)} if id_ is not None else {})

    async def body(_r):
        return daten
    monkeypatch.setattr(bot, "body", body)
    r = asyncio.run(handler(req))
    return r.status, json.loads(r.body)


def test_dashboard_anlegen_bearbeiten_und_liste(conn, monkeypatch):
    conn.api = _Api(info={"location": "Frankfurt"})
    st, d = _dash(monkeypatch, conn, bot.create_scheduled_task, "POST", _form())
    assert st == 200, d
    tid = d["data"]["id"] if "data" in d else d["id"]
    t = bot._find_scheduled_task(conn, tid)
    assert t["step_index"] == 0 and t["fehlversuche"] == 0 and t["next_execution"] == t["initial_execution"]
    st, d = _dash(monkeypatch, conn, bot.list_scheduled_tasks, "GET")
    daten = d["data"] if "data" in d else d
    assert daten["zeitzone_auto"] == "Europe/Berlin" and daten["zeitzone_quelle"] == "standort"
    assert [k["key"] for k in daten["karten"]] == list(bot._KARTEN_AUSWAHL)
    row = next(x for x in daten["tasks"] if x["id"] == tid)
    assert row["start_lokal"] == "2026-12-20T20:00" and row["naechste_karte"] == "Livonia"
    assert any(tt["key"] == "map_rotation" and tt["kartenwechsel"] for tt in daten["task_types"])
    t["step_index"] = 1
    st, d = _dash(monkeypatch, conn, bot.update_scheduled_task, "PUT",
                  _form(steps=[{"map": "Sakhal", "dauer": 7 * TAG}]), tid)
    assert st == 200 and t["step_index"] == 0 and t["steps"] == [{"map": "Sakhal", "dauer": 7 * TAG}]
    assert t["interval_seconds"] == 7 * TAG


def test_beschreibung_und_label_des_typs():
    assert bot.SCHEDULED_TASK_TYPES["map_rotation"]["label"] == "Kartenwechsel (Rotation)"
