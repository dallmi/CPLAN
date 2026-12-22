# Agent-Pack aus der Cloud

Stand: 22.12.2026. Der Testflow ist in der echten Umgebung durchgelaufen und hat alle zehn Dateien geschrieben. **Noch nicht live.**

Ein zweiter Flow baut jeden Morgen um 7:00 Uhr die zehn Datendateien des Agenten (01 bis 10) aus denselben CSV-Exporten wie Week Ahead. Dafür muss kein Rechner laufen.

```
6:00  bestehender Flow: SharePoint-Listen -> CSV in OneDrive
6:30  Week-Ahead-Flow
7:00  neuer Flow:       CSV -> Office Script -> cloud/agent-test/01 bis 10
```

Der Flow schreibt zuerst in einen **Testordner, den kein Agent liest**. `CPLAN/agent` bleibt unberührt, bis du umstellst (Schritt 5).

Die Dateien 11 bis 18 sind Regeln und Werkzeuge für den Agenten. Sie ändern sich nur mit dem Programm, deshalb fasst der Flow sie nicht an: Sie bleiben so in `CPLAN/agent` liegen, wie der letzte Lauf von `agentpack.cmd` sie geschrieben hat.

## Einrichten

Voraussetzung: Week Ahead aus der Cloud ist eingerichtet (läuft live seit 21.12.2026) ([README](README.md)). Adressen und Input-Ordner sind dann schon gespeichert.

### 1. Dateien holen

| Datei | Wohin | Erkennbar an |
|---|---|---|
| [agentflow.cmd](https://raw.githubusercontent.com/dallmi/CPLAN/agent-pack-cloud/agentflow.cmd) | CPLAN-Ordner, neben `cloudflow.cmd` | `agentflow.ps1` |
| [agentflow.ps1](https://raw.githubusercontent.com/dallmi/CPLAN/agent-pack-cloud/agentflow.ps1) | CPLAN-Ordner | `prepare_agent_flow.py` |
| [prepare_agent_flow.py](https://raw.githubusercontent.com/dallmi/CPLAN/agent-pack-cloud/pipeline/scripts/prepare_agent_flow.py) | `pipeline/scripts` | `agent-test` |
| [agent-pack.flow.json](https://raw.githubusercontent.com/dallmi/CPLAN/agent-pack-cloud/pipeline/cloud/agent-pack.flow.json) | `pipeline/cloud` | `Each_part` |
| [agent-pack.office-script.ts](https://raw.githubusercontent.com/dallmi/CPLAN/agent-pack-cloud/pipeline/cloud/agent-pack.office-script.ts) | nur zum Kopieren, siehe 2 | erste Zeile `// VERSION 1 (agent pack)` |

### 2. Zweites Skript anlegen

1. In SharePoint im Ordner `CPLAN/cloud` den Ordner `agent-test` anlegen.
2. `geb-members.xlsx` öffnen → **Automatisieren** → **Neues Skript**. `CPLAN Week Ahead` nicht anfassen.
3. Den vorhandenen Code durch den ganzen Inhalt von `agent-pack.office-script.ts` ersetzen, in `CPLAN Agent Pack` umbenennen, **Skript speichern**.

### 3. Zweite Probe

1. Power Automate → **Erstellen** → **Direkter Cloud-Flow**, Name `ZZ CPLAN Agent Probe`, Trigger **Flow manuell auslösen**.
2. Aktion **Excel Online (Business) → Skript ausführen**: wie bei der ersten Probe, aber Skript `CPLAN Agent Pack`. `mode` bleibt auf `probe`; in alle leeren Textfelder ein `x`; `last` unverändert.
3. **Speichern** → **Testen**. In der Ausgabe muss stehen: `Self-check passed (1). Converted: none.`

Steht dort etwas anderes oder ist die Probe rot: aufhören und die Meldung schicken.

### 4. Testflow erzeugen und vergleichen

1. `agentflow.cmd` doppelklicken. Es fragt nur nach der **Codeansicht** der Aktion *Skript ausführen* aus der neuen Probe.
2. **ZZ Flow factory** → **Ausführen** → **definitionJson** → einfügen → **Flow ausführen**.
3. `CPLAN - Agent pack (test)` **einschalten** und **ausführen**. Es sind etwa 50 Skriptaufrufe, ähnlich wie bei Week Ahead.
4. Im Ordner `cloud/agent-test` liegen danach zehn Dateien.
5. Am selben Tag `agentpack.cmd` laufen lassen, die Synchronisierung abwarten, dann in einer Eingabeaufforderung im CPLAN-Ordner: `agentflow.cmd -Compare`. Erwartet: *Alle zehn Dateien sind gleich.*

### 5. Umstellen

Wenn der Vergleich an einigen Tagen gleich war: `agentflow.cmd -Live`, wie in 4.2 einfügen, `CPLAN - Agent pack` einschalten, Testflow und Probe ausschalten. Morgens dann `refresh.cmd -NoAgentPack`, damit nicht zwei Wege dieselben Dateien schreiben.

Nach einer Programmänderung, die 11 bis 18 betrifft, einmal `agentpack.cmd` laufen lassen.

## Was der erste echte Lauf zeigen muss

| Punkt | Aktion | Geprüft ist bisher |
|---|---|---|
| Power Automate nimmt *Auswählen* und *An Zeichenfolgenvariable anfügen* in einer Schleife an | *Each part* | nur im Simulator |
| Die Aktivitätenliste (simuliert 4 bis 7 MB) lässt sich in einer Variablen zusammensetzen und speichern | *Activities file*, *Each file* | nur im Simulator |
| *Figures* bleibt unter 5 MB | *Figures* | simuliert: 2,2 MB bei 20.000 Zeilen, 4,6 MB bei 48.000 |

## Wann der Flow abbricht

Alle zehn Dateien sind fertig, bevor die erste geschrieben wird. Fehlt etwas, behält der Agent den vollständigen Stand vom Vortag:

- der interne oder externe Export oder die Pack-Liste fehlt oder ist unvollständig gelesen
- die Spalte „Hide from public“ fehlt, oder die Mitgliederliste hat einen Fehler
- rund um das heutige Datum ist nichts geplant (dann sind die Exporte vermutlich alt)

Bricht er erst **beim Speichern** ab, können neue neben alten Dateien liegen. Die Zusammenfassung wird zuletzt geschrieben: Trägt sie das heutige Datum, sind auch alle anderen neu. Den Flow dann einfach noch einmal ausführen.

## Unterschiede zu Python

- `05-activities.csv` und bei gleichem Änderungsdatum auch `07-packs.csv` enthalten dieselben Zeilen, aber in anderer Reihenfolge.
- Fehlt die Pack-Liste, lässt Python Datei 07 weg. Der Flow bricht ab.

## Ändern

1. Regel in Python ändern, dann in `agent-pack.core.ts`. Spalten, Blöcke und das Glossar kommen von selbst mit; die Sätze der Zusammenfassung stehen im Skript.
2. `python -m pipeline.scripts.build_cloud_agent_pack`. Nach Änderungen an `week-ahead.core.ts` ebenfalls, denn beide Skripte teilen den Code.
3. `python -m pytest tests/test_cloud_agent_pack.py` vergleicht alle zehn Dateien.

Der Berichtszeitraum für die Spalte `in_report` steht in `report_calendar.py` (`CONFIG`) und wird ins Skript übernommen. Beim Jahreswechsel dort ändern und das Skript neu erzeugen.
