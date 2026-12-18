# -*- coding: utf-8 -*-
"""模型注册表接口。

**解决的实际问题**：项目里有多个权重，而旧代码各处硬编码同一个文件名，
导致 mAP50-95 高 3.8 个点的 yolo11s 完全闲置。这里把「有哪些模型、
各自什么成绩、当前在用哪个、建议切换到哪个」变成可查询的数据。
"""
from __future__ import annotations

import hashlib
import logging
import shutil
from dataclasses import replace
from pathlib import Path

from anyio import to_thread
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from ..config import Settings
from ..deps import get_current_user, get_db, require_center
from ..models import ModelInfo, User
from ..schemas import ModelListOut, ModelOut, ModelSelectIn
from ..services import knowledge, scenarios
from ..services.registry import best_recommendation, ranked, sync
from ..services.storage import UploadTooLarge, safe_filename, save_upload_stream

router = APIRouter(prefix="/models", tags=["models"])

logger = logging.getLogger(__name__)

# 上传加固的硬上限：即便 config 里把 max_upload_mb 调成 5000，权重也不该吃满内存。
_MAX_MODEL_BYTES = 512 * 1024 * 1024


class CheckpointRejected(Exception):
    """权重文件本身不可用（不是服务器或权限问题），用于给上传方一个 422。"""


def _validate_onnx_model(source: bytes | Path) -> None:
    """用 onnxruntime 只读加载一次，确认是可推理的 ONNX 模型。

    ONNX 是纯计算图、没有 pickle 反序列化，风险远低于 .pt；但"能打开"和
    "能推理"不是一回事（缺算子/输入维度错的图会在第一次推理时才炸），
    所以这里直接建 InferenceSession 并检查输入输出存在。
    """
    try:
        import onnxruntime as ort
    except Exception as exc:  # noqa: BLE001
        raise CheckpointRejected(
            "服务器未安装 onnxruntime，无法校验 ONNX 权重（pip install onnxruntime）"
        ) from exc
    try:
        target = str(source) if isinstance(source, Path) else source
        session = ort.InferenceSession(target, providers=["CPUExecutionProvider"])
        inputs = session.get_inputs()
        outputs = session.get_outputs()
    except Exception as exc:  # noqa: BLE001
        raise CheckpointRejected(f"ONNX 权重无法加载：{exc}") from exc
    if not inputs or not outputs:
        raise CheckpointRejected("ONNX 权重没有输入或输出节点，不是可推理的模型。")


def _role(settings: Settings) -> str:
    """本端模型库的身份：主机只认 pc 权重，树莓派只认 edge 权重。"""
    return "edge" if settings.server.edge_mode else "pc"


def _visible_row(row: ModelInfo, settings: Settings) -> bool:
    """本端模型列表里是否该出现这一行。

    判据是"当前推理后端能不能加载"，不是"权重放在哪个目录"：
    - onnx 后端（默认轻量安装）→ 所有 .onnx 都列出来（含 weights/edge/ 下的）；
    - torch 后端 → 只列本端角色目录下的 .pt，避免用户点了才发现没有 torch。
    """
    if not row.exists:
        return False
    is_onnx = row.path.lower().endswith(".onnx")
    backend = str(settings.inference.backend or "").strip().lower()
    if backend == "onnx":
        return is_onnx
    if backend == "auto":
        # auto 按后缀挑后端：两种格式都可能加载（缺 torch 时 .pt 会给出安装提示）
        return True
    return (not is_onnx) and row.profile == _role(settings)


def _format_error(row: ModelInfo, settings: Settings) -> str | None:
    """格式与当前后端不符时返回可照做的提示；相符返回 None。"""
    is_onnx = row.path.lower().endswith(".onnx")
    backend = str(settings.inference.backend or "").strip().lower()
    if backend == "auto":
        # auto 会按后缀自动匹配后端，不存在"格式不符"
        return None
    if is_onnx and backend != "onnx":
        return (
            "该权重是 ONNX 格式，需要把 inference.backend 设为 onnx 才能加载"
            "（树莓派部署即如此；本机开发环境用 torch 时请选 .pt 权重）。"
        )
    if not is_onnx and backend == "onnx":
        return (
            "该权重是 torch（.pt）格式，当前 inference.backend=onnx 只能加载 .onnx；"
            "请换成本端的 ONNX 权重。"
        )
    return None


def _detector(request: Request):
    detector = getattr(request.app.state, "detector", None)
    if detector is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="推理服务未初始化"
        )
    return detector


