"""LoRa 接收端接口回归：门控、鉴权（fail-closed）、设备校验、payload 上限、幂等、link 需登录。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import (
    DatabaseConfig,
    InferenceConfig,
    LoRaConfig,
    ServerConfig,
    Settings,
)
from app.main import create_app
from app.models import Device, DeviceStatus
from app.services import throttle


def _make_client(tmp_path: Path, lora: LoRaConfig) -> TestClient:
    throttle.reset()
    settings = Settings(
        project_root=tmp_path,
        config_file=tmp_path / "config.yaml",
        data_dir=tmp_path / "runtime-data",
        template_dir=tmp_path / "scene",
        server=ServerConfig(serve_frontend=False),
        database=DatabaseConfig(url=f"sqlite:///{(tmp_path / 'app.db').as_posix()}"),
        inference=InferenceConfig(preload=False),
        lora=lora,
    )
    return TestClient(create_app(settings))


def _add_device(client: TestClient) -> int:
    db = client.app.state.session_factory()
    try:
        dev = Device(hardware_id="hw-lora-test", name="lora", status=DeviceStatus.PENDING)
        db.add(dev)
        db.commit()
        db.refresh(dev)
        return dev.id
    finally:
        db.close()


def _register_and_login(client: TestClient) -> str:
    client.post("/api/auth/register", json={"username": "lora_user", "password": "secret123"})
    r = client.post("/api/auth/login", json={"username": "lora_user", "password": "secret123"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_disabled_returns_404(tmp_path: Path) -> None:
    with _make_client(tmp_path, LoRaConfig(enabled=False, token="t")) as c:
        r = c.post("/api/lora/detection", json={"device_id": 1, "seq": 0, "payload": {}})
    assert r.status_code == 404


def test_empty_token_fails_closed(tmp_path: Path) -> None:
    with _make_client(tmp_path, LoRaConfig(enabled=True, token="")) as c:
        r = c.post(
            "/api/lora/detection",
            json={"device_id": 1, "seq": 0, "payload": {}},
            headers={"X-LoRa-Token": ""},
        )
    assert r.status_code == 503


def test_wrong_or_missing_token_401(tmp_path: Path) -> None:
    with _make_client(tmp_path, LoRaConfig(enabled=True, token="s3cret")) as c:
        did = _add_device(c)
        body = {"device_id": did, "seq": 1, "payload": {}}
        assert c.post("/api/lora/detection", json=body).status_code == 401
        assert (
            c.post("/api/lora/detection", json=body, headers={"X-LoRa-Token": "nope"}).status_code
            == 401
        )


def test_unknown_device_404(tmp_path: Path) -> None:
    with _make_client(tmp_path, LoRaConfig(enabled=True, token="s3cret")) as c:
        r = c.post(
            "/api/lora/detection",
            json={"device_id": 999, "seq": 1, "payload": {}},
            headers={"X-LoRa-Token": "s3cret"},
        )
    assert r.status_code == 404


def test_oversized_payload_413(tmp_path: Path) -> None:
    with _make_client(tmp_path, LoRaConfig(enabled=True, token="s3cret")) as c:
        did = _add_device(c)
        body = {"device_id": did, "seq": 2, "payload": {"blob": "x" * 5000}}
        r = c.post("/api/lora/detection", json=body, headers={"X-LoRa-Token": "s3cret"})
    assert r.status_code == 413


def test_ingest_idempotent_and_link_requires_login(tmp_path: Path) -> None:
    with _make_client(tmp_path, LoRaConfig(enabled=True, token="s3cret")) as c:
        did = _add_device(c)
        headers = {"X-LoRa-Token": "s3cret"}
        body = {"device_id": did, "seq": 7, "payload": {"counts": {"x": 2}}}

        r1 = c.post("/api/lora/detection", json=body, headers=headers)
        assert r1.status_code == 200 and r1.json()["status"] == "ok"
        r2 = c.post("/api/lora/detection", json=body, headers=headers)
        assert r2.status_code == 200 and r2.json()["status"] == "duplicate"

        # 链路状态不是公开接口：匿名 401，登录后 200 且能看到刚收到的那条
        assert c.get("/api/lora/link").status_code == 401
        token = _register_and_login(c)
        r3 = c.get("/api/lora/link", headers={"Authorization": f"Bearer {token}"})
        assert r3.status_code == 200, r3.text
        body3 = r3.json()
        assert body3["enabled"] is True
        assert body3["token_configured"] is True
        assert body3["total"] == 1
        assert body3["last_seq"] == 7
        # 时间是 naive UTC 入库：出接口必须带 Z，前端 new Date() 才能按 UTC 正确显示
        assert body3["last_at"].endswith("Z")
        assert body3["server_time"].endswith("Z")


def test_link_reports_disabled_state(tmp_path: Path) -> None:
    """未启用时 /link 也要明确回报 enabled/token_configured，前端据此只显示"未启用"。"""
    with _make_client(tmp_path, LoRaConfig(enabled=False, token="")) as c:
        token = _register_and_login(c)
        r = c.get("/api/lora/link", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["enabled"] is False
        assert body["token_configured"] is False
        assert body["total"] == 0
