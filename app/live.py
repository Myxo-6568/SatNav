# app/live.py
# Live collision-monitoring dashboard (matplotlib).
import datetime as dt
import threading
import time
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from sgp4.api import SatrecArray
from data.positions import times_from
from screening.engine import screen
from risk.risk import score_rows
from alerts.alerts import Alerter, TIER_HEX, worst_tier

RE = 6378.137
N_NEAR = 10
RESCREEN_EVERY_S = 600      # simulated seconds between background re-screens
RESCREEN_HORIZON_S = 6 * 3600  # each re-screen looks 6 h ahead
LOCAL_BOX_KM = 300
UTC = dt.timezone.utc


def gmst(jd):
    """Greenwich sidereal angle (rad) rotates TEME positions into Earth-fixed."""
    t = (jd - 2451545.0) / 36525.0
    sec = (
        67310.54841
        + (876600 * 3600 + 8640184.812866) * t
        + 0.093104 * t**2
        - 6.2e-6 * t**3
    )
    return np.radians((sec % 86400.0) / 240.0)


def latlon(r, jd):
    lon = np.degrees(np.arctan2(r[..., 1], r[..., 0]) - gmst(jd))
    lon = (lon + 180.0) % 360.0 - 180.0
    lat = np.degrees(np.arctan2(r[..., 2], np.hypot(r[..., 0], r[..., 1])))
    return lat, lon


