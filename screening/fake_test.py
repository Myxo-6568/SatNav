import pandas as pd
from screening.screen import run

FAKE_ID, ISS_ID = 900000001, 25544

cat = pd.read_csv("data/catalog.csv", dtype={"EPOCH": str})
if FAKE_ID not in set(cat.NORAD_CAT_ID):
    raise SystemExit(
        "FAKE-TEST is not in the catalog. Run make_fake, then build_catalog, first."
    )

epoch_text = cat.loc[cat.NORAD_CAT_ID == ISS_ID, "EPOCH"].iloc[0]
start = pd.to_datetime(epoch_text, utc=True).to_pydatetime()
print("screening from the ISS data epoch:", start.isoformat())
run(start=start)