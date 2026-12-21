"""Αλλαγές στους φορτιστές της Ελλάδας από το Μητρώο ΜΥΦΑΗ (Υπουργείο Υποδομών και Μεταφορών).

Τρέχει μία φορά τη μέρα (από τη ρίζα του αποθετηρίου):
    python3 -I scripts/chargers.py [GR.IDRO.static.data.latest.json.zip]

Χωρίς όρισμα κατεβάζει το αρχείο από το electrokinisi.yme.gov.gr (ανανεώνεται εκεί κάθε πρωί ~04:40).
Συγκρίνει με το χθεσινό στιγμιότυπο (data/chargers-snapshot.json) και γράφει:
  - docs/market/chargers.json : ό,τι διαβάζει η εφαρμογή (σύνολα ανά δίκτυο + αλλαγές των τελευταίων 90 ημερών)
  - data/chargers-snapshot.json : το νέο στιγμιότυπο (μία γραμμή ανά τοποθεσία)
Την πρώτη φορά γράφει μόνο το στιγμιότυπο, οπότε αλλαγές φαίνονται από την επόμενη μέρα.
"""
import io, json, math, os, re, sys, time, zipfile, datetime, urllib.request, urllib.parse, collections
from zoneinfo import ZoneInfo

URL = "https://electrokinisi.yme.gov.gr/public/static_files/GR.IDRO.static.data.latest.json.zip"
# δυναμικό αρχείο (κάθε 10 λεπτά): κατάσταση κάθε σημείου και τιμή χωρίς λογαριασμό (OCPI tariffs)
DYN_URL = "https://electrokinisi.yme.gov.gr/public/static_files/GR.IDRO.dynamic.data.latest.json.zip"
BAD = {"OUTOFORDER", "INOPERATIVE"}
TZ = ZoneInfo("Europe/Athens")
# δίκτυα με δωρεάν φόρτιση (δεν δηλώνουν τιμή στο Μητρώο): m = λεπτά ανά φόρτιση, chk = πότε ελέγξαμε τους όρους, u = πηγή.
# Οι όροι αλλάζουν χωρίς ανακοίνωση: αν αλλάξουν, αλλάζει μόνο εδώ (η εφαρμογή τα διαβάζει από το chargers.json).
FREE = {
    "Lidl": {"m": 20, "chk": "2026-12-14", "store": 1,
             "u": "https://www.caranddriver.gr/xristika/arthro/lidl_ti_allakse_sti_fortisi_ton_ilektrikon_aytokiniton-7849181/"},
}
SNAP = "data/chargers-snapshot.json"
OUT = "docs/market/chargers.json"
KEEP_DAYS = 90
MAX_CH = 600
OTHER = "Άλλοι μικροί φορείς"
ALL_OUT = "docs/market/chargers_all.json"
DIMOI = "data/dimoi.json"
# Tesla Superchargers: δεν είναι στο Μητρώο ΜΥΦΑΗ, τους παίρνουμε από το OpenStreetMap (ODbL). Αν το Overpass δεν απαντήσει, μένει το αρχείο της προηγούμενης φοράς.
TESLA = "data/tesla.json"
TESLA_NET = "Tesla Supercharger"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass.private.coffee/api/interpreter"]  # όρια δήμων (geoBoundaries GRC ADM3, Καλλικράτης)
# Περιφέρειες (σειρά = δείκτης στη λίστα) και ταχυδρομικοί κώδικες (2 πρώτα ψηφία) → Περιφέρεια
REGIONS = ["Αττική", "Κεντρική Μακεδονία", "Ανατολική Μακεδονία και Θράκη", "Δυτική Μακεδονία", "Ήπειρος", "Θεσσαλία",
           "Ιόνια Νησιά", "Δυτική Ελλάδα", "Στερεά Ελλάδα", "Πελοπόννησος", "Βόρειο Αιγαίο", "Νότιο Αιγαίο", "Κρήτη"]
