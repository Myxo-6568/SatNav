# data/positions.py
import glob, pathlib
import numpy as np
import pandas as pd
from sgp4.api import Satrec, SatrecArray, jday
from sgp4 import omm

HERE = pathlib.Path(__file__).parent

def start_jd(start):
    """datetime (UTC) -> (jd, fr) Julian date in two parts."""
    return jday(start.year, start.month, start.day, start.hour, start.minute,
                start.second + start.microsecond / 1e6)

def times_from(start, seconds):
    """Start time + array of seconds -> arrays (jd, fr) for SGP4."""
    jd0, fr0 = start_jd(start)
    s = np.atleast_1d(np.asarray(seconds, dtype=float))
    return np.full(s.shape, jd0), fr0 + s / 86400.0

def load_satrecs():
    """Return (ids, satrecs) for every object in catalog.csv."""
    cat = pd.read_csv(HERE / "catalog.csv", dtype={"EPOCH": str})
    wanted = dict(zip(cat["NORAD_CAT_ID"], cat["EPOCH"]))   # id -> exact epoch text
    ids, sats = [], []
    for path in sorted(glob.glob(str(HERE / "raw" / "*.csv"))):
        with open(path) as f:
            for fields in omm.parse_csv(f):
                nid = int(fields["NORAD_CAT_ID"])
                if wanted.get(nid) != fields["EPOCH"]:
                    continue                      # not in catalog, or an older copy
                fields = dict(fields, NORAD_CAT_ID="0")   # avoid the 5-digit limit
                sat = Satrec()
                omm.initialize(sat, fields)
                ids.append(nid); sats.append(sat)
                del wanted[nid]                   # take each object once
    return np.array(ids), sats

class Propagator:
    def __init__(self):
        self.ids, self.sats = load_satrecs()
        self.array = SatrecArray(self.sats)
        self.index = {nid: i for i, nid in enumerate(self.ids)}

    def get_positions(self, jd, fr):
        """
        jd, fr : arrays of length m (from times_from)
        returns ids (n,), r (n, m, 3) km, v (n, m, 3) km/s   [TEME frame]
        """
        err, r, v = self.array.sgp4(jd, fr)
        bad = err != 0
        r[bad] = np.nan
        v[bad] = np.nan
        return self.ids, r, v
