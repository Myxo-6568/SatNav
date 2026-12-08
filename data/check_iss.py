# data/check_iss.py
import pathlib
from sgp4 import omm
from skyfield.api import load, EarthSatellite, wgs84

RAW = pathlib.Path(__file__).parent / "raw" / "stations.csv"
ts = load.timescale()
with open(RAW) as f:
    fields = next(r for r in omm.parse_csv(f) if r["NORAD_CAT_ID"] == "25544")
iss = EarthSatellite.from_omm(ts, fields)
t = ts.now()
pos = wgs84.geographic_position_of(iss.at(t))
print(t.utc_strftime(), "UTC")
print(f"lat {pos.latitude.degrees:.2f}  lon {pos.longitude.degrees:.2f}  "
      f"height {pos.elevation.km:.1f} km")
