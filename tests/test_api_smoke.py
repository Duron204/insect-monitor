"""API 冒烟回归：不联网、不加载模型，验证应用能起、能注册登录、能查空数据。

每个用例用独立的临时目录与 SQLite 文件，不碰真实 `backend/data/`。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DatabaseConfig, ServerConfig, Settings
from app.main import create_app
from app.services import throttle


@pytest.fixture()
def client(tmp_path: Path):
    throttle.reset()
    settings = Settings(
        project_root=tmp_path,
        config_file=tmp_path / "config.yaml",
        data_dir=tmp_path / "runtime-data",
        template_dir=tmp_path / "scene",
        server=ServerConfig(serve_frontend=False),
        database=DatabaseConfig(url=f"sqlite:///{(tmp_path / 'app.db').as_posix()}"),
    )
    app = create_app(settings)
    with TestClient(app) as c:
        yield c


def _register_and_login(client: TestClient, username: str = "alice") -> str:
    r = client.post("/api/auth/register", json={"username": username, "password": "secret123"})
    assert r.status_code == 201, r.text
    r = client.post("/api/auth/login", json={"username": username, "password": "secret123"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_health_ok_without_model(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["model_loaded"] is False


def test_register_login_me(client: TestClient) -> None:
    token = _register_and_login(client)
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["username"] == "alice"


def test_duplicate_username_rejected(client: TestClient) -> None:
    _register_and_login(client)
    r = client.post("/api/auth/register", json={"username": "alice", "password": "secret123"})
    assert r.status_code == 409


def test_wrong_password_and_unauthenticated(client: TestClient) -> None:
    _register_and_login(client)
    r = client.post("/api/auth/login", json={"username": "alice", "password": "wrong-pass"})
    assert r.status_code == 401
    # 未带令牌访问受保护接口 → 401
    r = client.get("/api/stats/summary")
    assert r.status_code == 401


def test_authenticated_empty_stats_and_tasks(client: TestClient) -> None:
    token = _register_and_login(client)
    headers = {"Authorization": f"Bearer {token}"}
    r = client.get("/api/stats/summary", headers=headers)
    assert r.status_code == 200, r.text
    r = client.get("/api/tasks", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("items") == []


def test_edge_login_disabled_on_center(client: TestClient) -> None:
    r = client.post("/api/auth/edge")
    assert r.status_code == 404
