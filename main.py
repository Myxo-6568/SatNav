# main.py
# SatNav: download -> catalog -> screen -> risk -> alerts -> live app.
import argparse
import pandas as pd


def main():
    ap = argparse.ArgumentParser(
        description="SatNav TLE-based collision detection"
    )
    ap.add_argument(
        "--download",
        action="store_true",
        help="download fresh CelesTrak data first (at most once per 2 hours)",
    )
    ap.add_argument(
        "--custom",
        action="store_true",
        help="protect your own satellite from orbit/my_satellite.json",
    )
    ap.add_argument(
        "--demo",
        action="store_true",
        help="add the FAKE-TEST satellite and start at the ISS data epoch",
    )
    ap.add_argument(
        "--hours",
        type=float,
        default=72.0,
        help="look-ahead window in hours",
    )
    ap.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="starting time speed in the app",
    )
    ap.add_argument(
        "--no-gui",
        action="store_true",
        help="screen and print alerts only",
    )
    a = ap.parse_args()

    if a.download:
        from data.download import download_all

        download_all()
        from data.build_catalog import build

        build()

    from app.state import load_world
    from screening.engine import screen
    from risk.risk import score_rows, WATCH_KM
    from alerts.alerts import raise_alert

    world = load_world(custom=a.custom, demo=a.demo)
    print(f"screening {a.hours:g} h ahead from {world.start:%Y-%m-%d %H:%M} UTC")
    rows = screen(
        world.primary,
        world.secs,
        world.sec_ids,
        world.start,
        horizon_s=a.hours * 3600,
        keep_km=50.0,
        progress=True,
    )
    events = score_rows(rows, world)

    tag = "_demo" if a.demo else "_custom" if a.custom else ""
    df = pd.DataFrame(events)
    if len(df):
        df = df.drop(columns="tca")
        df.to_csv(f"events_scored{tag}.csv", index=False)
        df[df.miss_km < WATCH_KM].to_csv(f"events{tag}.csv", index=False)

    close = [e for e in events if e["miss_km"] < WATCH_KM]
    print(
        f"{len(events)} approaches within 50 km, {len(close)} within "
        f"{WATCH_KM:g} km (saved events_scored{tag}.csv)"
    )
    for e in close:
        raise_alert(e)

    if not a.no_gui:
        from app.live import run_app

        print("opening live window - close it to quit")
        run_app(world, events, speed=a.speed, horizon_s=a.hours * 3600)


if __name__ == "__main__":
    main()