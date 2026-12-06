#!/usr/bin/env python3
"""Test für den Zurück-Knopf über dem Bild (system/lichtung-overlay.py) unter echtem sway.
Startet sway ohne Bildschirm (headless), ein rotes Vollbild-Fenster als „Video“ und einen
Schein-Dienst, der die Modi hidden / full / compact vorgibt. Prüft per Bildschirmfoto:
  - full:    Knopf mit Text oben links, über dem Vollbild-Fenster
  - compact: nur zwei kleine Symbole – deutlich kleiner, Bild weitgehend frei
  - hidden:  nichts zu sehen
Braucht: sway, grim, python3-gi, gir1.2-gtklayershell-0.1, python3-pil.
Ohne diese Programme wird der Test übersprungen (Ergebnis „übersprungen“, kein Fehler)."""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
OVERLAY = os.path.join(HERE, "..", "system", "lichtung-overlay.py")
PY = next((p for p in ("/usr/bin/python3.12", "/usr/bin/python3") if os.path.exists(p)), "python3")
SHOTS = os.environ.get("SHOTS", "/tmp/shots")
results = []


def check(name, cond, info=""):
    results.append(bool(cond)); print(("OK  " if cond else "FAIL"), name, info, flush=True)


def have_gi():
    return subprocess.run([PY, "-c", "import gi; gi.require_version('Gtk','3.0'); gi.require_version('GtkLayerShell','0.1')"],
                          capture_output=True).returncode == 0


def main():
    if not (shutil.which("sway") and shutil.which("grim") and have_gi()):
        print("übersprungen: sway/grim/GtkLayerShell fehlen"); return 0
    from PIL import Image
    os.makedirs(SHOTS, exist_ok=True)
    state = {"mode": "full"}
    posts = []

    class H(http.server.BaseHTTPRequestHandler):
        def _j(self, o):
            b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self): self._j({"show": state["mode"] != "hidden", "mode": state["mode"]})
        def do_POST(self):
            posts.append(self.rfile.read(int(self.headers.get("Content-Length", 0)))); self._j({"ok": True})
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    rt = tempfile.mkdtemp(); os.chmod(rt, 0o700)
    conf = os.path.join(rt, "sway.conf")
    open(conf, "w").write('output * bg #000000 solid_color\ndefault_border none\nfor_window [title="VIDEO"] fullscreen enable\n')
    env = dict(os.environ, XDG_RUNTIME_DIR=rt, WLR_BACKENDS="headless", WLR_LIBINPUT_NO_DEVICES="1", WLR_RENDERER="pixman")
    env.pop("WAYLAND_DISPLAY", None); env.pop("SWAYSOCK", None)
    sway = subprocess.Popen(["sway", "-c", conf], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs = [sway]
    try:
        for _ in range(50):
            socks = [f for f in os.listdir(rt) if f.startswith("sway-ipc")]
            if socks and any(f.startswith("wayland-") and not f.endswith(".lock") for f in os.listdir(rt)): break
            time.sleep(0.1)
        disp = sorted(f for f in os.listdir(rt) if f.startswith("wayland-") and not f.endswith(".lock"))[0]
        env.update(SWAYSOCK=os.path.join(rt, socks[0]), WAYLAND_DISPLAY=disp, GDK_BACKEND="wayland",
                   LICHTUNG_URL="http://127.0.0.1:%d" % srv.server_port)
        subprocess.run(["swaymsg", "output", "*", "mode", "1920x1080"], env=env, capture_output=True)
        video = ("import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk\n"
                 "w=Gtk.Window(title='VIDEO'); c=Gtk.CssProvider(); c.load_from_data(b'window{background:#c83232;}')\n"
                 "Gtk.StyleContext.add_provider_for_screen(w.get_screen(),c,800); w.show_all(); Gtk.main()")
        procs.append(subprocess.Popen([PY, "-c", video], env=env, stderr=subprocess.DEVNULL)); time.sleep(1.5)
        procs.append(subprocess.Popen([PY, OVERLAY], env=env, stderr=subprocess.PIPE)); time.sleep(2)

        def shot(name):
            f = os.path.join(SHOTS, "overlay_%s.png" % name)
            subprocess.run(["grim", f], env=env, check=True)
            return Image.open(f).convert("RGB")

        def light_px(im):
            """Helle Pixel (Schrift/Symbol in Lichtung-Weiß)."""
            px = im.load(); w, h = im.size
            return sum(1 for y in range(h) for x in range(w) if min(px[x, y]) > 170)

        def box(im):
            """Umriss aller Pixel, die nicht „Video-Rot“ sind (= der Knopf)."""
            w, h = im.size; px = im.load(); xs, ys = [], []
            for y in range(0, h // 4, 2):
                for x in range(0, w // 2, 2):
                    r, g, b = px[x, y]
                    if abs(r - 200) + abs(g - 50) + abs(b - 50) > 40: xs.append(x); ys.append(y)
            return (min(xs), min(ys), max(xs), max(ys)) if xs else None

        full = box(shot("full"))
        check("full: Knopf oben links über dem Vollbild-Fenster", full and full[0] < 120 and full[1] < 120, str(full))
        lightf = light_px(shot("full").crop(full)) if full else 0
        check("full: Text und Symbole sichtbar", lightf > 400, "%d helle Pixel" % lightf)
        check("full: breit genug für Text (Zurück + Startseite)", full and full[2] - full[0] > 300, str(full))

        state["mode"] = "compact"; time.sleep(1.2)
        comp = box(shot("compact"))
        check("compact: sichtbar, oben links", comp and comp[0] < 120 and comp[1] < 120, str(comp))
        check("compact: viel kleiner (nur Symbole, kein Text)", comp and full and (comp[2] - comp[0]) < (full[2] - full[0]) * 0.45, str(comp))
        light = light_px(shot("compact").crop(comp)) if comp else 0
        check("compact: Symbole sind wirklich gezeichnet (nicht nur leere Kreise)", light > 40, "%d helle Pixel" % light)
        check("compact: kleiner als 3 % des Bildes", comp and (comp[2] - comp[0]) * (comp[3] - comp[1]) < 1920 * 1080 * 0.03)

        state["mode"] = "hidden"; time.sleep(1.2)
        check("hidden: nichts zu sehen", box(shot("hidden")) is None)

        state["mode"] = "full"; time.sleep(1.2)
        check("full: kommt wieder", box(shot("full2")) is not None)
        check("Overlay läuft noch (kein Absturz)", procs[-1].poll() is None)
    finally:
        for p in reversed(procs):
            p.terminate()
        srv.shutdown()
    print("\nERGEBNIS: %d/%d bestanden" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
