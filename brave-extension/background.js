/* Lichtung TV – Brave-Erweiterung (Hintergrund)
 * ----------------------------------------------
 * - holt die Einstellungen vom Lichtung-Dienst (Zoom, Kinomodus, Qualität …)
 * - stellt YouTube-Tabs automatisch auf den gewählten TV-Zoom
 * - reicht Meldungen der Webseiten (Fortschritt, "spielt gerade") an den Dienst weiter
 * Der Dienst läuft auf diesem Laptop: http://127.0.0.1:8770
 */
'use strict';
const BASE = 'http://127.0.0.1:8770';
let cfg = { ytZoom: 1.25, ytCinema: true, ytQuality: 'hd1080', normalize: true, webZoom: 1 };
let cfgAt = 0;

async function config() {
  if (Date.now() - cfgAt < 20000) return cfg;
  try {
    cfg = Object.assign(cfg, await (await fetch(BASE + '/api/brave/config')).json());
    cfgAt = Date.now();
  } catch (_) { /* Dienst gerade nicht da – alte Werte behalten */ }
  return cfg;
}

const isYouTube = (url) => /^https:\/\/(www|m)\.youtube\.com\//.test(url || '');

async function applyZoom(tabId, url) {
  const c = await config();
  const want = isYouTube(url) ? Number(c.ytZoom || 1) : Number(c.webZoom || 1);
  if (!want || want === 1 && !isYouTube(url)) return;
  try {
    const cur = await chrome.tabs.getZoom(tabId);
    if (Math.abs(cur - want) > 0.01) await chrome.tabs.setZoom(tabId, want);
  } catch (_) {}
}

chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.status === 'loading' && tab.url) applyZoom(tabId, tab.url);
});

const playingBy = new Map();   // "Tab:Rahmen" → { p: spielt?, t: Zeit der Meldung }
chrome.tabs.onRemoved.addListener((id) => { for (const k of playingBy.keys()) if (k.startsWith(id + ':')) playingBy.delete(k); });

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  const post = (path, body) => fetch(BASE + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    .then((r) => r.json()).catch(() => ({}));
  (async () => {
    switch (msg.type) {
      case 'config': return reply(await config());
      case 'progress': return reply(await post('/api/continue', msg.data));
      case 'activity': {
        // Alle Tabs und Rahmen zusammenfassen: Ein Hintergrund-Tab ohne Video darf das
        // laufende Video nicht "überstimmen" (früher galt einfach die letzte Meldung).
        const key = (sender.tab ? sender.tab.id : 'x') + ':' + (sender.frameId || 0);
        playingBy.set(key, { p: !!(msg.data && msg.data.playing), t: Date.now() });
        let any = false;
        for (const [k, v] of playingBy) {
          if (Date.now() - v.t > 45000) playingBy.delete(k);
          else if (v.p) any = true;
        }
        return reply(await post('/api/activity', Object.assign({}, msg.data, { playing: any })));
      }
      case 'mini': return reply(await post('/api/mini', msg.data));
      case 'home': return reply(await post('/api/home', {}));
      case 'nav': return reply(await post('/api/brave/nav', msg.data));
      case 'win': {
        // Fenstertyp: "app" = Kinofenster (--app=…) ohne Adressleiste
        try { const w = await chrome.windows.get(sender.tab.windowId); return reply({ type: w.type }); }
        catch (_) { return reply({}); }
      }
      case 'lookup': return reply(await fetch(BASE + '/api/continue/lookup?url=' + encodeURIComponent(msg.url)).then((r) => r.json()).catch(() => ({})));
      default: return reply({});
    }
  })();
  return true; // Antwort kommt asynchron
});

// Nach einem Lichtung-Update: neuere Erweiterung auf der Platte → sofort neu laden (ohne Brave-Neustart)
async function selfUpdate() {
  try {
    const m = await (await fetch(chrome.runtime.getURL('manifest.json') + '?t=' + Date.now(), { cache: 'no-store' })).json();
    if (m.version && m.version !== chrome.runtime.getManifest().version) chrome.runtime.reload();
  } catch (_) {}
}
setInterval(selfUpdate, 60000);

config();
