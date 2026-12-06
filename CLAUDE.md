# Hinweise für Claude (Lichtung TV)

## Arbeitsablauf: Änderungen immer in `main` (ausdrücklicher Wunsch des Besitzers)

Der Fernseher holt Updates aus `main`. Darum gilt für **jede** Änderung, ohne erneut zu fragen:

1. Auf dem Arbeits-Branch der Sitzung entwickeln, committen und pushen.
2. Testen (siehe unten). Nur wenn die Tests grün sind bzw. Fehler nachweislich schon vorher da waren.
3. Den Arbeits-Branch **automatisch in `main` mergen** und `main` pushen
   (`git fetch origin main`, dann Fast-Forward oder normaler Merge – niemals Force-Push auf `main`).
4. **`main` danach noch einmal komplett durchtesten** (frischer Checkout von `origin/main`).
5. Dem Besitzer kurz melden: was drin ist, Testergebnis, dass das Update gezogen werden kann.

Kein Pull Request nötig – direkt mergen ist erlaubt und gewünscht.
Der alte Branch `v2` ist eine getrennte, veraltete Vorgeschichte: nicht mergen.

## Tests

```sh
python3 tests/test_server.py                      # Dienst/API (läuft auch in der CI vor jedem ISO-Bau)
# Oberfläche: Dienst mit leerem Datenordner starten, dann
LICHTUNG_DATA=/tmp/lichtung-test python3 server/lichtung_server.py &
python3 tests/ui_test.py                          # Chrome unter /usr/bin/google-chrome, pip install playwright
python3 tests/ui_test_v2.py                       # nach ui_test.py (braucht die erledigte Einrichtung)
python3 tests/contrast_test.py                    # Lesbarkeit in allen Designs (Dienst muss laufen)
python3 tests/extension_test.py                   # Brave-Erweiterung in Chrome (ohne Internet)
python3 tests/overlay_test.py                     # Zurück-Knopf unter headless sway
#   braucht: apt-get install sway grim python3-gi python3-gi-cairo gir1.2-gtklayershell-0.1
#   (GTK-Python-Module gehören zu /usr/bin/python3.12 – der Test findet es selbst)
```

In der Cloud-Umgebung schlagen in `ui_test.py` 4 Tests immer fehl, weil es dort kein Ton-Gerät
und kein Internet-Video gibt: „Ton-Ausgänge werden gelistet“, „Player spielt das Video“,
„Weiterschauen merkt Mediathek-Sendung“, „Live-TV: Esc → Startseite“. Das ist kein Fehler im Code
(geprüft gegen den alten Stand) – alle anderen müssen grün sein.

## Sonstiges

- Antworten und Texte auf Deutsch, für Laien verständlich.
- Bildschirmfotos der Tests (/tmp/shots) auch wirklich ANSEHEN – grüne Tests allein haben schon
  leere Symbole übersehen.
- Brave-Erweiterung: bei Änderungen die Version in `brave-extension/manifest.json` erhöhen
  (sie lädt sich dann auf dem Fernseher selbst neu).
