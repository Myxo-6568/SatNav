# orbit/custom.py
# Turns orbit/my_satellite.json into an SGP4 satellite starting at a given time.
import datetime as dt
import json
import math
import pathlib
import numpy as np
from sgp4.api import Satrec, WGS72, jday
from sgp4 import omm

ROOT = pathlib.Path(__file__).resolve().parent.parent
CFG_PATH = ROOT / "orbit" / "my_satellite.json"

MU72, RE72 = 398600.8, 6378.135  # WGS-72 constants used inside SGP4
RHO0 = 0.15696615                # SGP4 reference density, kg/m^2/Earth radius


def load_config(path=CFG_PATH):
    return json.loads(pathlib.Path(path).read_text())


def _jd(when):
    return jday(
        when.year,
        when.month,
        when.day,
        when.hour,
        when.minute,
        when.second + when.microsecond / 1e6,
    )


def ballistic(cfg):
    """Cd*A/m in m^2/kg."""
    if "bstar" in cfg:
        return 2.0 * float(cfg["bstar"]) / RHO0
    return cfg.get("cd", 2.2) * cfg.get("area_m2", 0.06) / cfg.get("mass_kg", 4.0)


def bstar(cfg):
    return float(cfg["bstar"]) if "bstar" in cfg else 0.5 * RHO0 * ballistic(cfg)


def iss_satrec():
    with open(ROOT / "data" / "raw" / "active.csv") as f:
        fields = next(r for r in omm.parse_csv(f) if r["NORAD_CAT_ID"] == "25544")
    sat = Satrec()
    omm.initialize(sat, fields)
    return sat


def current_raan_deg(sat, when):
    """RAAN of a satellite's orbit at time `when`, from its position and velocity."""
    jd, fr = _jd(when)
    err, r, v = sat.sgp4(jd, fr)
    if err:
        raise ValueError(f"SGP4 error {err} while reading RAAN")
    h = np.cross(r, v)
    node = np.cross([0.0, 0.0, 1.0], h)
    return math.degrees(math.atan2(node[1], node[0])) % 360.0


def satrec_from_config(cfg, epoch, iss=None):
    per, apo = float(cfg["perigee_km"]), float(cfg["apogee_km"])
    inc = float(cfg["inclination_deg"])
    if apo < per:
        raise ValueError("apogee_km must be greater than or equal to perigee_km")
    if per < 160:
        raise ValueError(
            "perigee below 160 km: the satellite would re-enter within hours"
        )
    if not 0 <= inc <= 180:
        raise ValueError("inclination_deg must be between 0 and 180")

    rp, ra = RE72 + per, RE72 + apo
    a = (rp + ra) / 2.0
    e = (ra - rp) / (ra + rp)
    n_rad_min = math.sqrt(MU72 / a**3) * 60.0

    raan = cfg.get("raan_deg", 0.0)
    if raan == "iss":
        raan = current_raan_deg(iss or iss_satrec(), epoch)

    jd, fr = _jd(epoch)
    sat = Satrec()
    sat.sgp4init(
        WGS72,
        "i",
        99999,
        (jd + fr) - 2433281.5,
        bstar(cfg),
        0.0,
        0.0,
        e,
        math.radians(cfg.get("arg_perigee_deg", 0.0)),
        math.radians(inc),
        math.radians(cfg.get("mean_anomaly_deg", 0.0)),
        n_rad_min,
        math.radians(float(raan)),
    )
    if sat.error != 0:
        raise ValueError(f"SGP4 rejected this orbit (error code {sat.error})")
    return sat


def perigee_apogee(sat):
    a = sat.a * sat.radiusearthkm
    return (
        a * (1 - sat.ecco) - sat.radiusearthkm,
        a * (1 + sat.ecco) - sat.radiusearthkm,
    )


def describe(cfg, sat):
    per, apo = perigee_apogee(sat)
    period_min = 2 * math.pi / sat.no_kozai
    inc = math.degrees(sat.inclo)
    print(f"Satellite      : {cfg['name']}")
    print(f"Perigee/apogee : {per:.1f} / {apo:.1f} km")
    print(f"Period         : {period_min:.2f} min ({1440 / period_min:.2f} orbits/day)")
    print(
        f"Inclination    : {inc:.2f} deg (ground track reaches +/-"
        f"{min(inc, 180 - inc):.1f} deg latitude)"
    )
    print(f"RAAN           : {math.degrees(sat.nodeo):.2f} deg")
    print(f"B* (drag term) : {sat.bstar:.3e}")


if __name__ == "__main__":
    cfg = load_config()
    now = dt.datetime.now(dt.timezone.utc)
    sat = satrec_from_config(cfg, now)
    describe(cfg, sat)
    from orbit.hifi import compare

    compare(sat, ballistic(cfg), hours=24, title=cfg["name"])