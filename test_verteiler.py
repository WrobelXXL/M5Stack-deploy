"""Prüft den Verteiler gegen ein nachgebautes GitHub und ein nachgebautes Gerät.
Aufruf: python -m unittest"""
import hashlib, hmac, json, threading, types, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import verteiler

PW = "nur-fuer-den-test"


class Attrappe(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def antworte(self, code, daten):
        self.send_response(code)
        self.send_header("Content-Length", str(len(daten)))
        self.end_headers()
        self.wfile.write(daten)

    def do_GET(self):
        t = self.server.test
        if self.path.startswith("/stand"):
            t.stand = self.path.split("=")[1]; t.ist.pop("sucht", None)
            return self.antworte(200, b"ok")
        if self.path == "/version":
            t.einmal = f"zahl{t.zaehler}"; t.zaehler += 1
            return self.antworte(200, json.dumps({**t.ist, "einmal": t.einmal}).encode())
        if "/deploy.yml/runs?" in self.path and t.bau:
            return self.antworte(200, json.dumps({"workflow_runs": [t.bau]}).encode())
        if t.neu and self.path.endswith("/latest/download/version.json"):
            return self.antworte(200, json.dumps(getattr(t, "veraltet", None) or t.neu).encode())
        if t.neu and self.path.endswith(f"/download/v{t.neu['version'].split('-')[0]}/version.json"):
            return self.antworte(200, json.dumps(t.neu).encode())
        if t.neu and self.path.endswith("/download/v7/firmware.bin"):
            return self.antworte(200, t.programm)
        self.antworte(404, b"")

    def do_POST(self):
        t = self.server.test
        daten = self.rfile.read(int(self.headers["Content-Length"]))
        t.uploads += 1
        text = f"{t.einmal}:{hashlib.sha256(daten).hexdigest()}:{len(daten)}"
        if hmac.new(PW.encode(), text.encode(), hashlib.sha256).hexdigest() != self.headers["X-Signatur"]:
            return self.antworte(401, "Passwort stimmt nicht".encode())
        if t.startet: t.ist = {**t.ist, "version": t.neu["version"], "gebaut": t.neu["gebaut"]}
        self.antworte(200, b"ok")


class Test(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Attrappe)
        self.server.test = self
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        adresse = f"127.0.0.1:{self.server.server_port}"
        self.programm = b"programm" * 5000
        self.neu = {"version": "7-abc", "tag": "v7", "gebaut": 200, "sha256": hashlib.sha256(self.programm).hexdigest()}
        self.ist = {"name": "M5Stack-1", "version": "6-xyz", "gebaut": 100, "bereit": True}
        self.zaehler = self.uploads = 0
        self.startet = True
        self.stand = self.bau = None
        self.geraete = [{"name": "M5Stack-1", "repo": "WrobelXXL/M5Stack-1", "adresse": adresse}]
        verteiler.GITHUB = verteiler.GITHUB_API = "http://" + adresse
        verteiler.NEUSTART_FRIST = 1
        verteiler.time.sleep = lambda s: None
        verteiler.letzte_meldung.clear(); verteiler.versuche.clear(); verteiler.neueste.clear()
        verteiler.os.environ["UPDATE_PASSWORT"] = PW

    def tearDown(self): self.server.shutdown(); self.server.server_close()

    def lauf(self):
        verteiler.runde(self.geraete)
        return verteiler.letzte_meldung["M5Stack-1"]

    def test_neue_version(self):
        self.assertIn("7-abc läuft", self.lauf())
        self.assertIn("aktuell", self.lauf())
        self.assertEqual(self.uploads, 1)

    def test_usb_version_bleibt(self):
        self.ist.update(version="lokal", gebaut=300)
        self.assertIn("neueres Programm", self.lauf())
        self.assertEqual(self.uploads, 0)

    def test_falsches_geraet(self):
        self.ist["name"] = "M5Stack-2"
        self.assertIn("meldet sich M5Stack-2", self.lauf())
        self.assertEqual(self.uploads, 0)

    def test_falsches_passwort(self):
        verteiler.os.environ["UPDATE_PASSWORT"] = "falsch"
        self.assertIn("Passwort stimmt nicht", self.lauf())
        self.assertEqual(self.ist["version"], "6-xyz")

    def test_kaputtes_programm_nicht_endlos(self):
        self.startet = False
        for _ in range(5): text = self.lauf()
        self.assertEqual(self.uploads, 3)
        self.assertIn("warte auf eine neue", text)

    def test_beschaedigter_download(self):
        self.programm += b"x"
        self.assertIn("beschädigt", self.lauf())
        self.assertEqual(self.uploads, 0)

    def test_zwei_geraete_ein_programm(self):
        zwei = types.SimpleNamespace(ist={**self.ist, "name": "M5Stack-2"}, neu=self.neu, zaehler=0, uploads=0, startet=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Attrappe)
        server.test = zwei
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.geraete.append({"name": "M5Stack-2", "repo": "WrobelXXL/M5Stack-1",
                             "adresse": f"127.0.0.1:{server.server_port}"})
        self.lauf()
        server.shutdown(); server.server_close()
        self.assertEqual([self.ist["version"], zwei.ist["version"]], ["7-abc", "7-abc"])
        self.assertEqual([self.uploads, zwei.uploads], [1, 1])

    def test_ausgeschaltetes_geraet_holt_update_nach(self):
        richtig = self.geraete[0]["adresse"]
        self.geraete[0]["adresse"] = "127.0.0.1:9"      # dort antwortet niemand: Gerät ist aus
        for _ in range(5): self.assertIn("nicht erreichbar", self.lauf())
        self.geraete[0]["adresse"] = richtig             # wieder eingeschaltet
        self.assertIn("7-abc läuft", self.lauf())
        self.assertEqual(self.uploads, 1)

    def test_github_wird_nicht_staendig_gefragt(self):
        self.lauf()
        self.neu = {**self.neu, "version": "8-neu"}
        self.assertIn("7-abc", self.lauf())              # innerhalb von INTERVALL gilt die alte Antwort
        verteiler.neueste.clear()
        self.assertNotIn("aktuell", self.lauf())

    def test_suche_am_geraet(self):
        self.ist.update(version="7-abc", gebaut=200, sucht=True)
        self.lauf(); self.assertEqual(self.stand, "aktuell")
        self.stand = None; self.lauf(); self.assertIsNone(self.stand)        # nur auf Nachfrage
        self.neu = {**self.neu, "version": "8-neu", "gebaut": 300}
        self.lauf(); self.assertEqual(self.uploads, 0)                       # GitHub noch nicht wieder dran
        self.ist["sucht"] = True
        self.assertIn("8-neu läuft", self.lauf()); self.assertEqual(self.uploads, 1)

    def test_suche_waehrend_gebaut_wird(self):
        self.ist.update(version="7-abc", gebaut=200, sucht=True)
        self.bau = {"run_number": 8, "status": "in_progress", "conclusion": None}
        self.assertIn("wird gerade gebaut", self.lauf())
        self.assertEqual((self.stand, self.uploads), ("baut", 0))

    def test_suche_wenn_latest_noch_die_alte_nennt(self):
        self.ist.update(version="7-abc", gebaut=200, sucht=True)
        self.veraltet = self.neu
        self.neu = {**self.neu, "version": "8-neu", "gebaut": 300}
        self.bau = {"run_number": 8, "status": "completed", "conclusion": "success"}
        self.assertIn("8-neu läuft", self.lauf()); self.assertEqual(self.uploads, 1)

    def test_suche_nach_fehlgeschlagenem_bau(self):
        self.ist.update(version="7-abc", gebaut=200, sucht=True)
        self.bau = {"run_number": 8, "status": "completed", "conclusion": "failure"}
        self.lauf(); self.assertEqual(self.stand, "aktuell")

    def test_suche_ohne_github(self):
        self.neu = None; self.ist["sucht"] = True
        self.lauf(); self.assertEqual(self.stand, "fehler")

    def test_noch_kein_release(self):
        self.neu = None
        self.assertIn("noch keine Version", self.lauf())


if __name__ == "__main__":
    unittest.main()
