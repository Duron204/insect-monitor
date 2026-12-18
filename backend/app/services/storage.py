# -*- coding: utf-8 -*-
"""产物落盘与上传文件的存放策略。

安全要点：**文件名一律视为不可信输入**。设备与浏览器传来的名字可能带
`..\\..\\` 或绝对路径，因此只取基名并过滤非法字符，绝不直接拼接路径。
"""
from __future__ import annotations

import logging
import re
import shutil
import time
from pathlib import Path
from typing import Any

from ..config import Settings

logger = logging.getLogger("insect.storage")

# 保留中文（现场很可能是中文文件名），其余可疑字符一律替换
_UNSAFE = re.compile(r"[^0-9A-Za-z._\u4e00-\u9fff\u3040-\u30ff-]")


#: 分块读上传内容的块大小。它决定的是**峰值内存**，不是磁盘占用。
_UPLOAD_CHUNK = 1024 * 1024


class UploadTooLarge(ValueError):
    """上传内容超过 `storage.max_upload_mb`。

    继承 `ValueError` 是刻意的：批量上传那条路径本来就按 `except Exception` 逐项
    收集 `str(exc)` 当作用户可见的错误文本，所以它能原样接住这个异常，
    不必为了一个尺寸检查把那条路改成 HTTPException。
    """

    def __init__(self, limit_mb: int) -> None:
        super().__init__(f"文件超过 {limit_mb} MB")
        self.limit_mb = limit_mb


