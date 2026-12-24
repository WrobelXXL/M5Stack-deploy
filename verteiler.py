"""Bringt neue Programme von GitHub auf die M5Stack-Geräte im Heimnetz.

Für jedes Gerät in geraete.json:
  1. neueste Version im GitHub-Repo nachsehen (mehrere Geräte können dasselbe Repo nutzen)
  2. Gerät fragen, welche Version läuft
  3. bei einer neueren: herunterladen, prüfen und über WLAN aufspielen

Einstellungen (in Coolify als Umgebungsvariablen):
  UPDATE_PASSWORT              dasselbe wie in include/update_daten.h
  UPDATE_PASSWORT_M5STACK_2    nur falls ein Gerät ein eigenes hat
  ADRESSE_M5STACK_1            IP-Adresse, falls der Name im Netz nicht gefunden wird
  INTERVALL                    Sekunden, bis wieder bei GitHub nachgesehen wird (Standard 60)
  ABFRAGE                      Sekunden zwischen zwei Anfragen an die Geräte (Standard 10). Kurz, damit ein
                               Gerät, das ausgeschaltet war, sein Update gleich nach dem Einschalten bekommt
"""
import hashlib, hmac, http.client, json, os, re, time, urllib.error, urllib.request

GITHUB = os.environ.get("GITHUB_URL", "https://github.com")
GITHUB_API = os.environ.get("GITHUB_API", "https://api.github.com")
INTERVALL = int(os.environ.get("INTERVALL", "60"))
ABFRAGE = int(os.environ.get("ABFRAGE", "10"))
NEUSTART_FRIST = int(os.environ.get("NEUSTART_FRIST", "90"))
MAX_VERSUCHE = 3      # pro Version, damit ein kaputtes Programm nicht endlos aufgespielt wird

letzte_meldung = {}
versuche = {}
neueste = {}          # Repo -> (Zeitpunkt, version.json), damit GitHub nicht ständig gefragt wird


class Problem(Exception):
    pass


def melde(name, text):
    """Schreibt nur ins Log, wenn sich etwas geändert hat."""
    if letzte_meldung.get(name) != text:
        letzte_meldung[name] = text
        print(f"{time.strftime('%d.%m. %H:%M:%S')}  {name}: {text}", flush=True)


def einstellung(art, name):
    return os.environ.get(f"{art}_{re.sub(r'[^A-Z0-9]', '_', name.upper())}")


def lade(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as antwort:
            return antwort.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise Problem("noch keine Version auf GitHub")
        raise Problem(f"GitHub antwortet mit Fehler {e.code}")
    except OSError as e:
        raise Problem(f"GitHub nicht erreichbar ({e})")


def neueste_version(repo):
    zeit, version = neueste.get(repo, (None, None))
    if zeit is None or time.monotonic() - zeit >= INTERVALL:
        version = json.loads(lade(f"{GITHUB}/{repo}/releases/latest/download/version.json"))
        neueste[repo] = (time.monotonic(), version)
    return version


def letzter_bau(repo):
    """Was GitHub zuletzt gebaut hat: (Nummer, Stand). Stand: "baut", "fertig" oder "fehler"
    Nur für Suchen von Hand, denn ohne Anmeldung sind 60 solche Fragen pro Stunde erlaubt"""
    try:
        r = json.loads(lade(f"{GITHUB_API}/repos/{repo}/actions/workflows/deploy.yml/runs"
                            f"?branch=main&per_page=1&t={time.time_ns()}"))["workflow_runs"][0]
        return r["run_number"], ("baut" if r["status"] != "completed" else
                                 "fertig" if r["conclusion"] == "success" else "fehler")
    except (Problem, ValueError, KeyError, IndexError, TypeError):
        return None, "fehler"        # dann zählt nur die veröffentlichte Version


def suche_neueste(repo):
    """Wie neueste_version, aber ganz frisch. True = eine noch neuere wird gerade gebaut"""
    nummer, stand = letzter_bau(repo)
    neueste.pop(repo, None)
    if stand == "fertig":            # "latest" nennt nach dem Veröffentlichen noch eine Weile die alte Version
        try:
            neueste[repo] = (time.monotonic(), json.loads(lade(f"{GITHUB}/{repo}/releases/download/v{nummer}/version.json")))
        except (Problem, ValueError):
            pass
    return stand == "baut"


def frage_geraet(adresse):
    try:
        v = http.client.HTTPConnection(adresse, timeout=10)
        v.request("GET", "/version")
        return json.loads(v.getresponse().read())
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise Problem(f"Gerät unter {adresse} nicht erreichbar ({e})")


def spiele_auf(adresse, programm, summe, einmal, passwort):
    text = f"{einmal}:{summe}:{len(programm)}"
    signatur = hmac.new(passwort.encode(), text.encode(), hashlib.sha256).hexdigest()
    try:
        v = http.client.HTTPConnection(adresse, timeout=60)
        v.request("POST", "/update", programm, {
            "Content-Type": "application/octet-stream", "X-Sha256": summe, "X-Signatur": signatur})
        a = v.getresponse()
        antwort = a.read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException) as e:
        raise Problem(f"Übertragung abgebrochen ({e})")
    if a.status != 200:
        raise Problem(f"Gerät lehnt ab: {antwort}")


