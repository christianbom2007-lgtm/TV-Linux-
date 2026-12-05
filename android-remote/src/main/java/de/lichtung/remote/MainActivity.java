package de.lichtung.remote;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.KeyEvent;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Lichtung Fernbedienung
 * ----------------------
 * Zeigt die Handy-Fernbedienung des Fernsehers (http://TV:8770/remote) als eigene App:
 *  - merkt sich Fernseher und Code → beim nächsten Öffnen sofort verbunden
 *  - findet den Fernseher im WLAN selbst wieder, auch wenn er eine neue Adresse bekommt
 *  - Lautstärketasten des Handys steuern die Lautstärke am Fernseher
 *  - QR-Code vom Fernseher mit der Kamera scannen → "Mit Lichtung öffnen"
 * Ohne Bibliotheken (kein AndroidX), damit die App winzig bleibt.
 */
public class MainActivity extends Activity {
    static final int PORT = 8770;
    static final String SETUP = "file:///android_asset/setup.html";

    WebView web;
    SharedPreferences prefs;
    final Handler ui = new Handler(Looper.getMainLooper());
    volatile boolean scanning;
    boolean onRemote;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        if (Build.VERSION.SDK_INT >= 21) {
            getWindow().setStatusBarColor(0xff0b0d0c);
            getWindow().setNavigationBarColor(0xff0b0d0c);
        }
        prefs = getSharedPreferences("tv", MODE_PRIVATE);
        if (prefs.getBoolean("awake", false)) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        web.setBackgroundColor(0xff0b0d0c);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setUserAgentString(s.getUserAgentString() + " LichtungApp/1");
        web.addJavascriptInterface(new Bridge(), "LichtungApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                if (url.startsWith("file:") || url.startsWith(base())) return false;
                // Fremde Links (z. B. Hilfe) im normalen Browser öffnen
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); } catch (Exception ignored) { }
                return true;
            }

            @Override
            @SuppressWarnings("deprecation")
            public void onReceivedError(WebView v, int code, String desc, String failingUrl) {
                if (failingUrl != null && failingUrl.startsWith("http")) {
                    onRemote = false;
                    showSetup("Fernseher nicht erreichbar – ich suche ihn im WLAN …", true);
                }
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                onRemote = url != null && url.startsWith("http");
                if (onRemote && Build.VERSION.SDK_INT >= 19) {
                    // Code merken, falls er auf der Seite eingetippt wurde
                    v.evaluateJavascript("localStorage.getItem('lichtung-pin')", new ValueCallback<String>() {
                        @Override public void onReceiveValue(String val) {
                            if (val != null && val.matches("\"\\d{4}\"")) prefs.edit().putString("pin", val.replace("\"", "")).apply();
                        }
                    });
                }
            }
        });
        setContentView(web);

        if (!handleIntent(getIntent())) start();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
    }

    /** QR-Code-Link http://192.168.x.y:8770/remote#1234 → merken und verbinden */
    boolean handleIntent(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null) return false;
        Uri u = intent.getData();
        if (u.getHost() == null) return false;
        String pin = u.getFragment();
        SharedPreferences.Editor e = prefs.edit().putString("host", u.getHost());
        if (pin != null && pin.matches("\\d{4}")) e.putString("pin", pin);
        e.apply();
        load();
        return true;
    }

    String host() { return prefs.getString("host", ""); }
    String pin() { return prefs.getString("pin", ""); }
    String base() { return "http://" + host() + ":" + PORT + "/"; }

    void start() {
        if (host().isEmpty()) { showSetup("", true); return; }
        // Erst kurz prüfen: ist der Fernseher unter der alten Adresse da? Sonst suchen.
        new Thread(new Runnable() {
            @Override public void run() {
                final boolean ok = ping(host()) != null;
                ui.post(new Runnable() {
                    @Override public void run() {
                        if (ok) load(); else showSetup("Fernseher nicht unter " + host() + " – ich suche ihn …", true);
                    }
                });
            }
        }).start();
    }

    void load() {
        String p = pin();
        web.loadUrl(base() + "remote" + (p.isEmpty() ? "" : "#" + p));
    }

    void showSetup(String msg, boolean autoScan) {
        onRemote = false;
        try {
            web.loadUrl(SETUP + "?msg=" + URLEncoder.encode(msg, "UTF-8") + (autoScan ? "&scan=1" : "")
                    + "&host=" + URLEncoder.encode(host(), "UTF-8"));
        } catch (Exception e) {
            web.loadUrl(SETUP);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        // Zurück in der App: Verbindung prüfen, notfalls Fernseher neu suchen
        if (!onRemote || host().isEmpty()) return;
        new Thread(new Runnable() {
            @Override public void run() {
                if (ping(host()) != null) return;
                String found = findFirst();
                if (found != null) {
                    prefs.edit().putString("host", found).apply();
                    ui.post(new Runnable() { @Override public void run() { load(); } });
                } else {
                    ui.post(new Runnable() { @Override public void run() { showSetup("Fernseher nicht gefunden. Ist er an und im selben WLAN?", false); } });
                }
            }
        }).start();
    }

    /* ---------- Lautstärketasten → Fernseher ---------- */
    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        int k = e.getKeyCode();
        if (onRemote && prefs.getBoolean("volkeys", true)
                && (k == KeyEvent.KEYCODE_VOLUME_UP || k == KeyEvent.KEYCODE_VOLUME_DOWN)) {
            if (e.getAction() == KeyEvent.ACTION_DOWN) sendKey(k == KeyEvent.KEYCODE_VOLUME_UP ? "volup" : "voldown");
            return true;     // Handy-Lautstärke bleibt, wie sie ist
        }
        return super.dispatchKeyEvent(e);
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack() && !onRemote) web.goBack();
        else moveTaskToBack(true);      // App bleibt im Hintergrund offen → sofort wieder da
    }

    void sendKey(final String key) {
        new Thread(new Runnable() {
            @Override public void run() {
                post("api/key", "{\"key\":\"" + key + "\"}");
            }
        }).start();
    }

    /* ---------- Netzwerk ---------- */
    String post(String path, String body) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(base() + path).openConnection();
            c.setConnectTimeout(1500);
            c.setReadTimeout(3000);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            c.setRequestProperty("X-Remote-Pin", pin());
            c.setRequestProperty("X-Remote-Name", URLEncoder.encode(Build.MODEL == null ? "Android" : Build.MODEL, "UTF-8"));
            OutputStream o = c.getOutputStream();
            o.write(body.getBytes("UTF-8"));
            o.close();
            return read(c.getInputStream());
        } catch (Exception e) {
            return null;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    /** Antwortet unter dieser Adresse ein Lichtung-Fernseher? → Name, sonst null */
    static String ping(String ip) {
        if (ip == null || ip.isEmpty()) return null;
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL("http://" + ip + ":" + PORT + "/api/ping").openConnection();
            c.setConnectTimeout(800);
            c.setReadTimeout(1500);
            JSONObject j = new JSONObject(read(c.getInputStream()));
            return j.optBoolean("lichtung") ? j.optString("name", "Lichtung TV") : null;
        } catch (Exception e) {
            return null;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    static String read(InputStream in) throws java.io.IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = in.read(buf)) > 0) b.write(buf, 0, n);
        in.close();
        return b.toString("UTF-8");
    }

    /** Eigene WLAN-Adressen (192.168.x.y …) → zu durchsuchende Netze (x.y.z.1–254) */
    static List<String> prefixes() {
        List<String> out = new ArrayList<>();
        try {
            for (NetworkInterface ni : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!ni.isUp() || ni.isLoopback()) continue;
                for (InetAddress a : Collections.list(ni.getInetAddresses())) {
                    if (a instanceof Inet4Address && a.isSiteLocalAddress()) {
                        String ip = a.getHostAddress();
                        String pre = ip.substring(0, ip.lastIndexOf('.') + 1);
                        if (!out.contains(pre)) out.add(pre);
                    }
                }
            }
        } catch (Exception ignored) { }
        return out;
    }

    interface Found { void found(String ip, String name); }

    /** Durchsucht das WLAN nach Lichtung-Fernsehern (Port 8770, /api/ping) */
    static void scan(final Found cb) {
        ExecutorService pool = Executors.newFixedThreadPool(48);
        for (String pre : prefixes()) {
            for (int i = 1; i < 255; i++) {
                final String ip = pre + i;
                pool.execute(new Runnable() {
                    @Override public void run() {
                        String name = ping(ip);
                        if (name != null) cb.found(ip, name);
                    }
                });
            }
        }
        pool.shutdown();
        try { pool.awaitTermination(25, TimeUnit.SECONDS); } catch (InterruptedException ignored) { }
    }

    static String findFirst() {
        final String[] hit = {null};
        scan(new Found() {
            @Override public synchronized void found(String ip, String name) { if (hit[0] == null) hit[0] = ip; }
        });
        return hit[0];
    }

    void js(final String code) {
        ui.post(new Runnable() { @Override public void run() { web.loadUrl("javascript:" + code); } });
    }

    static String q(String s) { return JSONObject.quote(s == null ? "" : s); }

    /* ---------- Brücke für setup.html und die Fernbedienungs-Seite ---------- */
    class Bridge {
        @JavascriptInterface public String host() { return MainActivity.this.host(); }
        @JavascriptInterface public boolean volKeys() { return prefs.getBoolean("volkeys", true); }
        @JavascriptInterface public void setVolKeys(boolean on) { prefs.edit().putBoolean("volkeys", on).apply(); }
        @JavascriptInterface public boolean awake() { return prefs.getBoolean("awake", false); }
        @JavascriptInterface public void setAwake(final boolean on) {
            prefs.edit().putBoolean("awake", on).apply();
            ui.post(new Runnable() {
                @Override public void run() {
                    if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                    else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                }
            });
        }

        @JavascriptInterface public void scan() {
            if (scanning) return;
            scanning = true;
            new Thread(new Runnable() {
                @Override public void run() {
                    final AtomicInteger n = new AtomicInteger();
                    MainActivity.scan(new Found() {
                        @Override public void found(String ip, String name) {
                            n.incrementAndGet();
                            js("window.found&&found(" + q(ip) + "," + q(name) + ")");
                        }
                    });
                    scanning = false;
                    js("window.scanDone&&scanDone(" + n.get() + ")");
                }
            }).start();
        }

        @JavascriptInterface public void connect(final String ip) {
            new Thread(new Runnable() {
                @Override public void run() {
                    final String name = ping(ip.trim());
                    if (name == null) { js("window.failed&&failed(" + q(ip) + ")"); return; }
                    prefs.edit().putString("host", ip.trim()).apply();
                    ui.post(new Runnable() { @Override public void run() { load(); } });
                }
            }).start();
        }

        /** Anderen Fernseher wählen (aus der Fernbedienung: System → App) */
        @JavascriptInterface public void forget() {
            ui.post(new Runnable() { @Override public void run() { showSetup("", true); } });
        }
    }
}