def break_wrap(lon, lat):
    """Insert gaps where the track jumps across the 180 deg line."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    jumps = np.where(np.abs(np.diff(lon)) > 180)[0] + 1
    return np.insert(lon, jumps, np.nan), np.insert(lat, jumps, np.nan)


def hms(seconds):
    s = int(abs(seconds))
    return (
        ("-" if seconds < 0 else "")
        + f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
    )


def dist_colour(d):
    return (
        "#d62728"
        if d < 5
        else "#ff7f0e"
        if d < 25
        else "#bcbd22"
        if d < 100
        else "#7f7f7f"
    )


class LiveApp:
    def __init__(self, world, events, speed=1.0):
        self.w = world
        self.events = sorted(events, key=lambda e: e["tca"])
        self.prim = SatrecArray([world.primary])
        self.sec = SatrecArray(list(world.secs))
        self.ids = list(world.sec_ids)
        self.speed, self.paused, self.local = float(speed), False, False
        self.sim_anchor, self.wall_anchor = world.start, time.time()
        self.alerter = Alerter()
        self.lock, self.busy = threading.Lock(), False
        self.last_screen = world.start
        self.track_at = None
        self.period_s = 2 * np.pi / world.primary.no_kozai * 60.0
        self._build()

    # clock
    def now(self):
        if self.paused:
            return self.sim_anchor
        return self.sim_anchor + dt.timedelta(
            seconds=(time.time() - self.wall_anchor) * self.speed
        )

    def _reanchor(self, when=None):
        self.sim_anchor, self.wall_anchor = (when or self.now()), time.time()

    # figure
    def _build(self):
        self.fig = plt.figure(figsize=(15, 9))
        try:
            self.fig.canvas.manager.set_window_title("SatNav live collision monitor")
        except AttributeError:
            pass

        gs = self.fig.add_gridspec(
            3,
            2,
            width_ratios=[1.05, 1],
            height_ratios=[1, 1, 0.85],
            left=0.03,
            right=0.98,
            top=0.92,
            bottom=0.04,
            hspace=0.3,
        )
        self.ax3 = self.fig.add_subplot(gs[0:2, 0], projection="3d")
        self.axm = self.fig.add_subplot(gs[0, 1])
        self.axn = self.fig.add_subplot(gs[1, 1])
        self.axn.axis("off")
        self.axe = self.fig.add_subplot(gs[2, :])
        self.axe.axis("off")

        u, v = np.meshgrid(np.linspace(0, 2 * np.pi, 36), np.linspace(0, np.pi, 18))
        self.earth = self.ax3.plot_wireframe(
            RE * np.cos(u) * np.sin(v),
            RE * np.sin(u) * np.sin(v),
            RE * np.cos(v),
            color="#7aa6c2",
            linewidth=0.3,
        )
        (self.track3,) = self.ax3.plot([0], [0], [0], color="#1f4e79", lw=1)
        self.p3 = self.ax3.scatter(
            [0], [0], [0], s=90, c="#d62728", marker="*", depthshade=False
        )
        self.n3 = self.ax3.scatter(
            [0] * N_NEAR,
            [0] * N_NEAR,
            [0] * N_NEAR,
            s=22,
            c="#7f7f7f",
            depthshade=False,
        )
        self.links = [
            self.ax3.plot([0], [0], [0], lw=0.9, color="#ff7f0e")[0]
            for _ in range(3)
        ]
        self.ax3.set_box_aspect((1, 1, 1))

        self.axm.set_xlim(-180, 180)
        self.axm.set_ylim(-90, 90)
        self.axm.set_xticks(range(-180, 181, 60))
        self.axm.set_yticks(range(-90, 91, 30))
        self.axm.grid(alpha=0.3)
        self.axm.set_title("Ground track (lat / lon)", fontsize=10)
        self.axm.axhline(0, color="#999", lw=0.6)
        (self.trackm,) = self.axm.plot([], [], color="#1f4e79", lw=1)
        (self.nm,) = self.axm.plot([], [], "o", color="#ff7f0e", ms=3)
        (self.pm,) = self.axm.plot([], [], "*", color="#d62728", ms=13)

        self.txt_near = self.axn.text(
            0, 1, "", family="monospace", fontsize=8.5, va="top"
        )
        self.txt_evt = self.axe.text(
            0, 1, "", family="monospace", fontsize=8.5, va="top"
        )
        self.banner = self.fig.text(
            0.5,
            0.985,
            "",
            ha="center",
            va="top",
            fontsize=13,
            color="white",
            weight="bold",
            bbox=dict(boxstyle="round,pad=0.4", fc=TIER_HEX["safe"], ec="none"),
        )
        self.footer = self.fig.text(
            0.5, 0.935, "", ha="center", va="top", fontsize=9, color="#333"
        )
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)

    # background re-screen
    def rescreen(self, when):
        if self.busy:
            return
        self.busy, self.last_screen = True, when

        def work():
            try:
                rows = screen(
                    self.w.primary,
                    self.w.secs,
                    self.w.sec_ids,
                    when,
                    horizon_s=RESCREEN_HORIZON_S,
                    keep_km=50.0,
                )
                scored = score_rows(rows, self.w)
                cut = when + dt.timedelta(seconds=RESCREEN_HORIZON_S)
                with self.lock:
                    later = [e for e in self.events if e["tca"] > cut]
                    self.events = sorted(later + scored, key=lambda e: e["tca"])
            except Exception as exc:
                print("re-screen failed:", exc)
            finally:
                self.busy = False

        threading.Thread(target=work, daemon=True).start()

    # one animation frame
    def frame(self, _):
        now = self.now()
        jd, fr = times_from(now, [0.0])
        jd_now = jd[0] + fr[0]

        _, rp, vp = self.prim.sgp4(jd, fr)
        rp, vp = rp[0, 0], vp[0, 0]
        _, rs, vs = self.sec.sgp4(jd, fr)
        rs, vs = rs[:, 0], vs[:, 0]

        rel, vrel = rs - rp, vs - vp
        d = np.linalg.norm(rel, axis=1)
        d = np.where(np.isfinite(d), d, np.inf)
        near = np.argsort(d)[:N_NEAR]
        near = near[np.isfinite(d[near])]

        # live linear closest-approach prediction
        rv = np.einsum("ij,ij->i", rel[near], vrel[near])
        vv = np.maximum(np.einsum("ij,ij->i", vrel[near], vrel[near]), 1e-12)
        tstar = -rv / vv
        cpa = np.where(
            tstar > 0,
            np.linalg.norm(rel[near] + vrel[near] * tstar[:, None], axis=1),
            d[near],
        )

        # orbit track, refreshed every 30 simulated seconds
        if (
            self.track_at is None
            or abs((now - self.track_at).total_seconds()) > 30
        ):
            t = np.linspace(0, self.period_s, 240)
            tj, tf = times_from(now, t)
            _, tr, _ = self.prim.sgp4(tj, tf)
            self.track_r = tr[0]
            self.track_ll = latlon(self.track_r, tj + tf)
            self.track_at = now

        cols = [dist_colour(x) for x in d[near]]
        if self.local:
            pts = rel[near]
            inside = np.all(np.abs(pts) < LOCAL_BOX_KM, axis=1)
            pts = np.where(inside[:, None], pts, np.nan)
            centre, box = np.zeros(3), LOCAL_BOX_KM
            self.earth.set_visible(False)
            self.track3.set_visible(False)
        else:
            pts, centre = rs[near], rp
            box = np.linalg.norm(rp) + 1500
            self.earth.set_visible(True)
            self.track3.set_visible(True)
            self.track3.set_data_3d(*self.track_r.T)

        self.p3._offsets3d = ([centre[0]], [centre[1]], [centre[2]])
        self.n3._offsets3d = (pts[:, 0], pts[:, 1], pts[:, 2])
        self.n3.set_facecolors(cols)
        self.n3.set_edgecolors(cols)

        for j, line in enumerate(self.links):
            if j < len(near) and np.all(np.isfinite(pts[j])):
                line.set_data_3d(
                    [centre[0], pts[j, 0]],
                    [centre[1], pts[j, 1]],
                    [centre[2], pts[j, 2]],
                )
                line.set_visible(True)
            else:
                line.set_visible(False)

        c = centre if self.local else np.zeros(3)
        for setlim, k in (
            (self.ax3.set_xlim, 0),
            (self.ax3.set_ylim, 1),
            (self.ax3.set_zlim, 2),
        ):
            setlim(c[k] - box, c[k] + box)

        self.ax3.set_title(
            "Local view +/-%d km (z)" % LOCAL_BOX_KM
            if self.local
            else "3D view, TEME frame (z = zoom)",
            fontsize=10,
        )

        # ground track
        lat, lon = self.track_ll
        self.trackm.set_data(*break_wrap(lon, lat))
        plat, plon = latlon(rp, jd_now)
        nlat, nlon = latlon(rs[near], jd_now)
        self.pm.set_data([plon], [plat])
        self.nm.set_data(nlon, nlat)

        # live nearest table
        lines = [
            f"LIVE: {len(near)} nearest of {len(self.ids)} objects to {self.w.primary_name}",
            f"{'object':22} {'dist km':>9} {'trend':>8} {'lin.CPA km':>10} {'in':>9}",
        ]
        for j, i in enumerate(near):
            name = str(self.w.names.get(self.ids[i], self.ids[i]))[:22]
            trend = "closing" if rv[j] < 0 else "opening"
            when = hms(tstar[j]) if tstar[j] > 0 else "-"
            lines.append(
                f"{name:22} {d[i]:9.1f} {trend:>8} {cpa[j]:10.2f} {when:>9}"
            )
        self.txt_near.set_text("\n".join(lines))

        # upcoming events + alert banner
        with self.lock:
            upcoming = [
                e for e in self.events if (e["tca"] - now).total_seconds() > -60
            ]
        soon = [e for e in upcoming if (e["tca"] - now).total_seconds() < 86400]
        level = self.alerter.update(
            worst_tier(e["tier"] for e in soon), soon[0] if soon else None
        )

        ev_lines = [
            f"UPCOMING CLOSE APPROACHES (SGP4 search) - {len(upcoming)} listed",
            f"{'countdown':>10} {'TCA (UTC)':19} {'object':22} {'miss km':>8} "
            f"{'km/s':>6} {'Pc':>8} tier",
        ]
        for e in upcoming[:7]:
            ev_lines.append(
                f"{hms((e['tca'] - now).total_seconds()):>10} "
                f"{e['tca'].strftime('%Y-%m-%d %H:%M:%S')} "
                f"{str(e['name'])[:22]:22} "
                f"{e['miss_km']:8.3f} {e['rel_speed_kms']:6.2f} "
                f"{e['pc']:8.1e} {e['tier']}"
            )
        if not upcoming:
            ev_lines.append("  none within 50 km in the screened window")
        self.txt_evt.set_text("\n".join(ev_lines))

        nxt = (
            f" | next: {upcoming[0]['name']} in "
            f"{hms((upcoming[0]['tca'] - now).total_seconds())}, "
            f"miss {upcoming[0]['miss_km']:.2f} km"
            if upcoming
            else ""
        )
        self.banner.set_text(f"STATUS: {level.upper()}{nxt}")
        self.banner.get_bbox_patch().set_facecolor(TIER_HEX[level])

        mode = (
            "DEMO"
            if self.w.demo
            else "CUSTOM SAT"
            if self.w.custom
            else "ISS"
        )
        self.footer.set_text(
            f"{now.strftime('%Y-%m-%d %H:%M:%S')} UTC | x{self.speed:g}"
            f"{' PAUSED' if self.paused else ''} | mode {mode}"
            f"{' | re-screening...' if self.busy else ''} | "
            "keys: space +/- 0 z r s"
        )

        if abs((now - self.last_screen).total_seconds()) > RESCREEN_EVERY_S:
            self.rescreen(now)
        return []

    # keyboard
    def on_key(self, ev):
        k = ev.key
        if k == " ":
            self._reanchor()
            self.paused = not self.paused
        elif k in ("+", "="):
            self._reanchor()
            self.speed = min(self.speed * 2, 4096)
        elif k == "-":
            self._reanchor()
            self.speed = max(self.speed / 2, 1)
        elif k == "0":
            self.speed, self.paused = 1.0, False
            self._reanchor(dt.datetime.now(UTC))
            self.track_at = None
        elif k == "z":
            self.local = not self.local
        elif k == "r":
            self.rescreen(self.now())
        elif k == "s":
            name = f"screenshot_{dt.datetime.now().strftime('%H%M%S')}.png"
            self.fig.savefig(name, dpi=130)
            print("saved", name)


def run_app(world, events, speed=1.0):
    app = LiveApp(world, events, speed)
    app.anim = FuncAnimation(
        app.fig, app.frame, interval=1000, cache_frame_data=False
    )
    plt.show()