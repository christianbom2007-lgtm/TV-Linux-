#!/usr/bin/env python3
"""Lichtung TV – Zurück-Knopf ÜBER dem Bild.

Im YouTube-Kinofenster (Brave ohne Adressleiste) gibt es keinen Zurück-Knopf von Brave.
Dieses kleine Programm zeichnet ihn als eigene Ebene von sway ("layer shell", wie die
Lautstärke-Anzeige) – über jedem Fenster, ganz unabhängig von Brave und YouTube.

Zwei Erscheinungsbilder (der Lichtung-Dienst entscheidet per GET /api/overlay):
  full    → Übersicht, Suche, Pause: „‹ Zurück   ⌂ Startseite“ mit Text
  compact → Video läuft / Vollbild: nach einem Tastendruck kurz zwei kleine,
            durchsichtige Symbole ohne Text – das Bild bleibt frei
Klick „Zurück“ → /api/key back (eine Seite zurück, auf der ersten Seite → Startseite)
Klick „Start“  → /api/key home
Der Knopf nimmt nie den Tastatur-Fokus – Fernbedienung und Tastatur bleiben bei der Seite.
"""
import json
import math
import os
import threading
import time
import urllib.request

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

try:                       # zum Zeichnen der Symbole (Paket python3-gi-cairo)
    import cairo           # noqa: F401
    gi.require_foreign("cairo")
    CAIRO = True
except Exception:          # fehlt es, Symbole als Schriftzeichen – nie leere Kreise
    CAIRO = False

BASE = os.environ.get("LICHTUNG_URL", "http://127.0.0.1:8770")   # andere Adresse nur für Tests
INK = (0.937, 0.914, 0.875)          # #efe9df – gleiche Schriftfarbe wie die Lichtung-Oberfläche


def call(method, path, body=None, timeout=3):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


def press(key):
    threading.Thread(target=lambda: _safe(lambda: call("POST", "/api/key", {"key": key})), daemon=True).start()


