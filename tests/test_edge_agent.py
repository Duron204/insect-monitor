"""边缘代理上报状态码语义回归。

409 表示「中心正持有同一 seq 的占位 / 正在处理」——属于可重试；若被当成永久拒绝，
代理会把这条抓拍移进 dead/ 并不再自动补发。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.config import InferenceConfig, ServerConfig, Settings
from app.services.edge_agent import (
    AgentError,
    EdgeAgentService,
    PermanentUploadError,
)


class _Transport:
    def __init__(self, status: int) -> None:
        self._status = status

    def request_json(self, method, url, *, payload=None, headers=None):
        return self._status, {"detail": "test"}


def _service(tmp_path: Path, status: int) -> EdgeAgentService:
    settings = Settings(
        project_root=tmp_path,
        config_file=tmp_path / "config.yaml",
        data_dir=tmp_path / "data",
        template_dir=tmp_path / "scene",
        server=ServerConfig(serve_frontend=False),
        inference=InferenceConfig(preload=False),
    )
    service = EdgeAgentService(
        settings, detector=None, local_camera=None, transport=_Transport(status)
    )
    service._state.device_token = "ipd_test_token"  # noqa: SLF001
    return service


@pytest.mark.parametrize("status", [408, 409, 429, 500, 502, 503])
def test_retryable_statuses_do_not_raise_permanent(tmp_path: Path, status: int) -> None:
    svc = _service(tmp_path, status)
    with pytest.raises(AgentError) as ei:
        svc._upload({"seq": 1})  # noqa: SLF001
    assert not isinstance(ei.value, PermanentUploadError)


@pytest.mark.parametrize("status", [400, 404, 413, 422])
def test_other_4xx_are_permanent(tmp_path: Path, status: int) -> None:
    svc = _service(tmp_path, status)
    with pytest.raises(PermanentUploadError):
        svc._upload({"seq": 1})  # noqa: SLF001
