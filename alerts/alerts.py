# alerts/alerts.py
# Part 4a: coloured alerts with hysteresis, a beep, and a log file.
import datetime as dt
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

TIERS = ["safe", "watch", "warning", "alert"]
LEVEL = {t: i for i, t in enumerate(TIERS)}
TIER_HEX = {
    "safe": "#2ca02c",
    "watch": "#bcbd22",
    "warning": "#ff7f0e",
    "alert": "#d62728",
}
ANSI = {
    "safe": "\033[92m",
    "watch": "\033[93m",
    "warning": "\033[38;5;208m",
    "alert": "\033[91m",
}
RESET = "\033[0m"


def worst_tier(tiers):
    tiers = list(tiers)
    return max(tiers, key=lambda t: LEVEL[t]) if tiers else "safe"


def describe(e):
    return (
        f"{e.get('name', e.get('secondary_name', '?'))} TCA {e['tca_utc']} UTC "
        f"miss {float(e['miss_km']):.3f} km Pc {float(e['pc']):.1e}"
    )


def raise_alert(e):
    """Print one event as a coloured line."""
    t = e["tier"]
    print(f"{ANSI[t]}[{t.upper():7}] {describe(e)}{RESET}")


class Alerter:
    def __init__(self, log_path=ROOT / "alerts.log", hold=2):
        self.current = "safe"
        self.lower_count = 0
        self.hold = hold
        self.log_path = pathlib.Path(log_path)

    def update(self, new_tier, event=None):
        """Feed the latest worst tier. Returns the (hysteresis-filtered) level."""
        if LEVEL[new_tier] > LEVEL[self.current]:
            self._change(new_tier, event)
        elif LEVEL[new_tier] < LEVEL[self.current]:
            self.lower_count += 1
            if self.lower_count >= self.hold:
                self._change(new_tier, event)
        else:
            self.lower_count = 0
        return self.current

    def _change(self, new_tier, event):
        old, self.current, self.lower_count = self.current, new_tier, 0
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        text = f"{stamp} UTC {old} -> {new_tier}" + (
            f" {describe(event)}" if event else ""
        )
        print(f"{ANSI[new_tier]}ALERT LEVEL: {text}{RESET}")
        if new_tier == "alert":
            sys.stdout.write("\a")  # terminal beep
            sys.stdout.flush()
        with open(self.log_path, "a") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    import pandas as pd

    ev = pd.read_csv(ROOT / "events_scored.csv")
    if ev.empty:
        print("no scored events - status SAFE")
    for e in ev.to_dict("records"):
        raise_alert(e)
    a = Alerter()
    a.update(worst_tier(ev.tier) if len(ev) else "safe")

