# SatNav

SatNav is a student-built Python prototype for exploring satellite orbits and
screening for close approaches. It uses public CelesTrak General Perturbations
(GP) orbit data, propagates those orbits with SGP4, and displays results in a
desktop dashboard.

> **Important:** SatNav is an educational prototype, not an operational
> collision-warning service. Its orbit data can be stale or uncertain, and its
> collision-probability estimate does not include orbit uncertainty. A
> WARNING or ALERT is a model result to investigate, not proof that a
> collision will happen.

## What SatNav tracks

In the normal mode, SatNav tracks **ISS (ZARYA)**, NORAD catalog ID **25544**.
That catalog name identifies the International Space Station as one tracked
object; it does not mean SatNav controls the ISS or steers another satellite
to follow it. SatNav propagates the ISS's published orbit and compares it
against other cataloged objects with overlapping orbital heights.

Other modes:

- **Custom:** tracks a hypothetical satellite defined in
  `orbit/my_satellite.json`. It is a simulation, not a physical spacecraft.
- **Demo:** tracks the ISS and adds an in-memory `FAKE-TEST` object so the
  dashboard can demonstrate a close-approach alert. The fake object is not
  real and is not written to the catalog.

## Get the project from GitHub

Run these commands in **Terminal**. The project repository is
`Myxo-6568/SatNav`; if it is still private, your GitHub account must have
access to clone it.

```bash
git clone https://github.com/Myxo-6568/SatNav.git
cd SatNav
```

Run all SatNav commands from this project folder (the folder containing
`main.py`).

## Install it

You need Python **3.11 or newer** and Git. The required libraries are listed
in `requirements.txt`; the setup below installs them into a project-specific
virtual environment.

### macOS or Linux — Terminal

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

The prompt should now start with `(.venv)`. In each new Terminal window,
activate the environment again:

```bash
cd SatNav
source .venv/bin/activate
```

You can also run the environment's Python without activating it:

```bash
.venv/bin/python main.py
```

### Windows — PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

In each new PowerShell window:

```powershell
cd SatNav
.\.venv\Scripts\Activate.ps1
```

Without activating, use:

```powershell
.\.venv\Scripts\python.exe main.py
```

## Get orbit data

The project does **not** download new orbit data every time it starts.
`python main.py` uses the data already stored on that computer.

For a first-time setup, run this once in **Terminal/PowerShell** from the
project folder with the virtual environment active:

```bash
python main.py --download
```

This downloads available GP data from CelesTrak, builds the local catalog,
screens the default 72-hour window, and then opens the dashboard. To download
and screen without opening a window:

```bash
python main.py --download --no-gui
```

CelesTrak data are requested as CSV GP/OMM records rather than old two-line
TLE text. The downloader requests the `active`,
`fengyun-1c-debris`, `iridium-33-debris`, and `cosmos-2251-debris` groups, plus
the satellite catalog (`satcat.csv`) used for approximate object sizes.
`data/raw/active.csv` is the essential group because it contains the ISS.

Downloads are cached locally for two hours. If CelesTrak reports that data
have not changed, or returns an HTTP error such as 403, stop: do not retry in
a loop. Wait about two hours before trying again, or switch to another
network such as a phone hotspot. The project keeps orbit data and generated
outputs out of Git, so each computer needs its own data download.

The catalog builder keeps the newest record per object, drops GP records
older than three days and objects with computed perigee at or below 100 km,
and adds approximate object radii. Without `satcat.csv`, it uses default
sizes. For reliable results, refresh the data when they are old; downloads
are not automatic.

## Run SatNav

Run these commands from the project folder in **Terminal/PowerShell**.
Activate `.venv` first, or replace `python` with the virtual-environment
Python path described above.

| Command | What it does |
|---|---|
| `python main.py` | Screen the ISS and open the live dashboard. |
| `python main.py --download` | Download available data, rebuild the catalog, screen, and open the dashboard. |
| `python main.py --no-gui` | Screen and print results without opening the dashboard. |
| `python main.py --demo --speed 16` | Run the accelerated FAKE-TEST demonstration. |
| `python main.py --custom` | Screen for approaches to the satellite configured in `orbit/my_satellite.json`. |
| `python main.py --hours 24` | Use a 24-hour initial screening window instead of 72 hours. |
| `python -m orbit.custom` | Print custom-orbit details and create the SGP4/Cowell comparison chart. |
| `python -m data.check_iss` | Print an ISS position check using Skyfield. |

The main command also accepts `--speed N` to set the dashboard's starting
playback speed. For example:

```bash
python main.py --hours 48 --speed 4
```

Available flags:

- `--download` — request data from CelesTrak, then rebuild the catalog.
- `--custom` — use the configured hypothetical satellite as the primary.
- `--demo` — add the fake demo object and start from the ISS GP epoch.
- `--hours N` — initial screening horizon in hours (default: `72`).
- `--speed N` — dashboard time playback multiplier (default: `1`).
- `--no-gui` — finish after screening and terminal output.

