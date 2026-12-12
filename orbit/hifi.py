import numpy as np
from scipy.integrate import solve_ivp

MU = 398600.4418        # km^3/s^2 (WGS-84)
RE = 6378.137           # km
J2 = 1.08262668e-3
J3 = -2.53265648e-6
OMEGA_E = 7.292115e-5   # Earth rotation, rad/s

# Exponential atmosphere (Vallado): base height km, density kg/m^3, scale height km
ATM = [
    (150, 2.070e-9, 22.523),
    (180, 5.464e-10, 29.740),
    (200, 2.789e-10, 37.105),
    (250, 7.248e-11, 45.546),
    (300, 2.418e-11, 53.628),
    (350, 9.518e-12, 53.298),
    (400, 3.725e-12, 58.515),
    (450, 1.585e-12, 60.828),
    (500, 6.967e-13, 63.822),
    (600, 1.454e-13, 71.835),
    (700, 3.614e-14, 88.667),
    (800, 1.170e-14, 124.64),
    (900, 5.245e-15, 181.05),
    (1000, 3.019e-15, 268.00),
]


def density(h_km):
    base = ATM[0]
    for row in ATM:
        if row[0] <= h_km:
            base = row
    h0, rho0, H = base
    return rho0 * np.exp(-(h_km - h0) / H)


def accel(t, y, b):
    r, v = y[:3], y[3:]
    x, yy, z = r
    rn = np.linalg.norm(r)
    r2 = rn * rn
    a = -MU * r / rn**3

    k2 = -1.5 * J2 * MU * RE**2 / rn**5
    q = z * z / r2
    a = a + k2 * np.array([x * (1 - 5 * q), yy * (1 - 5 * q), z * (3 - 5 * q)])

    k3 = -2.5 * J3 * MU * RE**3 / rn**7
    s = 3 * z - 7 * z**3 / r2
    a = a + k3 * np.array([x * s, yy * s, 6 * z * z - 7 * z**4 / r2 - 0.6 * r2])

    if b > 0:
        v_rel = v - np.cross([0.0, 0.0, OMEGA_E], r)  # air co-rotates with Earth
        a = a - 0.5 * b * density(rn - RE) * np.linalg.norm(v_rel) * v_rel * 1000.0

    return np.concatenate([v, a])


def propagate(r0, v0, t_s, b=0.0):
    sol = solve_ivp(
        accel,
        (t_s[0], t_s[-1]),
        np.concatenate([r0, v0]),
        t_eval=t_s,
        args=(b,),
        method="DOP853",
        rtol=1e-10,
        atol=1e-9,
    )
    if not sol.success:
        raise RuntimeError(sol.message)
    return sol.y[:3].T, sol.y[3:].T


def compare(sat, b, hours=24, title="satellite"):
    """Run SGP4 and the Cowell model side by side and plot the gap."""
    import matplotlib.pyplot as plt

    t = np.linspace(0, hours * 3600, int(hours * 60) + 1)  # one point per minute
    jd0, fr0 = sat.jdsatepoch, sat.jdsatepochF
    r_s = np.array([sat.sgp4(jd0, fr0 + ti / 86400.0)[1] for ti in t])
    _, r0, v0 = sat.sgp4(jd0, fr0)
    r_h, _ = propagate(np.array(r0), np.array(v0), t, b)

    gap = np.linalg.norm(r_s - r_h, axis=1)
    alt = np.linalg.norm(r_h, axis=1) - RE
    print(f"Model gap after {hours} h: {gap[-1]:.2f} km (max {gap.max():.2f} km)")

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
    a1.plot(t / 3600, gap, color="#1f4e79")
    a1.set_ylabel("SGP4 vs Cowell gap (km)")
    a1.set_title(f"{title}: two independent orbit models")
    a1.grid(alpha=0.3)

    a2.plot(t / 3600, alt, color="#d62728", lw=0.8)
    a2.set_ylabel("height (km)")
    a2.set_xlabel("hours from epoch")
    a2.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig("model_comparison.png", dpi=150)
    print("saved model_comparison.png")
    plt.show()