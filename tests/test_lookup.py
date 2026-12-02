"""/lookup: nur der Bot-Eigentümer, nur im Haupt-Discord, Antwort nur für ihn - Nutzer-ID <-> @Benutzername."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
bot_mod = pytest.importorskip("bot")
discord = bot_mod.discord

EIGENTUEMER, FREMD, ZIEL, ZIEL2 = 42, 43, 111111111111111111, 222222222222222222
HAUPT = bot_mod._BYPASS_HAUPT_GUILD_ID


class _Resp:
    status, reason = 404, "nf"


class _Konto:
    def __init__(self, uid, name, global_name=None, bot=False):
        self.id, self.name, self.global_name, self.bot = uid, name, global_name, bot
        self.display_avatar = type("A", (), {"url": "https://cdn.example/a.png"})()


class _Mitglied(_Konto):
    def __init__(self, uid, name, global_name=None, nick=None):
        super().__init__(uid, name, global_name)
        self.nick, self.display_name = nick, nick or global_name or name


class _Gilde:
    def __init__(self, gid, name, mitglieder=()):
        self.id, self.name, self.members = gid, name, list(mitglieder)

    def get_member(self, uid):
        return next((m for m in self.members if m.id == int(uid)), None)


class _Antwort:
    def __init__(self):
        self.deferred, self.ephemeral_def = False, None

    async def defer(self, ephemeral=False):
        self.deferred, self.ephemeral_def = True, ephemeral

    def is_done(self):
        return self.deferred


class _Folge:
    def __init__(self):
        self.gesendet = []

    async def send(self, content=None, embed=None, ephemeral=False):
        self.gesendet.append({"content": content, "embed": embed, "ephemeral": ephemeral})


class _Interaktion:
    def __init__(self, user_id=EIGENTUEMER, guild_id=HAUPT):
        self.user, self.guild_id, self.locale = type("U", (), {"id": user_id})(), guild_id, None
        self.response, self.followup = _Antwort(), _Folge()


@pytest.fixture
def welt(monkeypatch, tmp_path):
    monkeypatch.setattr(bot_mod, "_EIGENTUEMER_IDS", {EIGENTUEMER})
    monkeypatch.setattr(bot_mod, "db", bot_mod.EconomyDB(str(tmp_path / "l.db")))
    ziel = _Mitglied(ZIEL, "brigarde_erkelen_2.0", "Gta modder", nick="Modder")
    gilden = [_Gilde(HAUPT, "Haupt-Discord", [ziel]), _Gilde(777, "Kunde X", [_Mitglied(ZIEL2, "anderer_user", "Anderer")])]
    monkeypatch.setattr(type(bot_mod.bot), "guilds", property(lambda s: gilden))
    monkeypatch.setattr(bot_mod.bot, "get_guild", lambda gid: next((g for g in gilden if g.id == int(gid)), None))

    async def fetch(uid):
        if int(uid) == ZIEL:
            return _Konto(ZIEL, "brigarde_erkelen_2.0", "Gta modder")
        raise discord.NotFound(_Resp(), "Unknown User")
    monkeypatch.setattr(bot_mod.bot, "fetch_user", fetch)
    return gilden


def _lauf(suche, **kw):
    i = _Interaktion(**kw)
    asyncio.run(bot_mod.cmd_lookup.callback(i, suche))
    return i


def _text(i):
    e = i.followup.gesendet[0]["embed"]
    return "\n".join(filter(None, [e.title, e.description] + [f"{f.name} {f.value}" for f in e.fields])) if e else i.followup.gesendet[0]["content"]


def test_nur_im_haupt_discord_registriert_und_nur_fuer_admins_sichtbar():
    cmd = bot_mod.bot.tree.get_command("lookup", guild=discord.Object(id=HAUPT))
    assert cmd is not None and bot_mod.bot.tree.get_command("lookup") is None      # nicht global
    assert cmd.default_permissions.administrator is True


def test_nur_der_eigentuemer_und_nur_im_haupt_discord(welt):
    assert "Nur der Bot-Eigentümer" in _text(_lauf(str(ZIEL), user_id=FREMD))
    assert "Haupt-Discord" in _text(_lauf(str(ZIEL), guild_id=777))
    i = _lauf(str(ZIEL), user_id=FREMD)
    assert i.response.ephemeral_def is True and i.followup.gesendet[0]["ephemeral"] is True    # auch die Ablehnung ist privat


def test_id_zeigt_benutzername_und_details(welt):
    bot_mod.db.link_user(HAUPT, ZIEL, "Spieler1")
    i = _lauf(str(ZIEL))
    t = _text(i)
    assert "@brigarde_erkelen_2.0" in t and "Gta modder" in t and f"`{ZIEL}`" in t
    assert "Haupt-Discord (Modder)" in t                       # Server, auf dem er ist, samt Nickname
    assert "`Spieler1`" in t and "Konto erstellt" in t
    assert i.followup.gesendet[0]["ephemeral"] is True


@pytest.mark.parametrize("form", [f"<@{ZIEL}>", f"<@!{ZIEL}>", f"  {ZIEL} "])
def test_id_auch_als_erwaehnung(welt, form):
    assert "@brigarde_erkelen_2.0" in _text(_lauf(form))


def test_unbekannte_id(welt):
    assert "kein Discord-Konto" in _text(_lauf("999999999999999999"))


def test_name_zu_id(welt):
    assert "@brigarde_erkelen_2.0" in _text(_lauf("@Brigarde_Erkelen"))        # genau ein Treffer -> gleich alle Details
    assert "@brigarde_erkelen_2.0" in _text(_lauf("gta modder"))               # Anzeigename
    t = _text(_lauf("er"))                                                     # mehrere Treffer -> Liste mit IDs
    assert f"`{ZIEL}`" in t and f"`{ZIEL2}`" in t and "Treffer" in t


def test_dayz_name_zu_id(welt):
    bot_mod.db.link_user(HAUPT, ZIEL, "Zombiejaeger")
    t = _text(_lauf("zombiejaeg"))
    assert "@brigarde_erkelen_2.0" in t and "`Zombiejaeger`" in t


def test_verifizierung_zeigt_verknuepfte_konten_ohne_ip(welt):
    db = bot_mod.db
    db.verif_konto_merken(ZIEL, "brigarde_erkelen_2.0"); db.verif_konto_merken(5555, "katzen41")
    db.verif_signal_merken(ZIEL, "ip", "hash-a"); db.verif_signal_merken(5555, "ip", "hash-a")
    t = _text(_lauf(str(ZIEL)))
    assert "Verifizierung" in t and "katzen41" in t and "5555" in t
    assert "hash-a" not in t                                                   # nie IP-Hash oder Rohwerte
    assert "katzen41" in _text(_lauf("katzen41")) or "5555" in _text(_lauf("katzen41"))   # auch über den Namen auffindbar


def test_nichts_gefunden(welt):
    assert "Niemand gefunden" in _text(_lauf("gibtesnicht"))


def test_ohne_premium_nutzbar():
    assert "lookup" in bot_mod._PREMIUM_FREE_COMMANDS


def test_dashboard_nutzer_ohne_discord_des_bots(welt, monkeypatch):
    monkeypatch.setattr(bot_mod.cfg, "consent", {"333333333333333333": {"version": "2026-11-15", "ts": 1791048806.0, "name": "NurImDashboard"}})
    t = _text(_lauf("nurimdash"))                                    # Name -> ID, obwohl in keinem Discord des Bots
    assert "333333333333333333" in t or "Dashboard" in t
    d = _text(_lauf("333333333333333333"))                           # ID: Discord kennt das Konto nicht (Stub) - die Zustimmung steht trotzdem da
    assert "Dashboard-Zustimmung" in d and "2026-11-15" in d and "NurImDashboard" in d
