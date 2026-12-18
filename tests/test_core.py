"""核心回归：限流、后端解析、配置段、运行时数据目录。

这些是不依赖数据库/网络的纯逻辑护栏，几毫秒跑完，适合每次提交前执行：
    python -m pytest -q tests
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import SECTION_TYPES, Settings, load_settings
from app.services import appdata, throttle
from app.services.detector import DetectorService


# ---------------------------------------------------------------- throttle
def test_throttle_blocks_after_limit_then_resets() -> None:
    args = ("login", "127.0.0.1", "tester")
    throttle.reset()
    for _ in range(throttle.MAX_FAILS):
        assert throttle.too_many(*args) is False
        throttle.note_fail(*args)
    assert throttle.too_many(*args) is True
    throttle.reset()
    assert throttle.too_many(*args) is False


# ---------------------------------------------------------------- backend
class _StubService:
    def __init__(self, configured: str) -> None:
        self._settings = SimpleNamespace(inference=SimpleNamespace(backend=configured))


@pytest.mark.parametrize(
    ("path", "configured", "expected"),
    [
        ("weights/a.onnx", "auto", "onnx"),
        ("weights/a.pt", "auto", "torch"),
        ("weights/a.onnx", "", "onnx"),
        ("weights/a.onnx", "torch", "torch"),  # 显式配置优先于后缀
    ],
)
def test_resolve_backend_name(path: str, configured: str, expected: str) -> None:
    stub = _StubService(configured)
    assert DetectorService._resolve_backend_name(stub, Path(path)) == expected


# ---------------------------------------------------------------- config
def test_config_sections_include_security() -> None:
    # P0 修复点：security 段曾漏注册，配置校验会静默跳过它。
    for name in ("server", "database", "inference", "storage", "security", "agent"):
        assert name in SECTION_TYPES, f"配置段 {name} 未注册类型"


def test_load_settings_reads_lora_and_environment(tmp_path: Path) -> None:
    # P0 回归：Settings(...) 曾漏传 lora/environment，YAML 里写了也一直走默认值。
    path = tmp_path / "config.yaml"
    path.write_text(
        "lora:\n  enabled: true\n  token: s3cret\n"
        "environment:\n  enabled: true\n  sample_interval_s: 7\n",
        encoding="utf-8",
    )
    settings = load_settings(path)
    assert settings.lora.enabled is True
    assert settings.lora.token == "s3cret"
    assert settings.environment.enabled is True
    assert settings.environment.sample_interval_s == 7


@pytest.mark.skipif(sys.version_info < (3, 10), reason="SQLAlchemy 2 的 Mapped[int | None] 需要 Python 3.10+")
def test_onnx_validator_rejects_non_onnx_bytes() -> None:
    # 上传校验的失败路径必须抛自己的异常，路由才能回 422 而不是 500。
    from app.routers.models import CheckpointRejected, _validate_onnx_model

    with pytest.raises(CheckpointRejected):
        _validate_onnx_model(b"this is not an onnx model")


def test_settings_paths_are_inside_project() -> None:
    s = Settings()
    root = s.project_root.resolve()
    for path in (s.data_dir, s.template_dir):
        assert path.resolve().is_relative_to(root), f"{path} 不在项目目录内"


# ---------------------------------------------------------------- appdata
def test_appdata_bootstrap_copies_baseline_into_runtime_dir(tmp_path: Path) -> None:
    appdata.set_data_dir(tmp_path / "scene")
    appdata._BOOTSTRAPPED = False
    appdata._bootstrap()
    for name in appdata._ACTIVE_FILES:
        assert (tmp_path / "scene" / name).is_file(), f"{name} 未从包内基线复制"
