import math
import pathlib
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent

# thresholds: change these to tune the detector
WATCH_KM = 5.0
WARN_KM = 1.0
PC_WARN = 1e-5   # 1 in 100,000
PC_ALERT = 1e-4  # 1 in 10,000

ISS_ID, ISS_RADIUS_M = 25544, 55.0
DEFAULT_RADIUS_M = 1.0


def pc_max(radius_m, miss_km):
    """Alfano maximum probability of collision. radius_m = combined radius."""
    r_km = radius_m / 1000.0
    if miss_km <= r_km:
        return 1.0
    return min(1.0, r_km * r_km / (math.e * miss_km * miss_km))


def tier(miss_km, pc):
    if pc > PC_ALERT:
        return "alert"
    if miss_km < WARN_KM or pc > PC_WARN:
        return "warning"
    if miss_km < WATCH_KM:
        return "watch"
    return "safe"


def score_rows(rows, world):
    """Add name, combined radius, pc and tier to event dicts from screening.engine."""
    prim_r = world.radius.get(world.primary_id, DEFAULT_RADIUS_M)
    out = []
    for r in rows:
        sid = r["secondary_id"]
        R = prim_r + world.radius.get(sid, DEFAULT_RADIUS_M)
        pc = pc_max(R, r["miss_km"])
        out.append(
            dict(
                r,
                name=world.names.get(sid, str(sid)),
                combined_radius_m=round(R, 2),
                pc=pc,
                tier=tier(r["miss_km"], pc),
            )
        )
    return out


def score_csv(events_path="events.csv", out_path="events_scored.csv"):
    """Part 3 handoff: read step 2's events.csv, write events_scored.csv."""
    ev = pd.read_csv(ROOT / events_path)
    cat = pd.read_csv(ROOT / "data" / "catalog.csv")
    radius = dict(zip(cat.NORAD_CAT_ID, cat.RADIUS_M))
    radius.setdefault(900000001, DEFAULT_RADIUS_M)  # FAKE-TEST
    radius[ISS_ID] = ISS_RADIUS_M

    if ev.empty:
        print(f"{events_path} has no events - nothing to score")
        ev.assign(pc=[], tier=[]).to_csv(ROOT / out_path, index=False)
        return ev

    R = ISS_RADIUS_M + ev.secondary_id.map(radius).fillna(DEFAULT_RADIUS_M)
    ev["combined_radius_m"] = R.round(2)
    ev["pc"] = [pc_max(r, d) for r, d in zip(R, ev.miss_km)]
    ev["tier"] = [tier(d, p) for d, p in zip(ev.miss_km, ev.pc)]
    ev.to_csv(ROOT / out_path, index=False)
    print(
        ev[["secondary_name", "tca_utc", "miss_km", "pc", "tier"]].to_string(
            index=False
        )
    )
    print(f"wrote {out_path}: {len(ev)} events")
    return ev


if __name__ == "__main__":
    import sys

    score_csv(*sys.argv[1:3])