# -*- coding: utf-8 -*-
"""当前生效的场景数据目录（label_map / species / alert_rules 所在处）。

为什么需要一个可变的模块级目录而不是各模块各写 `Path(__file__)...`：
- 部署后运行数据应落在可写目录，而不是 Python 包目录里（包目录可能只读）；
- 切换场景本质上是"换这三份文件的当前副本"，读侧必须跟着换。

目录约定：
- `backend/app/data/`   包内只读基线：`profiles/` 与三份默认文件（随代码发布）
- `backend/data/`       运行时可写目录：生效的三份文件、app.db、上传等
首次访问时若运行时目录缺三份文件，会从包内基线复制一份，保证老库直接可用。
"""
from __future__ import annotations

from pathlib import Path

_PACKAGE_DATA: Path = Path(__file__).resolve().parents[1] / "data"
_RUNTIME_DATA: Path = Path(__file__).resolve().parents[2] / "data"
_ACTIVE_FILES = ("label_map.json", "species.json", "alert_rules.yaml")

_DATA_DIR: Path = _RUNTIME_DATA
_BOOTSTRAPPED = False


def _bootstrap() -> None:
    global _BOOTSTRAPPED
    if _BOOTSTRAPPED:
        return
    try:
        _DATA_DIR.mkdir(parents=True, exist_ok=True)
        for name in _ACTIVE_FILES:
            dst = _DATA_DIR / name
            if dst.is_file():
                continue
            src = _PACKAGE_DATA / name
            if src.is_file():
                dst.write_bytes(src.read_bytes())
    finally:
        _BOOTSTRAPPED = True


def data_dir() -> Path:
    """运行时可写目录（含生效的三份场景文件）。"""
    _bootstrap()
    return _DATA_DIR


def bundled_data_dir() -> Path:
    """包内只读基线目录（profiles 与默认文件），用于首次引导与场景源。"""
    return _PACKAGE_DATA


def profiles_dir() -> Path:
    """场景源目录：运行时目录优先，否则用包内基线。"""
    runtime = _DATA_DIR / "profiles"
    if runtime.is_dir():
        return runtime
    return _PACKAGE_DATA / "profiles"


def set_data_dir(path: Path) -> None:
    global _DATA_DIR, _BOOTSTRAPPED
    _DATA_DIR = Path(path)
    _BOOTSTRAPPED = False
