#!/usr/bin/env python3
"""Lichtung TV – Zurück-Knopf ÜBER dem Bild.

Im YouTube-Kinofenster (Brave ohne Adressleiste) gibt es keinen Zurück-Knopf von Brave.
Bisher kam der Knopf nur aus der Brave-Erweiterung – lädt Brave sie nicht oder versteckt
YouTube ihn, sah man nichts. Dieses kleine Programm zeichnet den Knopf als eigene
Ebene von sway ("layer shell", wie die Lautstärke-Anzeige) – über jedem Fenster,
ganz unabhängig von Brave und YouTube.

Wann er sichtbar ist, entscheidet der Lichtung-Dienst (GET /api/overlay):
nur im Kinofenster; während ein Video läuft nur kurz nach einer Eingabe.
Klick „Zurück“  → /api/key back  (eine Seite zurück, auf der ersten Seite → Startseite)
Klick „Start“   → /api/key home
Der Knopf nimmt nie den Tastatur-Fokus – Fernbedienung und Tastatur bleiben bei YouTube.
"""
import json
import threading
import time
import urllib.request

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

BASE = "http://127.0.0.1:8770"


def call(method, path, body=None, timeout=3):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def press(key):
    threading.Thread(target=lambda: _safe(lambda: call("POST", "/api/key", {"key": key})), daemon=True).start()


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


class Overlay(Gtk.Window):
    def __init__(self):
        super().__init__()
        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "lichtung-zurueck")
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)   # auch über Vollbild-Fenstern
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(self, -1)                   # schiebt nichts zur Seite
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)

        h = 1080
        try:
            mon = Gdk.Display.get_default().get_monitor(0)
            h = mon.get_geometry().height or h
        except Exception:
            pass
        m = int(h * 0.025)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, m)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, m)

        fs = max(14, int(h * 0.024))
        css = Gtk.CssProvider()
        css.load_from_data(("""
            window { background: transparent; }
            button {
              background: rgba(10,12,11,0.86); color: #efe9df;
              border: 1px solid rgba(239,233,223,0.22); border-radius: 999px;
              padding: %dpx %dpx; font: 600 %dpx sans-serif;
              box-shadow: none; text-shadow: none; -gtk-icon-shadow: none;
            }
            button:hover, button:active { background: #efe9df; color: #0b0d0c; }
        """ % (int(fs * 0.45), int(fs * 0.95), fs)).encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # Durchsichtiger Hintergrund
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.set_app_paintable(True)

        box = Gtk.Box(spacing=int(fs * 0.5))
        back = Gtk.Button(label="‹  Zurück")
        home = Gtk.Button(label="⌂  Startseite")
        for b in (back, home):
            b.set_can_focus(False)
            b.set_relief(Gtk.ReliefStyle.NONE)
        back.connect("clicked", lambda *_: press("back"))
        home.connect("clicked", lambda *_: press("home"))
        box.pack_start(back, False, False, 0)
        box.pack_start(home, False, False, 0)
        self.add(box)
        box.show_all()
        self.visible_now = False

    def set_shown(self, show):
        if show == self.visible_now:
            return False
        self.visible_now = show
        if show:
            self.show()
        else:
            self.hide()       # versteckt = keine Fläche, Klicks gehen ans Video
        return False


def poll(win):
    fails = 0
    while True:
        st = _safe(lambda: call("GET", "/api/overlay", timeout=2))
        if st is None:
            fails += 1
            show = False
        else:
            fails = 0
            show = bool(st.get("show"))
        GLib.idle_add(win.set_shown, show)
        time.sleep(0.6 if fails < 5 else 3)


def main():
    win = Overlay()
    threading.Thread(target=poll, args=(win,), daemon=True).start()
    Gtk.main()


if __name__ == "__main__":
    main()
