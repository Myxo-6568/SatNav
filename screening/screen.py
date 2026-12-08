# screening/screen.py
import datetime as dt
import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from sgp4.api import SatrecArray
from data.positions import load_satrecs, times_from, start_jd

ISS_ID     = 25544
HORIZON_S  = 3 * 86400     # look 3 days ahead
DT         = 30.0          # coarse step, seconds
CHUNK      = 240           # steps per chunk (2 hours)
MARGIN_KM  = 25.0          # altitude filter margin
REPORT_KM  = 5.0           # close-approach threshold
DOCKED_KM  = 10.0          # never farther than this = docked

def run(start=None):
    start = start or dt.datetime.now(dt.timezone.utc)
    cat = pd.read_csv("data/catalog.csv")
    ids, sats = load_satrecs()
    idx = {nid: i for i, nid in enumerate(ids)}

    # 2.2 altitude filter
    iss = cat.loc[cat.NORAD_CAT_ID == ISS_ID].iloc[0]
    near = cat[(cat.PERIGEE_KM <= iss.APOGEE_KM + MARGIN_KM) &
               (cat.APOGEE_KM >= iss.PERIGEE_KM - MARGIN_KM) &
               (cat.NORAD_CAT_ID != ISS_ID)]
    sec_ids = np.array([n for n in near.NORAD_CAT_ID if n in idx])
    print(f"altitude filter kept {len(sec_ids)} of {len(cat)} objects")

    primary = sats[idx[ISS_ID]]
    secs = [sats[idx[n]] for n in sec_ids]
    prim_arr, sec_arr = SatrecArray([primary]), SatrecArray(secs)

    # 2.3 coarse sweep
    t_all = np.arange(0, HORIZON_S + DT, DT)
    brackets, max_dist = [], np.zeros(len(secs))
    for k0 in range(0, len(t_all) - 1, CHUNK):
        t = t_all[k0 : k0 + CHUNK + 1]
        jd, fr = times_from(start, t)
        _, rp, vp = prim_arr.sgp4(jd, fr)
        _, rs, vs = sec_arr.sgp4(jd, fr)
        rel, vrel = rs - rp, vs - vp
        d = np.maximum(np.linalg.norm(rel, axis=2), 1e-9)
        rdot = np.einsum("nmk,nmk->nm", rel, vrel) / d
        speed = np.linalg.norm(vrel, axis=2)
        max_dist = np.fmax(max_dist, np.nanmax(d, axis=1))
        switch = (rdot[:, :-1] < 0) & (rdot[:, 1:] >= 0)
        nearest = np.minimum(d[:, :-1], d[:, 1:])
        gate = REPORT_KM + 1.2 * speed[:, :-1] * DT / 2
        for i, k in zip(*np.nonzero(switch & (nearest < gate))):
            brackets.append((i, t[k], t[k + 1]))
    docked = set(np.nonzero(max_dist < DOCKED_KM)[0])
    print(f"{len(brackets)} candidate approaches; skipping {len(docked)} docked objects")

    # 2.4 + 2.5 refine and describe
    jd0, fr0 = start_jd(start)
    def state(sat, t):
        _, r, v = sat.sgp4(jd0, fr0 + t / 86400.0)
        return np.array(r), np.array(v)

    names = cat.set_index("NORAD_CAT_ID")["OBJECT_NAME"]
    rows = []
    for i, t_lo, t_hi in brackets:
        if i in docked:
            continue
        sec = secs[i]
        f = lambda t: np.linalg.norm(state(sec, t)[0] - state(primary, t)[0])
        res = minimize_scalar(f, bounds=(t_lo, t_hi), method="bounded",
                              options={"xatol": 0.01})
        tca = res.x
        rp, vp = state(primary, tca); rs, vs = state(sec, tca)
        dr, dv = rs - rp, vs - vp
        R = rp / np.linalg.norm(rp)
        N = np.cross(rp, vp); N /= np.linalg.norm(N)
        T = np.cross(N, R)
        rows.append(dict(
            secondary_id=int(sec_ids[i]),
            secondary_name=names.get(sec_ids[i], ""),
            tca_utc=(start + dt.timedelta(seconds=float(tca))).isoformat(timespec="seconds"),
            miss_km=round(float(res.fun), 3),
            rel_speed_kms=round(float(np.linalg.norm(dv)), 3),
            radial_km=round(float(dr @ R), 3),
            along_km=round(float(dr @ T), 3),
            cross_km=round(float(dr @ N), 3)))

    out = pd.DataFrame(rows).sort_values("miss_km") if rows else pd.DataFrame()
    if len(out):
        out[out.miss_km < REPORT_KM].sort_values("tca_utc").to_csv("events.csv", index=False)
        out.head(20).to_csv("closest.csv", index=False)
        print(out.head(10).to_string(index=False))
    print(f"{int((out.miss_km < REPORT_KM).sum()) if len(out) else 0} events under {REPORT_KM} km")

if __name__ == "__main__":
    run()