@router.get("", response_model=ModelListOut)
def list_models(
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ModelListOut:
    settings: Settings = request.app.state.settings
    rows = sync(db, settings)

    detector = getattr(request.app.state, "detector", None)
    current_path = None
    if detector is not None and detector.loaded:
        current_path = detector.info().get("model_path")

    # 只列本端能用的权重：主机上出现 .onnx 会让人点了才报错，
    # 树莓派上出现 .pt 同理 —— 过滤要在列表这一层做完。
    available = [row for row in ranked(rows) if _visible_row(row, settings)]
    # 推荐只在本场景内比较：跨场景的 mAP 不可比（叶片 8 类 vs 虫害 15 类），
    # 拿虫害模型去推荐"切到叶片"会把用户带离当前任务。
    active_scenario = knowledge.active_scenario()
    same_scenario = [row for row in available if row.scenario == active_scenario]
    # 正在用的那个不该被"推荐切换"：界面上「当前使用」和「建议切换」同时挂出来是自相矛盾的。
    # detector.info() 给的是绝对路径，注册表里存的是相对项目根的路径，先对齐成相对路径。
    current_rel = ""
    if current_path:
        try:
            current_rel = (
                Path(current_path).resolve().relative_to(settings.project_root).as_posix()
            )
        except ValueError:
            current_rel = str(current_path).replace("\\", "/")
    candidates = [row for row in same_scenario if row.path != current_rel]
    recommendation = best_recommendation(candidates)
    return ModelListOut(
        current=current_path,
        recommended_id=recommendation.id if recommendation else None,
        active_scenario=active_scenario,
        items=[ModelOut.model_validate(row) for row in available],
    )


@router.post("/select", response_model=ModelOut)
async def select_model(
    payload: ModelSelectIn,
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ModelOut:
    row = db.get(ModelInfo, payload.id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="模型不存在")
    if not row.exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="该权重文件已不存在，请刷新模型列表"
        )

    settings: Settings = request.app.state.settings
    format_error = _format_error(row, settings)
    if format_error is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=format_error)
    if not _visible_row(row, settings):
        role_zh = "主机端" if row.profile == "pc" else "树莓派端"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"该权重属于{role_zh}，本端不提供。",
        )

    # 场景 = 类别名表 + 物种说明 + 告警规则这三份文件。
    # 权重内嵌的类别名决定它属于哪个场景；切换模型时同步换掉这三份文件，
    # 否则 15 类虫害模型会被套上 8 类叶片病的名字（id 0-7 全错）。
    weight_path = settings.project_root / row.path
    target = row.scenario or scenarios.scenario_for_weight(weight_path)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="识别不到该权重内嵌的类别名，无法判断它属于哪个场景（叶片病害/虫害）。",
        )
    previous = knowledge.active_scenario()
    # 记下切换前的权重，写回 config 失败时要能退回去：否则进程里是新模型、
    # 文件里是旧模型，下次重启就"莫名其妙变回旧模型"，排查成本极高。
    detector = _detector(request)
    previous_rel = ""
    try:
        current_path = detector.info().get("model_path") if detector.loaded else None
        if current_path:
            previous_rel = (
                Path(current_path).resolve().relative_to(settings.project_root).as_posix()
            )
    except (ValueError, OSError):
        previous_rel = ""
    # 切换期间拦住新推理：先换标签再换权重会出现"旧权重 + 新标签"，
    # 每个类别 id 都会对应错的虫名。门内完成加载、换标签、写回配置；
    # 任何一步失败都恢复旧权重 + 旧标签后再放行。
    detector.begin_model_switch()
    loaded_new = False
    try:
        try:
            # 加载权重是阻塞操作（读盘 + 预热前向），放线程池避免卡住事件循环
            await to_thread.run_sync(detector.load, row.path)
            loaded_new = True
            scenarios.switch_profile(target)
        except Exception as exc:  # noqa: BLE001 - 需要把失败原因原样告诉用户
            try:
                if previous and previous != target:
                    scenarios.switch_profile(previous)
                if loaded_new and previous_rel:
                    await to_thread.run_sync(detector.load, previous_rel)
            except Exception:  # noqa: BLE001 - 还原失败也不该盖住真正的错误
                logger.exception("模型切换失败后还原 %s 失败", previous_rel or "旧模型")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"模型加载/场景切换失败：{exc}",
            ) from exc

        knowledge.seed_species(db)
        try:
            # 重启后仍用这个权重：default_model 写回当前进程加载的那份 config.yaml
            scenarios.persist_default_model(settings.config_file, row.path)
        except Exception as exc:  # noqa: BLE001 - 已加载成功，只是没记住
            # 写不进去就把运行态退回旧权重，保证"进程里跑的"和"文件里记的"一致
            try:
                if previous and previous != target:
                    scenarios.switch_profile(previous)
                if previous_rel:
                    await to_thread.run_sync(detector.load, previous_rel)
            except Exception:  # noqa: BLE001 - 回退失败时至少保留下面的原始错误
                logger.exception("写回配置失败后回退到 %s 失败", previous_rel or "旧模型")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"无法写回 {settings.config_file.name}（{exc}），"
                    "已退回原来的模型；请检查文件权限后重试。"
                ),
            ) from exc
    finally:
        detector.end_model_switch()
    # 进程内的 settings 也要跟着改。registry.sync() 每次列模型都会按
    # settings.inference.default_model 重算 is_default，只写文件的话，
    # 切完模型下一次刷新列表，"默认"标记会跳回上一个模型。
    request.app.state.settings = replace(
        settings, inference=replace(settings.inference, default_model=row.path)
    )
    return ModelOut.model_validate(row)


