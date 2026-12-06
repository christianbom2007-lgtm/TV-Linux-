#!/usr/bin/env python3
"""Lichtung TV – Lüfter leiser: weniger Wärme statt Lüfter-Basteln.

Bei den meisten Laptops kann Linux den Lüfter nicht direkt steuern (das macht die
Firmware). Er dreht aber nur hoch, wenn es warm wird. Darum setzt Lichtung an der
Wärme an – sicher, denn die Firmware schützt weiterhin vor Überhitzung:
  1. Turbo aus: der Prozessor taktet nicht mehr kurz auf Höchstwerte (größter Lüfter-Auslöser)
  2. Höchstleistung begrenzen (z. B. 85 %) und Energie-Vorgabe "sparsam"
  3. Lenovo-Kühlmodus "leise" (platform_profile: quiet / low-power), wenn der Laptop ihn hat
  4. YouTube im Format H.264 (macht die Brave-Erweiterung): das dekodiert der Grafikchip
     fast ohne Wärme – VP9/AV1 rechnet auf älteren Laptops der Prozessor.

Modi: leistung | ausgewogen | leise (Standard) | sehrleise
Schreiben braucht Root: lichtung-admin cooling <modus> ruft  python3 cooling.py apply <modus>.
Lesen (Temperatur, Lüfter-Drehzahl) geht ohne Root. Alles mit einstellbarem
Wurzelordner (root), damit die Tests mit einem nachgebauten /sys laufen.
"""
import glob
import json
import os
import sys

MODES = {
    #             Turbo  max. Leistung  Energie-Vorgabe        Lenovo-Kühlmodus (erste vorhandene)   YouTube H.264
    "leistung":   dict(turbo=True,  max_pct=100, epp="balance_performance", profile=["balanced", "performance"], h264=False),
    "ausgewogen": dict(turbo=True,  max_pct=100, epp="balance_power",       profile=["balanced"],                h264=False),
    "leise":      dict(turbo=False, max_pct=85,  epp="balance_power",       profile=["quiet", "low-power", "balanced"], h264=True),
    "sehrleise":  dict(turbo=False, max_pct=65,  epp="power",               profile=["low-power", "quiet", "balanced"], h264=True),
}
DEFAULT = "leise"
NAMES = {"leistung": "Volle Leistung", "ausgewogen": "Ausgewogen", "leise": "Leise", "sehrleise": "Sehr leise"}


def _p(root, path):
    return os.path.join(root, path.lstrip("/"))


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def detect(root="/"):
    """Was kann dieser Laptop? Nur Pfade, die es wirklich gibt."""
    sysd = _p(root, "/sys")
    pstate = _p(root, "/sys/devices/system/cpu/intel_pstate")
    cpus = sorted(glob.glob(os.path.join(sysd, "devices/system/cpu/cpu[0-9]*/cpufreq")))
    prof = _p(root, "/sys/firmware/acpi/platform_profile")
    return {
        "no_turbo": os.path.join(pstate, "no_turbo") if os.path.exists(os.path.join(pstate, "no_turbo")) else None,
        "max_perf_pct": os.path.join(pstate, "max_perf_pct") if os.path.exists(os.path.join(pstate, "max_perf_pct")) else None,
        "boost": _p(root, "/sys/devices/system/cpu/cpufreq/boost") if os.path.exists(_p(root, "/sys/devices/system/cpu/cpufreq/boost")) else None,
        "epp": [os.path.join(c, "energy_performance_preference") for c in cpus
                if os.path.exists(os.path.join(c, "energy_performance_preference"))],
        "cpus": cpus,
        "profile": prof if os.path.exists(prof) else None,
        "profiles": (_read(prof + "_choices") or "").split() if os.path.exists(prof) else [],
    }


