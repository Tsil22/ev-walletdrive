#!/usr/bin/env python3
"""Καιρός για το EV WalletDrive από το Open-Meteo -> docs/market/weather.json.
Αν το αρχείο είναι ήδη σημερινό (ώρα Ελλάδας) δεν κάνει τίποτα. Αν η λήψη αποτύχει ή λείπουν
πόλεις, το παλιό αρχείο μένει όπως είναι και το script τελειώνει με σφάλμα.
Χρήση: weather.py [--force] [--raw αρχείο.json] [--out αρχείο.json] [--today YYYY-MM-DD]"""
import argparse, datetime, json, os, sys, time, urllib.request
from zoneinfo import ZoneInfo

CITIES = [
    ("ath", 37.98, 23.73), ("skg", 40.64, 22.94), ("pat", 38.25, 21.73), ("her", 35.34, 25.13),
    ("lar", 39.64, 22.42), ("ioa", 39.66, 20.85), ("vol", 39.36, 22.94), ("kal", 37.04, 22.11),
    ("kav", 40.94, 24.41), ("alx", 40.85, 25.87), ("rho", 36.43, 28.22), ("cha", 35.51, 24.02),
    ("cfu", 39.62, 19.92), ("nic", 35.17, 33.36), ("lim", 34.68, 33.04), ("lca", 34.92, 33.63),
    ("ber", 52.52, 13.4), ("muc", 48.14, 11.58), ("ham", 53.55, 9.99), ("fra", 50.11, 8.68),
    ("cgn", 50.94, 6.96), ("par", 48.86, 2.35), ("lyo", 45.76, 4.84), ("mrs", 43.3, 5.37),
    ("tls", 43.6, 1.44), ("rom", 41.9, 12.5), ("mil", 45.46, 9.19), ("nap", 40.85, 14.27),
    ("tor", 45.07, 7.69), ("mad", 40.42, -3.7), ("bcn", 41.39, 2.17), ("vlc", 39.47, -0.38),
    ("sev", 37.39, -5.98),
]
URL = ("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(str(c[1]) for c in CITIES)
       + "&longitude=" + ",".join(str(c[2]) for c in CITIES)
       + "&daily=temperature_2m_min,temperature_2m_max,weather_code&hourly=shortwave_radiation"
       + "&timezone=auto&forecast_days=3&past_days=92")


def tomorrow(day):
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()


def fetch():
    for i in range(4):
        try:
            with urllib.request.urlopen(URL, timeout=60) as r:
                return json.load(r)
        except (OSError, ValueError) as e:
            print(f"attempt {i + 1}: {e}", file=sys.stderr)
            if i < 3:
                time.sleep(20 * (i + 1))
    sys.exit("Open-Meteo: download failed")


def build(raw, today):
    if not isinstance(raw, list) or len(raw) != len(CITIES):
        sys.exit("Open-Meteo: unexpected answer")
    keep, days, hist = {today, tomorrow(today)}, {}, {}
    for (cid, _, _), e in zip(CITIES, raw):
        d, hv = e["daily"], e["hourly"]["shortwave_radiation"]
        idx = {t: j for j, t in enumerate(e["hourly"]["time"])}
        for k, date in enumerate(d["time"]):
            mn, mx = d["temperature_2m_min"][k], d["temperature_2m_max"][k]
            if mn is None or mx is None:
                continue
            if date < today:
                hist.setdefault(date, {})[cid] = round((mn + mx) / 2, 1)
                continue
            st = idx.get(date + "T00:00")
            code = d["weather_code"][k]
            if date not in keep or st is None or st + 24 >= len(hv) or code is None:
                continue
            slots = [int(round(hv[st + h + 1] or 0)) for h in range(24)]
            days.setdefault(date, {})[cid] = [round(mn, 1), round(mx, 1), int(code), slots]
    for date in sorted(keep):
        if len(days.get(date, {})) != len(CITIES):
            sys.exit(f"Open-Meteo: missing cities for {date}")
    return {"updated": today, "source": "Open-Meteo", "days": days, "hist": hist}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--raw")
    ap.add_argument("--out", default="docs/market/weather.json")
    ap.add_argument("--today", default=datetime.datetime.now(ZoneInfo("Europe/Athens")).date().isoformat())
    a = ap.parse_args()
    if not a.force:
        try:
            with open(a.out, encoding="utf-8") as f:
                old = json.load(f)
            if old.get("updated") == a.today and tomorrow(a.today) in old.get("days", {}):
                print("already up to date")
                return
        except (OSError, ValueError):
            pass
    if a.raw:
        with open(a.raw, encoding="utf-8") as f:
            raw = json.load(f)
    else:
        raw = fetch()
    doc = build(raw, a.today)
    with open(a.out + ".tmp", "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"), ensure_ascii=False)
    os.replace(a.out + ".tmp", a.out)
    print("weather", a.today, len(doc["hist"]), "past days")


if __name__ == "__main__":
    main()