TK = {}
for a, b, r in [(10, 19, 0), (20, 24, 9), (25, 27, 7), (28, 29, 6), (30, 30, 7), (31, 31, 6), (32, 36, 8), (37, 43, 5),
                (44, 48, 4), (49, 49, 6), (50, 53, 3), (54, 63, 1), (64, 69, 2), (70, 74, 12), (80, 83, 10), (84, 85, 11)]:
    for x in range(a, b + 1):
        TK[x] = r
# κέντρα Περιφερειών, όταν λείπει ή είναι λάθος ο Τ.Κ.
RC = [(38.0, 23.75), (40.7, 23.0), (41.0, 25.3), (40.4, 21.6), (39.6, 20.7), (39.5, 22.3), (39.0, 20.4), (38.4, 21.6),
      (38.6, 22.9), (37.4, 22.3), (39.2, 26.2), (36.8, 25.9), (35.2, 24.9)]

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


def load_zip(path, url=URL):
    if path:
        raw = open(path, "rb").read()
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "ev-walletdrive-bot"})
        raw = urllib.request.urlopen(req, timeout=120).read()
    z = zipfile.ZipFile(io.BytesIO(raw))
    info = z.infolist()[0]
    data = json.loads(z.read(info).decode("utf-8-sig"))
    stamp = "%04d-%02d-%02d" % info.date_time[:3]
    return data["Locations"], stamp


def hours_of(loc):
    """Ωράριο από το Μητρώο, όταν δεν είναι 24ωρο: "0700-2100|…" για Δευ…Κυρ (κενό = κλειστό). None = 24ωρο ή άγνωστο."""
    o = loc.get("opening_times") or {}
    rh = o.get("regular_hours") or []
    if o.get("twentyfourseven") or not rh:
        return None
    days = [[] for _ in range(7)]
    for h in rh:
        try:
            w, a, b = int(h["weekday"]), h["period_begin"].replace(":", ""), h["period_end"].replace(":", "")
        except Exception:
            continue
        if 1 <= w <= 7 and len(a) == 4 and len(b) == 4 and a.isdigit() and b.isdigit():
            days[w - 1].append(a + "-" + b)
    if not any(days):
        return None
    return "|".join(",".join(sorted(set(d))) for d in days)


def open_at(hrs, dt):
    """Είναι ανοιχτό τη στιγμή dt (τοπική ώρα); Χωρίς ωράριο = ναι."""
    if not hrs:
        return True
    parts = hrs.split("|")
    hm = dt.strftime("%H%M")
    for p in parts[dt.weekday()].split(","):
        if not p:
            continue
        a, b = p.split("-")
        if (a <= hm < b) if a < b else (hm >= a or hm < b or a == b):
            return True
    # βάρδια που περνά τα μεσάνυχτα από την προηγούμενη μέρα
    for p in parts[(dt.weekday() - 1) % 7].split(","):
        if p:
            a, b = p.split("-")
            if b < a and hm < b:
                return True
    return False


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
    # όνομα που είναι μόνο κωδικός (π.χ. «LGR0842EVCP01») → «Δίκτυο Πόλη»
    if re.fullmatch(r"[A-Z0-9_.-]{6,}", name) and re.search(r"\d", name):
        name = ("%s %s" % (net_of(loc), city)).strip()[:60]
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


