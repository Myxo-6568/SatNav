import datetime as dt
import threading
import time

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation
from matplotlib.lines import Line2D
from matplotlib.widgets import Button
from mpl_toolkits.mplot3d import proj3d
from sgp4.api import SatrecArray

from alerts.alerts import Alerter, LEVEL, worst_tier
from data.positions import times_from
from risk.risk import score_rows
from screening.engine import screen

MU = 398600.8
N_NEAR = 10
RESCREEN_EVERY_S = 600
RESCREEN_HORIZON_S = 6 * 3600
EVENT_DISPLAY_HORIZON_S = 72 * 3600
LOCAL_BOX_KM = 300
ISS_NORAD_ID = 25544
GP_EPOCH_MATCH_DAYS = 2.0 / 86400.0
GP_MEAN_MOTION_MATCH_RAD_MIN = 1e-10
GP_ECCENTRICITY_MATCH = 5e-8
GP_ANGLE_MATCH_RAD = 1e-6
# GP elements are rounded; tolerances cover that precision, not physical range.
UTC = dt.timezone.utc

BG = "#07111f"
PANEL = "#0b1a2b"
CARD = "#0e2034"
BORDER = "#1c354c"
TEXT = "#e7f2fa"
MUTED = "#90a8ba"
CYAN = "#4bd7e8"
BLUE = "#5b9cff"
LIME = "#d8f36a"
TIER_COLOR = {
    "safe": "#39d5a2",
    "watch": "#d8e86e",
    "warning": "#ffb454",
    "alert": "#ff647c",
}

TAB_NAMES = (
    "01  3D PLOT",
    "02  GROUND TRACK",
    "03  CLOSE APPROACHES",
    "04  10 CLOSEST LIVE",
    "05  DANGER WARNING",
)