@router.post(
    "/upload",
    response_model=ModelOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_center)],
)
async def upload_model(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ModelOut:
    """登记新的 ONNX 权重。

    **Web 上传只接受 .onnx**。`.pt` 是 pickle 容器，`torch.load` 默认会执行
    权重里的任意可调用对象；仅靠 opcode 白名单无法可靠地证明一个 pickle 安全
    （memo/BINGET 可以直接把模块名送上操作数栈，绕过只看字面量的扫描）。
    因此 `.pt` 改为由管理员手工放进 `weights/` 目录，registry 会自动收录；
    需要上传的模型请先导出为 ONNX。
    """
    settings: Settings = request.app.state.settings

    suffix = Path(file.filename or "").suffix.lower()
    if suffix != ".onnx":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Web 上传仅支持 .onnx；.pt 请由管理员放入 weights/ 目录后刷新模型列表",
        )

    # 分块落盘再校验：ONNX 用路径直接加载，避免把 512MB 权重读进 Python 内存。
    try:
        cap_mb = max(
            1,
            min(
                int(settings.storage.max_upload_mb),
                _MAX_MODEL_BYTES // (1024 * 1024),
            ),
        )
        tmp = await save_upload_stream(settings, file.filename, file, max_mb=cap_mb)
    except UploadTooLarge as exc:
        raise HTTPException(
            status_code=413,  # 同上：避免绑定会随 Starlette 版本改名的常量
            detail=str(exc),
        ) from None

    try:
        size = tmp.stat().st_size
        if size < 1024:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="文件过小，不是有效的权重文件"
            )
        if size > _MAX_MODEL_BYTES:
            raise HTTPException(
                status_code=413, detail=f"权重超过 {_MAX_MODEL_BYTES // (1024 * 1024)} MB 上限"
            )
        # 纯 CPU 解析，放线程池，别阻塞事件循环
        await to_thread.run_sync(_validate_onnx_model, tmp)
    except CheckpointRejected as exc:
        logger.warning("拒绝模型上传 %r（%d 字节）：%s", file.filename, tmp.stat().st_size, exc)
        tmp.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except Exception:
        # 大小/磁盘/解析异常都不能把半截上传留在 uploads 里。
        tmp.unlink(missing_ok=True)
        raise
    try:
        digest = hashlib.sha256()
        with tmp.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        digest_hex = digest.hexdigest()

        weights_dir = settings.project_root / "weights"
        weights_dir.mkdir(parents=True, exist_ok=True)
        safe_name = safe_filename(file.filename)
        if not safe_name.lower().endswith(".onnx"):
            safe_name += ".onnx"
        target = weights_dir / safe_name
        if target.exists():
            # 同名不同内容：不要静默覆盖别人正在用的权重，另存一份带指纹的文件。
            existing = hashlib.sha256(target.read_bytes()).hexdigest()
            if existing != digest_hex:
                target = weights_dir / f"{target.stem}-{digest_hex[:8]}{target.suffix}"
        if not target.exists():
            shutil.move(str(tmp), str(target))
    finally:
        tmp.unlink(missing_ok=True)
    logger.info(
        "模型上传入库：user=%s file=%s bytes=%d sha256=%s",
        _.username,
        target.name,
        size,
        digest_hex,
    )

    rows = sync(db, settings)
    relative = target.relative_to(settings.project_root).as_posix()
    row = next((item for item in rows if item.path == relative), None)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="权重已保存但登记失败"
        )
    return ModelOut.model_validate(row)
