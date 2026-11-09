"""One-off: build flightagg/data/airports.json from OurAirports (public domain). Not run at runtime.

    python tools/build_airports.py [--src DIR]   # DIR holds airports.csv countries.csv regions.csv
Without --src the three CSVs are downloaded from https://davidmegginson.github.io/ourairports-data/ .
"""
import argparse
import csv
import json
import re
import tempfile
import urllib.request
from pathlib import Path

BASE = "https://davidmegginson.github.io/ourairports-data/"
RANK = {"large_airport": 3, "medium_airport": 2, "small_airport": 1}
OUT = Path(__file__).resolve().parent.parent / "flightagg" / "data" / "airports.json"


def rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src")
    src = Path(ap.parse_args().src or tempfile.mkdtemp(prefix="ourairports-"))
    for n in ("airports", "countries", "regions"):
        if not (src / f"{n}.csv").exists():
            urllib.request.urlretrieve(f"{BASE}{n}.csv", src / f"{n}.csv")
    countries = {r["code"]: r["name"] for r in rows(src / "countries.csv")}
    regions = {r["code"]: (r["name"], r["local_code"]) for r in rows(src / "regions.csv")}
    best = {}
    for r in rows(src / "airports.csv"):
        code, rank = r["iata_code"].strip().upper(), RANK.get(r["type"])
        if not rank or len(code) != 3 or r["scheduled_service"] != "yes":
            continue
        rname, rcode = regions.get(r["iso_region"], ("", ""))
        rcode = rcode if rcode.isalpha() and len(rcode) <= 3 else ""
        city = re.sub(r"\s*\(.*?\)", "", r["municipality"]).split(",")[0].strip() or r["name"]
        rec = {"code": code, "name": r["name"], "city": city, "region": rname,
               "region_code": rcode, "country": countries.get(r["iso_country"], r["iso_country"]),
               "country_code": r["iso_country"], "lat": round(float(r["latitude_deg"]), 3),
               "lon": round(float(r["longitude_deg"]), 3), "rank": rank}
        kw = ", ".join(k.strip() for k in r["keywords"].split(",") if k.strip() and len(k.strip()) > 2)[:80]
        if kw:
            rec["kw"] = kw
        if code not in best or best[code]["rank"] < rank:
            best[code] = rec
    out = sorted(best.values(), key=lambda a: a["code"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {len(out)} airports to {OUT} ({OUT.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
