# -*- coding: utf-8 -*-
"""鉴权路由：注册 / 登录 / 当前用户 / 改口令 / 头像。

口令一律 bcrypt（SHA-256 预哈希后再 bcrypt）。旧桌面端的 `UserDatabase.db`
与无盐 SHA-256 兼容逻辑已移除，账号只存在于本后端的 `app.db`。
"""
from __future__ import annotations


import hashlib
import io
import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import Settings
from ..deps import get_current_user, get_db, get_settings, require_center
from ..models import User, utcnow
from ..services import audit, throttle
from ..schemas import (
    AvatarOut,
    MessageOut,
    PasswordChange,
    PasswordChangeOut,
    TokenOut,
    UserCreate,
    UserLogin,
    UserOut,
)
from ..security import (
    create_access_token,
    hash_password,
    verify_password,
)
from ..services.storage import UploadTooLarge, read_upload_limited

router = APIRouter(prefix="/auth", tags=["auth"])

_ALLOWED_AVATAR_EXT = {".jpg", ".jpeg", ".png", ".webp"}
_MAX_AVATAR_MB = 2

# 统一的口令错误文案：不区分「用户不存在」与「密码错误」，避免用户名枚举
_LOGIN_WINDOW_S = throttle.WINDOW_S

#: 注册限流：同一来源 IP 每小时最多成功注册这么多账号。
#: 注册是匿名入口，不限流的话配合「按账号限流的绑定/登录」可以靠刷小号绕过。
_REGISTER_WINDOW_S = 3600.0
_MAX_REGISTERS_PER_IP = 10


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "-"


def _too_many(ip: str, username: str) -> bool:
    return throttle.too_many("login", ip, username)


def _note_fail(ip: str, username: str) -> None:
    throttle.note_fail("login", ip, username)

_BAD_CREDENTIALS = "用户名或密码不正确"