The first screen can take a while because SatNav compares thousands of
objects. The dashboard opens after this initial screen completes.

## Dashboard guide

The window has five tabs. Click a tab or press **1–5**. The live display
updates once per second; its position and velocity states are propagated with
SGP4.

### 1. 3D Plot

Shows Earth, the primary satellite, its predicted one-orbit path, nearby
tracked objects, and a direction indicator for the primary's velocity. The
solid cyan orbit segment is on the camera-facing side; the dashed pale-blue
segment is on the far side. Satellite markers on the camera-facing side are
drawn brightly; far-side markers can be hidden by Earth. The velocity line
shows direction only, not the physical vector length.

The telemetry panel reports:

| Quantity | Meaning |
|---|---|
| **Altitude** | Height above the spherical Earth radius used by the display. |
| **Orbit speed** | Magnitude of the current velocity, in km/s. |
| **Subpoint** | Approximate latitude/longitude below the satellite. |
| **Position `r`** | Current three-component position in the TEME frame, in km. |
| **Velocity `v`** | Current three-component velocity in TEME, in km/s. |
| **Radial speed** | Rate of change of distance from Earth's centre; positive is moving outward. |
| **Flight-path angle** | Angle between the velocity direction and local horizontal. |
| **Specific angular momentum `h`** | Magnitude of `r × v`, in km²/s. |
| **Specific orbital energy `epsilon`** | Approximate kinetic plus gravitational energy per unit mass, in km²/s². |
| **Semi-major axis `a` / eccentricity `e`** | SGP4 mean-orbit size and shape. |
| **Inclination `i`** | Tilt of the orbital plane relative to Earth's equator. |
| **RAAN** | Right ascension of the ascending node: orientation of the orbital plane. |
| **Argument of perigee `omega`** | Direction of perigee within the orbital plane. |
| **Mean anomaly `M`** | The satellite's progress around the mean orbit, measured from perigee. |
| **Perigee `rp` / apogee `ra`** | Approximate low and high altitudes of the mean orbit. |
| **Period `T`** | Approximate time for one orbit. |
| **GP epoch / data age** | Timestamp of the source orbit record and its age relative to the simulated clock. |

Orbital elements are **mean elements from the source GP record**. Position
and velocity are the live SGP4-propagated state; the two are related but are
not the same kind of measurement. `TEME` means True Equator, Mean Equinox, the
coordinate frame used by SGP4.

Press **Z** to switch to a local view of up to ±300 km around the primary;
press **Z** again to return to the Earth-centred view.

### 2. Ground Track

Shows the primary's approximate path over Earth's latitude and longitude
for about one orbit. The star marks its current subpoint; dots mark current
subpoints of the nearest tracked objects. Longitude breaks at ±180° so the
map does not draw a false line across the whole plot.

### 3. Close Approaches

Lists orbit-propagated approach predictions inside the selected look-ahead
window, sorted by highest risk tier, then smallest miss distance, then
earliest time. Use **PREV/NEXT** to browse all listed events. The initial
screen includes approaches within 50 km; the dashboard then re-screens six
hours ahead about every ten simulated minutes.

| Column | Meaning |
|---|---|
| **TCA (UTC)** | Time of closest approach in Coordinated Universal Time. |
| **Countdown** | Time remaining until TCA. |
| **Object** | Catalog name of the other tracked object. |
| **Miss km** | Predicted minimum separation at TCA. |
| **Rel. km/s** | Relative speed at TCA. |
| **Pc** | Rough maximum collision-probability estimate from object size and miss distance. |
| **Tier** | SAFE, WATCH, WARNING, or ALERT according to the thresholds below. |

Zero approaches under 5 km is a normal result for the ISS.

### 4. 10 Closest Live

Shows the ten nearest eligible catalog objects **at the current simulated
time**. This is different from the future approach predictions in Tab 3.

- **Range km:** current straight-line separation.
- **Trend:** whether the range is currently decreasing (CLOSING) or increasing (OPENING).
- **Linear CPA km / In:** a quick straight-line estimate of closest distance and time to it; it does not account for curved orbits.
- **NORAD ID:** catalog identifier, which is more reliable than an object name.

In ISS mode, records whose epoch and orbit elements match the ISS within the
precision of the published GP data are omitted. CelesTrak can list docked
vehicles and station modules as separate objects with nearly identical
records; tiny computed differences are not meaningful collision distances.

### 5. Danger Warning

Shows the worst predicted tier among events in the next 24 hours, plus a
short list of priority events. It may show a different time range from the
Close Approaches tab, which uses the selected `--hours` value. The status
rises immediately and waits for two lower readings before falling, to reduce
flicker.

### Risk tiers and `Pc`

SatNav uses these thresholds (first matching tier wins):

