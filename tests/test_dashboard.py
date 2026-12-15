import unittest
from types import SimpleNamespace

from app.dashboard import has_matching_gp_orbit


def gp_record(**changes):
    values = {
        "jdsatepoch": 2460000.0,
        "jdsatepochF": 0.25,
        "no_kozai": 0.067,
        "ecco": 0.0007,
        "inclo": 0.9,
        "nodeo": 1.2,
        "argpo": 2.3,
        "mo": 0.4,
    }
    return SimpleNamespace(**(values | changes))


class MatchingGpOrbitTests(unittest.TestCase):
    def test_accepts_rounding_differences_in_docked_records(self):
        primary = gp_record()
        docked_record = gp_record(
            jdsatepochF=primary.jdsatepochF + 0.0005 / 86400,
            ecco=primary.ecco - 2e-8,
            mo=primary.mo + 5e-7,
        )

        self.assertTrue(has_matching_gp_orbit(primary, docked_record))

    def test_keeps_a_satellite_at_a_distinct_orbital_phase(self):
        self.assertFalse(
            has_matching_gp_orbit(gp_record(), gp_record(mo=0.41))
        )

    def test_keeps_a_satellite_with_a_different_epoch(self):
        self.assertFalse(
            has_matching_gp_orbit(gp_record(), gp_record(jdsatepochF=0.26))
        )


if __name__ == "__main__":
    unittest.main()
