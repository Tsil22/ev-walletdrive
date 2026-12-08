"""Αλλαγές στους φορτιστές της Ελλάδας από το Μητρώο ΜΥΦΑΗ (Υπουργείο Υποδομών και Μεταφορών).

Τρέχει μία φορά τη μέρα (από τη ρίζα του αποθετηρίου):
    python3 -I scripts/chargers.py [GR.IDRO.static.data.latest.json.zip]

Χωρίς όρισμα κατεβάζει το αρχείο από το electrokinisi.yme.gov.gr (ανανεώνεται εκεί κάθε πρωί ~04:40).
Συγκρίνει με το χθεσινό στιγμιότυπο (data/chargers-snapshot.json) και γράφει:
  - docs/market/chargers.json : ό,τι διαβάζει η εφαρμογή (σύνολα ανά δίκτυο + αλλαγές των τελευταίων 90 ημερών)
  - data/chargers-snapshot.json : το νέο στιγμιότυπο (μία γραμμή ανά τοποθεσία)
Την πρώτη φορά γράφει μόνο το στιγμιότυπο, οπότε αλλαγές φαίνονται από την επόμενη μέρα.
"""
import io, json, math, os, sys, zipfile, datetime, urllib.request, collections

URL = "https://electrokinisi.yme.gov.gr/public/static_files/GR.IDRO.static.data.latest.json.zip"
SNAP = "data/chargers-snapshot.json"
OUT = "docs/market/chargers.json"
KEEP_DAYS = 90
MAX_CH = 600
OTHER = "Άλλοι μικροί φορείς"

# όνομα δικτύου στην εφαρμογή: πρώτα από (party_id, operator), μετά από party_id
BY_OP = {
    ("WAV", "Watt&Volt Roaming"): "Watt+Volt",
    ("WAV", "Protergia Roaming"): "Chargespot (Protergia)",
    ("WAV", "Chargespot"): "Chargespot (Protergia)",
    ("B41", "Chargespot"): "Chargespot (Protergia)",
    ("HEC", "EKO Charge&Go"): "EKO (Charge&Go)",
    ("HEC", "ElpeFuture"): "ElpeFuture",
}
BY_PARTY = {
    "PPC": "ΔΕΗ blue", "NRG": "NRG incharge", "JLT": "Joltie", "BLK": "Blink", "EMU": "EV Loader",
    "ELE": "Electrip", "EVZ": "EVziin", "FRZ": "Fortizo", "7X3": "ChargePlus", "EVR": "PlugQ",
    "LDL": "Lidl", "TOT": "TotalEnergies", "OPM": "Open Mobility", "HRN": "Ήρων", "TSL": "Tesla Supercharger",
}


def net_of(loc):
    p = loc.get("party_id") or ""
    op = ((loc.get("operator") or {}).get("name") or "").strip()
    sub = ((loc.get("suboperator") or {}).get("name") or "").strip()
    return BY_OP.get((p, op)) or BY_OP.get((p, sub)) or BY_PARTY.get(p) or op or p or "?"


def load_zip(path):
    if path:
        raw = open(path, "rb").read()
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "ev-walletdrive-bot"})
        raw = urllib.request.urlopen(req, timeout=120).read()
    z = zipfile.ZipFile(io.BytesIO(raw))
    info = z.infolist()[0]
    data = json.loads(z.read(info).decode("utf-8-sig"))
    stamp = "%04d-%02d-%02d" % info.date_time[:3]
    return data["Locations"], stamp


def compact(loc):
    """[δίκτυο, όνομα, πόλη, lat, lon, σημεία, max kW, έχει DC]"""
    pts, kw, dc = 0, 0, 0
    for e in loc.get("evses") or []:
        if e.get("status") == "REMOVED":
            continue
        pts += 1
        for c in e.get("connectors") or []:
            kw = max(kw, (c.get("max_electric_power") or 0) / 1000)
            if c.get("power_type") == "DC":
                dc = 1
    co = loc.get("coordinates") or {}
    try:
        lat, lon = round(float(co["latitude"]), 5), round(float(co["longitude"]), 5)
    except Exception:
        lat = lon = None
    name = " ".join(str(loc.get("name") or loc.get("address") or "").split())[:60]
    city = " ".join(str(loc.get("city") or "").split())[:30]
    return [net_of(loc), name, city, lat, lon, pts, round(kw), dc]


def dist_m(a, b):
    if None in (a[3], a[4], b[3], b[4]):
        return 1e9
    x = math.radians(b[4] - a[4]) * math.cos(math.radians((a[3] + b[3]) / 2))
    y = math.radians(b[3] - a[3])
    return 6371000 * math.hypot(x, y)


def read_json(p, default):
    try:
        return json.load(open(p, encoding="utf8"))
    except Exception:
        return default


def write_snapshot(snap):
    os.makedirs(os.path.dirname(SNAP), exist_ok=True)
    with open(SNAP, "w", encoding="utf8") as f:
        f.write('{"date":%s,"since":%s,"locs":{\n' % (json.dumps(snap["date"]), json.dumps(snap["since"])))
        items = sorted(snap["locs"].items())
        for i, (k, v) in enumerate(items):
            f.write("%s:%s%s\n" % (json.dumps(k, ensure_ascii=False), json.dumps(v, ensure_ascii=False, separators=(",", ":")), "," if i < len(items) - 1 else ""))
        f.write("}}\n")


