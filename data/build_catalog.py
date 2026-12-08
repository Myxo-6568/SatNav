# data/build_catalog.py
import glob, pathlib
import numpy as np
import pandas as pd

HERE = pathlib.Path(__file__).parent
MU, RE = 398600.4418, 6378.137
MAX_AGE_DAYS = 3.0
DEFAULT_RADIUS_M = {"PAY": 1.0, "R/B": 2.0, "DEB": 0.3, "UNK": 0.5}
ISS_ID, ISS_RADIUS_M = 25544, 55.0        # ISS is ~109 m across

def build():
    files = sorted(glob.glob(str(HERE / "raw" / "*.csv")))
    df = pd.concat([pd.read_csv(f, dtype={"EPOCH": str}) for f in files])

    df["EPOCH_DT"] = pd.to_datetime(df["EPOCH"], utc=True)
    # keep only the newest element set per object
    df = df.sort_values("EPOCH_DT").drop_duplicates("NORAD_CAT_ID", keep="last")

    now = pd.Timestamp.now(tz="UTC")
    df["AGE_DAYS"] = (now - df["EPOCH_DT"]).dt.total_seconds() / 86400
    old = df["AGE_DAYS"] > MAX_AGE_DAYS
    print(f"dropping {old.sum()} objects with data older than {MAX_AGE_DAYS} days")
    df = df[~old]

    n = df["MEAN_MOTION"] * 2 * np.pi / 86400          # rad/s
    a = (MU / n**2) ** (1 / 3)                         # km
    df["PERIGEE_KM"] = a * (1 - df["ECCENTRICITY"]) - RE
    df["APOGEE_KM"] = a * (1 + df["ECCENTRICITY"]) - RE
    df = df[df["PERIGEE_KM"] > 100]                   # already re-entering

    sat = pd.read_csv(HERE / "satcat.csv", usecols=["NORAD_CAT_ID", "OBJECT_TYPE", "RCS"])
    df = df.merge(sat, on="NORAD_CAT_ID", how="left")
    df["RADIUS_M"] = np.sqrt(df["RCS"] / np.pi)
    fallback = df["OBJECT_TYPE"].map(DEFAULT_RADIUS_M).fillna(0.5)
    df["RADIUS_M"] = df["RADIUS_M"].fillna(fallback)
    df.loc[df["NORAD_CAT_ID"] == ISS_ID, "RADIUS_M"] = ISS_RADIUS_M

    cols = ["NORAD_CAT_ID", "OBJECT_NAME", "OBJECT_TYPE", "EPOCH", "AGE_DAYS",
            "PERIGEE_KM", "APOGEE_KM", "RADIUS_M"]
    df[cols].to_csv(HERE / "catalog.csv", index=False)
    print(f"catalog.csv: {len(df)} objects")

if __name__ == "__main__":
    build()