class Icon(Gtk.DrawingArea):
    """Symbol als Linie gezeichnet (wie in der Oberfläche): 'back' = Pfeil, 'home' = Haus."""

    def __init__(self, kind, size):
        super().__init__()
        self.kind = kind
        self.set_size_request(size, size)
        self.connect("draw", self.draw)

    def draw(self, _w, cr):
        s = self.get_allocated_width()
        ctx = self.get_style_context()
        col = ctx.get_color(ctx.get_state())
        cr.set_source_rgba(col.red, col.green, col.blue, col.alpha)
        cr.set_line_width(max(1.6, s * 0.1))
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        k = s / 24.0
        if self.kind == "back":
            cr.move_to(15 * k, 5 * k); cr.line_to(8 * k, 12 * k); cr.line_to(15 * k, 19 * k)
        else:
            cr.move_to(4 * k, 11 * k); cr.line_to(12 * k, 4.5 * k); cr.line_to(20 * k, 11 * k)
            cr.move_to(6 * k, 9.5 * k); cr.line_to(6 * k, 19.5 * k); cr.line_to(18 * k, 19.5 * k); cr.line_to(18 * k, 9.5 * k)
            cr.move_to(10 * k, 19.5 * k); cr.line_to(10 * k, 14.5 * k); cr.line_to(14 * k, 14.5 * k); cr.line_to(14 * k, 19.5 * k)
        cr.stroke()
        return False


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
            h = Gdk.Display.get_default().get_monitor(0).get_geometry().height or h
        except Exception:
            pass
        self.h = h
        fs = max(13, round(h * 0.019))            # Schrift: wie die Oberfläche (≈ 1.9 % Bildhöhe)
        self.fs = fs
        css = Gtk.CssProvider()
        css.load_from_data(("""
            window { background: transparent; }
            button {
              background: rgba(16,18,17,0.80); color: rgb(239,233,223);
              border: 1px solid rgba(239,233,223,0.14); border-radius: 999px;
              padding: %(py)dpx %(px)dpx %(py)dpx %(pxl)dpx; font: 600 %(fs)dpx sans-serif;
              box-shadow: none; text-shadow: none; -gtk-icon-shadow: none;
              min-height: 0; min-width: 0;
              transition: background 150ms ease, color 150ms ease;
            }
            button label { padding-left: %(gap)dpx; }
            button:hover, button:active { background: rgb(239,233,223); color: rgb(11,13,12); border-color: rgb(239,233,223); }
            /* klein beim Video: nur Symbol, rund, durchsichtig */
            .compact button { background: rgba(10,12,11,0.42); border-color: rgba(239,233,223,0.12);
              color: rgba(239,233,223,0.9); padding: %(cp)dpx; }
            .glyph { font-weight: 700; }
            .compact button:hover { background: rgba(239,233,223,0.9); color: rgb(11,13,12); }
        """ % {"fs": fs, "py": round(fs * .55), "px": round(fs * 1.15), "pxl": round(fs * .85),
               "gap": round(fs * .45), "cp": round(fs * .5)}).encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.set_app_paintable(True)

        self.box = Gtk.Box(spacing=round(fs * .55))
        self.buttons = []
        for kind, text, key in (("back", "Zurück", "back"), ("home", "Startseite", "home")):
            b = Gtk.Button()
            b.set_can_focus(False)
            b.set_relief(Gtk.ReliefStyle.NONE)
            inner = Gtk.Box()
            if CAIRO:
                icon = Icon(kind, round(fs * 1.15))
            else:
                icon = Gtk.Label(label="‹" if kind == "back" else "⌂")
                icon.get_style_context().add_class("glyph")
                icon.set_size_request(round(fs * 1.25), round(fs * 1.25))
            icon.set_valign(Gtk.Align.CENTER)
            label = Gtk.Label(label=text)
            inner.pack_start(icon, False, False, 0)
            inner.pack_start(label, False, False, 0)
            b.add(inner)
            b.connect("clicked", lambda *_a, k=key: press(k))
            self.box.pack_start(b, False, False, 0)
            self.buttons.append((b, icon, label))
        self.add(self.box)
        self.box.show_all()
        self.mode = "hidden"
        self.fade = None
        self.set_mode("full", force=True)
        self.hide()
        self.mode = "hidden"

    def set_mode(self, mode, force=False):
        """mode: hidden | compact | full"""
        if mode == self.mode and not force:
            return False
        old, self.mode = self.mode, mode
        if mode == "hidden":
            self.animate(0.0, then_hide=True)
            return False
        compact = mode == "compact"
        m = round(self.h * (0.022 if compact else 0.028))
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, m)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, m)
        ctx = self.box.get_style_context()
        (ctx.add_class if compact else ctx.remove_class)("compact")
        for _b, icon, label in self.buttons:
            label.set_visible(not compact)
            if CAIRO:
                icon.set_size_request(*(2 * [round(self.fs * (1.25 if compact else 1.15))]))
        if old == "hidden" or force:
            self.set_opacity(0.0)
            self.show()
        self.resize(1, 1)        # nach dem Umschalten auf die neue (kleinere) Größe schrumpfen
        self.animate(0.85 if compact else 1.0)
        return False

    def animate(self, target, then_hide=False):
        """Sanft ein-/ausblenden (≈ 200 ms)."""
        if self.fade:
            GLib.source_remove(self.fade)
        start, t0 = self.get_opacity(), time.monotonic()

        def step():
            p = min(1.0, (time.monotonic() - t0) / 0.2)
            e = 1 - math.pow(1 - p, 3)
            self.set_opacity(start + (target - start) * e)
            if p >= 1:
                self.fade = None
                if then_hide:
                    self.hide()       # versteckt = keine Fläche, Klicks gehen ans Video
                return False
            return True
        self.fade = GLib.timeout_add(16, step)


def poll(win):
    fails = 0
    while True:
        st = _safe(lambda: call("GET", "/api/overlay", timeout=2))
        if st is None:
            fails += 1
            mode = "hidden"
        else:
            fails = 0
            mode = st.get("mode") or ("full" if st.get("show") else "hidden")
        GLib.idle_add(win.set_mode, mode)
        time.sleep(0.4 if fails < 5 else 3)


def main():
    win = Overlay()
    threading.Thread(target=poll, args=(win,), daemon=True).start()
    Gtk.main()


if __name__ == "__main__":
    main()
