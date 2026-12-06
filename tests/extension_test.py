#!/usr/bin/env python3
"""Test der Brave-Erweiterung (brave-extension/) in echtem Chrome mit Kinofenster (--app).
Kein Internet nötig: YouTube & Co. werden durch kleine Testseiten mit laufendem Video ersetzt,
der Lichtung-Dienst durch einen Schein-Dienst.
Prüft:
  - Video läuft → Dienst erfährt "läuft" (sonst stünde der große Zurück-Knopf im Film)
  - ein Hintergrund-Tab ohne Video "überstimmt" das laufende Video nicht
  - Video in einem eingebetteten Player-Rahmen (iframe, z. B. arte/ZDF) zählt auch
  - Leiste in der Seite: beim Video nur kleine Symbole, ohne Video mit Text
  - läuft der Zurück-Knopf über dem Bild (Overlay), zeigt die Seite keinen zweiten
  - Lüfter leiser: YouTube bekommt „VP9/AV1 geht nicht“ → schickt H.264 (Grafikchip statt Prozessor)
Braucht: pip install playwright, Chrome unter /usr/bin/google-chrome (oder CHROME=…)."""
import asyncio, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.abspath(os.path.join(HERE, "..", "brave-extension"))
CHROME = os.environ.get("CHROME", "/usr/bin/google-chrome")
SHOTS = os.environ.get("SHOTS", "/tmp/shots")
results = []

VID = """<video id=v autoplay playsinline style="width:900px;height:500px;background:#333"></video><script>
const c=document.createElement('canvas');c.width=320;c.height=180;const x=c.getContext('2d');let i=0;
setInterval(()=>{x.fillStyle='hsl('+(i++*5%360)+',60%,40%)';x.fillRect(0,0,320,180)},40);
const v=document.getElementById('v');v.srcObject=c.captureStream(25);v.muted=false;v.volume=1;v.play();</script>"""


def check(name, cond, info=""):
    results.append(bool(cond)); print(("OK  " if cond else "FAIL"), name, info, flush=True)


async def bar_state(page):
    """Zustand der Leiste (geschlossenes Shadow-DOM → von außen nur über Maße/Bild prüfbar)."""
    return await page.evaluate("""() => { const h = document.querySelector('lichtung-bar');
        if (!h) return null; return { connected: h.isConnected }; }""")


