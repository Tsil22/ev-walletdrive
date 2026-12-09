"""Ζωντανή κατάσταση φορτιστών από το Μητρώο ΜΥΦΑΗ, για την εφαρμογή (τρέχει από GitHub Actions κάθε ~10 λεπτά).

    python3 -I scripts/live.py OUT.json

Γράφει {"t": ώρα δεδομένων (UTC ISO), "s": {"lat,lon": [ελεύθερα, σε χρήση, χαλασμένα, σύνολο]}}
για κάθε τοποθεσία με συντεταγμένες. Το κλειδί είναι ίδιο με τα lat/lon (5 δεκαδικά) του chargers.json.
"""
import io, json, sys, zipfile, datetime, urllib.request, email.utils

BASE = "https://electrokinisi.yme.gov.gr/public/static_files/"
FREE = {"AVAILABLE"}
BUSY = {"CHARGING", "BLOCKED", "RESERVED"}
BAD = {"OUTOFORDER", "INOPERATIVE"}


def get(name):
    req = urllib.request.Request(BASE + name, headers={"User-Agent": "ev-walletdrive-bot"})
    r = urllib.request.urlopen(req, timeout=120)
    z = zipfile.ZipFile(io.BytesIO(r.read()))
    info = z.infolist()[0]
    try:  # ώρα του αρχείου από το Last-Modified (UTC)· η ώρα μέσα στο zip δεν έχει ζώνη
        t = email.utils.parsedate_to_datetime(r.headers.get("Last-Modified")).astimezone(datetime.timezone.utc).replace(tzinfo=None)
    except Exception:
        t = datetime.datetime.utcnow()
    return json.loads(z.read(info).decode("utf-8-sig"))["Locations"], t


def main(out):
    st, _ = get("GR.IDRO.static.data.latest.json.zip")
    dy, dt = get("GR.IDRO.dynamic.data.latest.json.zip")
    pos = {}
    for l in st:
        co = l.get("coordinates") or {}
        try:
            pos[l["id"]] = "%s,%s" % (round(float(co["latitude"]), 5), round(float(co["longitude"]), 5))
        except Exception:
            pass
    s = {}
    for l in dy:
        k = pos.get(l.get("id"))
        if not k:
            continue
        a = s.setdefault(k, [0, 0, 0, 0])
        for e in l.get("evses") or []:
            x = e.get("status")
            if x == "REMOVED":
                continue
            a[3] += 1
            if x in FREE:
                a[0] += 1
            elif x in BUSY:
                a[1] += 1
            elif x in BAD:
                a[2] += 1
    t = dt
    json.dump({"t": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "s": s}, open(out, "w"), separators=(",", ":"))
    print("live: %d locations, file time %s" % (len(s), t))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "status.json")
