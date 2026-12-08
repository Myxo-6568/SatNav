# screening/make_fake.py
import csv, pathlib
RAW = pathlib.Path(__file__).parent.parent / "data" / "raw"

with open(RAW / "active.csv", newline="") as f:
    reader = csv.DictReader(f)
    header = reader.fieldnames
    iss = next(r for r in reader if r["NORAD_CAT_ID"] == "25544")

fake = dict(iss)
fake["OBJECT_NAME"] = "FAKE-TEST"
fake["NORAD_CAT_ID"] = "900000001"           # obviously not a real object
fake["INCLINATION"] = str(float(iss["INCLINATION"]) + 10.0)

with open(RAW / "zz_fake.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=header)
    w.writeheader(); w.writerow(fake)
print("wrote zz_fake.csv - rerun build_catalog, and DELETE it before real runs")
