# PowerChute für Home Assistant

Sensoren für USV-Geräte, die über **PowerChute Serial Shutdown** (APC / Schneider Electric) verwaltet werden, sowie eine optionale automatische Konfiguration der Abschaltung.
Die Integration meldet sich wie der Browser an der lokalen PowerChute-Weboberfläche an und liest deren Seiten aus.

> English version: [README.md](README.md)

## Anwendungsfälle

- Batterie-Ladung und Laufzeit der USV in Home Assistant sehen.
- Eine Benachrichtigung erhalten, wenn die USV auf Batteriebetrieb umschaltet oder die Batterie schwach wird.
- Das Einbaudatum der Batterie und das Ergebnis des letzten Selbsttests im Blick behalten.
- Eine Diagnosedatei für eine Support-Anfrage herunterladen, aus der Passwörter und die Seriennummer entfernt sind.

## Sensoren

Die Namen orientieren sich an der Home-Assistant-Integration NUT, wenn es dort einen entsprechenden Wert gibt. Die Entity-IDs setzen sich aus dem Gerätenamen und dem englischen Namen des Sensors zusammen, zum Beispiel `sensor.powerchute_back_ups_xs_700u_battery_charge`.

Aktiv sind nur die Werte, die für Abschaltentscheidungen und den Batterietest wichtig sind. Alle anderen sind deaktiviert. Die Werte mit „(Gerät)“ stehen in der Kategorie Diagnose, weil Home Assistant Sensoren nicht in der Kategorie Konfiguration zulässt.

| Sensor | Einheit | Kategorie | Standard |
|---|---|---|---|
| USV-Status (Text) | | – | aktiv |
| Eingangsspannung | V | – | aktiv |
| Ausgangslast | % | – | aktiv |
| Batterie-Ladung | % | – | aktiv |
| Restlaufzeit der Batterie | s | – | aktiv |
| Batteriezustand | Text | – | aktiv |
| Batteriespannung | V | – | deaktiviert |
| Datum letzter Batterie-Selbsttest | | – | aktiv |
| Restlaufzeit nach letztem Selbsttest | s | – | aktiv |
| Berechnete Laufzeitgrenze (Soll) | s | – | aktiv |
| Laufzeitgrenze (Gerät) | s | Diagnose | aktiv |
| Herunterfahrzeit des Betriebssystems (Gerät) | s | Diagnose | aktiv |
| Zeit im Batteriebetrieb bis Abschaltung (Gerät) | s | Diagnose | aktiv |
| Ergebnis des letzten Batterie-Selbsttests (Gerät) | | Diagnose | aktiv |
| Letzter Befehlsdatei-Test / Ergebnis | Zeitstempel / Text | Diagnose | aktiv |
| Gemessene Betriebssystem-Abschaltzeit | s | Diagnose | aktiv |
| Herstellungsdatum | | Diagnose | deaktiviert |
| Batterie eingebaut am | | Diagnose | deaktiviert |
| Überlastschwelle (Gerät) | % | Diagnose | deaktiviert |
| Obere Umschaltschwelle (Gerät) | V | Diagnose | deaktiviert |
| Untere Umschaltschwelle (Gerät) | V | Diagnose | deaktiviert |
| Empfindlichkeit für Eingangsleistung (Gerät) | | Diagnose | deaktiviert |
| Piepser (Gerät) | | Diagnose | deaktiviert |

Begriffe:

- **Batteriezustand**: der Zustand des Akkus, wie das Gerät ihn meldet. Ist keine Batterie eingebaut, ist der Sensor nicht verfügbar.
- **Berechnete Laufzeitgrenze (Soll)**: kein Messwert und keine Einstellung, die du direkt ändern kannst. Die Integration berechnet sie aus den Optionen und den PowerChute-Werten. Mit aktivem automatischem Schreiben werden abweichende Werte auf das Gerät geschrieben.
- **Laufzeitgrenze (Gerät)**: der Wert, den PowerChute tatsächlich eingestellt hat. Vergleiche ihn mit der berechneten Laufzeitgrenze (Soll).

