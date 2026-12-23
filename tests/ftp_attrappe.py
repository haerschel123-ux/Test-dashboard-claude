"""Kleiner echter FTP-Server im Arbeitsspeicher (nur für Tests): zählt Befehle und kann Netz-Laufzeit nachstellen."""
import socket
import threading
import time


class FtpAttrappe:
    def __init__(self, dateien, laufzeit=0.0, mdtm=True):
        self.dateien = {p: [d if isinstance(d, bytes) else d.encode("utf-8"), 20260101000000 + i] for i, (p, d) in enumerate(dateien.items())}
        self.laufzeit, self.mdtm, self.befehle, self.gesendet = laufzeit, mdtm, [], 0
        self._s = socket.create_server(("127.0.0.1", 0))
        self.port = self._s.getsockname()[1]
        threading.Thread(target=self._annehmen, daemon=True).start()

    def aendern(self, pfad, inhalt):
        """Datei von aussen aendern (z. B. durch das Spiel), am Bot vorbei."""
        alt = self.dateien.get(pfad, [b"", 20260101000000])
        self.dateien[pfad] = [inhalt.encode("utf-8"), alt[1] + 1]

    def zahl(self, befehl):
        return sum(1 for b in self.befehle if b.split(" ")[0] == befehl)

    def zu(self):
        self._s.close()

    def _annehmen(self):
        while True:
            try:
                c, _ = self._s.accept()
            except OSError:
                return
            threading.Thread(target=self._bedienen, args=(c,), daemon=True).start()

    def _bedienen(self, c):
        ordner, daten, umbenennen = "/", None, None
        f = c.makefile("rb")

        def sag(t):
            c.sendall((t + "\r\n").encode())

        def pfad(a):
            return a if a.startswith("/") else ordner.rstrip("/") + "/" + a
        try:
            sag("220 bereit")
            for roh in f:
                zeile = roh.decode("utf-8", "replace").strip()
                self.befehle.append(zeile)
                b, _, a = zeile.partition(" ")
                b = b.upper()
                time.sleep(self.laufzeit)
                if b == "USER":
                    sag("331 Passwort")
                elif b == "PASS":
                    sag("230 ok")
                elif b in ("TYPE", "NOOP"):
                    sag("200 ok")
                elif b in ("PASV", "EPSV"):
                    daten = socket.create_server(("127.0.0.1", 0))
                    p = daten.getsockname()[1]
                    sag(f"227 (127,0,0,1,{p >> 8},{p & 255})" if b == "PASV" else f"229 ok (|||{p}|)")
                elif b == "CWD":
                    ordner = a.rstrip("/") or "/"
                    sag("250 ok")
                elif b in ("MDTM", "SIZE"):
                    e = self.dateien.get(pfad(a))
                    if e is None or (b == "MDTM" and not self.mdtm):
                        sag("550 nein")
                    else:
                        sag(f"213 {e[1] if b == 'MDTM' else len(e[0])}")
                elif b in ("RETR", "NLST", "STOR"):
                    if b == "RETR" and pfad(a) not in self.dateien:
                        sag("550 fehlt")
                        continue
                    sag("150 los")
                    d, _ = daten.accept()
                    if b == "STOR":
                        inhalt = b""
                        while True:
                            t = d.recv(65536)
                            if not t:
                                break
                            inhalt += t
                        self.dateien[pfad(a)] = [inhalt, 20260601000000 + len(self.befehle)]
                    else:
                        inhalt = self.dateien[pfad(a)][0] if b == "RETR" else "".join(
                            n.rsplit("/", 1)[1] + "\r\n" for n in self.dateien if n.rsplit("/", 1)[0] == ordner).encode()
                        # rund 2 MB/s, wie eine normale Verbindung zum Gameserver
                        time.sleep(len(inhalt) / 2_000_000 if self.laufzeit else 0)
                        self.gesendet += len(inhalt)
                        d.sendall(inhalt)
                    d.close()
                    daten.close()
                    sag("226 fertig")
                elif b == "RNFR":
                    umbenennen = pfad(a)
                    sag("350 weiter")
                elif b == "RNTO":
                    self.dateien[pfad(a)] = self.dateien.pop(umbenennen)
                    sag("250 ok")
                elif b == "DELE":
                    sag("250 ok" if self.dateien.pop(pfad(a), None) else "550 fehlt")
                elif b == "QUIT":
                    sag("221 bye")
                    return
                else:
                    sag("502 kenne ich nicht")
        except OSError:
            pass
        finally:
            c.close()