def dyn_info(locs, path=None):
    """Από το δυναμικό αρχείο: τιμές επισκεπτών ανά δίκτυο {δίκτυο: [AC, DC, HPC]} και χαλασμένα σημεία ανά τοποθεσία."""
    try:
        dl, dstamp = load_zip(path, DYN_URL)
    except Exception as e:
        print("chargers: dynamic file failed: %s" % e)
        return None, {}
    sl = {l["id"]: l for l in locs if l.get("id")}
    prices = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    bad = collections.Counter()
    now = datetime.datetime.now(TZ)
    for l in dl:
        st = sl.get(l.get("id"))
        if not st:
            continue
        net = net_of(st)
        # εκτός ωραρίου (π.χ. κλειστό κατάστημα Lidl) ο φορτιστής δηλώνεται INOPERATIVE: δεν είναι βλάβη
        shut = not open_at(hours_of(st), now)
        kind = {}
        for e in st.get("evses") or []:
            for c in e.get("connectors") or []:
                kw = (c.get("max_electric_power") or 0) / 1000
                kind[(e.get("uid"), c.get("id"))] = "ac" if c.get("power_type") != "DC" else ("hpc" if kw >= 150 else "dc")
        for e in l.get("evses") or []:
            if e.get("status") in BAD and not shut:
                bad[l["id"]] += 1
            for c in e.get("connectors") or []:
                k = kind.get((e.get("uid"), c.get("id")))
                if not k:
                    continue
                for t in c.get("_openapiTariffs") or []:
                    if t.get("type") not in ("AD_HOC_PAYMENT", "DEFAULT"):
                        continue
                    for el in t.get("elements") or []:
                        for pc in el.get("price_components") or []:
                            try:
                                g = float(pc.get("price")) * (1 + float(pc.get("vat") or 0) / 100)
                            except Exception:
                                continue
                            if pc.get("type") == "ENERGY" and 0.05 < g < 1.5:
                                prices[net][k][round(g, 2)] += 1
    known = set(BY_OP.values()) | set(BY_PARTY.values())
    reg = {}
    for net, kk in prices.items():
        if net not in known:
            continue
        row = []
        for k in ("ac", "dc", "hpc"):
            c = kk.get(k)
            row.append(c.most_common(1)[0][0] if c and sum(c.values()) >= 10 else None)
        if any(row):
            reg[net] = row
    return {"d": dstamp, "n": reg}, bad


def dcl_of(new, bad, hrs=None):
    """ταχυφορτιστές (DC) με συντεταγμένες: [δίκτυο, όνομα, πόλη, lat, lon, σημεία, max kW, χαλασμένα σημεία, ωράριο ή ""]"""
    hrs = hrs or {}
    return sorted([[v[0], "" if v[0] == OTHER else v[1]] + v[2:7] + [bad.get(k, 0), hrs.get(k) or ""] for k, v in new.items() if v[7] and v[3] is not None],
                  key=lambda v: (v[3], v[4]))


def region_of(loc, lat, lon):
    pc = "".join(ch for ch in str(loc.get("postal_code") or "") if ch.isdigit())
    r = TK.get(int(pc[:2])) if len(pc) == 5 else None
    if lat is None:
        return r
    near = min(range(len(RC)), key=lambda i: (RC[i][0] - lat) ** 2 + ((RC[i][1] - lon) * 0.8) ** 2)
    if r is None:
        return near
    # Τ.Κ. που δεν ταιριάζει καθόλου με τη θέση (λάθος καταχώριση) → η πλησιέστερη Περιφέρεια
    d = ((RC[r][0] - lat) ** 2 + ((RC[r][1] - lon) * 0.8) ** 2) ** 0.5
    return r if d < 2.2 else near


_DM = None


def _dimoi():
    global _DM
    if _DM is None:
        _DM = []
        try:
            for n, polys in json.load(open(DIMOI, encoding="utf8"))["d"]:
                for p in polys:
                    xs = [c[0] for c in p[0]]; ys = [c[1] for c in p[0]]
                    _DM.append((n, p, min(xs), max(xs), min(ys), max(ys)))
        except (OSError, ValueError, KeyError):
            pass
    return _DM


def _inside(x, y, ring):
    c, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]; xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            c = not c
        j = i
    return c


def dimos_of(lat, lon):
    """Ο δήμος του σημείου· αν πέφτει λίγο έξω από τα (απλοποιημένα) όρια, π.χ. στην ακτή, ο πλησιέστερος ως ~6 km."""
    dm = _dimoi()
    for n, p, x0, x1, y0, y1 in dm:
        if x0 <= lon <= x1 and y0 <= lat <= y1 and _inside(lon, lat, p[0]) and not any(_inside(lon, lat, h) for h in p[1:]):
            return n
    best, bd = None, 0.06 ** 2
    for n, p, x0, x1, y0, y1 in dm:
        if x0 - 0.05 <= lon <= x1 + 0.05 and y0 - 0.05 <= lat <= y1 + 0.05:
            for x, y in p[0]:
                d = ((x - lon) * 0.8) ** 2 + (y - lat) ** 2
                if d < bd:
                    best, bd = n, d
    return best


