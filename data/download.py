# data/download.py
import pathlib, time, requests

RAW = pathlib.Path(__file__).parent / "raw"
RAW.mkdir(exist_ok=True)

GP_URL = "https://celestrak.org/NORAD/elements/gp.php"
GROUPS = ["active", "fengyun-1c-debris", "iridium-33-debris", "cosmos-2251-debris"]
SATCAT_URL = "https://celestrak.org/pub/satcat.csv"   # object sizes (used in 1.3)
TWO_HOURS = 2 * 3600

def fetch(url, out_path, params=None):
    # Reuse the saved file if it is less than 2 hours old.
    if out_path.exists() and time.time() - out_path.stat().st_mtime < TWO_HOURS:
        print("cached:", out_path.name)
        return
    reply = requests.get(url, params=params, timeout=120,
                         headers={"User-Agent": "PES-SatNav-student-project (vishruth.v23@gmail.com)"})
    reply.raise_for_status()                 # stop on 403/404 - don't retry blindly
    text = reply.text
    if "OBJECT_NAME" not in text[:300]:      # CelesTrak sends a message instead of data
        raise RuntimeError(f"{out_path.name}: unexpected reply: {text[:200]}")
    out_path.write_text(text)
    print("downloaded:", out_path.name, len(text) // 1024, "KB")

def download_all():
    for g in GROUPS:
        fetch(GP_URL, RAW / f"{g}.csv", params={"GROUP": g, "FORMAT": "csv"})
    fetch(SATCAT_URL, RAW.parent / "satcat.csv")

if __name__ == "__main__":
    download_all()
