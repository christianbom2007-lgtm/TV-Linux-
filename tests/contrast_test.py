#!/usr/bin/env python3
"""Lesbarkeits-Test: In ALLEN Design-Paketen prüfen, ob Text auf Knöpfen, Wahl-Optionen,
Menüs und Kacheln genug Kontrast zum Hintergrund hat (WCAG-Kontrast ≥ 3 : 1, für große TV-Schrift).
Findet z. B. „dunkle Schrift auf dunklem Knopf“, wenn ein Design eine Grundfarbe überschreibt.
Voraussetzung wie ui_test.py: Dienst läuft auf :8770 (Einrichtung erledigt)."""
import asyncio, json, sys
from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8770"
MIN = 3.0
results = []

# Läuft im Browser: für jedes sichtbare Element mit eigenem Text Farbe + tatsächlichen Hintergrund bestimmen
PROBE = r"""(sel) => {
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); };
    return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const mix = (top, bot) => { const a = top[3]; return [0,1,2].map((i) => top[i] * a + bot[i] * (1 - a)).concat(1); };
  function bgOf(el) {           // Hintergrund von innen nach außen zusammensetzen
    const layers = [];
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') return null;   // Bild/Verlauf: nicht sicher messbar
      const c = parse(cs.backgroundColor); if (c && c[3] > 0) { layers.push(c); if (c[3] >= .98) break; }
    }
    let col = [11, 13, 12, 1];
    for (let i = layers.length - 1; i >= 0; i--) col = mix(layers[i], col);
    return col;
  }
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect(); if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.top > innerHeight) continue;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || +cs.opacity < .3) continue;
    const text = (el.innerText || '').trim(); if (!text) continue;
    const fg = parse(cs.color), bg = bgOf(el); if (!fg || !bg) continue;
    const f = mix(fg, bg), L1 = lum(f), L2 = lum(bg), ratio = (Math.max(L1, L2) + .05) / (Math.min(L1, L2) + .05);
    out.push({ text: text.slice(0, 30), cls: el.className, ratio: Math.round(ratio * 100) / 100 });
  }
  return out;
}"""
SEL = ".btn, .btn.primary, .icon-btn, .qbtn, .chip, .menu-list button, .s-nav button, .row-label, .field > label"


def check(name, cond, info=""):
    results.append(bool(cond)); print(("OK  " if cond else "FAIL"), name, info, flush=True)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 1920, "height": 1080})
        async def mocks(route):
            if not route.request.url.startswith(BASE): return await route.fulfill(body="")
            return await route.continue_()
        await ctx.route("**/*", mocks)
        pg = await ctx.new_page()
        await pg.goto(BASE + "/"); await pg.wait_for_timeout(1500)
        await pg.evaluate("chooseProfile(S.state.profiles.find(p=>p.isDefault)||S.state.profiles[0])"); await pg.wait_for_timeout(800)
        ids = await pg.evaluate("PACKAGES.map(p=>p.id)")
        for pid in ids:
            await pg.evaluate(f"applyPackage(PACKAGES.find(p=>p.id==='{pid}'))"); await pg.wait_for_timeout(500)
            bad = []
            # Startseite (Schnellknöpfe, Reihen-Titel)
            bad += [x for x in await pg.evaluate(PROBE, SEL) if x["ratio"] < MIN]
            # Einstellungen mit Wahl-Optionen (gewählte Option = .btn.primary) und markiertem Bereich
            await pg.evaluate("openSettings()"); await pg.wait_for_timeout(500)
            for sec in ("browser", "look", "saver"):
                await pg.evaluate(f"document.querySelector('.s-nav button[data-sec=\"{sec}\"]')?.click()"); await pg.wait_for_timeout(400)
                bad += [x for x in await pg.evaluate(PROBE, SEL) if x["ratio"] < MIN]
            await pg.keyboard.press("Escape"); await pg.wait_for_timeout(200)
            await pg.evaluate("typeof closeSettings==='function' ? closeSettings() : (typeof goHomeUi==='function' && goHomeUi())")
            await pg.wait_for_timeout(300)
            uniq = {(x["text"], x["cls"]): x for x in bad}.values()
            check(f"Lesbar im Design „{pid}“", not bad, "; ".join(f'„{x["text"]}“ ({x["cls"]}) {x["ratio"]}:1' for x in list(uniq)[:4]))
        await b.close()
    print("\nERGEBNIS: %d/%d bestanden" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