- **ALERT:** `Pc > 1e-4`.
- **WARNING:** miss distance below 1 km, or `Pc > 1e-5`.
- **WATCH:** miss distance below 5 km.
- **SAFE:** none of the above.

`Pc` is calculated from the combined estimated object radius `R` and miss
distance `d` using `R² / (e × d²)`, with distances converted to kilometres
and the result capped at 1. This is a rough maximum estimate only. It does
not include orbit uncertainty, so it must not be interpreted as a
mission-grade probability or warning.

### Keyboard controls

| Key | Action |
|---|---|
| `1`–`5` | Select a dashboard tab. |
| `Space` | Pause/resume simulated time. |
| `+` or `=` | Double playback speed. |
| `-` | Halve playback speed (minimum ×1). |
| `0` | Return to real-time playback from current UTC. |
| `Z` | Toggle local/Earth-centred view in the 3D tab. |
| `R` | Request an immediate background re-screen. |
| `S` | Save a dashboard screenshot as a PNG in the current folder. |

## Configure a hypothetical satellite

Edit **the file** `orbit/my_satellite.json` with a text editor. Do not paste
the JSON into Terminal. The checked-in example defines `PES-SAT-1` with a
415 km perigee, 425 km apogee, and 51.64° inclination.

Important fields:

- `name`: label shown in the app.
- `perigee_km`, `apogee_km`: orbit altitudes above Earth, in kilometres.
- `inclination_deg`: tilt of the orbit, from 0° to 180°.
- `raan_deg`: numeric angle in degrees, or `"iss"` to use the ISS's current
  RAAN when creating the orbit. `"iss"` aligns the plane orientation only;
  it does not copy the ISS's position or exact trajectory.
- `arg_perigee_deg`, `mean_anomaly_deg`: orientation and starting position
  within the orbital plane.
- `cd`, `area_m2`, `mass_kg`: drag coefficient, cross-sectional area, and
  mass used to estimate atmospheric drag.
- `radius_m`: approximate object radius used by the risk estimate.
- `bstar` (optional): provide the SGP4 drag term directly instead of deriving
  it from `cd`, `area_m2`, and `mass_kg`.

The custom orbit must have perigee of at least 160 km, apogee no lower than
perigee, and inclination between 0° and 180°. Keep the JSON valid.

## Output files

When events are found, SatNav writes:

- `events_scored.csv` — screened events with object name, miss distance,
  relative speed, risk estimate, and tier.
- `events.csv` — subset of events with miss distance under 5 km.
- `events_scored_custom.csv` / `events_custom.csv` — custom-mode versions.
- `events_scored_demo.csv` / `events_demo.csv` — demo-mode versions.
- `alerts.log` — risk-tier changes during dashboard operation.
- `model_comparison.png` — SGP4/Cowell comparison created by
  `python -m orbit.custom`.

CSV and image outputs, downloaded orbit data, the virtual environment, and
log files are local working files; they are not intended to be committed to
Git.

## Troubleshooting

### `ISS (25544) missing from catalog`

Check that `data/raw/active.csv` exists and contains the ISS row. If it does,
rebuild the local catalog without downloading:

```bash
python -m data.build_catalog
```

Then run `python main.py` again. If the file is absent or does not contain
the ISS, request data once with `python main.py --download`; stop if CelesTrak
returns an error.

### The app says there are no close approaches

That can be correct, especially for the real ISS. Use `python main.py
--demo --speed 16` to demonstrate the alert path. The demo needs the normal
orbit data files.

### Python cannot import a required package

Make sure the virtual environment is activated in this Terminal window, then
install the requirements:

```bash
python -m pip install -r requirements.txt
```

### The GUI does not open

Do not use `--no-gui` when you want the dashboard. Run from a normal desktop
Terminal session with the project virtual environment active. The initial
orbit screening runs before the window opens.

## Project layout

| Path | Purpose |
|---|---|
| `main.py` | Command-line entry point; builds the world, screens, scores, and launches the dashboard. |
| `data/download.py` | Downloads and caches CelesTrak GP/SATCAT CSV files. |
| `data/build_catalog.py` | Filters orbit records and builds `data/catalog.csv`. |
| `data/positions.py` | Loads SGP4 records and propagates positions/velocities in TEME. |
| `screening/engine.py` | Searches for orbit-propagated close approaches. |
| `risk/risk.py` | Estimates `Pc` and assigns risk tiers. |
| `alerts/alerts.py` | Prints and logs risk-tier changes. |
| `app/dashboard.py` | Implements the five-tab live dashboard. |
| `orbit/my_satellite.json` | Custom satellite orbit and size parameters. |
| `orbit/custom.py`, `orbit/hifi.py` | Build and compare a custom SGP4 orbit with a higher-fidelity propagation. |
| `DISPLAY_GUIDE.txt` | Compact reference for dashboard controls and measurements. |
