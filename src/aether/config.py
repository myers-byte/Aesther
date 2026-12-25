import os
from pathlib import Path

from .settings import Settings

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("AETHER_DATA_DIR", ROOT / "var")).resolve()
SETTINGS = Settings(DATA_DIR / "settings.json")  # before the lines below, which read what it sets
DB_PATH = Path(os.environ.get("AETHER_DB", DATA_DIR / "jobs.sqlite3")).resolve()
BUILD_DIR = Path(os.environ.get("AETHER_BUILD_DIR", ROOT / "build")).resolve()
VM_DIR = DATA_DIR / "vms"
DEFAULT_DISK = Path(os.environ.get("AETHER_DISK", BUILD_DIR / "aether-guest.qcow2")).resolve()
UI_FILE = Path(os.environ.get("AETHER_UI_FILE", ROOT / "ui" / "index.html")).resolve()
SHARE = UI_FILE.parent.parent  # the guides and kernels are beside the console, in the source and when installed
STOCHASTICA_DIR = Path(os.environ.get("AETHER_STOCHASTICA_DIR", ROOT / "stochastica")).resolve()
API_HOST = os.environ.get("AETHER_API_HOST", os.environ.get("AETHER_HOST", "127.0.0.1"))
API_PORT = int(os.environ.get("AETHER_API_PORT", os.environ.get("AETHER_PORT", "8787")))
MAX_BODY_BYTES = 16384