async def read_upload_limited(stream: Any, limit_mb: int) -> bytes:
    """分块读完上传内容，一旦超过 `limit_mb` 立刻中止。

    **为什么不能 `await file.read()` 之后再比大小**：那样限制的只是"允不允许入库"，
    内存早就吃完了。500MB 的 `.pt` 会先分配 500MB 再回 413 —— 在 1~2GB 内存的
    树莓派上，这个 413 本身就是那次 OOM 的遗言。分块读把峰值压在 limit 附近。

    `stream` 只要求有 `await read(n)`，所以 `UploadFile` 与任何流式对象都能用。
    """
    limit = limit_mb * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await stream.read(_UPLOAD_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise UploadTooLarge(limit_mb)
        chunks.append(chunk)
    return b"".join(chunks)


#: 落盘前要求文件系统至少保留的余量（MB）。上传/产物是现场最容易把 SD 卡写爆的地方：
#: 写爆时 `write_bytes` 只会抛一个模糊的 OSError，还可能留下半截文件。提前检查能给出
#: 一句人话，并把"写一半"变成"根本没写"。
_MIN_FREE_DISK_MB = 200


class InsufficientDiskSpace(OSError):
    """磁盘剩余空间低于安全水位，拒绝落盘。继承 OSError 让调用方按 IO 失败处理。"""

    def __init__(self, path: Path, free_mb: float, need_mb: float) -> None:
        super().__init__(
            f"磁盘空间不足：{path} 所在分区剩余 {free_mb:.0f} MB，"
            f"至少需要 {need_mb:.0f} MB（含 {_MIN_FREE_DISK_MB} MB 安全余量）"
        )
        self.free_mb = free_mb
        self.need_mb = need_mb


def ensure_disk_space(
    path: Path, need_bytes: int = 0, *, min_free_mb: int = _MIN_FREE_DISK_MB
) -> None:
    """写之前确认 `path` 所在分区剩余空间 >= 本次写入量 + `min_free_mb`。"""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    free_mb = usage.free / (1024 * 1024)
    need_mb = need_bytes / (1024 * 1024) + min_free_mb
    if free_mb < need_mb:
        raise InsufficientDiskSpace(path, free_mb, need_mb)


def write_bytes(target: Path, data: bytes, *, min_free_mb: int = _MIN_FREE_DISK_MB) -> Path:
    """`Path.write_bytes` 的带检查版本：先验余量再写，写爆前就失败。"""
    ensure_disk_space(target, len(data), min_free_mb=min_free_mb)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def safe_filename(name: str | None, fallback: str = "file") -> str:
    """把任意输入变成安全的单段文件名（不含任何目录成分）。"""
    base = Path(name or "").name            # 去掉目录部分（含 Windows 反斜杠）
    base = base.replace("\\", "/").split("/")[-1]
    cleaned = _UNSAFE.sub("_", base).strip("._")
    return (cleaned or fallback)[:120]


def task_dir(settings: Settings, task_id: int) -> Path:
    """每个任务一个独立产物目录，删除任务时整目录一起删。"""
    directory = settings.abs_outputs_dir / f"{task_id:06d}"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def upload_dir(settings: Settings) -> Path:
    directory = settings.abs_uploads_dir
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def save_upload(settings: Settings, filename: str | None, data: bytes) -> Path:
    """保存原始上传文件，返回绝对路径。写盘前先检查磁盘余量。"""
    target = upload_dir(settings) / f"{int(time.time() * 1000)}_{safe_filename(filename)}"
    write_bytes(target, data)
    return target


async def save_upload_stream(
    settings: Settings,
    filename: str | None,
    stream: Any,
    *,
    max_mb: int | None = None,
) -> Path:
    """边读边写上传内容，峰值内存只有一个分块，而不是整段视频。

    视频原来走 `read_upload_limited` 把几百 MB 读进内存再落盘；树莓派只有
    1~2GB 内存，一个 500MB 上传就足够把整机拖进 swap。这里直接写文件，
    超过 `storage.max_upload_mb`（或调用方给的 `max_mb`）立刻中止并删除半截文件。
    """
    target = upload_dir(settings) / f"{int(time.time() * 1000)}_{safe_filename(filename)}"
    ensure_disk_space(target, 0)
    limit_mb = max(1, int(max_mb if max_mb is not None else settings.storage.max_upload_mb))
    limit = limit_mb * 1024 * 1024
    total = 0
    try:
        with target.open("wb") as fh:
            while True:
                chunk = await stream.read(_UPLOAD_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise UploadTooLarge(limit_mb)
                fh.write(chunk)
    except Exception:
        # 半截视频既不能处理也不该占着 SD 卡；失败路径统一清掉。
        target.unlink(missing_ok=True)
        raise
    return target


def remove_task_dir(settings: Settings, task_id: int) -> tuple[int, int]:
    """删除任务的产物目录（幂等）。返回 `(已删条目数, 失败条目数)`。

    **不再静默吞掉 OSError**：删不掉（权限、文件被占用、只读盘）是现场最常见的
    故障之一，以前 `except OSError: pass` 会让上层以为"删干净了"，日志里却什么都
    没有。现在逐条 warning，并把失败数交给调用方（purge 统计、手动删除接口）。
    调用方忽略返回值也安全（`routers/tasks.py` 就是这么用的）。
    """
    directory = settings.abs_outputs_dir / f"{task_id:06d}"
    if not directory.exists():
        return (0, 0)
    removed = 0
    failed = 0
    # 先深后浅：目录必须在子项之后才能 rmdir。
    children = sorted(directory.rglob("*"), key=lambda p: len(p.parts), reverse=True)
    for child in children:
        try:
            if child.is_file() or child.is_symlink():
                child.unlink()
            else:
                child.rmdir()
            removed += 1
        except OSError as exc:
            failed += 1
            logger.warning("删除产物条目失败 %s: %s", child, exc)
    try:
        directory.rmdir()
        removed += 1
    except OSError as exc:
        failed += 1
        logger.warning("删除任务目录失败 %s: %s", directory, exc)
    return (removed, failed)


def url_for_output(task_id: int, filename: str) -> str:
    """把产物文件映射成前端可直接访问的 URL（/media/outputs 已挂载）。

    **它返回的是一个"裸地址"，还不能直接给浏览器用** —— `/media/outputs` 现在由
    `app/media_guard.py` 守着，必须带 `?mt=<票据>`。要回给前端的地址一律走
    `sign_task_media()`，它会把票据拼上去。库里存的、盘上用的仍然是这个裸地址。
    """
    return f"/media/outputs/{task_id:06d}/{filename}"


#: 媒体票据的查询参数名。`media_guard.py` 读的就是这个 —— 改一处必须改两处。
MEDIA_TICKET_PARAM = "mt"


def sign_task_media(
    path: str | None,
    *,
    task_id: int,
    user_id: int,
    settings: Settings,
) -> str | None:
    """给一条产物的地址拼上 `?mt=<票据>`，让它能被 `<img>` / `<video>` 直接取用。

    只处理 `/media/outputs/` 开头的地址；`None` 与别的地址（绝对 URL 等）原样返回。
    它不是通用地址改写器，只负责"给自家的产物签名"。

    票据是**用途隔离 + 任务隔离**的（见 `security.new_task_media_ticket`）：
    一枚票据只能取那一条任务的产物，拿去当登录令牌也不成立。
    """
    from ..security import new_task_media_ticket

    if not path or not path.startswith("/media/outputs/"):
        return path
    ticket = new_task_media_ticket(
        task_id,
        user_id,
        settings.resolved_jwt_secret,
        algorithm=settings.auth.algorithm,
    )
    separator = "&" if "?" in path else "?"
    return f"{path}{separator}{MEDIA_TICKET_PARAM}={ticket}"


def sign_task_media_fields(item: Any, *, task_id: int, user_id: int, settings: Settings) -> Any:
    """把 `TaskOut` / `TaskDetailOut` 上的两个产物地址就地换成签名地址。

    做成"传任意带这两个属性的对象"而不是显式依赖 `schemas.TaskOut`：
    `storage` 是底层模块，不该反过来 import 接口层。代价只是这里没有类型检查，
    所以两个字段名必须与 `schemas.TaskOut` 保持一致（改一处要改两处）。
    """
    item.result_image_path = sign_task_media(
        item.result_image_path, task_id=task_id, user_id=user_id, settings=settings
    )
    item.result_video_path = sign_task_media(
        item.result_video_path, task_id=task_id, user_id=user_id, settings=settings
    )
    return item
