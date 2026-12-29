import os
import sys
from pathlib import Path

os.environ.setdefault("SERVE_FRONTEND", "false")
os.environ.setdefault("ADAPTER_MODE", "mock")

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402, F401