Die Integration schreibt nur die Herunterfahr-Einstellungen: optional bei jeder Abfrage, wenn automatisches Schreiben aktiviert ist (standardmäßig aus), und beim Dienstaufruf `apply_recommended_shutdown_settings`. Admin-Dienste decken außerdem den Befehlsdatei-Test, den Batterie-Selbsttest und die Betriebssystem-Abschaltzeit-Messung ab. Siehe [Automatische Herunterfahr-Einstellungen](#automatische-herunterfahr-einstellungen).

## Aktionen

Alle Aktionen erwarten den Konfigurationseintrag (`entry_id`). Aufruf unter **Entwicklerwerkzeuge → Aktionen** oder aus Automationen. Sofern nicht anders vermerkt, dürfen nur Administratoren diese Dienste aufrufen. Die zugehörigen Buttons am Gerät stehen jedem zur Verfügung, der die PowerChute-Entitäten steuern darf.

| Aktion | Wirkung |
|---|---|
| `powerchute.apply_recommended_shutdown_settings` | Schreibt die berechneten Herunterfahr-Einstellungen (Laufzeitgrenzen-Modus, Laufzeitgrenze, OS-Herunterfahrzeit, Befehlsdatei, USV-Abschaltung). Verweigert das Schreiben, wenn die OS-Herunterfahrzeit geraten wäre. |
| `powerchute.start_os_shutdown_measurement` | Unter Home Assistant OS startet eine geführte Messung aus zeitgestempelten Host-Logs des vorherigen Boots. Ohne Supervisor ein Ping-Ziel setzen; der Ping läuft, bis das Ziel unerreichbar ist. Button: **Betriebssystem-Abschaltzeit messen**. |
| `powerchute.run_command_file_test` | Führt die auf der PowerChute-Seite ausgewählte Befehlsdatei einmal aus. Die Datei kann den Host herunterfahren. Button: **Befehlsdatei-Test starten**. |
| `powerchute.run_battery_selftest` | Führt den Batterie-Selbsttest sofort aus. Button: **Batterie-Selbsttest starten**. Geplante Läufe sind opt-in (siehe [Batterie-Selbsttest](#batterie-selbsttest)). |
| `powerchute.report_tested_device` | Erzeugt eine Benachrichtigung mit vorausgefülltem GitHub-Issue-Formular für die Geräteliste. Es wird nichts automatisch hochgeladen. Button: **Getestetes Gerät melden**. |

## Batterie-Selbsttest

Geplante Batterie-Selbsttests sind **standardmäßig aus**. Aktiviere **Geplante Batterie-Selbsttests ausführen** in den Optionen (oder den passenden Schalter), damit der USV-Selbsttest (Seite Diagnose von PowerChute) einmal pro Intervall läuft. Die Option **Intervall des Batterie-Selbsttests (Tage)** akzeptiert 1 bis 365 Tage (Standard 30) und gilt nur, wenn geplante Tests aktiviert sind.

- Das erste Intervall beginnt mit der Einrichtung, daher läuft direkt nach der Installation kein Test.
- Der Test läuft nur bei Netzspannung (Eingangsspannung größer als 0). Sonst wird er auf eine spätere Abfrage verschoben.
- Ein Test gilt nur als erledigt, wenn PowerChute ein neues Datum des Selbsttests anzeigt. Sonst wird der Test nach einer Stunde erneut versucht, und das Problem wird einmal protokolliert.
- Nach einem bestätigten Test speichert die Integration die Restlaufzeit, die PowerChute nach dem Test anzeigt. Die Sensoren **Datum letzter Batterie-Selbsttest**, **Restlaufzeit nach letztem Selbsttest** und **Ergebnis des letzten Batterie-Selbsttests (Gerät)** zeigen das Ergebnis. Sie bleiben nach einem Neustart erhalten. Ein fehlgeschlagenes Geräte-Ergebnis erscheint nach Button/Dienst als Fehler in der UI.
- Dienst `run_battery_selftest` (nur für Administratoren) führt den Test sofort aus. Der Button **Batterie-Selbsttest starten** tut dasselbe.
- Während des Tests wechselt die USV kurz in den Batteriebetrieb.
- Offener Punkt: Der Selbsttest prüft den Akku. Die danach angezeigte Laufzeit ist eine Schätzung von PowerChute, keine vollständige Entladungsmessung. Prüfe an deinem Gerät, ob dieser Wert für dich brauchbar ist.

## Automatische Herunterfahr-Einstellungen

Die Integration berechnet die Laufzeitgrenze aus der Anwendungsverzögerung, die PowerChute meldet, der Zeit für das Herunterfahren des Betriebssystems und einem Sicherheitszuschlag (Optionen). Die Grenze muss zwischen 120 und 480 Sekunden liegen, dem Bereich des PowerChute-Feldes. Außerhalb dieses Bereichs zeigt der Sensor keinen Wert an.

- **Zeit für das Herunterfahren des Betriebssystems**: Standardmäßig wird der Wert genommen, der auf der PowerChute-Seite eingestellt ist (Option **Vom Gerät übernehmen**). In den Optionen kannst du **Aus Messung** oder einen festen Wert wählen: 60, 120, 180 oder 240 Sekunden. Ist der Gerätewert nicht lesbar oder keine dieser Stufen, können Sensoren weiterhin eine berechnete Schätzung zeigen, aber es wird nichts geschrieben, bis ein nutzbarer Gerätewert, eine Messung oder ein fester Optionswert vorliegt.
- **Berechnete Laufzeitgrenze (Soll)** (Sensor): Anwendungsverzögerung + Zeit für das Herunterfahren des Betriebssystems (aufgerundet auf die nächste PowerChute-Stufe) + Sicherheitszuschlag.
- **Automatisches Schreiben**: standardmäßig aus. Aktiviere **Berechnete Herunterfahr-Einstellungen automatisch schreiben** in den Optionen, wenn die Integration bei Abweichungen schreiben soll. Dann kann jede Abfrage Änderungen übernehmen, und Änderungen auf der PowerChute-Seite überschreibt das nächste automatische Schreiben. Nach jedem Schreiben prüft die Integration die gespeicherten Werte.
- **Fehlgeschlagenes Schreiben**: Mit aktivem automatischem Schreiben wiederholt die Integration den Versuch bei der ersten Abfrage nach Ablauf der Wartezeit. Die Wartezeit beträgt mindestens 30 Sekunden und verdoppelt sich danach bis höchstens 10 Minuten. Bei jedem Versuch wird die Grenze mit den dann aktuellen Werten neu berechnet. Eine Grenze außerhalb von 120 bis 480 Sekunden wird nie geschrieben.
- **Messung der Herunterfahrzeit des Betriebssystems**: Unter Home Assistant OS werden die zeitgestempelten Host-Logs des vorherigen Boots über den Supervisor ausgewertet. Sonst ein Ping-Ziel setzen und **Betriebssystem-Abschaltzeit messen** nutzen (Ping bis unerreichbar — nur Untergrenze). Eine geführte Messung kann ohne Supervisor nicht abgeschlossen werden. Der Diagnose-Sensor **Gemessene Betriebssystem-Abschaltzeit** zeigt den gespeicherten Wert. Mit **Aus Messung** in der Option wird er für Empfehlung und automatisches Schreiben genutzt.
- Dienst `start_os_shutdown_measurement` (nur für Administratoren): startet auf Home Assistant OS eine geführte Messung oder pinged das konfigurierte Ziel bis unerreichbar. Ohne Supervisor ist ein Ping-Ziel erforderlich. Der Button **Betriebssystem-Abschaltzeit messen** tut dasselbe für Nutzer mit Entitätssteuerung.
- Dienst `apply_recommended_shutdown_settings`: schreibt sofort den Modus „Laufzeitgrenze“, die Laufzeitgrenze, die Herunterfahrzeit, die Befehlsdatei und die Option, die USV abzuschalten, ohne automatisches Schreiben zu aktivieren. Er verweigert das Schreiben, wenn die Herunterfahrzeit geraten wäre. Vorher liest er die Werte des Geräts neu, danach liest er die Seite erneut und prüft die gespeicherten Werte. Den Dienst können nur Administratoren aufrufen.
- Dienst `run_command_file_test` (nur für Administratoren): führt die auf der PowerChute-Seite ausgewählte Befehlsdatei einmal aus. Fährt die Datei den Host herunter, wird er wirklich heruntergefahren. Der Button **Befehlsdatei-Test starten** tut dasselbe. Die Sensoren **Letzter Befehlsdatei-Test** und **Ergebnis letzter Befehlsdatei-Test** zeigen den letzten erfolgreichen Lauf. Jeder Benutzer, der die Entitäten steuern darf, kann diesen Button drücken. Gib die Steuerung der PowerChute-Entitäten deshalb nur Benutzern, denen du ein Herunterfahren des Hosts zutraust.
- Optionen (öffne den Eintrag und wähle **Konfigurieren**): automatisches Schreiben (Standard aus), Sicherheitszuschlag (Standard 180 s, 60 bis 240 s), Zeit für das Herunterfahren des Betriebssystems (Standard: vom Gerät übernehmen; oder **Aus Messung**; oder fest 60, 120, 180 oder 240 s), USV nach dem Herunterfahren abschalten (Standard an), Befehlsdatei (Standard `host-shutdown.cmd`), optionales Ping-Ziel für die Betriebssystem-Abschaltzeit-Messung, Intervall des Batterie-Selbsttests (Standard 30 Tage, 1 bis 365).
- Die Schalter **Berechnete Herunterfahr-Einstellungen automatisch schreiben**, **USV nach dem Herunterfahren des Betriebssystems abschalten** und **Geplante Batterie-Selbsttests ausführen**, die Zahl-Entitäten **Sicherheitszuschlag** und **Intervall des Batterie-Selbsttests** sowie die Auswahl **Angenommene Herunterfahrzeit des Betriebssystems (Einstellung)** gibt es auch als Entitäten in der Kategorie Konfiguration. **Befehlsdatei** und **Ping-Ziel für Betriebssystem-Abschaltzeit-Messung** sind nur im Options-Flow (Admin). Eine Änderung an einer Options-Entität lädt die Integration neu und berechnet die Einstellungen neu.

## Datenaktualisierung

Die Integration liest die PowerChute-Seiten alle 60 Sekunden. Durch diese Anfragen bleibt die eigene Anmeldesitzung
aktiv. Beendet PowerChute die Sitzung, meldet sich die Integration automatisch erneut an. Ist PowerChute nicht
erreichbar, zeigen die Sensoren bis zur nächsten erfolgreichen Aktualisierung „nicht verfügbar“ an.

## Einrichtung

1. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen** und wähle **PowerChute**.
2. Gib den Host (Hostname, IP oder PowerChute-URL — Schema/Pfad werden entfernt), den Port (`6547`) und ein PowerChute-Benutzerkonto ein.
3. Lass **HTTPS-Zertifikat prüfen** nur aktiviert, wenn PowerChute ein vertrauenswürdiges Zertifikat hat.
   PowerChute nutzt standardmäßig ein selbstsigniertes Zertifikat, deshalb muss die Option meist deaktiviert werden.

Schlägt die Anmeldung später fehl (zum Beispiel nach einer Passwortänderung), fragt Home Assistant nach dem neuen Passwort.
Um Port, Konto oder die Zertifikatsprüfung später zu ändern, öffne den Eintrag und wähle **Neu konfigurieren**.
Der Host lässt sich dort nicht ändern; für einen anderen Host richte einen neuen Eintrag ein. Die Integration muss
dafür nicht entfernt und neu hinzugefügt werden.

## Automatisierungsbeispiel

Benachrichtigung, wenn die Batterie-Ladung unter 50 % fällt:

```yaml
automation:
  - alias: "USV-Akku niedrig"
    triggers:
      - trigger: numeric_state
        # Beispiel für das Gerät „PowerChute Back-UPS XS 700U“. Prüfe die Entitäts-ID deiner USV
        # unter Einstellungen → Geräte & Dienste → Entitäten.
        entity_id: sensor.powerchute_back_ups_xs_700u_battery_charge
        below: 50
    actions:
      - action: notify.mobile_app_handy
        data:
          message: "USV-Akku unter 50 %"
```

Ersetze `notify.mobile_app_handy` durch deinen eigenen Benachrichtigungsdienst.

## Unterstützte Geräte

<!-- supported-devices:start -->
USV-Geräte, die über **PowerChute Serial Shutdown** verwaltet werden (bekannte Agent-Versionen: 1.6.x).

| Hersteller | Modell | Agent-Version | USV-Firmware | Hardware | Ergebnis | Hinweise |
|---|---|---|---|---|---|---|
| APC | Back-UPS XS 700U | 1.6.x | — | — | funktioniert | — |

Weitere funktionierende Modelle bitte über das Issue-Formular **Tested device** melden. Neue Meldungen werden automatisch in diese Liste übernommen.
<!-- supported-devices:end -->


## Voraussetzungen

- Home Assistant 2026.12.0 oder neuer
- PowerChute Serial Shutdown ist von Home Assistant aus erreichbar (Standardport `6547`)
- Ein PowerChute-Benutzerkonto

## Installation

1. In HACS nach **PowerChute** suchen und aus dem Standardkatalog installieren.
2. Home Assistant neu starten.
3. Die Integration unter **Einstellungen → Geräte & Dienste** einrichten, wie unter Einrichtung beschrieben.

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=powerchute)

Falls die Integration noch nicht gelistet ist (oder du dieses Repo bevorzugst), füge dieses Repository in HACS als benutzerdefiniertes Repository hinzu (Kategorie: Integration), installiere dann **PowerChute** und starte neu.

## Diagnose

Die Diagnosedatei lädst du auf der Seite der Integration herunter. Sie enthält die Einstellungen des Eintrags und die
zuletzt von PowerChute gelesenen Werte. Host, Benutzername, Passwort und Seriennummer werden vor dem Speichern entfernt.

## Fehlerbehebung

| Problem | Was du prüfen solltest |
|---|---|
| Keine Verbindung | Host und Port stimmen, PowerChute läuft und die Firewall lässt Port 6547 zu. |
| Anmeldung fehlgeschlagen | Benutzername und Passwort stimmen. Melde dich mit demselben Konto an der PowerChute-Weboberfläche an. |
| Zertifikatsfehler | Deaktiviere **HTTPS-Zertifikat prüfen** unter „Neu konfigurieren“, außer PowerChute hat ein vertrauenswürdiges Zertifikat. |
| Sensoren nicht verfügbar | Home Assistant protokolliert einen Hinweis, sobald die Verbindung verloren geht. Prüfe, ob PowerChute erreichbar ist. |
| Ein Wert fehlt | Die USV meldet diesen Wert nicht an PowerChute. |
| Werte fehlen nach einem PowerChute-Update | Der Seitenaufbau der Weboberfläche hat sich möglicherweise geändert. Melde das mit der Diagnosedatei. |

## Entfernen

1. Öffne **Einstellungen → Geräte & Dienste → PowerChute**, wähle den Eintrag und dann **Löschen**.
2. Optional: Deinstalliere die Integration in HACS und starte Home Assistant neu.

Beim Löschen des Eintrags werden das Gerät und seine Sensoren entfernt. Das gespeicherte Passwort wird ebenfalls gelöscht.

## Sicherheitshinweise

- Die Integration speichert das Passwort im Konfigurationseintrag von Home Assistant. Passwörter werden nie protokolliert.
- Nutze ein eigenes PowerChute-Konto mit einem starken Passwort.
- Wenn du die Zertifikatsprüfung deaktivierst, fällt der Schutz gegen Man-in-the-Middle-Angriffe weg. Tu das nur in deinem eigenen Netzwerk.

## Einschränkungen

- Schreibt die Herunterfahr-Einstellungen am Gerät: wenn automatisches Schreiben aktiv ist und das Gerät von den berechneten Werten abweicht, und beim Dienstaufruf `apply_recommended_shutdown_settings`. Die Optionen schreibt sie in ihre eigene Konfiguration, wenn du die Entitäten oder die Optionen änderst. Daneben startet sie den Batterie-Selbsttest (Seite Diagnose), den Befehlsdatei-Test und die Betriebssystem-Abschaltzeit-Messung (geführt/Ping), über die Dienste und die Buttons. Keine anderen Steuerbefehle.
- Die Statustexte (zum Beispiel „Unbekannt, Überlastet“) richten sich nach der Sprache der PowerChute-Weboberfläche.
- Die Integration liest die HTML-Seiten der Weboberfläche. Ein PowerChute-Update kann den Seitenaufbau ändern.
- Gerätedaten werden über die deutschen und englischen Bezeichnungen der Weboberfläche erkannt. Andere Sprachen werden nicht erkannt.
- Nicht lesbar über PowerChute (Back-UPS XS 700U): Batterie-Grenzwerte (10 %/50 %), Batterietyp, Batterie-Nennspannung, Netz-Nennspannung, Nennleistung, Alarmtext, Timer und USB-Kennungen. PowerChute zeigt nur Werte, die die USV meldet. SNMP ist für Back-UPS nicht verfügbar. Diese Werte sind nur über USB-HID erreichbar.
- Keine automatische Erkennung: Die Integration wird über die Host-Adresse hinzugefügt.

## Buy me a coffee

Gefällt dir diese Integration? Dann lade mich gerne auf einen Kaffee ein! ☕ Deine Unterstützung hilft mir dabei, weiter an coolen Features zu arbeiten.

[![Buy Me A Coffee](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=rosch100&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/rosch100)

## Lizenz

Apache License 2.0, siehe [LICENSE](LICENSE).
