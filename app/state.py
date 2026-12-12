# app/state.py
# Loads the catalog and builds the "world": primary satellite + nearby objects.
import datetime as dt
from types import SimpleNamespace
import pathlib
import pandas as pd
from sgp4.api import Satrec
from sgp4 import omm
from data.positions import load_satrecs
from orbit.custom import load_config, satrec_from_config, perigee_apogee, iss_satrec

ROOT = pathlib.Path(__file__).resolve().parent.parent
ISS_ID, ISS_RADIUS_M = 25544, 55.0
FAKE_ID, CUSTOM_ID = 900000001, 999999999


def jd_to_datetime(jd, fr):
    return dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(
        days=(jd - 2440587.5) + fr
    )


def _fake_satrec():
    with open(ROOT / "data" / "raw" / "active.csv") as f:
        fields = dict(
            next(r for r in omm.parse_csv(f) if r["NORAD_CAT_ID"] == "25544")
        )
    fields["INCLINATION"] = str(float(fields["INCLINATION"]) + 10.0)
    fields["NORAD_CAT_ID"] = "0"
    sat = Satrec()
    omm.initialize(sat, fields)
    return sat


def load_world(custom=False, demo=False, margin_km=50.0):
    cat = pd.read_csv(ROOT / "data" / "catalog.csv")
    if FAKE_ID in set(cat.NORAD_CAT_ID):
        raise SystemExit(
            "zz_fake.csv is still in data/raw - delete it and rebuild the catalog"
        )

    ids, sats = load_satrecs()
    idx = {int(n): i for i, n in enumerate(ids)}
    if ISS_ID not in idx:
        raise SystemExit(
            "ISS (25544) missing from catalog - check data/raw/active.csv"
        )

    names = dict(zip(cat.NORAD_CAT_ID, cat.OBJECT_NAME))
    radius = dict(zip(cat.NORAD_CAT_ID, cat.RADIUS_M))
    radius[ISS_ID] = ISS_RADIUS_M

    iss = sats[idx[ISS_ID]]
    start = dt.datetime.now(dt.timezone.utc)

    if custom:
        cfg = load_config()
        primary = satrec_from_config(cfg, start, iss=iss)
        pid = CUSTOM_ID
        names[pid] = cfg["name"]
        radius[pid] = float(cfg.get("radius_m", 1.0))
        per, apo = perigee_apogee(primary)
    else:
        primary, pid = iss, ISS_ID
        row = cat.loc[cat.NORAD_CAT_ID == ISS_ID].iloc[0]
        per, apo = float(row.PERIGEE_KM), float(row.APOGEE_KM)

    near = cat[
        (cat.PERIGEE_KM <= apo + margin_km)
        & (cat.APOGEE_KM >= per - margin_km)
        & (cat.NORAD_CAT_ID != pid)
    ]
    sec_ids = [int(n) for n in near.NORAD_CAT_ID if int(n) in idx]
    secs = [sats[idx[n]] for n in sec_ids]

    if demo:
        secs.append(_fake_satrec())
        sec_ids.append(FAKE_ID)
        names[FAKE_ID], radius[FAKE_ID] = "FAKE-TEST", 1.0
        start = jd_to_datetime(
            iss.jdsatepoch, iss.jdsatepochF
        )  # fake is close only near epoch

    print(
        f"primary: {names[pid]} ({per:.0f}-{apo:.0f} km) | "
        f"{len(secs)} objects within +/-{margin_km:.0f} km of its height"
    )
    return SimpleNamespace(
        primary=primary,
        primary_id=pid,
        primary_name=names[pid],
        radius=radius,
        secs=secs,
        sec_ids=sec_ids,
        names=names,
        start=start,
        demo=demo,
        custom=custom,
    )