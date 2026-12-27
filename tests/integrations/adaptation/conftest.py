import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parents[3] / "benchmarks" / "cross_sdk"
if str(BENCH) not in sys.path:
    sys.path.insert(0, str(BENCH))