def _kw(v):
    m = re.search(r"([\d.]+)\s*(kW|W)?", str(v or ""), re.I)
    if not m:
        return 0
    x = float(m.group(1))
    return x / 1000 if (m.group(2) or "").upper() == "W" or x > 2000 else x


def fetch_tesla():
    """[κλειδί, όνομα, πόλη, lat, lon, σημεία, max kW, ανοιχτός σε όλους (1/0/None), Τ.Κ.] από το OpenStreetMap· None αν αποτύχει."""
    # bbox (γρήγορο· το area της Ελλάδας κάνει timeout στο Overpass)· η Τουρκία φεύγει πιο κάτω με τα όρια των δήμων
    q = ('[out:json][timeout:60][bbox:34.7,19.3,41.8,29.7];nwr["amenity"="charging_station"]["brand"~"tesla",i];out center tags;'
         'nwr["amenity"="charging_station"]["operator"~"tesla",i];out center tags;'
         'nwr["amenity"="charging_station"]["name"~"supercharger",i];out center tags;')
    data = None
    for u in OVERPASS:
        try:
            req = urllib.request.Request(u, data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": "ev-walletdrive-bot (github.com/Tsil22/ev-walletdrive)"})
            data = json.loads(urllib.request.urlopen(req, timeout=120).read())
            break
        except Exception as e:
            print("tesla: %s failed: %s" % (u, e))
            time.sleep(5)
    if not data:
        return None
    out, seen = [], set()
    for e in data.get("elements") or []:
        k = "OSM/%s/%s" % (e.get("type"), e.get("id"))
        t = e.get("tags") or {}
        c = e.get("center") or e
        if k in seen or c.get("lat") is None or not dimos_of(c["lat"], c["lon"]):
            continue
        seen.add(k)
        txt = " ".join(str(t.get(x) or "") for x in ("name", "brand", "operator", "network")).lower()
        if "tesla" not in txt and "supercharger" not in txt:
            continue
        kw = max([_kw(v) for x, v in t.items() if x.startswith("socket:") and x.endswith(":output")] + [_kw(t.get("charging_station:output"))] + [0])
        dc = any(x.startswith(("socket:type2_combo", "socket:tesla_supercharger", "socket:chademo")) for x in t)
        # μόνο ταχυφορτιστές: όχι οι «Destination» (AC σε ξενοδοχεία κ.λπ.)
        if "destination" in txt or not ("supercharger" in txt or dc or kw >= 50):
            continue
        pts = 0
        try:
            pts = int(t.get("capacity") or 0)
        except ValueError:
            pass
        if not pts:
            for x, v in t.items():
                if x.startswith("socket:") and x.count(":") == 1 and str(v).isdigit():
                    pts = max(pts, int(v))
        acc = (t.get("access") or "").lower()
        opn = 1 if t.get("authentication:none") == "yes" or "non-tesla" in txt else (0 if acc in ("customers", "private") else None)
        name = re.sub(r"(?i)\btesla\b|\bsupercharger\b|[-–·,]", " ", t.get("name:el") or t.get("name") or "")
        out.append([k, " ".join(name.split())[:50], " ".join(str(t.get("addr:city") or "").split())[:30],
                    round(c["lat"], 5), round(c["lon"], 5), pts, round(kw or 250), opn, t.get("addr:postcode") or ""])
    return out


def tesla_rows():
    """Superchargers από το OpenStreetMap, με συμπλήρωση από την προηγούμενη λήψη (π.χ. «ανοιχτός σε όλους»)."""
    old = read_json(TESLA, {"l": []})
    new = fetch_tesla()
    if new is None or (old["l"] and len(new) < len(old["l"]) * 0.5):
        print("tesla: kept %d stations from %s" % (len(old["l"]), old.get("updated")))
        return old["l"]
    for n in new:
        m = min(old["l"], key=lambda o: dist_m(o, n), default=None)
        if m and dist_m(m, n) < 400:
            # ελληνικό όνομα από την προηγούμενη φορά, αν το OpenStreetMap έχει μόνο λατινικό
            if not n[1] or (re.search("[α-ωΑ-Ω]", m[1]) and not re.search("[α-ωΑ-Ω]", n[1])):
                # δύο σταθμοί δίπλα (π.χ. «Psathopyrgos North / South», ένας σε κάθε ρεύμα): κρατάμε την κατεύθυνση
                d = next((g for e, g in (("north", "Βόρεια"), ("south", "Νότια"), ("east", "Ανατολικά"), ("west", "Δυτικά"))
                          if re.search(r"\b%s\b" % e, n[1], re.I)), "")
                base = re.sub(r"\s+(Βόρεια|Νότια|Ανατολικά|Δυτικά)$", "", m[1]) if d else m[1]
                n[1] = (base + " " + d).strip() if d and not base.endswith(d) else m[1]
            n[2] = n[2] or m[2]
            n[5] = n[5] or m[5]
            if n[7] is None:
                n[7] = m[7]
    json.dump({"updated": datetime.date.today().isoformat(), "src": "OpenStreetMap (ODbL)", "l": new},
              open(TESLA, "w", encoding="utf8"), ensure_ascii=False, indent=0)
    print("tesla: %d Superchargers from OpenStreetMap" % len(new))
    return new


def write_all(locs, bad, stamp):
    """Όλες οι θέσεις για τη λίστα «Φορτιστές»: [δίκτυο, όνομα, πόλη, lat, lon, σημεία, max kW, τύποι (1 AC, 2 DC, 4 HPC), Περιφέρεια, χαλασμένα, δήμος, κλειδί σταθμού, ωράριο]
    ωράριο = δείκτης στη λίστα "h" (-1 = 24ωρο ή άγνωστο)"""
    known = set(BY_OP.values()) | set(BY_PARTY.values())
    rows = []
    size = collections.Counter(net_of(l) for l in locs)
    for l in locs:
        if not l.get("publish", True) or not l.get("id"):
            continue
        v = compact(l)
        if v[5] <= 0 or v[3] is None:
            continue
        mask = 0
        for e in l.get("evses") or []:
            if e.get("status") == "REMOVED":
                continue
            for c in e.get("connectors") or []:
                if c.get("power_type") == "DC":
                    mask |= 4 if (c.get("max_electric_power") or 0) >= 150000 else 2
                else:
                    mask |= 1
        net = v[0] if (v[0] in known or size[v[0]] >= 5) else OTHER
        # ο κωδικός «party/location_id» μένει προσωρινά στο τέλος, για να γίνει 12ο πεδίο μετά τον δήμο
        rows.append([net, "" if net == OTHER else v[1], v[2], v[3], v[4], v[5], v[6], mask, region_of(l, v[3], v[4]), bad.get(l["id"], 0),
                     hours_of(l), "%s/%s" % (l.get("party_id") or "", l["id"])])
    # Tesla Superchargers (OpenStreetMap): χωρίς ζωντανή κατάσταση και τιμή· 14ο πεδίο = ανοιχτός και σε άλλα αυτοκίνητα (1/0/null)
    tes = {}
    for t in tesla_rows():
        city = t[2]
        if not city and rows:
            near = min(rows, key=lambda r: (r[3] - t[3]) ** 2 + ((r[4] - t[4]) * 0.8) ** 2)
            city = near[2]
        rows.append([TESLA_NET, t[1] or ("Supercharger " + city).strip(), city, t[3], t[4], t[5], t[6], 4 if t[6] >= 150 else 2,
                     region_of({"postal_code": t[8] if len(t) > 8 else ""}, t[3], t[4]), 0, "", t[0]])
        tes[t[0]] = t[7]
    rows.sort(key=lambda r: (r[8], r[2], r[1]))
    keys = [r.pop() for r in rows]
    hl = [r.pop() for r in rows]
    htab = sorted({h for h in hl if h})
    hidx = {h: i for i, h in enumerate(htab)}
    # 11ο πεδίο: δείκτης στη λίστα "dimoi" (-1 = άγνωστος)
    dm = [dimos_of(r[3], r[4]) for r in rows]
    # όλοι οι δήμοι (και όσοι δεν έχουν φορτιστή), με Περιφέρεια και κέντρο: "dc" = [[Περιφέρεια, lat, lon]]
    cen = {}
    for n, p, x0, x1, y0, y1 in _dimoi():
        a = (x1 - x0) * (y1 - y0)
        if n not in cen or a > cen[n][0]:
            cen[n] = (a, round(sum(c[1] for c in p[0]) / len(p[0]), 4), round(sum(c[0] for c in p[0]) / len(p[0]), 4))
    names = sorted(cen) or sorted({n for n in dm if n})
    idx = {n: i for i, n in enumerate(names)}
    # 12ο πεδίο: κλειδί σταθμού «party/location_id», ίδιο με το «k» του data.evorama.gr (πρώην ev-data.tsitas.gr) (ζωντανή κατάσταση)
    for r, n, k, h in zip(rows, dm, keys, hl):
        r.append(idx.get(n, -1))
        r.append(k)
        r.append(hidx.get(h, -1))
        if k in tes:
            r.append(tes[k])
    dcs = []
    for n in names:
        if n not in cen:
            dcs.append([-1, None, None]); continue
        la, lo = cen[n][1], cen[n][2]
        reg = collections.Counter(r[8] for r in rows if r[10] == idx[n])
        if reg:
            rg = reg.most_common(1)[0][0]
        else:
            near = min(rows, key=lambda r: (r[3] - la) ** 2 + ((r[4] - lo) * 0.8) ** 2) if rows else None
            rg = near[8] if near else -1
        dcs.append([rg, la, lo])
    json.dump({"updated": stamp, "regions": REGIONS, "dimoi": names, "dc": dcs, "h": htab, "l": rows}, open(ALL_OUT, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    print("chargers: list of %d locations for the app" % len(rows))


def add_dyn(path_dyn=None):
    """Μόνο το δυναμικό μέρος (τιμές + βλάβες) πάνω σε υπάρχον chargers.json, π.χ. όταν το στατικό έχει ήδη περαστεί."""
    snap = read_json(SNAP, None)
    doc = read_json(OUT, None)
    if not snap or not doc:
        return
    locs, stamp = load_zip(None)
    reg, bad = dyn_info(locs, path_dyn)
    write_all(locs, bad, stamp)
    doc["free"] = FREE
    if reg:
        doc["reg"] = reg
        doc["dcl"] = dcl_of(snap["locs"], bad, {l["id"]: hours_of(l) for l in locs if l.get("id")})
        print("chargers: visitor prices for %d networks, %d locations with broken points" % (len(reg["n"]), len(bad)))
    json.dump(doc, open(OUT, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))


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
        print("chargers: registry file %s already processed; refreshing prices and broken points only" % stamp)
        add_dyn()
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
           # ταχυφορτιστές για τις προτάσεις στάσεων στο Ταξίδι (δες dcl_of)
           "dcl": dcl_of(new, {}, {l["id"]: hours_of(l) for l in locs if l.get("id")}),
           "free": FREE}
    reg, bad = dyn_info(locs)
    write_all(locs, bad, stamp)
    if reg:
        doc["reg"] = reg  # τιμές επισκεπτών ανά δίκτυο από το Μητρώο {d, n:{δίκτυο:[AC,DC,HPC]}}
        doc["dcl"] = dcl_of(new, bad, {l["id"]: hours_of(l) for l in locs if l.get("id")})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(doc, open(OUT, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    write_snapshot({"date": stamp, "since": since, "locs": new})
    c = collections.Counter(x["t"] for x in ch)
    print("chargers: visitor prices for %d networks" % len((doc.get("reg") or {}).get("n", {})))
    print("chargers %s: %d locations, %d points; today +%d new, -%d removed, %d point changes%s" % (
        stamp, len(new), doc["total"]["pts"], c["+"], c["-"], c["+p"] + c["-p"],
        ("; skipped as feed errors: " + ", ".join(skipped)) if skipped else ""))


if __name__ == "__main__":
    main()