def _to_token_out(user: User, settings: Settings) -> TokenOut:
    token, expires_in = create_access_token(
        subject=str(user.id),
        secret=settings.resolved_jwt_secret,
        expires_hours=settings.auth.jwt_expire_hours,
        algorithm=settings.auth.algorithm,
        extra={"username": user.username, "tv": int(user.token_version or 0)},
    )
    return TokenOut(
        access_token=token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_center)],
)
def register(
    payload: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> UserOut:
    """注册新账号。**只在主机端开放**。

    树莓派是"一台设备一个账号"：它的账号由 `/auth/edge` 自动创建，
    再允许注册只会堆出多套互相看不见的数据，现场也没人清理。

    注册是匿名入口，按来源 IP 限流；`avatar_path` 不接受客户端指定
    （只能从空开始，之后走上传头像接口），避免塞任意外链/路径进 `<img src>`。
    """
    ip = _client_ip(request)
    if throttle.too_many(
        "register", ip, "*", window_s=_REGISTER_WINDOW_S, max_fails=_MAX_REGISTERS_PER_IP
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="该来源注册过于频繁，请稍后再试",
        )
    exists = db.scalar(select(User).where(User.username == payload.username))
    if exists is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该用户名已被注册")

    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    throttle.note_fail("register", ip, "*", window_s=_REGISTER_WINDOW_S)
    return UserOut.model_validate(user)


@router.post("/edge", response_model=TokenOut)
def edge_login(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenOut:
    """Pi 精简模式自动登录（仅 server.edge_mode=true 时存在）。

    树莓派网页只做本地识别并上报中心，登录对现场操作没有意义。
    这里给一个固定的本地账号 `edge-local` 签发令牌；电脑端 edge_mode=false
    时该接口直接 404，不会成为公网上的免登录入口。
    """
    if not settings.server.edge_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    user = db.scalar(select(User).where(User.username == "edge-local"))
    if user is None:
        user = User(
            username="edge-local",
            password_hash=hash_password(secrets.token_urlsafe(32)),
        )
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            # 并发首登：另一个请求已经建好了，回滚后重新取
            db.rollback()
            user = db.scalar(select(User).where(User.username == "edge-local"))
        else:
            db.refresh(user)
    if user is None:
        raise HTTPException(status_code=500, detail="无法创建本地边缘账号")
    # 现场盒子没有"重新登录"的人：签一个长期本地令牌，避免 24h 后网页
    # 突然跳登录页。edge_mode=false 的电脑端根本走不到这里。
    token, expires_in = create_access_token(
        subject=str(user.id),
        secret=settings.resolved_jwt_secret,
        expires_hours=24 * 365 * 10,
        algorithm=settings.auth.algorithm,
        # 必须带 tv：登出/改密会把 edge-local 的 token_version +1，不带 tv 的新令牌
        # 会被 get_current_user 按 tv=0 判失效，边缘网页从此 401 锁死（随机口令无法登录）。
        extra={"username": user.username, "scope": "edge", "tv": int(user.token_version or 0)},
    )
    return TokenOut(
        access_token=token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post("/login", response_model=TokenOut)
def login(
    payload: UserLogin,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenOut:
    ip = request.client.host if request.client else "-"
    if _too_many(ip, payload.username):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"登录尝试过于频繁，请 {int(_LOGIN_WINDOW_S)} 秒后再试",
            headers={"Retry-After": str(int(_LOGIN_WINDOW_S))},
        )
    user = db.scalar(select(User).where(User.username == payload.username))
    if user is None or not user.is_active:
        # 失败也记：连续失败的来源 IP 是排查暴力破解的第一手证据。
        # 只记用户名，不记口令（哪怕明文只存在于请求体里，也不该落到日志）。
        _note_fail(ip, payload.username)
        audit.record_safe(db, "login_failed", actor_name=payload.username, target=f"ip={ip}")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_BAD_CREDENTIALS)

    if not verify_password(payload.password, user.password_hash):
        _note_fail(ip, payload.username)
        audit.record_safe(db, "login_failed", actor_name=payload.username, target=f"ip={ip}")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_BAD_CREDENTIALS)

    user.last_login_at = utcnow()
    db.commit()
    db.refresh(user)
    # 审计走独立事务：放在业务 commit 之后，避免业务失败却留下"已登录"记录
    audit.record_safe(db, "login", actor=user, target=f"ip={ip}")
    return _to_token_out(user, settings)


@router.get("/me", response_model=UserOut)
def me(current: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(current)


@router.post("/password", response_model=PasswordChangeOut)
def change_password(
    payload: PasswordChange,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PasswordChangeOut:
    """改口令：递增 token_version 吊销所有旧令牌，同时回一枚新令牌给当前页面续用。"""
    if not verify_password(payload.old_password, current.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="原密码不正确")

    current.password_hash = hash_password(payload.new_password)
    current.must_reset_password = False
    # 旧令牌全部失效（登出/别的设备都要重新登录）；当前页面拿响应里的新令牌继续用
    current.token_version = int(current.token_version or 0) + 1
    db.commit()
    db.refresh(current)
    token_out = _to_token_out(current, settings)
    return PasswordChangeOut(
        message="密码已更新，其它设备上的登录已失效",
        access_token=token_out.access_token,
        expires_in=token_out.expires_in,
        user=token_out.user,
    )


@router.post("/avatar", response_model=AvatarOut)
async def upload_avatar(
    file: UploadFile = File(...),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AvatarOut:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in _ALLOWED_AVATAR_EXT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"仅支持图片格式：{', '.join(sorted(_ALLOWED_AVATAR_EXT))}",
        )

    # 边读边数，超限立刻断 —— 不能先 `await file.read()` 再比大小：
    # 那样限制的只是"允不允许存"，而来人已经能让服务端分配一份任意大的内存了。
    try:
        data = await read_upload_limited(file, _MAX_AVATAR_MB)
    except UploadTooLarge:
        raise HTTPException(
            status_code=413,  # 同上：避免绑定会随 Starlette 版本改名的常量
            detail=f"头像不能超过 {_MAX_AVATAR_MB} MB",
        ) from None
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件为空")

    # 真正验证是不是图片，而不是只信扩展名
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不是有效的图片文件")

    avatar_dir = settings.data_dir / "avatars"
    avatar_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()[:12]
    filename = f"u{current.id}_{digest}{suffix}"
    (avatar_dir / filename).write_bytes(data)

    current.avatar_path = f"/media/avatars/{filename}"
    db.commit()
    return AvatarOut(avatar_path=current.avatar_path)


@router.post("/logout", response_model=MessageOut)
def logout(
    current: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> MessageOut:
    """登出即吊销：token_version + 1，旧令牌立刻失效（前端仍会清本地 token）。"""
    current.token_version = int(current.token_version or 0) + 1
    db.commit()
    return MessageOut(message="已登出")