async def run(overlay):
    from playwright.async_api import async_playwright
    posts = []
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            tempfile.mkdtemp(), executable_path=CHROME, headless=True,
            ignore_default_args=["--disable-extensions"], viewport={"width": 1280, "height": 720},
            args=["--headless=new", "--no-sandbox", "--load-extension=" + EXT, "--disable-extensions-except=" + EXT,
                  "--autoplay-policy=no-user-gesture-required", "--app=https://www.youtube.com/watch?v=abcdefghijk"])

        async def svc(route):
            req = route.request
            if "/api/activity" in req.url:
                posts.append(json.loads(req.post_data or "{}"))
            await route.fulfill(content_type="application/json", body=json.dumps({"ok": True, "overlay": overlay, "ytH264": not overlay, "ytCinema": True}))
        await ctx.route("http://127.0.0.1:8770/**", svc)
        page_html = lambda body: (lambda r: r.fulfill(content_type="text/html; charset=utf-8", body='<meta charset="utf-8">' + body))
        await ctx.route("https://www.youtube.com/watch**", page_html('<body style="margin:0;background:#111">' + VID + "</body>"))
        await ctx.route("https://www.youtube.com/", page_html('<body style="background:#111;color:#fff"><h1>Übersicht</h1></body>'))
        await ctx.route("https://embed.example/**", page_html('<body style="margin:0">' + VID + "</body>"))
        await ctx.route("https://www.arte.tv/**", page_html('<body style="margin:0;background:#000"><iframe src="https://embed.example/p" style="width:1000px;height:560px;border:0"></iframe></body>'))
        await ctx.route("https://idle.example/**", page_html("<h1>ohne Video</h1>"))
        await asyncio.sleep(1.5)
        # Die Erweiterung hat ihre Einstellungen evtl. schon VOR dem Schein-Dienst geholt (z. B. vom
        # echten Lichtung-Dienst, falls der nebenbei läuft) und merkt sie sich 20 s → frisch holen lassen
        for sw in ctx.service_workers:
            try:
                await sw.evaluate("cfgAt = 0")
            except Exception:
                pass
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.bring_to_front(); await page.wait_for_timeout(4500)
        tag = "overlay" if overlay else "ohne_overlay"

        if not overlay:
            check("Erweiterung geladen (Leiste in der Seite)", await bar_state(page))
            check("Video läuft → Dienst erfährt 'läuft'", any(x.get("playing") for x in posts), json.dumps(posts[-2:]))

            before = len(posts)
            idle = await ctx.new_page(); await idle.goto("https://idle.example/"); await idle.wait_for_timeout(5000)
            after = posts[before:]
            check("Hintergrund-Tab ohne Video überstimmt nicht", after and all(x.get("playing") for x in after), json.dumps(after))
            await idle.close(); await page.bring_to_front()

            # Leiste beim Video: klein (nur Symbole). Breite über ein Bildschirmfoto messen.
            await page.mouse.move(300, 300); await page.mouse.move(330, 320); await page.wait_for_timeout(700)
            os.makedirs(SHOTS, exist_ok=True)
            await page.screenshot(path=os.path.join(SHOTS, "ext_video.png"))
            w_video = await bar_width(page)
            check("Leiste beim Video: nur kleine Symbole", 0 < w_video < 200, "%d px" % w_video)

            await page.goto("https://www.youtube.com/"); await page.wait_for_timeout(2500)
            await page.mouse.move(400, 300); await page.mouse.move(420, 330); await page.wait_for_timeout(700)
            await page.screenshot(path=os.path.join(SHOTS, "ext_uebersicht.png"))
            w_idle = await bar_width(page)
            check("Leiste ohne Video: mit Text (deutlich breiter als beim Video)", w_idle > w_video * 1.5, "%d px" % w_idle)

            # Lüfter leiser (ytH264 an): ab dem nächsten Laden lehnt die Seite VP9/AV1 ab, H.264 geht
            await page.goto("https://www.youtube.com/watch?v=abcdefghijk"); await page.wait_for_timeout(2500)
            codecs = await page.evaluate("""() => ({ vp9: MediaSource.isTypeSupported('video/webm; codecs="vp9"'),
                av1: MediaSource.isTypeSupported('video/mp4; codecs="av01.0.05M.08"'),
                h264: MediaSource.isTypeSupported('video/mp4; codecs="avc1.4d401f"') })""")
            check("Lüfter leiser: YouTube bekommt H.264 statt VP9/AV1", codecs == {"vp9": False, "av1": False, "h264": True}, json.dumps(codecs))
            posts.clear(); await page.goto("https://www.arte.tv/de/"); await page.wait_for_timeout(7000)
            check("Video im eingebetteten Rahmen (iframe) zählt als 'läuft'", any(x.get("playing") for x in posts), json.dumps(posts))
        else:
            await page.goto("https://www.youtube.com/"); await page.wait_for_timeout(3000)
            await page.mouse.move(400, 300); await page.mouse.move(420, 330); await page.wait_for_timeout(700)
            await page.screenshot(path=os.path.join(SHOTS, "ext_%s.png" % tag))
            check("Overlay läuft → kein zweiter Zurück-Knopf in der Seite", await bar_width(page) == 0)
            # ytH264 aus (Modus „Volle Leistung“): nach dem Neuladen wieder alle Formate
            await page.evaluate("localStorage.setItem('lichtungH264', '1')")      # war vorher „leise“
            await page.reload(); await page.wait_for_timeout(1500)
            before = await page.evaluate("""() => MediaSource.isTypeSupported('video/webm; codecs="vp9"')""")
            check("Ausgangslage: H.264-Sperre war aktiv", before is False, str(before))
            # warten, bis die Erweiterung die neue Einstellung („Volle Leistung“) in der Seite gespeichert hat
            await page.wait_for_function("localStorage.getItem('lichtungH264') === '0'", timeout=15000)
            await page.reload(); await page.wait_for_timeout(1500)
            vp9 = await page.evaluate("""() => MediaSource.isTypeSupported('video/webm; codecs="vp9"')""")
            check("„Volle Leistung“: YouTube darf wieder VP9", vp9 is True, str(vp9))
        await ctx.close()


async def bar_width(page):
    """Breite der sichtbaren Leiste unten links, gemessen am Bild (helle Ränder/Schrift)."""
    import io
    from PIL import Image
    im = Image.open(io.BytesIO(await page.screenshot())).convert("RGB")
    w, h = im.size; px = im.load(); xs = []
    for y in range(int(h * 0.75), h, 2):
        for x in range(0, int(w * 0.6), 2):
            if min(px[x, y]) > 150:
                xs.append(x)
    return (max(xs) - min(xs)) if xs else 0


async def main():
    if not os.path.exists(CHROME):
        print("übersprungen: Chrome fehlt (%s)" % CHROME); return 0
    await run(False)
    await run(True)
    print("\nERGEBNIS: %d/%d bestanden" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
