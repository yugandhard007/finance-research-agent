import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["FINAGENT_OFFLINE"] = "1"
os.environ["FINAGENT_DATA_MODE"] = "snapshot"