def plan(mode, feats):
    """Welche Datei bekommt welchen Wert? (reine Logik, testbar) → [(pfad, wert), …]"""
    m = MODES.get(mode) or MODES[DEFAULT]
    w = []
    if feats["no_turbo"]:                       # Intel (intel_pstate)
        w.append((feats["no_turbo"], "0" if m["turbo"] else "1"))
    elif feats["boost"]:                        # AMD / acpi-cpufreq
        w.append((feats["boost"], "1" if m["turbo"] else "0"))
    if feats["max_perf_pct"]:
        w.append((feats["max_perf_pct"], str(m["max_pct"])))
    else:                                       # ohne intel_pstate: Höchsttakt je Kern begrenzen
        for c in feats["cpus"]:
            hi = _read(os.path.join(c, "cpuinfo_max_freq"))
            lo = _read(os.path.join(c, "cpuinfo_min_freq")) or "0"
            if hi and hi.isdigit():
                w.append((os.path.join(c, "scaling_max_freq"), str(max(int(lo), int(hi) * m["max_pct"] // 100))))
    for f in feats["epp"]:
        w.append((f, m["epp"]))
    if feats["profile"]:
        pick = next((p for p in m["profile"] if p in feats["profiles"]), None)
        if pick:
            w.append((feats["profile"], pick))
    return w


def apply(mode, root="/"):
    """Modus einstellen (braucht Root). Rückgabe: Bericht in Klartext + was geklappt hat."""
    feats = detect(root)
    done, failed = [], []
    for path, val in plan(mode, feats):
        try:
            with open(path, "w") as f:
                f.write(val)
            done.append((os.path.relpath(path, root), val))
        except OSError as e:
            failed.append((os.path.relpath(path, root), val, e.strerror or str(e)))
    return {"ok": not failed, "mode": mode if mode in MODES else DEFAULT, "done": done, "failed": failed,
            "summary": summary(feats, mode)}


def summary(feats, mode):
    """Kurz, für die Einstellungen: was dieser Modus auf DIESEM Laptop bewirkt."""
    m = MODES.get(mode) or MODES[DEFAULT]
    out = []
    if feats["no_turbo"] or feats["boost"]:
        out.append("Turbo " + ("an" if m["turbo"] else "aus"))
    if feats["max_perf_pct"] or feats["cpus"]:
        out.append("Leistung bis %d %%" % m["max_pct"])
    if feats["profile"]:
        pick = next((p for p in m["profile"] if p in feats["profiles"]), None)
        if pick:
            out.append("Lenovo-Kühlmodus „%s“" % {"quiet": "leise", "low-power": "sparsam", "balanced": "ausgewogen", "performance": "Leistung"}.get(pick, pick))
    if m["h264"]:
        out.append("YouTube als H.264 (Grafikchip statt Prozessor)")
    return out


def status(root="/"):
    """Temperatur und Lüfter (ohne Root lesbar)."""
    temps = []
    for z in glob.glob(_p(root, "/sys/class/thermal/thermal_zone*")):
        t, kind = _read(os.path.join(z, "temp")), (_read(os.path.join(z, "type")) or "")
        if t and t.lstrip("-").isdigit() and kind not in ("iwlwifi_1", "acpitz-fake") and 0 < int(t) < 130000:
            temps.append(int(t) / 1000)
    for f in glob.glob(_p(root, "/sys/class/hwmon/hwmon*/temp*_input")):
        t = _read(f)
        if t and t.isdigit() and 0 < int(t) < 130000:
            temps.append(int(t) / 1000)
    fans = []
    for f in glob.glob(_p(root, "/sys/class/hwmon/hwmon*/fan*_input")):
        v = _read(f)
        if v and v.isdigit():
            fans.append(int(v))
    feats = detect(root)
    turbo = None
    if feats["no_turbo"]:
        turbo = _read(feats["no_turbo"]) == "0"
    elif feats["boost"]:
        turbo = _read(feats["boost"]) == "1"
    return {"temp": round(max(temps), 1) if temps else None, "fans": fans, "turbo": turbo,
            "profile": _read(feats["profile"]) if feats["profile"] else None, "profiles": feats["profiles"]}


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "apply":
        r = apply(sys.argv[2], os.environ.get("LICHTUNG_SYSROOT", "/"))
        print(json.dumps(r, ensure_ascii=False))
        sys.exit(0 if r["ok"] else 1)
    if len(sys.argv) >= 2 and sys.argv[1] == "status":
        print(json.dumps(status(), ensure_ascii=False))
        sys.exit(0)
    print("Benutzung: cooling.py apply leistung|ausgewogen|leise|sehrleise  |  cooling.py status")
    sys.exit(2)