def warte_auf(adresse, version):
    ende = time.time() + NEUSTART_FRIST
    while time.time() < ende:
        time.sleep(3)
        try:
            if frage_geraet(adresse)["version"] == version:
                return
        except Problem:
            pass
    raise Problem(f"Version {version} ist nach dem Neustart nicht gelaufen")


def melde_ergebnis(adresse, ergebnis):
    """Antwort auf die Suche, die jemand am Gerät gestartet hat"""
    try:
        v = http.client.HTTPConnection(adresse, timeout=10)
        v.request("GET", f"/stand?ergebnis={ergebnis}")
        v.getresponse().read()
    except (OSError, http.client.HTTPException):
        pass                     # das Gerät zeigt dann von selbst "keine Antwort"


def pruefe(geraet):
    repo = geraet["repo"]
    name = geraet["name"]
    adresse = einstellung("ADRESSE", name) or geraet["adresse"]
    passwort = einstellung("UPDATE_PASSWORT", name) or os.environ.get("UPDATE_PASSWORT")
    if not passwort:
        raise Problem("UPDATE_PASSWORT fehlt")

    ist = frage_geraet(adresse)      # ist es aus, wird es in der nächsten Runde wieder versucht
    if not ist.get("sucht"):
        return vergleiche(name, repo, adresse, passwort, ist)
    print(f"{time.strftime('%d.%m. %H:%M:%S')}  {name}: sucht nach einem Update", flush=True)
    baut = suche_neueste(repo)       # jetzt gleich bei GitHub nachsehen
    for z in [z for z in versuche if z[0] == name]:
        del versuche[z]              # von Hand angestoßen, also auch ein neuer Versuch
    try:
        if not vergleiche(name, repo, adresse, passwort, ist):
            melde_ergebnis(adresse, "baut" if baut else "aktuell")
            if baut:
                melde(name, "eine neue Version wird gerade gebaut und kommt dann von selbst")
    except Exception:
        melde_ergebnis(adresse, "fehler")
        raise


def vergleiche(name, repo, adresse, passwort, ist):
    """Spielt eine neuere Version auf. True = aufgespielt, False = es gibt nichts Neueres"""
    if ist["name"] != name:
        raise Problem(f"unter {adresse} meldet sich {ist['name']}, nicht {name}")
    neu = neueste_version(repo)
    if ist["version"] == neu["version"]:
        melde(name, f"aktuell (Version {ist['version']})")
        return False
    if neu["gebaut"] <= ist["gebaut"]:
        melde(name, "auf dem Gerät läuft ein neueres Programm (per USB), ich lasse es")
        return False
    if not ist["bereit"]:
        raise Problem("auf dem Gerät ist kein Update-Passwort gespeichert")

    zaehler = (name, neu["version"])
    if versuche.get(zaehler, 0) >= MAX_VERSUCHE:
        raise Problem(f"Version {neu['version']} ging {MAX_VERSUCHE}-mal nicht, warte auf eine neue")
    programm = lade(f"{GITHUB}/{repo}/releases/download/{neu['tag']}/firmware.bin")
    summe = hashlib.sha256(programm).hexdigest()
    if summe != neu["sha256"]:
        raise Problem("heruntergeladenes Programm ist beschädigt")
    versuche[zaehler] = versuche.get(zaehler, 0) + 1
    melde(name, f"spiele Version {neu['version']} auf (bisher {ist['version']})")
    # frische Einmal-Zahl holen, denn der Download kann gedauert haben
    spiele_auf(adresse, programm, summe, frage_geraet(adresse)["einmal"], passwort)
    warte_auf(adresse, neu["version"])
    melde(name, f"Version {neu['version']} läuft")
    return True


def runde(geraete):
    for g in geraete:
        try:
            pruefe(g)
        except Problem as e:
            melde(g["name"], str(e))
        except Exception as e:      # ein Gerät darf die anderen nicht aufhalten
            melde(g["name"], f"unerwarteter Fehler: {e!r}")


if __name__ == "__main__":
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "geraete.json"), encoding="utf-8") as f:
        geraete = json.load(f)
    print(f"Verteiler läuft für {len(geraete)} Gerät(e), Abfrage alle {ABFRAGE} s, GitHub alle {INTERVALL} s", flush=True)
    while True:
        runde(geraete)
        time.sleep(ABFRAGE)
