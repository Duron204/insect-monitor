"""API 冒烟回归：不联网、不加载模型，验证应用能起、能注册登录、能查空数据。

每个用例用独立的临时目录与 SQLite 文件，不碰真实 `backend/data/`。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DatabaseConfig, InferenceConfig, ServerConfig, Settings
from app.main import create_app
from app.models import User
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


def test_delete_task_removes_record(client: TestClient) -> None:
    """删除任务：归属校验通过后删除任务行并返回 204。"""
    from app.models import Task, TaskMode, TaskStatus, utcnow

    token = _register_and_login(client)
    headers = {"Authorization": f"Bearer {token}"}
    db = client.app.state.session_factory()
    try:
        uid = db.query(User).filter_by(username="alice").one().id
        task = Task(
            user_id=uid,
            mode=TaskMode.IMAGE,
            status=TaskStatus.DONE,
            started_at=utcnow(),
            total_objects=0,
            unique_objects=0,
        )
        db.add(task)
        db.commit()
        task_id = task.id
    finally:
        db.close()

    r = client.delete(f"/api/tasks/{task_id}", headers=headers)
    assert r.status_code == 204, r.text

    db = client.app.state.session_factory()
    try:
        assert db.get(Task, task_id) is None
    finally:
        db.close()


def test_task_feedback_record_list_and_scope(client: TestClient) -> None:
    """识别反馈：记录、列表、校验与归属隔离，删除任务时级联清理。"""
    from app.models import Task, TaskFeedback, TaskMode, TaskStatus, utcnow

    token = _register_and_login(client)
    headers = {"Authorization": f"Bearer {token}"}
    db = client.app.state.session_factory()
    try:
        uid = db.query(User).filter_by(username="alice").one().id
        task = Task(
            user_id=uid,
            mode=TaskMode.IMAGE,
            status=TaskStatus.DONE,
            started_at=utcnow(),
            total_objects=0,
            unique_objects=0,
        )
        db.add(task)
        db.commit()
        task_id = task.id
    finally:
        db.close()

    # 非法类型由 schema 拒绝
    r = client.post(
        f"/api/tasks/{task_id}/feedback",
        json={"kind": "other"},
        headers=headers,
    )
    assert r.status_code == 422

    # 误检至少需要类别或备注
    r = client.post(
        f"/api/tasks/{task_id}/feedback",
        json={"kind": "false_positive"},
        headers=headers,
    )
    assert r.status_code == 422

    r = client.post(
        f"/api/tasks/{task_id}/feedback",
        json={"kind": "missed", "note": "右下角叶片有漏检"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "missed"
    assert r.json()["note"] == "右下角叶片有漏检"

    r = client.get(f"/api/tasks/{task_id}/feedback", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body) == 1
    assert body[0]["kind"] == "missed"

    # 其他账号既看不到任务，也看不到其反馈
    other = _register_and_login(client, username="bob")
    r = client.get(
        f"/api/tasks/{task_id}/feedback",
        headers={"Authorization": f"Bearer {other}"},
    )
    assert r.status_code == 404
    r = client.post(
        f"/api/tasks/{task_id}/feedback",
        json={"kind": "missed", "note": "越权"},
        headers={"Authorization": f"Bearer {other}"},
    )
    assert r.status_code == 404

    # 删除任务级联删除反馈
    r = client.delete(f"/api/tasks/{task_id}", headers=headers)
    assert r.status_code == 204, r.text
    db = client.app.state.session_factory()
    try:
        assert db.query(TaskFeedback).filter_by(task_id=task_id).count() == 0
    finally:
        db.close()


def test_edge_login_disabled_on_center(client: TestClient) -> None:
    r = client.post("/api/auth/edge")
    assert r.status_code == 404


def test_change_password_revokes_old_tokens_and_returns_new(client: TestClient) -> None:
    token = _register_and_login(client)
    old_headers = {"Authorization": f"Bearer {token}"}
    r = client.post(
        "/api/auth/password",
        json={"old_password": "secret123", "new_password": "newpass456"},
        headers=old_headers,
    )
    assert r.status_code == 200, r.text
    new_token = r.json()["access_token"]
    assert new_token and new_token != token

    # 旧令牌立即失效，响应里的新令牌可用
    assert client.get("/api/auth/me", headers=old_headers).status_code == 401
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_token}"}).status_code
        == 200
    )
    # 旧密码不能再登录，新密码可以
    assert (
        client.post("/api/auth/login", json={"username": "alice", "password": "secret123"}).status_code
        == 401
    )
    assert (
        client.post("/api/auth/login", json={"username": "alice", "password": "newpass456"}).status_code
        == 200
    )


def test_edge_login_survives_logout_and_token_version_bump(tmp_path: Path) -> None:
    """边缘端自动登录令牌必须带 tv：登出/改密后重新 /auth/edge 仍能拿到可用令牌。"""
    throttle.reset()
    settings = Settings(
        project_root=tmp_path,
        config_file=tmp_path / "config.yaml",
        data_dir=tmp_path / "runtime-data",
        template_dir=tmp_path / "scene",
        server=ServerConfig(serve_frontend=False, edge_mode=True),
        database=DatabaseConfig(url=f"sqlite:///{(tmp_path / 'app.db').as_posix()}"),
        inference=InferenceConfig(preload=False),
    )
    with TestClient(create_app(settings)) as c:
        r = c.post("/api/auth/edge")
        assert r.status_code == 200, r.text
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert c.get("/api/auth/me", headers=headers).status_code == 200
        # 边缘端也能看本机边缘代理状态（配对码入口）
        assert c.get("/api/system/agent", headers=headers).status_code == 200

        # 登出会 bump token_version：旧令牌失效
        assert c.post("/api/auth/logout", headers=headers).status_code == 200
        assert c.get("/api/auth/me", headers=headers).status_code == 401

        # 重新自动登录拿到的令牌必须携带新的 tv，不能仍被 401 挡死
        r2 = c.post("/api/auth/edge")
        assert r2.status_code == 200, r2.text
        headers2 = {"Authorization": f"Bearer {r2.json()['access_token']}"}
        assert c.get("/api/auth/me", headers=headers2).status_code == 200

        # 模拟改密/再次吊销（token_version +1）：旧令牌失效，重新 /auth/edge 依然可用
        db = c.app.state.session_factory()
        try:
            user = db.query(User).filter_by(username="edge-local").one()
            user.token_version = int(user.token_version or 0) + 1
            db.commit()
        finally:
            db.close()
        assert c.get("/api/auth/me", headers=headers2).status_code == 401
        r3 = c.post("/api/auth/edge")
        assert r3.status_code == 200, r3.text
        assert (
            c.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {r3.json()['access_token']}"}
            ).status_code
            == 200
        )
