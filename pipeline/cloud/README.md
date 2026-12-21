# Week Ahead aus der Cloud

Stand: 16.12.2026, Startzeit 6:30 seit 21.12.2026. **Lokal getestet. In der echten Umgebung laufen Probe, Fabrik und das Lesen aller Exporte. *Render* brach im ersten vollen Lauf ab (`value.replace is not a function`); die vermutete Ursache (`try…catch`) ist entfernt, Probe und neuer Lauf stehen aus.**

Ein Power-Automate-Flow baut jeden Morgen um 6:30 Uhr die Week-Ahead-Seite aus den CSV-Exporten. Dafür muss kein Rechner laufen und niemand angemeldet sein.

```
6:00  bestehender Flow: SharePoint-Listen -> CSV in OneDrive (unverändert)
6:30  neuer Flow:       CSV -> Office Script -> dashboard/WeekAhead_cloud.html
```

Der Flow schreibt zuerst eine **Testseite neben** die echte. `WeekAhead.html` bleibt unberührt, bis du umstellst (Schritt 6).

Studio, Datenbank und Agent-Pack brauchen weiterhin `refresh.cmd`.

## Einrichten (etwa 30 bis 40 Minuten, einmalig)

Voraussetzung: der Flow „ZZ Flow factory“ aus dem Projekt access-approvals. Im Feld *Anzeigename* seiner Aktion *Flow erstellen* muss der Ausdruck `json(triggerBody()['text'])?['displayName']` stehen.

### 1. Dateien holen

In den CPLAN-Ordner auf der Arbeitsmaschine, jeweils an denselben Platz wie im Repository:

