# -*- coding: utf-8 -*-
"""归属规则：**只有主人看得见自己的数据。看得见 = 能删。**

这个文件存在的唯一理由，是让这条规则**只写一遍**。它同时是「读」与「删」的判据，
散在四个路由里各写一个 `if`，迟早会写出四个略有差别的版本 —— 而差一点点的那一个
就是漏洞。

**口径：有主的数据只有主人看得见；无主（`IS NULL`）的数据是"设备级数据"，所有
已登录账号可见。** 后者专指**系统写入**的行，本应用只有一类：`local_camera` 定时
抓拍（`services/local_camera.py` 建 `Task` 时不写 `user_id`）—— 那是这台机器自己
拍的现场记录，不属于任何账号，同一台设备上的操作员本来就该都能看到。上传/批量/
视频任务的 `user_id` 一律写出，因此仍是严格私有。

**为什么不是"NULL 只给演示账号看"**：那样等于让本机摄像头的抓拍对**真正的现场
操作员**隐身（老库演示数据 `user_id=1`，操作员账号不是 1 时面板会空）。数据缺失
归属 ≠ 数据是别人的，两者要分开处理。

**已知代价与前提**：任何已注册账号都能看到无主的设备级数据。本项目的账号口径是
"局域网内的可信操作员"（注册开放、模型清单共享，见用户决定），所以接受。⚠️ 前提是
**本应用没有删除用户的接口**（已 grep 确认：`routers/` 下没有任何 `DELETE /users`
或 `db.delete(user)`）。`tasks.user_id` / `alerts.owner_id` 的外键是
`ON DELETE SET NULL`：**将来若要加删号功能，必须同时改外键为 CASCADE（或删号事务
里级联删任务/告警）**，否则那个账号的数据会变成"无主"，从而对所有账号可见。
启动时 `warn_legacy_unowned()` 会把无主行数量写进日志，便于现场核对。

**为什么不是自己的回 404 而不是 403**：读也收口了，"别人有主的任务"根本不出现在
任何界面上。这时回 403（"有这么一条，只是不是你的"）就把接口变成了一个**按 id
枚举别人数据量**的探针 —— 与 `routers/devices.py::_owned_device_or_404` 当初拒绝
泄露"这台设备存不存在"是同一个理由。所以两边统一：**看不见就等于不存在**。

刻意不做的事：

- **没有管理员 / 角色。** `User` 没有 `role` 列。历史无主数据只给演示账号
  (`id=1`) 看，是迁移期的折中，不是权限模型。
- **不区分读与写。** 看得见的就能删。例外只有一处：删除会连带抹掉产物目录且
  不可撤销 —— 但那不是权限问题，是**没有别的人能看见**，所以它自然只有主人能做。
- **不覆盖服务器资源。** 模型清单、虫种知识库、主机状态是这台机器上的软件资源，
  不是哪个账号的数据，它们仍然共享（这是用户明确选定的口径）。
"""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import Alert, Device, Task, User

#: 无主行（user_id / owner_id IS NULL）被视为设备级数据，对所有已登录账号可见。
#: 详见模块 docstring 的"已知代价与前提"：只有在"不提供删号接口"的前提下成立。
ALLOW_UNOWNED_SHARED = True


def owner_scope(column, user: User):
    """`WHERE` 谓词：**归我的，或设备级无主的**。

    参数是**列**而不是模型，因为 `Task` 上那列叫 `user_id`、`Alert` / `Device`
    上叫 `owner_id`：调用方各自传自己的列，规则本身仍然只有这一份。
    """
    if ALLOW_UNOWNED_SHARED:
        return or_(column == user.id, column.is_(None))
    return column == user.id


def warn_legacy_unowned(db: Session) -> dict[str, int]:
    """统计无主行（tasks.user_id / alerts.owner_id / devices.owner_id IS NULL）。

    启动时调用一次并记日志。按当前口径无主行是"设备级数据"、所有账号可见，
    因此这里不是安全告警，而是**核对提示**：数量与预期不符时（例如某次写库
    漏写 user_id）可以据此发现，并人工补归属。
    """
    counts: dict[str, int] = {}
    for label, model, column in (
        ("tasks", Task, Task.user_id),
        ("alerts", Alert, Alert.owner_id),
        ("devices", Device, Device.owner_id),
    ):
        counts[label] = int(
            db.scalar(select(func.count()).select_from(model).where(column.is_(None))) or 0
        )
    return counts


def owned_or_404(
    db: Session,
    model,
    obj_id: int,
    user: User,
    *,
    owner_attr: str,
    what: str,
):
    """取一条**调用者看得见**的行（自己的；演示账号外加无主的），否则 404。

    `owner_attr` 是必填的关键字参数，不给默认值：默认值会让"Task 到底用哪一列"
    变成靠记性的事，而写错列名的后果是**过滤静默失效**（所有行都"看得见"）。
    调用方必须明写 `owner_attr="user_id"` 或 `"owner_id"`。
    """
    row = db.get(model, obj_id)
    if row is None or not _is_visible(row, user, owner_attr):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"{what}不存在"
        )
    return row


def _is_visible(row, user: User, owner_attr: str) -> bool:
    owner_id = getattr(row, owner_attr)
    if owner_id == user.id:
        return True
    return owner_id is None and ALLOW_UNOWNED_SHARED