def main():
    locs, stamp = load_zip(sys.argv[1] if len(sys.argv) > 1 else None)
    new = {l["id"]: compact(l) for l in locs if l.get("publish", True) and l.get("id")}
    new = {k: v for k, v in new.items() if v[5] > 0}
    # μικροί φορέις (ξενοδοχεία, ιδιώτες κ.λπ.) σε μία ομάδα, χωρίς ονόματα προσώπων
    known = set(BY_OP.values()) | set(BY_PARTY.values())
    size = collections.Counter(v[0] for v in new.values())
    for v in new.values():
        if v[0] not in known and size[v[0]] < 5:
            v[0] = OTHER
    old_snap = read_json(SNAP, None)
    out = read_json(OUT, {"ch": []})
    changes = []
    since = stamp
    skipped = []

    if old_snap and old_snap.get("date") == stamp:
        print("chargers: registry file %s already processed, nothing to do" % stamp)
        return
    if old_snap:
        since = old_snap.get("since") or old_snap["date"]
        old = old_snap["locs"]
        added = [k for k in new if k not in old]
        removed = [k for k in old if k not in new]
        # προστασία: αν ένα δίκτυο «χάνει» πολλές τοποθεσίες σε μία μέρα, είναι πιθανότατα σφάλμα στη ροή του → κρατάμε τις παλιές
        per_net = collections.Counter(old[k][0] for k in old)
        rem_net = collections.Counter(old[k][0] for k in removed)
        for net, n in rem_net.items():
            if n > max(15, per_net[net] * 0.2):
                skipped.append("%s (-%d)" % (net, n))
                for k in [k for k in removed if old[k][0] == net]:
                    new[k] = old[k]
                removed = [k for k in removed if old[k][0] != net]
        # ίδια θέση με νέο κωδικό (ξαναπεράστηκε στο Μητρώο) → όχι αλλαγή
        for k in list(added):
            m = next((r for r in removed if old[r][0] == new[k][0] and dist_m(old[r], new[k]) < 60), None)
            if m:
                added.remove(k)
                removed.remove(m)
                d = new[k][5] - old[m][5]
                if d:
                    changes.append(("+p" if d > 0 else "-p", new[k], abs(d)))
        for k in added:
            changes.append(("+", new[k], new[k][5]))
        for k in removed:
            changes.append(("-", old[k], old[k][5]))
        for k in new:
            if k in old and k not in added:
                d = new[k][5] - old[k][5]
                if d and old[k][0] == new[k][0]:
                    changes.append(("+p" if d > 0 else "-p", new[k], abs(d)))

    ch = [{"d": stamp, "t": t, "net": v[0], "name": v[1], "city": v[2], "lat": v[3], "lon": v[4], "n": n, "kw": v[6], "dc": v[7]}
          for t, v, n in changes]
    order = {"+": 0, "+p": 1, "-p": 2, "-": 3}
    ch.sort(key=lambda c: (order[c["t"]], c["net"], c["city"], c["name"]))
    cutoff = (datetime.date.fromisoformat(stamp) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    allch = (ch + [c for c in out.get("ch", []) if c.get("d", "") >= cutoff and c.get("d") != stamp])[:MAX_CH]

    agg = collections.OrderedDict()
    for v in new.values():
        a = agg.setdefault(v[0], {"n": v[0], "loc": 0, "pts": 0, "dc": 0})
        a["loc"] += 1
        a["pts"] += v[5]
        a["dc"] += v[7]
    nets = sorted(agg.values(), key=lambda a: -a["loc"])

    doc = {"updated": stamp, "since": since, "src": "ΜΥΦΑΗ (Υπουργείο Υποδομών και Μεταφορών)",
           "url": "https://electrokinisi.yme.gov.gr/public/ChargingPoints/",
           "total": {"loc": len(new), "pts": sum(v[5] for v in new.values())}, "nets": nets, "ch": allch,
           # ταχυφορτιστές (DC) με συντεταγμένες, για τις προτάσεις στάσεων του σχεδιασμού διαδρομής: [δίκτυο, όνομα, πόλη, lat, lon, σημεία, max kW]
           "dcl": sorted([[v[0], "" if v[0] == OTHER else v[1]] + v[2:7] for v in new.values() if v[7] and v[3] is not None], key=lambda v: (v[3], v[4]))}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(doc, open(OUT, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    write_snapshot({"date": stamp, "since": since, "locs": new})
    c = collections.Counter(x["t"] for x in ch)
    print("chargers %s: %d locations, %d points; today +%d new, -%d removed, %d point changes%s" % (
        stamp, len(new), doc["total"]["pts"], c["+"], c["-"], c["+p"] + c["-p"],
        ("; skipped as feed errors: " + ", ".join(skipped)) if skipped else ""))


if __name__ == "__main__":
    main()
