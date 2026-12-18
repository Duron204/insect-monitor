"""pytest 路径夹具：让测试能 `import app.*`，不必设置 PYTHONPATH。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
