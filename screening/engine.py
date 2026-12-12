# screening/engine.py
# General close-approach search: any primary, any start time, any window.
import datetime as dt
import warnings
import numpy as np
from scipy.optimize import minimize_scalar
from sgp4.api import SatrecArray
from data.positions import times_from, start_jd

warnings.filterwarnings("ignore", category=RuntimeWarning)  # all-NaN rows from decayed objects

DT = 30.0          # coarse step, s
CHUNK = 240        # steps per chunk (2 h); lower to 120 if you get MemoryError
DOCKED_KM = 10.0   # never farther than this = docked / co-flying, skipped


def screen(primary, secs, sec_ids, start, horizon_s=3 * 86400, keep_km=5.0, progress=False):
    """Return a list of dicts, one per close approach with miss < keep_km, sorted by time."""
    if len(secs) == 0:
        return []

    prim_arr, sec_arr = SatrecArray([primary]), SatrecArray(list(secs))
    t_all = np.arange(0.0, horizon_s + DT, DT)
    brackets, max_dist = [], np.zeros(len(secs))

    for k0 in range(0, len(t_all) - 1, CHUNK):
        t = t_all[k0:k0 + CHUNK + 1]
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
        gate = keep_km + 1.2 * speed[:, :-1] * DT / 2
        for i, k in zip(*np.nonzero(switch & (nearest < gate))):
            brackets.append((int(i), float(t[k]), float(t[k + 1])))

        if progress:
            done = min(100, int(100 * (k0 + CHUNK) / len(t_all)))
            print(f"\r  screening... {done}%", end="", flush=True)

    if progress:
        print()

    docked = set(np.nonzero(max_dist < DOCKED_KM)[0].tolist())
    jd0, fr0 = start_jd(start)

    def state(sat, t):
        _, r, v = sat.sgp4(jd0, fr0 + t / 86400.0)
        return np.array(r), np.array(v)

    rows = []
    for i, t_lo, t_hi in brackets:
        if i in docked:
            continue
        sec = secs[i]
        f = lambda t: float(np.linalg.norm(state(sec, t)[0] - state(primary, t)[0]))
        res = minimize_scalar(
            f, bounds=(t_lo, t_hi), method="bounded", options={"xatol": 0.01}
        )
        if not np.isfinite(res.fun) or res.fun > keep_km:
            continue

        rp, vp = state(primary, res.x)
        rs, vs = state(sec, res.x)
        dr, dv = rs - rp, vs - vp
        R = rp / np.linalg.norm(rp)
        N = np.cross(rp, vp)
        N /= np.linalg.norm(N)
        T = np.cross(N, R)
        tca = start + dt.timedelta(seconds=float(res.x))

        rows.append(
            dict(
                secondary_id=int(sec_ids[i]),
                tca=tca,
                tca_utc=tca.isoformat(timespec="seconds"),
                miss_km=round(float(res.fun), 3),
                rel_speed_kms=round(float(np.linalg.norm(dv)), 3),
                radial_km=round(float(dr @ R), 3),
                along_km=round(float(dr @ T), 3),
                cross_km=round(float(dr @ N), 3),
            )
        )

    rows.sort(key=lambda r: r["tca"])
    return rows