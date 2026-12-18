# -*- coding: utf-8 -*-
"""树莓派边缘代理的本地身份与状态落盘（`agent.json` 与硬件标识）。

从 `edge_agent.py` 拆出；`edge_agent` 会重新导出这里的所有名字，外部导入路径不变。
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from ..config import harden_permissions


def _read_key(path: Path, key: str) -> str | None:
    """从 `Key : Value` 形式的文件里取一个值；读不到返回 None（不是抛）。"""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(key):
            _, _, value = stripped.partition(":")
            value = value.strip()
            if value:
                return value
    return None


def hardware_id_from_system() -> str | None:
    """从系统里认出这台机器：`/proc/cpuinfo` 的 `Serial` → `/etc/machine-id`。

    为什么不用 hostname：树莓派默认 hostname 是 `raspberrypi`，同一片田里
    两台盒子会撞成同一个 id —— 而配对正是靠这个 id 认出"还是同一台盒子"。
    `Serial` 是每片 Pi 唯一的，重启、换网络、重刷系统都不变。
    退化到 machine-id 是为了让开发机上跑模拟代理也能有个稳定的身份。
    """
    serial = _read_key(Path("/proc/cpuinfo"), "Serial")
    if serial:
        return f"pi-{serial.lower()}"
    machine_id = _read_key(Path("/etc/machine-id"), "")
    if machine_id:
        return f"mid-{machine_id.lower()}"
    return None


@dataclass
class AgentState:
    """落盘在 `data_dir/agent.json` 的代理身份与进度。

    **为什么必须落盘**：配对码是*人*去网页上输入的，中间 Pi 可能重启。没有
    这份文件，重启就会打印一个新码，而人正对着屏幕上那个旧码输。
    `seq` 同理 —— 上报幂等全靠它单调递增，重启后必须接着数，不能从头来。

    `device_token` 也在这里：拿到之后就不再轮询配对接口了（中心那边
    `pending_token_plain` 只发一次，轮询也拿不到第二遍）。

    """

    hardware_id: str = ""
    device_token: str = ""
    device_id: int | None = None
    pairing_code: str = ""
    #: `pair/start` 发下来的握手凭证，轮询时要带回去。**必须和配对码一起落盘** ——
    #: 落了码没落它，配到一半重启之后这台盒子就再也认不回自己的配对，
    #: 只能重新申请（而重新申请会把屏幕上那个正被人抄的码顶掉）。
    pairing_secret: str = ""
    seq: int = 0

    @classmethod
    def load(cls, path: Path) -> AgentState:
        """读状态文件。**坏文件当空状态**，而不是抛 —— 现场没有终端可调试，
        一个截断的 JSON 不该让代理彻底起不来（重新配对一遍即可恢复）。"""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        known = set(cls.__dataclass_fields__)
        data = {k: v for k, v in raw.items() if k in known}
        if data.get("device_id") is not None:
            try:
                data["device_id"] = int(data["device_id"])
            except (TypeError, ValueError):
                data["device_id"] = None
        if data.get("seq") is not None:
            try:
                data["seq"] = int(data["seq"])
            except (TypeError, ValueError):
                data["seq"] = 0
        return cls(**data)

    def save(self, path: Path) -> None:
        """原子写：先写 `.tmp` 再 `os.replace`。

        直接覆写的话，Pi 在写一半时掉电会留下一个截断的 JSON，
        下次启动就得重新配对、重新打印码 —— 而这正是这份文件要避免的事。
        """
        # 目录可能还没建（自定义 data_dir 时），而这里的失败后果很隐蔽：
        # 令牌存不下来 → 每次重启都重新配对、重印一个码，人对着旧码输半天。
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / (path.name + ".tmp")
        tmp.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, path)
        # agent.json 里有设备令牌，只给属主读写
        harden_permissions(path)
