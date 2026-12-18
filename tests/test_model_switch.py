"""模型切换的静态校验回归：HTTP `/api/models/select` 与 WebSocket `select_model` 共用。

重点是「格式/角色不匹配要拒绝」和「存在性检查要给出正确的状态码」——
以前 WebSocket 侧只做了 `detector.load`，绕过了这些校验和场景切换。
"""
from __future__ import annotations

import pytest

from app.config import InferenceConfig, ServerConfig, Settings
from app.models import ModelInfo
from app.services.model_switch import ModelSwitchError, check_selectable, is_visible_row


def _settings(backend: str = "onnx", edge: bool = False) -> Settings:
    return Settings(
        server=ServerConfig(edge_mode=edge),
        inference=InferenceConfig(backend=backend, preload=False),
    )


def _row(**overrides) -> ModelInfo:
    data = dict(name="m", path="weights/edge/a.onnx", exists=True, profile="edge")
    data.update(overrides)
    return ModelInfo(**data)


def test_none_row_is_404() -> None:
    with pytest.raises(ModelSwitchError) as ctx:
        check_selectable(None, _settings())
    assert ctx.value.status_code == 404


def test_missing_file_is_409() -> None:
    with pytest.raises(ModelSwitchError) as ctx:
        check_selectable(_row(exists=False), _settings())
    assert ctx.value.status_code == 409


def test_format_mismatch_is_400() -> None:
    with pytest.raises(ModelSwitchError) as ctx:
        check_selectable(_row(path="weights/edge/a.pt", profile="edge"), _settings("onnx"))
    assert ctx.value.status_code == 400


def test_wrong_role_is_403() -> None:
    row = _row(path="weights/edge/a.pt", profile="edge")
    settings = _settings("torch", edge=False)
    assert is_visible_row(row, settings) is False
    with pytest.raises(ModelSwitchError) as ctx:
        check_selectable(row, settings)
    assert ctx.value.status_code == 403


def test_selectable_ok() -> None:
    check_selectable(_row(), _settings("onnx", edge=True))  # 不抛错即通过


def test_try_begin_model_switch_is_mutually_exclusive() -> None:
    """同一时刻只允许一路切换：HTTP 与 WebSocket 并发时第二路应被拒绝而非交错。"""
    from app.services.detector import DetectorService

    detector = DetectorService(_settings())
    assert detector.try_begin_model_switch() is True
    assert detector.try_begin_model_switch() is False
    detector.end_model_switch()
    assert detector.try_begin_model_switch() is True
    detector.end_model_switch()


def test_unload_returns_to_not_loaded() -> None:
    from app.services.detector import DetectorService

    detector = DetectorService(_settings())
    detector.unload()
    assert detector.loaded is False
