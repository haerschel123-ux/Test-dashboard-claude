"""Phase 2: sicheres Speichern, .bak fuer Server-Dateien, ungueltige Positionen,
lesbare Ereignisse, Ankuendigungen bearbeiten, Stufen beim Laden."""
import io
import json
import os
import zipfile

import pytest

from test_gast_rechte import A, G_A, GAST, _ruf, _sitzung, bot, reg  # noqa: F401

FM = "340282346638528859811704183484516925440.0"


# ── Speichern ──
def test_abgebrochenes_speichern_laesst_alte_datei_heil(reg, monkeypatch):
    vorher = open("connections.json").read()

    def stirbt(data, f, **k):
        f.write('{"1000": {"ser')
        raise KeyboardInterrupt
    monkeypatch.setattr(bot.json, "dump", stirbt)
    with pytest.raises(KeyboardInterrupt):
        reg.save()
    assert open("connections.json").read() == vorher
    assert [f for f in os.listdir(".") if f.endswith(".tmp")] == []


def test_dateirechte_nur_fuer_eigentuemer(reg):
    reg.save()
    assert os.stat("connections.json").st_mode & 0o077 == 0


def test_defekte_connections_json_wird_wiederhergestellt(reg):
    heil = open("connections.json").read()
    open("connections.json", "w").write(heil[:len(heil) // 2])
    r = bot.ConnectionRegistry()
    r.load()
    assert set(r._conns) == {"1000", "1001", "2000"}
    defekt = [f for f in os.listdir(".") if ".defekt-" in f]
    assert len(defekt) == 1 and open(defekt[0]).read() == heil[:len(heil) // 2]


def test_defekt_ohne_sicherung_ueberschreibt_nichts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bot.cfg, "config", {})
    open("connections.json", "w").write('{"kaputt')
    r = bot.ConnectionRegistry()
    r.load()
    assert r._conns == {} and any(open(f).read() == '{"kaputt' for f in os.listdir(".") if ".defekt-" in f)


# ── Server-Dateien ──
class _Ftp:
    def __init__(self, dateien, stand="ok", bak_ok=True):
        self.d, self.stand, self.bak_ok = dict(dateien), stand, bak_ok

    def read_file_ex(self, p):
        if self.stand != "ok":
            return None, self.stand
        return (self.d[p], "ok") if p in self.d else (None, "missing")

    def write_file(self, p, inhalt):
        if p.endswith(".bak") and not self.bak_ok:
            return False
        self.d[p] = inhalt
        return True


def _schreiben(reg, ftp, inhalt="neu", pfad="db/types.xml"):
    c = reg.for_service("1000")
    c.ftp = ftp
    c.data["ftp_mission_dir"] = "/m/dayzOffline.enoch"
    return _ruf(_sitzung("1", admin=True), ("POST", "/api/serverfiles/write", {"pfad": pfad, "inhalt": inhalt}))[0]


V = "/m/dayzOffline.enoch/db/types.xml"


def test_datei_wird_vor_dem_ueberschreiben_gesichert(reg):
    ftp = _Ftp({V: "alt"})
    st, d = _schreiben(reg, ftp)
    assert st == 200 and ftp.d == {V: "neu", V + ".bak": "alt"} and d["data"]["backup"] == "db/types.xml.bak"
    _schreiben(reg, ftp)                                    # unveraendert: gute Sicherung bleibt stehen
    assert ftp.d[V + ".bak"] == "alt"


@pytest.mark.parametrize("ftp", [_Ftp({V: "alt"}, stand="error"), _Ftp({V: "alt"}, bak_ok=False)])
def test_ohne_sicherung_wird_nicht_geschrieben(reg, ftp):
    assert _schreiben(reg, ftp)[0] == 502 and ftp.d == {V: "alt"}


def test_neue_datei_braucht_keine_sicherung(reg):
    ftp = _Ftp({})
    assert _schreiben(reg, ftp)[0] == 200 and ftp.d == {V: "neu"}


def test_zip_nennt_fehlende_dateien():
    class F:
        def read_file_bytes(self, p):
            return None if p.endswith("b.xml") else b"x"
    z = zipfile.ZipFile(io.BytesIO(bot._serverfiles_zip_bauen(F(), "/m", [("a.xml", 1), ("b.xml", 1)])))
    assert sorted(z.namelist()) == ["_FEHLENDE_DATEIEN.txt", "a.xml"] and b"b.xml" in z.read("_FEHLENDE_DATEIEN.txt")


# ── Log ──
def test_unmoegliche_position_wird_verworfen(monkeypatch):
    p = bot.DayZLogParser()
    p.parse_line('12:00:00 | Player "Tom"(id=AAA pos=<5000.0, 6000.0, 1.0>) has been disconnected')
    roh = f'12:01:00 | Player "Tom"(id=AAA pos=<{FM}, {FM}, {FM}>) has been disconnected'
    ev = p.parse_line(roh)
    assert ev["type"] == "disconnect" and ev["player"] == "Tom" and ev["position"] is None and ev["raw"] == roh
    puffer = []
    monkeypatch.setattr(bot, "_EV_BUF", puffer)
    monkeypatch.setattr(bot, "_ev_persist", lambda: None)
    bot._ev_record(ev, p.player_positions, "1000")
    assert "x" not in puffer[0]                             # auch nicht die letzte bekannte Stelle als Marker
    assert bot._ev_parse_pos(f"{FM}, {FM}, 0") is None and bot._ev_parse_pos("-12.5, 15000, 3") == (-12.5, 15000.0)


def test_altbestand_ohne_unmoegliche_punkte(tmp_path, monkeypatch):
    f = tmp_path / "ev.json"
    f.write_text(json.dumps({"next_id": 3, "events": [{"id": 1, "x": 3.4e38, "z": 3.4e38}, {"id": 2, "x": 5.0, "z": 6.0}]}))
    monkeypatch.setattr(bot, "EV_PERSIST_FILE", str(f))
    puffer = []
    monkeypatch.setattr(bot, "_EV_BUF", puffer)
    monkeypatch.setattr(bot, "_ev_next_id", 1)
    bot._ev_load()
    assert puffer == [{"id": 1}, {"id": 2, "x": 5.0, "z": 6.0}]


def test_kopfzeile_ist_nicht_unerkannt():
    p = bot.DayZLogParser()
    assert p.parse_lines("AdminLog started on 2026-12-22 at 04:00:12\n") == []
    assert list(p.unerkannte_zeilen) == []
    p.parse_line("etwas voellig Unbekanntes")
    assert len(p.unerkannte_zeilen) == 1


@pytest.mark.parametrize("zeile,text", [
    ('12:01:00 | Player "Tom" (id=A pos=<5.0, 6.0, 1.0>)[HP: 80] hit by FallDamageHealth', "Tom · Sturzschaden"),
    ('12:01:00 | Player "Tom" (id=A pos=<5.0, 6.0, 1.0>) has raised Flag_NAPA on TerritoryFlag at <5.0, 1.0, 6.0>',
     "Tom · Flagge gehisst (NAPA)"),
    ('12:01:00 | Player "Tom" (id=A pos=<5.0, 6.0, 1.0>) has lowered Flag_NAPA on TerritoryFlag at <5.0, 1.0, 6.0>',
     "Tom · Flagge eingeholt (NAPA)")])
def test_lesbare_kartentexte(zeile, text):
    ev = bot.DayZLogParser().parse_line(zeile)
    assert bot._ev_summary(ev, bot._ev_classify(ev)) == text


# ── Ankuendigungen ──
@pytest.fixture
def ann(reg, monkeypatch):
    daten = {"announcements": [
        {"day": "monday", "time": "10:00", "message": "fremd", "channel_id": 9, "repeat": "weekly", "service_id": "2000"},
        {"day": "monday", "time": "10:00", "message": "alt", "channel_id": 5, "repeat": "weekly", "service_id": "1000",
         "last_sent": "2026-12-01", "image": "http://x/y.png"}]}
    monkeypatch.setattr(bot, "ann_data", daten)
    monkeypatch.setattr(bot, "_data", lambda: daten)
    monkeypatch.setattr(bot, "_kanal_gehoert_guilds", lambda g, k: None if k == 5 else bot.err("fremd", 403))
    return daten["announcements"]


NEU = {"day": "saturday", "time": "08:00", "message": "neu", "repeat": "biweekly", "channel_id": "5"}


def test_ankuendigung_bearbeiten(ann):
    sid = _sitzung(A)
    st = [s for s, _ in _ruf(sid, ("PUT", "/api/announcements/1", NEU), ("PUT", "/api/announcements/0", NEU),
                             ("PUT", "/api/announcements/1", {**NEU, "time": "25"}),
                             ("PUT", "/api/announcements/1", {**NEU, "channel_id": "77"}))]
    assert st == [200, 404, 400, 403]
    assert ann[1] == {**NEU, "channel_id": 5, "service_id": "1000", "last_sent": "2026-12-01", "image": "http://x/y.png"}
    assert ann[0]["message"] == "fremd"
    assert _ruf(_sitzung(bot and "43", True), ("PUT", "/api/announcements/1", NEU))[0][0] == 403


# ── Sitzung ──
def test_stufen_kommen_schon_mit_der_sitzung(reg):
    bot.cfg.config["module_tiers"] = {"tools": "beta", "shop": "public"}
    (st, d), = _ruf(_sitzung(A), ("GET", "/api/session", None))
    stufen = d["data"]["bereich_stufen"]
    assert st == 200 and stufen["tools"] == "beta" and stufen["roleshop"] == "public" and stufen["zones"] == "premium"


def test_nahkampf_kill_ohne_fragezeichen_meter():
    ev = {"killer": "A", "victim": "B", "weapon": "Hunting Knife", "distance": "?"}
    assert bot._ev_summary(ev, "kill_pvp") == "A → B mit Hunting Knife"
    assert bot._ev_summary(dict(ev, distance="12.5"), "kill_pvp") == "A → B mit Hunting Knife (12.5 m)"
