# -*- coding: utf-8 -*-
"""进程内失败限流（滑动窗口）。

网页登录、设备配对这类"可被匿名尝试的凭证校验"，都需要同一套口径：
- 60 秒窗口内同一 (来源 IP, 目标名) 失败 5 次即 429；
- 失败时间戳只留最近 32 条，避免内存被刷爆；
- 只记名字，不记口令。
"""
from __future__ import annotations

import time

#: 统计窗口（秒）。429 文案里的"请 N 秒后再试"也用它。
WINDOW_S = 60.0
#: 窗口内允许的失败次数。
MAX_FAILS = 5

_fails: dict[tuple[str, str, str], list[float]] = {}
_last_sweep = 0.0
_SWEEP_INTERVAL_S = 300.0


#: 粗清扫阈值：只删「最后失败时间已远超任何调用方窗口」的 key。
#: 不能再用 WINDOW_S 当阈值 —— 注册限流这类调用方窗口比 60 秒长得多，
#: 按 60 秒扫会把还在窗口里的记录提前删掉，限流形同虚设。
_SWEEP_AGE_S = 3600.0


def _sweep(now: float) -> None:
    """清掉已经过窗的 key。

    不限流时 `_fails` 只增不减：攻击者用海量随机用户名打登录，每个
    (IP, name) 都会留下一个空 list，进程内存会一直涨。每 5 分钟扫一次，
    只删“最后失败时间已过窗”的条目，不影响正在限流的 key。
    """
    global _last_sweep
    if now - _last_sweep < _SWEEP_INTERVAL_S:
        return
    _last_sweep = now
    for key, stamps in list(_fails.items()):
        if not stamps or now - stamps[-1] >= _SWEEP_AGE_S:
            _fails.pop(key, None)


def _key(namespace: str, ip: str, name: str) -> tuple[str, str, str]:
    return (namespace, ip or "-", (name or "").strip().lower())


def _stamps(namespace: str, ip: str, name: str, window_s: float = WINDOW_S) -> list[float]:
    now = time.monotonic()
    _sweep(now)
    key = _key(namespace, ip, name)
    stamps = [t for t in _fails.get(key, []) if now - t < window_s]
    _fails[key] = stamps
    return stamps


def too_many(
    namespace: str,
    ip: str,
    name: str,
    *,
    window_s: float = WINDOW_S,
    max_fails: int = MAX_FAILS,
) -> bool:
    """窗口内失败次数是否已达上限。"""
    return len(_stamps(namespace, ip, name, window_s)) >= max_fails


def note_fail(namespace: str, ip: str, name: str, *, window_s: float = WINDOW_S) -> None:
    """记一次失败（或计数事件）。"""
    _sweep(time.monotonic())
    key = _key(namespace, ip, name)
    now = time.monotonic()
    stamps = [t for t in _fails.get(key, []) if now - t < window_s]
    stamps.append(now)
    _fails[key] = stamps[-32:]


def reset(namespace: str | None = None) -> None:
    """清空计数（测试用；namespace 为空则全清）。"""
    if namespace is None:
        _fails.clear()
        return
    for key in [k for k in _fails if k[0] == namespace]:
        _fails.pop(key, None)


__all__ = ["WINDOW_S", "MAX_FAILS", "too_many", "note_fail", "reset"]
