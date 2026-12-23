# M5Stack-deploy – Verteiler

Läuft auf dem Raspi in Coolify und bringt neue Programme von GitHub über WLAN auf die M5Stacks.

```
push auf main  →  GitHub baut ein Release  →  Verteiler (Raspi)  →  M5Stack über WLAN
```

GitHub braucht dafür keinen Zugang zum Heimnetz: Der Verteiler schaut selbst jede Minute nach.
Ist ein M5Stack gerade ausgeschaltet, bekommt er das Update kurz nach dem nächsten Einschalten.
Ein Druck auf „Version“ in den Einstellungen des M5Stack lässt den Verteiler sofort nachsehen.

## In Coolify einrichten

1. **New Resource → Public Repository**, Adresse dieses Repos, Branch `main`.
2. **Build Pack:** `Docker Compose` (Datei `/docker-compose.yml`). Eine Domain braucht der Verteiler nicht, das Feld leer lassen.
3. **Environment Variables:** `UPDATE_PASSWORT` = dasselbe wie in `include/update_daten.h`.
4. Im Router dem M5Stack eine feste IP-Adresse geben und sie als `ADRESSE_M5STACK_1` eintragen.
   Die Adresse zeigt der Router an, oder das Gerät beim Start über USB
   (`python -m platformio device monitor`).
5. **Deploy.** In den Logs steht danach zu jedem Gerät, was los ist.

| Variable | wozu |
|---|---|
| `UPDATE_PASSWORT` | Pflicht |
| `ADRESSE_M5STACK_1` | IP-Adresse des Geräts, z. B. `10.0.0.50`. Nötig, wenn der Router den Namen `M5Stack-1` nicht kennt |
| `UPDATE_PASSWORT_M5STACK_2` | nur falls ein Gerät ein eigenes Passwort hat (auch in `docker-compose.yml` ergänzen) |
| `INTERVALL` | Sekunden, bis wieder bei GitHub nachgesehen wird, Standard 60 |

## Neues Gerät

1. Eine Zeile in `geraete.json` ergänzen. `repo` ist das Programm, das auf dem Gerät laufen soll.
   Alle Geräte mit demselben `repo` bekommen dasselbe Programm:

```json
[
  { "name": "M5Stack-1", "repo": "WrobelXXL/M5Stack-1", "adresse": "M5Stack-1" },
  { "name": "M5Stack-2", "repo": "WrobelXXL/M5Stack-1", "adresse": "M5Stack-2" }
]
```

2. In `docker-compose.yml` die Zeile `ADRESSE_M5STACK_2: ${ADRESSE_M5STACK_2:-}` ergänzen.
3. Auf `main` hochladen und in Coolify die Adresse eintragen.

Meldet sich unter einer Adresse ein anderes Gerät, spielt der Verteiler nichts auf.

## Testen

`python -m unittest`
