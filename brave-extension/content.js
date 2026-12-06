/* Lichtung TV – läuft in jeder Webseite in Brave
 * ---------------------------------------------
 *  - meldet, ob gerade ein Video läuft (dann kein Bildschirmschoner)
 *  - Weiterschauen: Fortschritt melden und beim erneuten Öffnen fortsetzen
 *  - Gleiche Lautstärke: sanfter Kompressor für Videos (laute Werbung/Intros
 *    werden leiser, leise Stimmen lauter) – nur bei Videos, bei denen das
 *    technisch sicher geht (YouTube, Twitch & Co.)
 *  - YouTube: Kinomodus-Schalter am <html>, Qualität an youtube-main.js
 */
(() => {
  'use strict';
  const send = (m) => new Promise((res) => { try { chrome.runtime.sendMessage(m, (r) => { void chrome.runtime.lastError; res(r || {}); }); } catch (_) { res({}); } });
  if (window.top !== window) {
    // Eingebetteter Player (z. B. arte, ZDF, Vimeo im iframe): nur melden, ob hier ein Video läuft.
    // Früher lief das Skript in Rahmen gar nicht – solche Videos galten als "läuft nicht".
    let last = null;
    setInterval(() => {
      const p = Array.from(document.querySelectorAll('video')).some((v) => !v.paused && !v.ended && v.readyState > 2 && !v.muted && v.volume > 0
        && v.getBoundingClientRect().width * v.getBoundingClientRect().height > 40000);
      if (p !== last || p) { send({ type: 'activity', data: { playing: p, source: 'brave' } }); last = p; }
    }, 3000);
    return;
  }
  let cfg = {};
  send({ type: 'config' }).then((c) => { cfg = c || {}; youtube(); });

  /* ---------- Hinweis unten (Shadow-DOM, damit die Seite nichts verändert) ---------- */
  const host = document.createElement('lichtung-toast');
  const root = host.attachShadow({ mode: 'closed' });
  root.innerHTML = `<style>.t{position:fixed;left:50%;bottom:6vh;transform:translate(-50%,300%);opacity:0;z-index:2147483647;padding:1.4vh 2.6vh;border-radius:999px;background:rgba(14,17,16,.88);border:1px solid rgba(239,233,223,.14);color:#efe9df;font:1.8vh ui-monospace,monospace;transition:transform .35s,opacity .3s}.t.s{transform:translate(-50%,0);opacity:1}</style><div class="t"></div>`;
  let tT;
  const toast = (msg) => {
    if (!host.isConnected) (document.body || document.documentElement).appendChild(host);
    const t = root.querySelector('.t'); t.textContent = msg; t.classList.add('s');
    clearTimeout(tT); tT = setTimeout(() => t.classList.remove('s'), 3000);
  };

  /* ---------- Videos ---------- */
  const videos = () => Array.from(document.querySelectorAll('video'));
  function mainVideo() {
    let best = null, area = 0;
    for (const v of videos()) {
      const r = v.getBoundingClientRect(), a = r.width * r.height;
      if (a > area && v.duration) { best = v; area = a; }
    }
    return best;
  }
  // Zählt nur, was man wirklich schaut: hörbar und groß genug. Stumme Vorschau-Videos
  // (YouTube spielt auf der Startseite kleine Clips ab) blockieren sonst den Bildschirmschoner.
  const watched = (v) => {
    if (v.paused || v.ended || v.readyState <= 2 || v.muted || v.volume === 0) return false;
    const r = v.getBoundingClientRect();
    return r.width * r.height > innerWidth * innerHeight * 0.06 || document.pictureInPictureElement === v;
  };
  const playing = () => videos().some(watched);

  function meta() {
    const ms = navigator.mediaSession && navigator.mediaSession.metadata;
    let title = ms && ms.title ? ms.title : document.title;
    title = title.replace(/\s*[-|–]\s*(YouTube|ARD Mediathek|ZDFmediathek|ZDF|arte|Netflix|Prime Video|Disney\+|Twitch).*$/i, '').trim();
    let image = '';
    if (ms && ms.artwork && ms.artwork.length) image = ms.artwork[ms.artwork.length - 1].src;
    if (!image) image = document.querySelector('meta[property="og:image"]')?.content || '';
    return { title: title || location.hostname, image };
  }

  let lastReport = 0, lastPlaying = null, lastActivity = 0;
  setInterval(() => {
    const p = playing();
    if (p !== lastPlaying || Date.now() - lastActivity > 30000) {
      send({ type: 'activity', data: { playing: p, source: 'brave' } });
      lastPlaying = p; lastActivity = Date.now();
    }
    const v = mainVideo();
    if (!v || v.paused || !isFinite(v.duration) || v.duration < 120) return;
    if (Date.now() - lastReport < 10000) return;
    lastReport = Date.now();
    const m = meta();
    send({ type: 'progress', data: { url: location.href, title: m.title, image: m.image, site: location.hostname, time: v.currentTime, duration: v.duration } });
  }, 3000);

  // Fortsetzen an der gemerkten Stelle
  let resumeFor = null;
  async function checkResume() {
    if (resumeFor === location.href) return;
    resumeFor = location.href;
    if (/[?&#]t=\d/.test(location.href)) return;   // Link hat schon eine Startzeit
    const saved = await send({ type: 'lookup', url: location.href });
    if (!saved || !saved.time || saved.time < 30) return;
    let tries = 0;
    const iv = setInterval(() => {
      const v = mainVideo();
      if (v && isFinite(v.duration)) {
        clearInterval(iv);
        if (Math.abs(v.duration - saved.duration) > 8) return;
        if (v.currentTime < saved.time - 15) {
          v.currentTime = saved.time - 3;
          toast(`Fortgesetzt bei ${Math.floor(saved.time / 60)}:${String(Math.floor(saved.time % 60)).padStart(2, '0')}`);
        }
      } else if (++tries > 40) clearInterval(iv);
    }, 500);
  }
  document.addEventListener('play', checkResume, true);
  let lastUrl = location.href;
  setInterval(() => { if (location.href !== lastUrl) { lastUrl = location.href; resumeFor = null; youtube(); } }, 1000);

  /* ---------- Gleiche Lautstärke (Kompressor) ---------- */
  const done = new WeakSet();
  let actx = null;
  function normalize(v) {
    if (!cfg.normalize || done.has(v)) return;
    // Nur bei "blob:"-Videos (Streaming wie YouTube): bei fremden Dateien würde
    // der Browser den Ton aus Sicherheitsgründen stumm schalten.
    if (!String(v.currentSrc || v.src).startsWith('blob:')) return;
    try {
      actx = actx || new AudioContext();
      const src = actx.createMediaElementSource(v);
      const comp = actx.createDynamicsCompressor();
      comp.threshold.value = -24; comp.knee.value = 24; comp.ratio.value = 4; comp.attack.value = 0.01; comp.release.value = 0.3;
      const gain = actx.createGain(); gain.gain.value = 1.35;
      src.connect(comp).connect(gain).connect(actx.destination);
      done.add(v);
      if (actx.state === 'suspended') v.addEventListener('play', () => actx.resume(), { once: false });
    } catch (_) { done.add(v); }
  }
  document.addEventListener('playing', (e) => { if (e.target instanceof HTMLVideoElement) normalize(e.target); }, true);

  /* ---------- Zurück-Taste, Startseite, Mini-Fenster ----------
   * Im Kino-Fenster (ohne Adressleiste) gibt es keinen Zurück-Knopf. Darum:
   *   Zurück-Taste der Fernbedienung (Esc), Browser-Zurück, Rücktaste → eine Seite zurück;
   *   ist man schon auf der ersten Seite → zurück zur Lichtung-Startseite.
   *   Zurück GEDRÜCKT HALTEN bei einem YouTube-Video → Mini-Fenster auf der Startseite.
   * Dazu eine kleine Leiste oben links (erscheint bei Maus/Tasten, verschwindet wieder). */
  const isYT = /(^|\.)youtube\.com$/.test(location.hostname);
  // Kinofenster (Brave mit --app=…) erkennt die Erweiterung sicher über den Fenstertyp;
  // display-mode allein war unzuverlässig (sway schaltet Vollbild → "fullscreen" oder nichts).
  let appWindow = matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: fullscreen)').matches;
  send({ type: 'win' }).then((w) => { if (w && (w.type === 'app' || w.type === 'popup')) appWindow = true; navReport(true); bar.auto(); });
  const ytId = () => {
    const u = new URL(location.href);
    return u.searchParams.get('v') || (u.pathname.match(/^\/(?:shorts|live)\/([\w-]{6,})/) || [])[1] || '';
  };
  const typingNow = () => {
    const a = document.activeElement;
    return !!a && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName));
  };
  // Ist WIRKLICH ein Menü/Dialog sichtbar? (YouTube hält viele versteckte Menüs dauerhaft im Code –
  // nur die zählen, die gerade sichtbar auf dem Bildschirm sind)
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    const cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && Number(cs.opacity) > 0.05;
  };
  const popupOpen = () => [...document.querySelectorAll('tp-yt-iron-dropdown, tp-yt-paper-dialog, dialog[open], [role="dialog"], [role="listbox"]')].some(shown);

  const canBack = () => history.length > 1 && sessionStorage.getItem('lichtungStart') !== location.href;
  function goBack() {
    if (canBack()) history.back();
    else send({ type: 'home' });
  }
  // Dem Lichtung-Dienst den Zustand melden. Damit entscheidet er bei der Zurück-Taste
  // (Handy, Fernbedienung, Win+Rücktaste) selbst: Brave-Zurück, Menü/Vollbild schließen
  // oder – auf der ersten Seite – zurück zur Startseite. Das klappt auch, wenn YouTube
  // die Esc-Taste schluckt.
  let navLast = '', navAt = 0, overlay = false;
  function navReport(force) {
    if (document.visibilityState === 'hidden' || !document.hasFocus()) return;
    const st = { canBack: canBack(), fullscreen: !!document.fullscreenElement, popup: popupOpen(), typing: typingNow(),
                 url: location.href, app: appWindow };
    const key = JSON.stringify(st);
    if (!force && key === navLast && Date.now() - navAt < 15000) return;
    navLast = key; navAt = Date.now();
    send({ type: 'nav', data: st }).then((r) => {
      // Zeigt sway schon den Zurück-Knopf über dem Bild (lichtung-overlay.py)? Dann keinen zweiten.
      const o = !!(r && r.overlay);
      if (o !== overlay) { overlay = o; bar.auto(); }
    });
  }
  setInterval(navReport, 1000);
  addEventListener('focus', () => navReport(true));
  document.addEventListener('fullscreenchange', () => { navReport(true); bar.auto(); });
  addEventListener('focusin', () => setTimeout(navReport, 50), true);
  addEventListener('focusout', () => setTimeout(navReport, 50), true);
  function goMini() {
    const id = ytId(), v = mainVideo();
    if (!isYT || !id) { toast('Mini-Fenster geht bei YouTube-Videos'); return; }
    const time = v ? v.currentTime : 0;
    if (v) v.pause();
    send({ type: 'mini', data: { action: 'open', yt: id, time, title: meta().title } });
  }
  if (!sessionStorage.getItem('lichtungStart')) sessionStorage.setItem('lichtungStart', location.href);

  let holdT = null, held = false;
  addEventListener('keydown', (e) => {
    const k = e.key;
    const isBack = k === 'Escape' || k === 'BrowserBack' || k === 'GoBack' || (k === 'Backspace' && !typingNow());
    if (!isBack || document.fullscreenElement) return;
    if (k === 'Escape' && popupOpen()) return;                    // erst Menüs schließen lassen
    if (k === 'Escape' && typingNow()) {                          // im Suchfeld: nur raus aus dem Feld
      e.preventDefault(); e.stopImmediatePropagation(); document.activeElement.blur(); return;
    }
    e.preventDefault(); e.stopImmediatePropagation();
    bar.show();
    if (e.repeat) return;
    held = false;
    clearTimeout(holdT);
    holdT = setTimeout(() => { holdT = null; held = true; if (isYT && ytId()) goMini(); }, 650);
  }, true);
  // Maus-Seitentaste "Zurück" übernimmt sway (lichtung-ctl back); hier nur, falls sway fehlt
  addEventListener('mouseup', (e) => { if (e.button === 3 && !navAt) { e.preventDefault(); goBack(); } }, true);
  addEventListener('keyup', (e) => {
    const k = e.key;
    if (!(k === 'Escape' || k === 'BrowserBack' || k === 'GoBack' || k === 'Backspace')) return;
    if (holdT) { clearTimeout(holdT); holdT = null; if (!held) goBack(); e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);

  // Leiste unten links
  const bar = (() => {
    const hostEl = document.createElement('lichtung-bar');
    const r = hostEl.attachShadow({ mode: 'closed' });
    r.innerHTML = `<style>
      .b{position:fixed;left:2.4vh;bottom:2.4vh;z-index:2147483647;display:flex;gap:1vh;opacity:0;transform:translateY(140%);transition:opacity .25s,transform .35s cubic-bezier(.2,.8,.2,1);pointer-events:none}
      .b.s{opacity:1;transform:none;pointer-events:auto}
      button{all:unset;cursor:pointer;display:flex;align-items:center;gap:.9vh;padding:1.4vh 2.4vh;border-radius:999px;background:rgba(10,12,11,.86);backdrop-filter:blur(14px);border:1px solid rgba(239,233,223,.22);color:#efe9df;font:600 2.2vh system-ui,sans-serif;box-shadow:0 1vh 3vh rgba(0,0,0,.35)}
      button:hover,button:focus-visible{background:rgba(239,233,223,.92);color:#0b0d0c}
      svg{width:2.6vh;height:2.6vh;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
      .h{align-self:center;color:rgba(239,233,223,.6);font:1.5vh system-ui,sans-serif;text-shadow:0 1px 4px #000;margin-left:.6vh}
      /* beim laufenden Video: nur kleine, durchsichtige Symbole – über der Spul-Leiste des Players */
      .b.c{bottom:11vh;gap:.8vh}
      .b.c button{padding:1.1vh;background:rgba(10,12,11,.42);border-color:rgba(239,233,223,.12);box-shadow:none;color:rgba(239,233,223,.9)}
      .b.c button:hover,.b.c button:focus-visible{background:rgba(239,233,223,.92);color:#0b0d0c}
      .b.c .t,.b.c .h{display:none}
    </style><div class="b">
      <button class="back"><svg viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg><span class="t">Zurück</span></button>
      <button class="home"><svg viewBox="0 0 24 24"><path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/></svg><span class="t">Start</span></button>
      <button class="mini"><svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><rect x="12" y="11" width="7" height="6" rx="1" fill="currentColor"/></svg><span class="t">Mini-Fenster</span></button>
      <span class="h">Zurück halten = Mini-Fenster · Win+Rücktaste = Zurück</span></div>`;
    const b = r.querySelector('.b');
    r.querySelector('.back').onclick = goBack;
    r.querySelector('.home').onclick = () => send({ type: 'home' });
    r.querySelector('.mini').onclick = goMini;
    let t, until = 0;
    // Im Kinofenster gibt es sonst KEINEN Weg zurück → Leiste bleibt dort stehen,
    // außer während ein Video läuft (dann erscheint sie bei Maus/Taste/Pause).
    const sticky = () => appWindow && !document.fullscreenElement && !(mainVideo() && playing()) && !overlay;
    const place = () => {
      if (!hostEl.isConnected) (document.body || document.documentElement).appendChild(hostEl);
      const mini = isYT && !!ytId();
      const own = !(overlay && appWindow);          // Zurück/Start kommen sonst vom Knopf über dem Bild
      r.querySelector('.back').style.display = own ? '' : 'none';
      r.querySelector('.home').style.display = own ? '' : 'none';
      r.querySelector('.mini').style.display = mini ? '' : 'none';
      r.querySelector('.h').style.display = mini ? '' : 'none';
      b.classList.toggle('c', !!(mainVideo() && playing()));
      return own || mini;
    };
    return {
      show() {
        if (!(isYT || appWindow) || document.fullscreenElement) return;
        if (!place()) { b.classList.remove('s'); return; }
        b.classList.add('s');
        const ms = b.classList.contains('c') ? 2500 : 3500;   // beim Video schneller wieder weg
        until = Date.now() + ms;
        clearTimeout(t); t = setTimeout(() => { if (!sticky()) b.classList.remove('s'); }, ms);
      },
      auto() {
        if (!(isYT || appWindow)) return;
        if (sticky()) { place(); b.classList.add('s'); }
        else if (Date.now() > until || document.fullscreenElement) b.classList.remove('s');
      },
    };
  })();
  let lastMove = 0;
  addEventListener('mousemove', (e) => { if (Date.now() - lastMove > 400) { lastMove = Date.now(); bar.show(); } }, { passive: true });
  document.addEventListener('pause', () => bar.auto(), true);
  document.addEventListener('playing', () => setTimeout(() => bar.auto(), 3600), true);
  setInterval(() => bar.auto(), 2000);

  /* ---------- YouTube ---------- */
  function youtube() {
    if (!/(^|\.)youtube\.com$/.test(location.hostname)) return;
    document.documentElement.classList.toggle('lichtung-kino', !!cfg.ytCinema);
    // Lüfter leiser: youtube-main.js liest das beim nächsten Laden ganz am Anfang (vor dem Player)
    try {
      const want = cfg.ytH264 ? '1' : '0';
      if (localStorage.getItem('lichtungH264') !== want) localStorage.setItem('lichtungH264', want);
    } catch (_) {}
    // Einstellungen an das Seiten-Skript (youtube-main.js) weitergeben
    window.postMessage({ lichtung: 'yt-config', quality: cfg.ytQuality || 'hd1080', cinema: !!cfg.ytCinema }, location.origin);
  }
})();
