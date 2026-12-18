# -*- coding: utf-8 -*-
"""树莓派边缘代理的传输层：错误类型、HTTP/WebSocket 封装与退避计算。

从 `edge_agent.py` 拆出；`edge_agent` 会重新导出这里的所有名字，外部导入路径不变。
这些是不依赖 `EdgeAgentService` 状态机的纯逻辑，可以单独阅读与测试。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

_CLOSE_AUTH_REQUIRED = 4401


class AgentError(Exception):
    """本模块所有可预期错误的基类。"""


class TokenRejected(AgentError):
    """中心明确拒绝了设备令牌（4401）—— 令牌被解绑吊销了。

    与"网络断了"必须分开：网络断了要退避重连，令牌没了要**清掉本地令牌
    并跳回配对流程**。混成一种处理方式，就会让一台被解绑的盒子拿着废令牌
    永远重连下去，而人还在网页上等它出现。
    """


class PermanentUploadError(AgentError):
    """中心明确拒绝这条载荷（4xx，且不是 401/403/408/429）。

    重试一万次也不会变成功；继续占着队头只会把后面的新数据一起堵死。
    移到 `edge_outbox/dead/` 留证，而不是直接删。
    """


class AgentTransport(Protocol):
    """代理与中心之间的两个动作：发一个 JSON 请求、开一条 WebSocket。

    抽成协议**只为一件事**：让配对 / 退避 / 重连这套状态机能在没有网络、
    没有 Pi 的机器上被测（见 `tests/test_agent_client.py` 的假传输）。
    生产实现就是下面的 `HttpTransport`，没有第二份实现。
    """

    def request_json(
        self,
        method: str,
        url: str,
        *,
        payload: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        """返回 `(状态码, 解析后的 JSON 体)`。**4xx/5xx 不抛异常** —— 响应体里
        通常有可读的原因（"配对码已过期"），抛了就只能报一个光秃秃的 400。"""
        ...

    def connect_ws(self, url: str) -> Any:
        """返回一个 **async 上下文管理器**，`async with` 之后拿到连接对象。

        `websockets` 的 `connect(...)` 本身就同时是可等待对象和异步上下文
        管理器，直接返回它即可。
        """
        ...


def _decode_json(body: bytes) -> dict:
    """尽最大努力把响应体读成 dict。读不出来就当空 dict。

    错误响应的体不总是 JSON（代理服务器会插一页 HTML），
    这里不该因为体不合规就把一个本来能重试的网络错误变成崩溃。
    """
    if not body:
        return {}
    try:
        parsed = json.loads(body.decode("utf-8", errors="replace"))
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


class HttpTransport:
    """标准库 `urllib` 实现。

    刻意不用 requests/httpx：`requirements-edge.txt` 里没有它们，也不该为一个
    只用到三个接口的代理新增依赖（根 requirements 里那份 numpy/opencv 的
    钉版冲突还没解决，正是不想再添乱）。
    """

    def __init__(self, timeout_s: float = 20.0) -> None:
        self._timeout = timeout_s

    def request_json(
        self,
        method: str,
        url: str,
        *,
        payload: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        data = None
        head = dict(headers or {})
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            head["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(url, data=data, headers=head, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return int(response.status), _decode_json(response.read())
        except urllib.error.HTTPError as exc:
            # HTTPError **本身也是一条响应**：4xx 的业务体里带着"配对码已过期"
            # 这种可读原因，顺手读出来交给调用方，排障时能省一轮猜测。
            # 连接层面的错误（URLError / timeout）照旧往外抛 —— 那些才是要退避的。
            with exc:
                return int(exc.code), _decode_json(exc.read())

    def connect_ws(self, url: str) -> Any:
        try:
            from websockets.asyncio.client import connect
        except ImportError as exc:  # pragma: no cover - 只在依赖缺失时走到
            raise AgentError(
                "缺少 WebSocket 客户端库。树莓派上执行："
                "pip install 'websockets>=14'（它本来随 uvicorn[standard] 一起装，"
                "requirements-edge.txt 里已显式钉住）"
            ) from exc
        # ping 交给库自己做：它跑在自己的任务里，跟我们的取帧节奏无关，
        # 断线能被它更早发现（否则要等到下一次 send 才知道对面没了）。
        return connect(url, open_timeout=self._timeout, ping_interval=20, ping_timeout=20)


def _close_code(exc: Exception) -> int | None:
    """取对端关闭码；不是连接关闭类异常就返回 None。

    读 `exc.rcvd.code` 而不是 `exc.code`：后者自 websockets 13.1 起**已废弃**，
    会往日志里刷 DeprecationWarning —— 树莓派上的 journald 不会过滤它，
    站内日志会被刷得没法看。
    `rcvd is None` 表示压根没收到关闭帧（TCP 直接断），那不是协议层的事。
    """
    rcvd = getattr(exc, "rcvd", None)
    if rcvd is None:
        return None
    return int(getattr(rcvd, "code", 0)) or None


def as_auth_rejection(exc: Exception) -> TokenRejected | None:
    """把"对端用 4401 关掉了连接"翻译成 `TokenRejected`，别的异常返回 None。

    **判据是关闭码，不是异常类型名** —— websockets 的异常层次在版本间挪过位置，
    而关闭码是协议里写死的。中心在关之前还会发一条
    `{"type":"error","code":"unauthorized"}`，但那条是尽力而为：
    网络抖动时可能还没读到就断了，所以只认关闭码。
    """
    if _close_code(exc) == _CLOSE_AUTH_REQUIRED:
        return TokenRejected("中心拒绝了设备令牌（4401），本地令牌已作废")
    return None


def _next_ws_url(center_url: str) -> str:
    """由中心的 HTTP 地址推出 WS 地址：http→ws、https→wss。

    这样"从局域网换到公网"就真的只改 `agent.center_url` 一个值 ——
    换成 https 时 WS 自动跟着上 wss，不需要第二个配置项。
    """
    parsed = urllib.parse.urlsplit(center_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return urllib.parse.urlunsplit((scheme, parsed.netloc, "/ws/agent", "", ""))


def backoff_delay(attempt: int, *, base_s: float, max_s: float, jitter: float) -> float:
    """第 `attempt` 次失败（从 0 数）之后该等多少秒。

    `jitter` 传 `[0, 1)` 的随机数，测试里注入定值。抖动是**乘性**的
    （`× (0.5 + jitter)`），目的是打散多台盒子同时重连的节拍，
    而不是改变退避的量级，所以 `max_s` 在抖动**之后**封顶 ——
    `reconnect_max_s` 这个配置名承诺的是硬上限，能冒出 1.5 倍就不叫上限了。

    `jitter=0.5`（乘 1.0）时序列恰好是 `min(max_s, base * 2**attempt)`：
    单调不减、封顶。这条性质是可证伪的，测试直接锁它。
    """
    raw = base_s * (2 ** max(0, int(attempt)))
    return min(max_s, raw * (0.5 + jitter))