def gmst(jd):
    """Greenwich sidereal angle (rad) for an approximate TEME ground track."""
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
    """Add gaps where a plotted path crosses the +/-180 degree boundary."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    jumps = np.where(np.abs(np.diff(lon)) > 180)[0] + 1
    return np.insert(lon, jumps, np.nan), np.insert(lat, jumps, np.nan)


def hms(seconds):
    seconds = float(seconds)
    s = int(abs(seconds))
    return (
        ("-" if seconds < 0 else "")
        + f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
    )


def dist_colour(distance):
    if distance < 5:
        return TIER_COLOR["alert"]
    if distance < 25:
        return TIER_COLOR["warning"]
    if distance < 100:
        return TIER_COLOR["watch"]
    return "#6e8396"


def event_priority(event):
    tier = str(event.get("tier", "safe")).lower()
    return (
        -LEVEL.get(tier, LEVEL["safe"]),
        float(event.get("miss_km", float("inf"))),
        event["tca"],
    )


def has_matching_gp_orbit(primary, secondary):
    """Identify near-identical GP records, not satellites merely nearby in space."""
    epoch_delta_days = abs(
        (primary.jdsatepoch + primary.jdsatepochF)
        - (secondary.jdsatepoch + secondary.jdsatepochF)
    )
    angle_differences = np.array(
        [
            primary.inclo - secondary.inclo,
            primary.nodeo - secondary.nodeo,
            primary.argpo - secondary.argpo,
            primary.mo - secondary.mo,
        ]
    )
    angle_differences = np.abs(
        (angle_differences + np.pi) % (2 * np.pi) - np.pi
    )
    return bool(
        epoch_delta_days <= GP_EPOCH_MATCH_DAYS
        and abs(primary.no_kozai - secondary.no_kozai)
        <= GP_MEAN_MOTION_MATCH_RAD_MIN
        and abs(primary.ecco - secondary.ecco) <= GP_ECCENTRICITY_MATCH
        and np.all(angle_differences <= GP_ANGLE_MATCH_RAD)
    )


class LiveApp:
    def __init__(
        self, world, events, speed=1.0,
        horizon_s=EVENT_DISPLAY_HORIZON_S,
    ):
        self.w = world
        self.events = sorted(events, key=lambda event: event["tca"])
        self.event_horizon_s = max(0.0, float(horizon_s))
        self.prim = SatrecArray([world.primary])
        self.sec = SatrecArray(list(world.secs))
        self.ids = list(world.sec_ids)
        self.iss_gp_duplicates = np.array(
            [
                world.primary_id == ISS_NORAD_ID
                and has_matching_gp_orbit(world.primary, secondary)
                for secondary in world.secs
            ],
            dtype=bool,
        )
        self.speed = float(speed)
        self.paused = False
        self.local = False
        self.active_tab = 0
        self.sim_anchor = world.start
        self.wall_anchor = time.time()
        self.alerter = Alerter()
        self.lock = threading.Lock()
        self.busy = False
        self.last_screen = world.start
        self.track_at = None
        self.approach_page = 0
        self.approach_events = []
        self.approach_now = world.start
        self.period_s = 2 * np.pi / world.primary.no_kozai * 60.0
        self.earth_view_box = max(
            world.primary.a * (1 + world.primary.ecco)
            * world.primary.radiusearthkm,
            world.primary.radiusearthkm,
        ) + 600.0
        self._orbit_box = None
        self._orbit_overlay_key = None
        self._build()

    def now(self):
        if self.paused:
            return self.sim_anchor
        return self.sim_anchor + dt.timedelta(
            seconds=(time.time() - self.wall_anchor) * self.speed
        )

    def _reanchor(self, when=None):
        self.sim_anchor = when or self.now()
        self.wall_anchor = time.time()

    def _card(self, position, title, eyebrow=None):
        ax = self.fig.add_axes(position)
        ax.set_facecolor(CARD)
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color(BORDER)
            spine.set_linewidth(0.8)
        ax.text(
            0.035,
            0.94,
            title,
            transform=ax.transAxes,
            color=TEXT,
            fontsize=12,
            fontweight="bold",
            va="top",
        )
        if eyebrow:
            ax.text(
                0.965,
                0.945,
                eyebrow,
                transform=ax.transAxes,
                color=CYAN,
                fontsize=8,
                ha="right",
                va="top",
            )
        return ax

    def _table(self, ax, headers, row_count, col_widths):
        table = ax.table(
            cellText=[["-" for _ in headers] for _ in range(row_count)],
            colLabels=headers,
            colWidths=col_widths,
            cellLoc="left",
            bbox=[0.02, 0.035, 0.96, 0.81],
        )
        table.auto_set_font_size(False)
        table.set_fontsize(8.5)
        for (row, col), cell in table.get_celld().items():
            cell.set_edgecolor(BORDER)
            cell.set_linewidth(0.55)
            cell.PAD = 0.025
            if row == 0:
                cell.set_facecolor("#142b40")
                cell.get_text().set_color(CYAN)
                cell.get_text().set_fontweight("bold")
                cell.get_text().set_fontsize(8)
                cell.get_text().set_ha("left")
            else:
                cell.set_facecolor(CARD)
                cell.get_text().set_color(TEXT)
                cell.get_text().set_fontsize(8.5)
        return table

    def _set_table(
        self, table, rows, row_count, tier_column=None, empty_label="NO DATA"
    ):
        column_count = len(table.get_celld()) // (row_count + 1)
        for row_idx in range(row_count):
            if not rows and row_idx == 0:
                values = [empty_label] + [""] * (column_count - 1)
            else:
                values = rows[row_idx] if row_idx < len(rows) else []
            tier = str(values[tier_column]).lower() if (
                tier_column is not None and row_idx < len(rows)
            ) else ""
            for col_idx in range(column_count):
                cell = table[(row_idx + 1, col_idx)]
                value = values[col_idx] if col_idx < len(values) else ""
                cell.get_text().set_text(str(value))
                cell.set_facecolor("#102338" if row_idx % 2 == 0 else CARD)
                cell.get_text().set_color(TEXT)
                if not rows and row_idx == 0:
                    cell.get_text().set_color(CYAN if col_idx == 0 else MUTED)
                    cell.get_text().set_fontweight("bold" if col_idx == 0 else "normal")
                if col_idx == tier_column and tier in TIER_COLOR:
                    cell.get_text().set_color(TIER_COLOR[tier])
                    cell.get_text().set_fontweight("bold")

    def _build(self):
        plt.rcParams["toolbar"] = "None"
        self.fig = plt.figure(figsize=(16, 9), dpi=80, facecolor=BG)
        self.fig.canvas.manager.set_window_title("SatNav | Orbital Safety Monitor")
        self.fig.text(
            0.035, 0.965, "SATNAV", color=TEXT, fontsize=18, fontweight="bold",
            va="top",
        )
        self.fig.text(
            0.036, 0.925, "ORBITAL SAFETY  /  LIVE MONITOR",
            color=MUTED, fontsize=8, va="top",
        )
        self.header_status = self.fig.text(
            0.715, 0.958, "", color=CYAN, fontsize=9, fontweight="bold",
            ha="right", va="top",
        )
        self.header_clock = self.fig.text(
            0.965, 0.958, "", color=TEXT, fontsize=9, ha="right", va="top",
        )
        self.fig.add_artist(
            plt.Line2D([0.035, 0.965], [0.895, 0.895], color=BORDER, lw=0.8)
        )

        self.nav_buttons = []
        x0, width, gap, y, height = 0.035, 0.176, 0.014, 0.823, 0.052
        for idx, label in enumerate(TAB_NAMES):
            ax = self.fig.add_axes([x0 + idx * (width + gap), y, width, height])
            button = Button(
                ax, label, color=PANEL, hovercolor="#17364c",
            )
            button.label.set_color(MUTED)
            button.label.set_fontsize(8.5)
            button.on_clicked(lambda _event, i=idx: self.select_tab(i))
            self.nav_buttons.append(button)

        self.pages = [[] for _ in TAB_NAMES]
        self._build_orbit_page()
        self._build_ground_page()
        self._build_approach_page()
        self._build_nearest_page()
        self._build_danger_page()

        self.footer = self.fig.text(
            0.035, 0.045, "", color=MUTED, fontsize=8, va="center",
        )
        self.fig.text(
            0.965, 0.045, "UTC  /  SGP4  /  TEME",
            color="#607b91", fontsize=8, ha="right", va="center",
        )
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        self.select_tab(0)

    def _build_orbit_page(self):
        ax = self.fig.add_axes([0.035, 0.135, 0.60, 0.665], projection="3d")
        ax.set_facecolor(PANEL)
        ax.view_init(elev=55, azim=125)
        ax.set_proj_type("ortho")
        ax.set_box_aspect((1, 1, 1), zoom=1.05)
        ax.set_axis_off()
        ax.text2D(
            0.035, 0.965, "ORBITAL TRAJECTORY",
            transform=ax.transAxes, color=CYAN, fontsize=9, fontweight="bold",
        )
        self.plot_scale_text = ax.text2D(
            0.965, 0.965, "EARTH-CENTRED TEME  /  km",
            transform=ax.transAxes, color=MUTED, fontsize=8, ha="right",
        )
        ax.text2D(
            0.965, 0.925,
            "ORBIT PATH  |  SOLID: NEAR SIDE  /  DASHED: FAR SIDE",
            transform=ax.transAxes, color=MUTED, fontsize=7, ha="right",
        )

        earth_radius = self.w.primary.radiusearthkm
        u, v = np.meshgrid(
            np.linspace(0, 2 * np.pi, 24), np.linspace(0, np.pi, 16)
        )
        self.earth = ax.plot_surface(
            earth_radius * np.cos(u) * np.sin(v),
            earth_radius * np.sin(u) * np.sin(v),
            earth_radius * np.cos(v),
            color="#123e5b",
            edgecolor="#3985a0",
            linewidth=0.2,
            alpha=0.55,
            shade=True,
        )
        self.primary3 = ax.scatter(
            [0], [0], [0], s=110, c=LIME, marker="*", depthshade=False,
            edgecolors="#f4ffd0", linewidths=0.6,
        )
        self.nearest3 = ax.scatter(
            [], [], [], s=34, c=[], depthshade=False,
            edgecolors="#dcecf4", linewidths=0.35,
        )
        (self.velocity3,) = ax.plot([], [], [], color=LIME, lw=1.7, alpha=0.95)
        self.orbit_ax = ax
        self.track_front = Line2D(
            [], [], transform=self.fig.transFigure, color=CYAN,
            lw=1.8, alpha=1.0, solid_capstyle="round", zorder=20,
        )
        self.track_back = Line2D(
            [], [], transform=self.fig.transFigure, color="#a9c8d8",
            lw=1.45, alpha=0.95, linestyle=(0, (3, 3)),
            solid_capstyle="round", zorder=20,
        )
        self.fig.add_artist(self.track_back)
        self.fig.add_artist(self.track_front)
        self.primary_overlay = Line2D(
            [], [], transform=self.fig.transFigure, linestyle="None",
            marker="*", markersize=11, color=LIME,
            markeredgecolor="#f4ffd0", markeredgewidth=0.7, zorder=24,
        )
        self.nearest_overlays = [
            Line2D(
                [], [], transform=self.fig.transFigure, linestyle="None",
                marker="o", markersize=6, color=BLUE,
                markeredgecolor="#dcecf4", markeredgewidth=0.5, zorder=23,
            )
            for _ in range(N_NEAR)
        ]
        self.fig.add_artist(self.primary_overlay)
        for marker in self.nearest_overlays:
            self.fig.add_artist(marker)
        self._primary_overlay_front = False
        self._nearest_overlay_front = np.zeros(N_NEAR, dtype=bool)
        self.plot_overlay = ax.text2D(
            0.035, 0.035, "Loading current state...",
            transform=ax.transAxes, color=TEXT, fontsize=8,
            bbox=dict(
                boxstyle="round,pad=0.55", facecolor=PANEL,
                edgecolor=BORDER, alpha=0.96,
            ),
        )

        info = self._card(
            [0.655, 0.135, 0.31, 0.665],
            "PRIMARY / ORBITAL TELEMETRY",
            "LIVE  /  SGP4",
        )
        self.primary_identity = info.text(
            0.055, 0.865, "",
            transform=info.transAxes, color=CYAN, fontsize=8,
        )

        self.orbit_readouts = {}
        self._orbit_readout(info, "altitude", "ALTITUDE", 0.055, 0.765, 16)
        self._orbit_readout(info, "speed", "ORBIT SPEED", 0.55, 0.765, 16)
        self._orbit_readout(info, "ground", "SUBPOINT  /  SPHERICAL APPROX.", 0.055, 0.655, 9)
        self._orbit_readout(info, "position", "POSITION r  /  TEME km", 0.055, 0.565, 8)
        self._orbit_readout(info, "velocity", "VELOCITY v  /  TEME km/s", 0.055, 0.475, 8)
        self._orbit_readout(info, "radial", "RADIAL SPEED  /  FLIGHT-PATH ANGLE", 0.055, 0.385, 8)
        self._orbit_readout(info, "invariants", "SPECIFIC ANGULAR MOMENTUM  /  ENERGY", 0.055, 0.335, 7.5)

        info.text(
            0.055, 0.265, "SGP4 MEAN ORBITAL ELEMENTS",
            transform=info.transAxes, color=CYAN, fontsize=8,
            fontweight="bold",
        )
        self._orbit_readout(info, "sma_ecc", "", 0.055, 0.245, 8)
        self._orbit_readout(info, "inc_raan", "", 0.055, 0.215, 8)
        self._orbit_readout(info, "argp_mean", "", 0.055, 0.185, 8)
        self._orbit_readout(info, "per_apo", "", 0.055, 0.155, 8)
        info.text(
            0.055, 0.105, "GP EPOCH / DATA AGE",
            transform=info.transAxes, color=MUTED, fontsize=7,
        )
        self._orbit_readout(info, "epoch", "", 0.055, 0.075, 7.5)
        self.orbit_info_ax = info
        self.pages[0].extend([self.orbit_ax, self.orbit_info_ax])

    def _orbit_readout(self, ax, key, label, x, y, size):
        if label:
            ax.text(
                x, y + (0.038 if size >= 10 else 0.025), label,
                transform=ax.transAxes, color=MUTED, fontsize=7,
            )
        self.orbit_readouts[key] = ax.text(
            x, y, "--", transform=ax.transAxes, color=TEXT,
            fontsize=size, fontweight="bold" if size >= 10 else "normal",
        )

    def _build_ground_page(self):
        ax = self._card(
            [0.035, 0.135, 0.93, 0.665],
            "GROUND TRACK",
            "LATITUDE / LONGITUDE",
        )
        ax.set_axis_on()
        ax.set_facecolor(CARD)
        ax.set_xlim(-180, 180)
        ax.set_ylim(-90, 90)
        ax.set_xticks(np.arange(-180, 181, 30))
        ax.set_yticks(np.arange(-90, 91, 15))
        ax.tick_params(colors=MUTED, labelsize=8)
        ax.grid(color=BORDER, alpha=0.7, linewidth=0.55)
        for spine in ax.spines.values():
            spine.set_color(BORDER)
        ax.axhline(0, color="#34516a", lw=0.7)
        ax.axvline(0, color="#34516a", lw=0.7)
        (self.trackm,) = ax.plot([], [], color=CYAN, lw=1.4, alpha=0.9)
        (self.nearestm,) = ax.plot([], [], "o", color=BLUE, ms=5, alpha=0.8)
        (self.primarym,) = ax.plot(
            [], [], "*", color=LIME, ms=13, markeredgecolor="#f4ffd0",
        )
        ax.set_xlabel("LONGITUDE  /  degrees", color=MUTED, fontsize=8)
        ax.set_ylabel("LATITUDE  /  degrees", color=MUTED, fontsize=8)
        self.ground_ax = ax
        self.pages[1].append(ax)

    def _build_approach_page(self):
        ax = self._card(
            [0.035, 0.135, 0.93, 0.665],
            "CLOSE APPROACHES",
            "INITIAL SCREEN  /  LIVE UPDATES",
        )
        ax.text(
            0.035, 0.88,
            f"NEXT {self.event_horizon_s / 3600:g} HOURS  |  "
            "PRIORITY: TIER > MISS > TCA  |  UTC",
            transform=ax.transAxes, color=MUTED, fontsize=8,
        )
        self.approach_summary = ax.text(
            0.69, 0.88, "", transform=ax.transAxes,
            color=CYAN, fontsize=8, ha="right",
        )
        self.approach_table = self._table(
            ax,
            ["TCA (UTC)", "COUNTDOWN", "OBJECT", "MISS KM", "REL. KM/S", "PC", "TIER"],
            9,
            [0.19, 0.13, 0.24, 0.105, 0.12, 0.11, 0.105],
        )
        self.approach_ax = ax
        self.approach_prev_ax = self.fig.add_axes([0.75, 0.705, 0.075, 0.034])
        self.approach_next_ax = self.fig.add_axes([0.835, 0.705, 0.075, 0.034])
        self.approach_prev_button = Button(
            self.approach_prev_ax, "PREV", color=PANEL, hovercolor="#17364c"
        )
        self.approach_next_button = Button(
            self.approach_next_ax, "NEXT", color=PANEL, hovercolor="#17364c"
        )
        for button in (self.approach_prev_button, self.approach_next_button):
            button.label.set_color(MUTED)
            button.label.set_fontsize(7)
        self.approach_prev_button.on_clicked(
            lambda _event: self._change_approach_page(-1)
        )
        self.approach_next_button.on_clicked(
            lambda _event: self._change_approach_page(1)
        )
        self.pages[2].extend(
            [ax, self.approach_prev_ax, self.approach_next_ax]
        )

    def _build_nearest_page(self):
        ax = self._card(
            [0.035, 0.135, 0.93, 0.665],
            "10 CLOSEST SATELLITES",
            "LIVE RANGE / LINEAR CPA",
        )
        ax.text(
            0.035, 0.88,
            "Current separation and a straight-line closest-approach estimate. "
            "Near-identical docked ISS orbit records are excluded.",
            transform=ax.transAxes, color=MUTED, fontsize=8,
        )
        self.nearest_table = self._table(
            ax,
            ["OBJECT", "NORAD ID", "RANGE KM", "TREND", "LINEAR CPA KM", "IN"],
            N_NEAR,
            [0.34, 0.13, 0.14, 0.13, 0.16, 0.10],
        )
        self.nearest_ax = ax
        self.pages[3].append(ax)

    def _build_danger_page(self):
        ax = self._card(
            [0.035, 0.135, 0.39, 0.665], "DANGER WARNING", "COLLISION RISK"
        )
        self.danger_level_text = ax.text(
            0.055, 0.76, "SAFE", transform=ax.transAxes,
            color=TIER_COLOR["safe"], fontsize=29, fontweight="bold",
        )
        self.danger_summary = ax.text(
            0.055, 0.64, "No elevated risk in the active forecast.",
            transform=ax.transAxes, color=TEXT, fontsize=10, wrap=True,
        )
        ax.text(
            0.055, 0.49, "RISK THRESHOLDS", transform=ax.transAxes,
            color=CYAN, fontsize=8, fontweight="bold",
        )
        tier_info = (
            ("SAFE", "No higher tier in the next 24 h", "safe"),
            ("WATCH", "Miss distance under 5 km", "watch"),
            ("WARNING", "Under 1 km or Pc > 1e-5", "warning"),
            ("ALERT", "Pc > 1e-4", "alert"),
        )
        for idx, (name, detail, tier) in enumerate(tier_info):
            y = 0.40 - idx * 0.085
            ax.text(
                0.06, y, name, transform=ax.transAxes,
                color=TIER_COLOR[tier], fontsize=9, fontweight="bold",
            )
            ax.text(
                0.31, y, detail, transform=ax.transAxes,
                color=MUTED, fontsize=8,
            )
        self.danger_event = ax.text(
            0.055, 0.055, "Risk estimates use miss distance and object size; "
            "they do not include orbit uncertainty.",
            transform=ax.transAxes, color=MUTED, fontsize=7.5, wrap=True,
        )
        self.danger_ax = ax

        event_ax = self._card(
            [0.45, 0.135, 0.515, 0.665],
            "PRIORITY EVENTS",
            "NEXT 24 HOURS",
        )
        event_ax.text(
            0.035, 0.88, "Closest predicted events and current risk tier",
            transform=event_ax.transAxes, color=MUTED, fontsize=8,
        )
        self.danger_table = self._table(
            event_ax,
            ["TCA (UTC)", "OBJECT", "MISS KM", "PC", "TIER"],
            6,
            [0.25, 0.31, 0.15, 0.15, 0.14],
        )
        self.danger_events_ax = event_ax
        self.pages[4].extend([ax, event_ax])

    def select_tab(self, index):
        self.active_tab = index
        for page_idx, axes in enumerate(self.pages):
            for ax in axes:
                ax.set_visible(page_idx == index)
        overlays_visible = index == 0 and not self.local
        self._set_orbit_path_visible(overlays_visible)
        self._set_orbit_markers_visible(overlays_visible)
        for button_idx, button in enumerate(self.nav_buttons):
            active = button_idx == index
            button.ax.set_facecolor("#14374a" if active else PANEL)
            button.ax.patch.set_edgecolor(CYAN if active else BORDER)
            button.ax.patch.set_linewidth(1.0 if active else 0.7)
            button.label.set_color(TEXT if active else MUTED)
        self.fig.canvas.draw_idle()

    def _set_orbit_path_visible(self, visible):
        self.track_front.set_visible(visible)
        self.track_back.set_visible(visible)

    def _set_orbit_markers_visible(self, visible):
        self.primary_overlay.set_visible(
            visible and self._primary_overlay_front
        )
        for marker, front in zip(
            self.nearest_overlays, self._nearest_overlay_front
        ):
            marker.set_visible(visible and front)

    def _camera_visible(self, positions):
        radii = np.linalg.norm(positions, axis=1)
        camera = np.array(
            [
                np.cos(np.radians(self.orbit_ax.elev))
                * np.cos(np.radians(self.orbit_ax.azim)),
                np.cos(np.radians(self.orbit_ax.elev))
                * np.sin(np.radians(self.orbit_ax.azim)),
                np.sin(np.radians(self.orbit_ax.elev)),
            ]
        )
        cos_angle = (positions @ camera) / np.maximum(radii, 1e-12)
        earth_radius = self.w.primary.radiusearthkm
        horizon = -np.sqrt(
            np.clip(
                1.0 - (earth_radius / np.maximum(radii, earth_radius)) ** 2,
                0,
                1,
            )
        )
        return cos_angle >= horizon

    def _project_points_to_figure(self, positions):
        projected = proj3d.proj_transform(
            positions[:, 0], positions[:, 1], positions[:, 2],
            self.orbit_ax.get_proj(),
        )
        display_xy = self.orbit_ax.transData.transform(
            np.column_stack((projected[0], projected[1]))
        )
        figure_xy = self.fig.transFigure.inverted().transform(display_xy)
        bounds = self.orbit_ax.get_window_extent()
        inside_axes = (
            (display_xy[:, 0] >= bounds.x0)
            & (display_xy[:, 0] <= bounds.x1)
            & (display_xy[:, 1] >= bounds.y0)
            & (display_xy[:, 1] <= bounds.y1)
        )
        valid = np.isfinite(positions).all(axis=1) & np.isfinite(figure_xy).all(axis=1)
        return figure_xy, inside_axes & valid

    def _update_orbit_markers(self, primary_position, nearest_positions, colors):
        self._primary_overlay_front = False
        self._nearest_overlay_front[:] = False
        if self.local:
            self.primary_overlay.set_data([], [])
            for marker in self.nearest_overlays:
                marker.set_data([], [])
            self._set_orbit_markers_visible(False)
            return

        positions = np.vstack((primary_position, nearest_positions))
        figure_xy, inside_axes = self._project_points_to_figure(positions)
        front = self._camera_visible(positions) & inside_axes

        self._primary_overlay_front = bool(front[0])
        if front[0]:
            self.primary_overlay.set_data(
                [figure_xy[0, 0]], [figure_xy[0, 1]]
            )
        else:
            self.primary_overlay.set_data([], [])

        for idx, marker in enumerate(self.nearest_overlays):
            point_idx = idx + 1
            if idx < len(nearest_positions):
                marker.set_color(colors[idx])
                if front[point_idx]:
                    marker.set_data(
                        [figure_xy[point_idx, 0]],
                        [figure_xy[point_idx, 1]],
                    )
                    self._nearest_overlay_front[idx] = True
                else:
                    marker.set_data([], [])
            else:
                marker.set_data([], [])
        self._set_orbit_markers_visible(
            self.active_tab == 0 and not self.local
        )

    def _update_orbit_path(self):
        if self.local or not hasattr(self, "track_r"):
            self.track_front.set_data([], [])
            self.track_back.set_data([], [])
            self._orbit_overlay_key = None
            self._set_orbit_path_visible(False)
            return

        key = (
            self.track_at,
            self.orbit_ax.elev,
            self.orbit_ax.azim,
            self._orbit_box,
            self.fig.canvas.get_width_height(),
        )
        if key == self._orbit_overlay_key:
            self._set_orbit_path_visible(self.active_tab == 0)
            return

        positions = np.asarray(self.track_r)
        near_side = self._camera_visible(positions)
        figure_xy, inside_axes = self._project_points_to_figure(positions)
        masks = (inside_axes & near_side, inside_axes & ~near_side)
        for line, mask in zip((self.track_front, self.track_back), masks):
            x, y = figure_xy.T.copy()
            x[~mask] = np.nan
            y[~mask] = np.nan
            line.set_data(x, y)
        self._orbit_overlay_key = key
        self._set_orbit_path_visible(self.active_tab == 0)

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
                cutoff = when + dt.timedelta(seconds=RESCREEN_HORIZON_S)
                with self.lock:
                    later = [e for e in self.events if e["tca"] > cutoff]
                    self.events = sorted(later + scored, key=lambda e: e["tca"])
            except Exception as exc:
                print("re-screen failed:", exc)
            finally:
                self.busy = False

        threading.Thread(target=work, daemon=True).start()

    def _update_tables(self, now, upcoming, near, distances, rv, tstar, cpa):
        display_events = [
            event for event in upcoming
            if 0 <= (event["tca"] - now).total_seconds()
            <= self.event_horizon_s
        ]
        self.approach_events = sorted(display_events, key=event_priority)
        self.approach_now = now
        self._render_approach_table()

        nearest_rows = []
        for j, idx in enumerate(near):
            sid = self.ids[idx]
            nearest_rows.append(
                [
                    str(self.w.names.get(sid, sid))[:28],
                    str(sid),
                    f"{distances[idx]:.2f}",
                    "CLOSING" if rv[j] < 0 else "OPENING",
                    f"{cpa[j]:.2f}",
                    hms(tstar[j]) if tstar[j] > 0 else "-",
                ]
            )
        self._set_table(
            self.nearest_table, nearest_rows, N_NEAR,
            empty_label="NO OTHER TRACKED OBJECTS",
        )

        danger_rows = []
        next_day = [
            event for event in upcoming
            if (event["tca"] - now).total_seconds() < 86400
        ]
        for event in sorted(next_day, key=event_priority)[:6]:
            danger_rows.append(
                [
                    event["tca"].strftime("%m-%d %H:%M"),
                    str(event["name"])[:26],
                    f"{event['miss_km']:.3f}",
                    f"{event['pc']:.1e}",
                    event["tier"].upper(),
                ]
            )
        self._set_table(
            self.danger_table, danger_rows, 6, tier_column=4,
            empty_label="NO EVENTS",
        )

    def _render_approach_table(self):
        page_count = max(1, (len(self.approach_events) + 8) // 9)
        self.approach_page = min(max(self.approach_page, 0), page_count - 1)
        start = self.approach_page * 9
        event_rows = []
        for event in self.approach_events[start:start + 9]:
            event_rows.append(
                [
                    event["tca"].strftime("%m-%d %H:%M:%S"),
                    hms((event["tca"] - self.approach_now).total_seconds()),
                    str(event["name"])[:28],
                    f"{event['miss_km']:.3f}",
                    f"{event['rel_speed_kms']:.2f}",
                    f"{event['pc']:.1e}",
                    event["tier"].upper(),
                ]
            )
        self._set_table(
            self.approach_table, event_rows, 9, tier_column=6,
            empty_label="NO APPROACHES",
        )
        shown = len(event_rows)
        self.approach_summary.set_text(
            f"PAGE {self.approach_page + 1}/{page_count}  |  "
            f"{shown} OF {len(self.approach_events)}"
        )
        self.approach_prev_button.label.set_color(
            CYAN if self.approach_page > 0 else MUTED
        )
        self.approach_next_button.label.set_color(
            CYAN if self.approach_page < page_count - 1 else MUTED
        )

    def _change_approach_page(self, amount):
        self.approach_page += amount
        self._render_approach_table()
        self.fig.canvas.draw_idle()

    def frame(self, _):
        now = self.now()
        jd, fr = times_from(now, [0.0])
        jd_now = jd[0] + fr[0]

        _, rp, vp = self.prim.sgp4(jd, fr)
        rp, vp = rp[0, 0], vp[0, 0]
        _, rs, vs = self.sec.sgp4(jd, fr)
        rs, vs = rs[:, 0], vs[:, 0]

        rel, vrel = rs - rp, vs - vp
        distances = np.linalg.norm(rel, axis=1)
        distances = np.where(np.isfinite(distances), distances, np.inf)
        candidates = np.flatnonzero(
            np.isfinite(distances) & ~self.iss_gp_duplicates
        )
        near = candidates[np.argsort(distances[candidates])[:N_NEAR]]

        rv = np.einsum("ij,ij->i", rel[near], vrel[near])
        vv = np.maximum(np.einsum("ij,ij->i", vrel[near], vrel[near]), 1e-12)
        tstar = -rv / vv
        cpa = np.where(
            tstar > 0,
            np.linalg.norm(rel[near] + vrel[near] * tstar[:, None], axis=1),
            distances[near],
        )

        if self.track_at is None or abs((now - self.track_at).total_seconds()) > 30:
            track_times = np.linspace(0, self.period_s, 240)
            tj, tf = times_from(now, track_times)
            _, track_r, _ = self.prim.sgp4(tj, tf)
            self.track_r = track_r[0]
            self.track_ll = latlon(self.track_r, tj + tf)
            self.track_at = now

        cols = [dist_colour(value) for value in distances[near]]
        if self.local:
            points = rel[near]
            inside = np.all(np.abs(points) < LOCAL_BOX_KM, axis=1)
            points = np.where(inside[:, None], points, np.nan)
            centre, box = np.zeros(3), LOCAL_BOX_KM
            self.earth.set_visible(False)
        else:
            points, centre = rs[near], rp
            box = self.earth_view_box
            self.earth.set_visible(True)

        self.primary3._offsets3d = ([centre[0]], [centre[1]], [centre[2]])
        self.nearest3._offsets3d = (
            points[:, 0], points[:, 1], points[:, 2]
        )
        self.nearest3.set_facecolors(cols)
        self.nearest3.set_edgecolors("#dcecf4")
        velocity_length = 80.0 if self.local else min(850.0, box * 0.1)
        velocity_end = centre + vp / max(np.linalg.norm(vp), 1e-12) * velocity_length
        self.velocity3.set_data_3d(
            [centre[0], velocity_end[0]],
            [centre[1], velocity_end[1]],
            [centre[2], velocity_end[2]],
        )
        view_centre = centre if self.local else np.zeros(3)
        if box != self._orbit_box:
            self.orbit_ax.set_xlim(
                view_centre[0] - box, view_centre[0] + box
            )
            self.orbit_ax.set_ylim(
                view_centre[1] - box, view_centre[1] + box
            )
            self.orbit_ax.set_zlim(
                view_centre[2] - box, view_centre[2] + box
            )
            self._orbit_box = box
        self._update_orbit_path()
        self._update_orbit_markers(rp, rs[near], cols)
        self.plot_scale_text.set_text(
            f"LOCAL TEME RELATIVE  /  +/-{LOCAL_BOX_KM} km"
            if self.local
            else f"EARTH-CENTRED TEME  /  +/-{box:,.0f} km"
        )

        lat, lon = self.track_ll
        self.trackm.set_data(*break_wrap(lon, lat))
        primary_lat, primary_lon = latlon(rp, jd_now)
        nearest_lat, nearest_lon = latlon(rs[near], jd_now)
        self.primarym.set_data([primary_lon], [primary_lat])
        self.nearestm.set_data(nearest_lon, nearest_lat)

        radius = self.w.primary.radiusearthkm
        rmag = np.linalg.norm(rp)
        speed = np.linalg.norm(vp)
        altitude = rmag - radius
        radial_speed = float(np.dot(rp, vp) / rmag)
        flight_path = np.degrees(
            np.arcsin(np.clip(radial_speed / max(speed, 1e-12), -1.0, 1.0))
        )
        angular_momentum = np.linalg.norm(np.cross(rp, vp))
        specific_energy = 0.5 * speed**2 - MU / rmag
        ground_lat, ground_lon = latlon(rp, jd_now)

        primary = self.w.primary
        semi_major = primary.a * radius
        eccentricity = primary.ecco
        perigee = semi_major * (1 - eccentricity) - radius
        apogee = semi_major * (1 + eccentricity) - radius
        epoch = dt.datetime(1970, 1, 1, tzinfo=UTC) + dt.timedelta(
            days=(primary.jdsatepoch - 2440587.5) + primary.jdsatepochF
        )
        epoch_age = (now - epoch).total_seconds() / 86400.0
        self.primary_identity.set_text(
            f"{self.w.primary_name}  /  NORAD {self.w.primary_id}"
        )
        self.orbit_readouts["altitude"].set_text(f"{altitude:,.1f} km")
        self.orbit_readouts["speed"].set_text(f"{speed:.3f} km/s")
        self.orbit_readouts["ground"].set_text(
            f"{ground_lat:+.2f} deg lat   {ground_lon:+.2f} deg lon"
        )
        self.orbit_readouts["position"].set_text(
            f"({rp[0]:+,.0f}, {rp[1]:+,.0f}, {rp[2]:+,.0f})"
        )
        self.orbit_readouts["velocity"].set_text(
            f"({vp[0]:+.3f}, {vp[1]:+.3f}, {vp[2]:+.3f})"
        )
        self.orbit_readouts["radial"].set_text(
            f"{radial_speed:+.4f} km/s   /   {flight_path:+.2f} deg"
        )
        self.orbit_readouts["invariants"].set_text(
            f"h = {angular_momentum:,.1f} km^2/s   "
            f"epsilon = {specific_energy:+.3f} km^2/s^2"
        )
        self.orbit_readouts["sma_ecc"].set_text(
            f"a = {semi_major:,.2f} km   /   e = {eccentricity:.6f}"
        )
        self.orbit_readouts["inc_raan"].set_text(
            f"i = {np.degrees(primary.inclo):.3f} deg   /   "
            f"RAAN = {np.degrees(primary.nodeo) % 360:.3f} deg"
        )
        self.orbit_readouts["argp_mean"].set_text(
            f"omega = {np.degrees(primary.argpo) % 360:.3f} deg   /   "
            f"M = {np.degrees(primary.mo) % 360:.3f} deg"
        )
        self.orbit_readouts["per_apo"].set_text(
            f"rp = {perigee:.1f} km   /   ra = {apogee:.1f} km   /   "
            f"T = {self.period_s / 60:.2f} min"
        )
        self.orbit_readouts["epoch"].set_text(
            f"{epoch:%Y-%m-%d %H:%M} UTC   /   age {epoch_age:.2f} d"
        )

        with self.lock:
            upcoming = [
                event for event in self.events
                if (event["tca"] - now).total_seconds() > -60
            ]
        next_event = upcoming[0] if upcoming else None
        if next_event:
            self.plot_overlay.set_text(
                f"NEXT TCA  /  {next_event['name']}  /  "
                f"{hms((next_event['tca'] - now).total_seconds())}  /  "
                f"MISS {next_event['miss_km']:.3f} km  /  "
                f"{next_event['tier'].upper()}"
            )
            self.plot_overlay.set_color(TIER_COLOR[next_event["tier"]])
        else:
            self.plot_overlay.set_text(
                "NO APPROACH WITHIN 50 KM  /  "
                "PRESS Z FOR LOCAL RELATIVE VIEW"
            )
            self.plot_overlay.set_color(MUTED)

        next_day = [
            event for event in upcoming
            if (event["tca"] - now).total_seconds() < 86400
        ]
        priority_event = (
            max(next_day, key=lambda event: LEVEL[event["tier"]])
            if next_day else None
        )
        level = self.alerter.update(
            worst_tier(event["tier"] for event in next_day),
            priority_event,
        )
        self.danger_level_text.set_text(level.upper())
        self.danger_level_text.set_color(TIER_COLOR[level])
        if level == "safe":
            summary = "No elevated risk in the active 24-hour forecast."
        elif priority_event:
            event = priority_event
            summary = (
                f"{event['name']} is the highest-priority upcoming event: "
                f"{event['miss_km']:.3f} km miss at "
                f"{event['tca'].strftime('%Y-%m-%d %H:%M UTC')}."
            )
        else:
            summary = "Review the upcoming event list for the current risk window."
        self.danger_summary.set_text(summary)
        if next_day:
            event = next_day[0]
            self.danger_event.set_text(
                f"NEXT EVENT  {event['name']}  |  "
                f"{event['miss_km']:.3f} km  |  "
                f"Pc {event['pc']:.1e}  |  "
                f"{hms((event['tca'] - now).total_seconds())} to TCA"
            )
        else:
            self.danger_event.set_text(
                "No close approaches under 50 km in the next 24 hours."
            )

        self._update_tables(now, upcoming, near, distances, rv, tstar, cpa)
        mode = "DEMO" if self.w.demo else "CUSTOM SAT" if self.w.custom else "ISS"
        self.header_status.set_text(
            f"{mode}  /  {level.upper()}  /  x{self.speed:g}"
        )
        self.header_status.set_color(TIER_COLOR[level])
        self.header_clock.set_text(now.strftime("%Y-%m-%d  %H:%M:%S UTC"))
        self.footer.set_text(
            f"{'PAUSED  /  ' if self.paused else ''}"
            f"{'RE-SCREENING  /  ' if self.busy else ''}"
            "1-5 tabs  |  SPACE pause  |  +/- speed  |  0 real time  |  "
            "Z zoom  |  R re-screen  |  S screenshot"
        )

        if abs((now - self.last_screen).total_seconds()) > RESCREEN_EVERY_S:
            self.rescreen(now)
        return []

    def on_key(self, event):
        key = event.key
        if key in ("1", "2", "3", "4", "5"):
            self.select_tab(int(key) - 1)
        elif key == " ":
            self._reanchor()
            self.paused = not self.paused
        elif key in ("+", "="):
            self._reanchor()
            self.speed = min(self.speed * 2, 4096)
        elif key == "-":
            self._reanchor()
            self.speed = max(self.speed / 2, 1)
        elif key == "0":
            self.speed, self.paused = 1.0, False
            self._reanchor(dt.datetime.now(UTC))
            self.track_at = None
        elif key == "z":
            self.local = not self.local
        elif key == "r":
            self.rescreen(self.now())
        elif key == "s":
            filename = f"satnav_{dt.datetime.now().strftime('%H%M%S')}.png"
            self.fig.savefig(filename, dpi=150, facecolor=BG)
            print("saved", filename)


def run_app(world, events, speed=1.0, horizon_s=EVENT_DISPLAY_HORIZON_S):
    app = LiveApp(world, events, speed, horizon_s)
    app.anim = FuncAnimation(
        app.fig, app.frame, interval=1000, cache_frame_data=False
    )
    plt.show(block=True)
