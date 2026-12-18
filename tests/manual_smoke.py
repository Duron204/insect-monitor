"""后端最小冒烟测试（不依赖 pytest / httpx，直接对运行中的服务发请求）。

用法：
    python tests/manual_smoke.py
    BASE=http://127.0.0.1:8000 python tests/manual_smoke.py

覆盖三件容易回归的事：
  1. 每个响应都带 X-Request-ID（排障用）
  2. 错误体统一为 {detail, error_code, request_id}
  3. 登录失败达阈值后返回 429 与 Retry-After
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("BASE", "http://127.0.0.1:8000").rstrip("/")
FAILS: list[str] = []


def call(path: str, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8", "replace")


def check(name: str, condition: bool, detail: str = "") -> None:
    print(("PASS  " if condition else "FAIL  ") + name + (f"  [{detail}]" if detail and not condition else ""))
    if not condition:
        FAILS.append(name)


def main() -> int:
    status, headers, _ = call("/api/health")
    headers = {k.lower(): v for k, v in headers.items()}
    check("health 200", status == 200, str(status))
    check("health 带 X-Request-ID", bool(headers.get("x-request-id")), str(headers))

    status, headers, payload = call("/api/__no_such_route__")
    headers = {k.lower(): v for k, v in headers.items()}
    check("未知路由 404", status == 404, str(status))
    try:
        body = json.loads(payload)
    except json.JSONDecodeError:
        body = {}
    check("错误体含 detail", "detail" in body, payload[:120])
    check("错误体含 error_code", body.get("error_code") == "HTTP_404", str(body.get("error_code")))
    check("错误体含 request_id", bool(body.get("request_id")), str(body.get("request_id")))
    check("错误体 request_id 与响应头一致", body.get("request_id") == headers.get("x-request-id"), "")

    probe = f"smoke_probe_{int(time.time())}"
    codes = [
        call("/api/auth/login", "POST", {"username": probe, "password": "definitely-wrong"})[0]
        for _ in range(6)
    ]
    check("前 5 次登录失败为 401", codes[:5] == [401] * 5, str(codes))
    check("第 6 次登录被限流为 429", codes[5] == 429, str(codes))
    status, headers, _ = call("/api/auth/login", "POST", {"username": probe, "password": "definitely-wrong"})
    headers = {k.lower(): v for k, v in headers.items()}
    check("429 带 Retry-After", headers.get("retry-after") is not None, str(headers))

    print("\n%d 项失败" % len(FAILS) if FAILS else "\n全部通过")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