| Datei | Erkennbar an |
|---|---|
| [cloudflow.cmd](https://raw.githubusercontent.com/dallmi/CPLAN/week-ahead-cloud/cloudflow.cmd) | `cloudflow.ps1` |
| [cloudflow.ps1](https://raw.githubusercontent.com/dallmi/CPLAN/week-ahead-cloud/cloudflow.ps1) | `prepare_cloud_flow.py` |
| [pipeline/scripts/prepare_cloud_flow.py](https://raw.githubusercontent.com/dallmi/CPLAN/week-ahead-cloud/pipeline/scripts/prepare_cloud_flow.py) | `SLICE = 2_000_000` |
| [pipeline/cloud/week-ahead.flow.json](https://raw.githubusercontent.com/dallmi/CPLAN/week-ahead-cloud/pipeline/cloud/week-ahead.flow.json) | `join(variables('Parts')` |
| [pipeline/cloud/week-ahead.page.html](https://raw.githubusercontent.com/dallmi/CPLAN/week-ahead-cloud/pipeline/cloud/week-ahead.page.html) | `Shown there, but not counted` |
| [pipeline/cloud/week-ahead.office-script.ts](https://raw.githubusercontent.com/dallmi/CPLAN/week-ahead-cloud/pipeline/cloud/week-ahead.office-script.ts) | erste Zeile `// VERSION 3` |

### 2. Ordner `cloud` anlegen

1. In SharePoint neben `CPLAN/dashboard` den Ordner `CPLAN/cloud` anlegen. **Zugriff nur für dich** (später auch für den zweiten Besitzer des Flows): Hier liegt die Mitgliederliste.
2. `week-ahead.page.html` hochladen.
3. `geb-members.xlsx` hochladen, dieselbe Datei, die heute im CPLAN-Ordner liegt. Gibt es nur die CSV: in Excel öffnen und als `.xlsx` speichern.

### 3. Office Script anlegen

1. `geb-members.xlsx` in SharePoint öffnen (Excel im Browser) → Reiter **Automatisieren** → **Neues Skript**.
2. Den vorhandenen Code löschen, den ganzen Inhalt von `week-ahead.office-script.ts` einfügen.
3. Umbenennen in `CPLAN Week Ahead` → **Skript speichern** → **Ausführen**. Fragt Excel nach Werten, nichts ändern und bestätigen. Es darf kein Fehler erscheinen.

Meldet Excel *Wir konnten Ihr Skript nicht freigeben*: **Schließen** und weitermachen, solange sich das Skript speichern lässt. Freigeben würde es nur für andere; der Flow läuft mit deinem Konto und liest es aus deinem OneDrive.

Fehlt der Reiter **Automatisieren**, sind Office Scripts gesperrt. Dann hier aufhören: Dieser Weg geht nicht.

### 4. Probe-Flow bauen

Er zeigt, ob der Connector erlaubt ist, und liefert die IDs für den echten Flow.

1. Power Automate → **Erstellen** → **Direkter Cloud-Flow**, Name `ZZ CPLAN Probe`, Trigger **Flow manuell auslösen**.
2. Aktion **OneDrive for Business → Dateien im Ordner auflisten**: den Ordner `Projekte/CPLAN/Input` auswählen.
3. Aktion **Excel Online (Business) → Skript ausführen** (*Run script*): Speicherort und Bibliothek von `CPLAN/cloud`, Datei `geb-members.xlsx`, Skript `CPLAN Week Ahead`. Danach erscheinen die Felder des Skripts: `mode` bleibt auf `probe`; in `now`, `source`, `text`, `state`, `exportedAt`, `packs` und `template` je ein `x` eintragen (Power Automate verlangt einen Wert, die Probe liest ihn nicht); `last` und `parts` unverändert lassen.
4. **Speichern** → **Testen**. Beide Aktionen müssen grün sein. In der Ausgabe der zweiten steht `Office Scripts run here`, die Zahl der Einträge in der Mitgliederliste und `Self-check passed (3)`: Das Skript hat aus erfundenen Zeilen eine kleine Seite gebaut. Nach jeder Änderung am Skript zuerst diese Probe laufen lassen, sie dauert Sekunden statt Minuten.

### 5. Flow erzeugen und testen

1. `cloudflow.cmd` doppelklicken. Es fragt nacheinander nach drei Dingen; jeweils kopieren und im Fenster **Enter** drücken:
   - Adresse des Ordners `CPLAN/dashboard` aus der Adresszeile
   - **Codeansicht** der Aktion *Dateien im Ordner auflisten*
   - **Codeansicht** der Aktion *Skript ausführen*
2. **ZZ Flow factory** → **Ausführen** → Feld **definitionJson** → **Strg+V** → **Flow ausführen**.
3. **Meine Flows** → `CPLAN - Week Ahead page (test)` → **Einschalten** → **Ausführen**. Der Lauf dauert bei rund 95 MB Exporten etwa 10 Minuten oder länger (geschätzt: 50 Aufrufe zu je 12 Sekunden). Was in der Schleife passiert, zeigt Power Automate erst, wenn sie fertig ist.
4. `comingup.cmd` am selben Tag ausführen und warten, bis OneDrive synchronisiert hat. Dann in einer Eingabeaufforderung im CPLAN-Ordner: `cloudflow.cmd -Compare`. Erwartet: *Beide Seiten sind gleich*.

### 6. Umstellen

Wenn der Vergleich an einigen Tagen gleich war:

1. `cloudflow.cmd -Live` → wie in 5.2 in die Fabrik einfügen → den neuen Flow `CPLAN - Week Ahead page` einschalten.
2. Den Test-Flow und `ZZ CPLAN Probe` ausschalten.
3. Morgens `refresh.cmd -NoComingUp` verwenden, damit nicht zwei Wege dieselbe Datei schreiben.
4. Beim Flow unter **Besitzer** eine zweite Person eintragen. Die Verbindungen bleiben deine: Fällt dein Konto weg, muss sie eigene hinterlegen und braucht Zugriff auf Input-Ordner, `CPLAN/cloud` und das Skript.

## Was der erste echte Lauf zeigen muss

Lokal geprüft ist die Logik, nicht das Verhalten von Microsofts Diensten. Offen sind:

| Punkt | Woran man es sieht | Abhilfe |
|---|---|---|
| Stücke von 2 Mio. Zeichen gehen durch (1 Mio. ist erprobt) | Aktion *Reduce* | `python pipeline\scripts\prepare_cloud_flow.py --slice 1000000` und neu erzeugen |
| *Render* läuft durch und bleibt unter 5 MB | Aktion *Render* | Meldung schicken; sie nennt jetzt die Stelle im Skript |
| 6:30 Uhr liegt nach dem Ende des Exports | „Data as of“ auf der Seite | Uhrzeit im Trigger ändern |

## Wann der Flow abbricht

Er schreibt dann **nichts**; die Seite vom Vortag bleibt stehen, der Lauf ist rot und nennt den Grund:

- der interne oder externe Export fehlt oder wurde nicht vollständig gelesen
- die Spalte „Hide from public“ fehlt
- die Mitgliederliste hat einen Fehler (die Meldung nennt die Zeile, keinen Namen)

Fehlt ein Archiv, die Pack-Liste oder die Mitgliederliste, läuft er weiter und schreibt `WARNING` in die Ausgabe von *Render*.

Der Laufverlauf des Flows enthält die gelesenen Exporte, auch vertrauliche Zeilen. Besitzer des Flows sehen ihn.

## Ändern

Im Office Script darf `try…catch` nur in `main` stehen, und keine Funktion darf eine andere Funktion als Parameter bekommen. Excel wandelt solche Stellen vor dem Lauf um; dabei können Werte verloren gehen, ohne dass es lokal auffällt. Ein Test prüft beides; sicher zeigt es nur die Probe (Schritt 4). Sie nennt hinter `Converted:` die umgewandelten Funktionen, erwartet ist `none`.

Python bleibt die Vorlage, das Office Script ist die zweite Fassung derselben Regeln.

1. Regel in Python ändern, dann in `week-ahead.core.ts`. Spalten, Regionen, Grenzwerte und das Seitenlayout kommen von selbst mit.
2. `python -m pipeline.scripts.build_cloud_week_ahead`
3. `python -m pytest tests/test_cloud_week_ahead.py tests/test_cloud_flow.py` vergleicht beide Seiten Byte für Byte.
4. Auf die Arbeitsmaschine: geändertes Layout → `week-ahead.page.html` neu hochladen. Geänderte Regel → Inhalt des Office Scripts ersetzen. Geänderter Flow → Schritt 5 wiederholen, alten Flow löschen.

| Datei | |
|---|---|
| `week-ahead.core.ts` | von Hand geschrieben |
| `week-ahead.office-script.ts`, `week-ahead.page.html`, `week-ahead.flow.json` | erzeugt, nicht von Hand ändern |

Bekannte Abweichung: Daten in anderen Formaten als `TT.MM.JJJJ` und ISO (`2026-12-16T08:00:00Z`) liest das Skript nicht. Python rät dort. Das Skript zählt solche Zeilen in seiner Meldung.
