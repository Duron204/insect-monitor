# -*- coding: utf-8 -*-
"""场景（profile）发现与热切换。

一个"场景"= 一套 `label_map.json` + `species.json` + `alert_rules.yaml`，
放在 `data/profiles/<name>/` 下；当前生效的三份文件在 `data/` 根。

模型与场景的绑定**不靠人工登记**：读出权重内嵌的类别名，和每个 profile 的
类别名集合逐一比对，完全相等才算匹配。这样新增/替换权重时不会出现
"15 类模型套着 8 类标签"这种界面与结果对不上的情况。
"""
from __future__ import annotations

import ast
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import alerts, appdata, detector, knowledge, species_samples

_PROFILE_FILES = ("label_map.json", "species.json", "alert_rules.yaml")


def available_profiles(profiles_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """扫描 `profiles/<name>/label_map.json`，返回 {name: {name, scenario, class_names}}。"""
    root = Path(profiles_dir) if profiles_dir is not None else appdata.profiles_dir()
    found: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return found
    for child in sorted(root.iterdir()):
        label_map = child / "label_map.json"
        if not child.is_dir() or not label_map.is_file():
            continue
        try:
            payload = json.loads(label_map.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        names: list[str] = []
        for item in payload.get("classes", []):
            if not isinstance(item, dict):
                continue
            try:
                class_id = int(item["class_id"])
            except (KeyError, TypeError, ValueError):
                continue
            names.append((class_id, str(item.get("en") or item.get("zh") or "").strip()))
        found[child.name] = {
            "name": child.name,
            "scenario": str(payload.get("scenario") or "unknown"),
            "class_names": [name for _, name in sorted(names) if name],
        }
    return found


@lru_cache(maxsize=64)
def _class_names_cached(path_str: str, _mtime_ns: int, _size: int) -> tuple[str, ...]:
    path = Path(path_str)
    suffix = path.suffix.lower()
    try:
        if suffix == ".onnx":
            return tuple(_onnx_names(path))
        if suffix in (".pt", ".pth"):
            return tuple(_torch_names(path))
    except Exception:  # noqa: BLE001 — 读不出类别就当未知，不能因此让模型页 500
        return ()
    return ()


def _onnx_names(path: Path) -> list[str]:
    import onnxruntime as ort

    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    raw = (session.get_modelmeta().custom_metadata_map or {}).get("names")
    if not raw:
        return []
    payload = ast.literal_eval(raw)
    if isinstance(payload, dict):
        items = sorted(((int(k), str(v)) for k, v in payload.items()), key=lambda x: x[0])
        return [v for _, v in items]
    if isinstance(payload, (list, tuple)):
        return [str(v) for v in payload]
    return []


def _torch_names(path: Path) -> list[str]:
    import torch

    ckpt = torch.load(str(path), map_location="cpu", weights_only=False)
    model = ckpt.get("model") if isinstance(ckpt, dict) else None
    names = getattr(model, "names", None) if model is not None else None
    if names is None and isinstance(ckpt, dict):
        names = ckpt.get("names")
    if isinstance(names, dict):
        return [str(v) for _, v in sorted(((int(k), v) for k, v in names.items()), key=lambda x: x[0])]
    if isinstance(names, (list, tuple)):
        return [str(v) for v in names]
    return []


def class_names_from_weight(path: Path) -> list[str]:
    """读权重内嵌的类别名；读不出或格式不支持时返回空列表。"""
    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return []
    return list(_class_names_cached(str(path.resolve()), stat.st_mtime_ns, stat.st_size))


def scenario_for_weight(path: Path, profiles: dict[str, dict[str, Any]] | None = None) -> str | None:
    """类别名集合与某个 profile 完全相等 → 返回该 profile 的 scenario，否则 None。"""
    names = class_names_from_weight(path)
    if not names:
        return None
    wanted = set(names)
    for profile in (profiles if profiles is not None else available_profiles()).values():
        if set(profile.get("class_names") or []) == wanted:
            return str(profile["scenario"])
    return None


def _atomic_copy(src: Path, dst: Path) -> None:
    """用固定后缀的临时文件替换目标文件。

    不用 tempfile.mkstemp：在部分 Windows 环境（包目录只读/杀软占用）里
    mkstemp 会长时间阻塞，表现成"切模型卡死"。这里只做同目录 write + replace，
    失败会立刻抛出真实 errno，便于上层提示"数据目录不可写"。
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".switching")
    try:
        tmp.write_bytes(src.read_bytes())
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def switch_profile(name: str, data_dir: Path | None = None) -> None:
    """把 `profiles/<name>/` 的三份文件原子复制到数据目录根，并清空读缓存。

    `name` 可以是目录名（`insect15`），也可以是场景名（`insect`）——
    调用方拿到的通常是 `label_map.json` 里的 scenario，两者不一定同名。
    """
    root = Path(data_dir) if data_dir is not None else appdata.data_dir()
    src_dir = _resolve_profile_dir(root, name)
    missing = [f for f in _PROFILE_FILES if not (src_dir / f).is_file()]
    if missing:
        raise FileNotFoundError(f"场景 {name} 缺少文件：{', '.join(missing)}")
    for filename in _PROFILE_FILES:
        _atomic_copy(src_dir / filename, root / filename)
    reset_caches()


def _resolve_profile_dir(root: Path, name: str) -> Path:
    # 运行目录优先（允许现场覆盖），其次用包内基线 profiles/。
    bases = [root / "profiles"]
    bundled = appdata.bundled_data_dir() / "profiles"
    if bundled not in bases:
        bases.append(bundled)
    for base in bases:
        direct = base / name
        if direct.is_dir():
            return direct
        # 目录名与场景名不同名时按 scenario 反查：insect → profiles/insect15
        for profile_name, info in available_profiles(base).items():
            if info["scenario"] == name:
                return base / profile_name
    return root / "profiles" / name


def reset_caches() -> None:
    detector.reset_labels()
    knowledge.reset_species_cache()
    alerts.reset_rules_cache()
    # 知识库参考图也是按场景挑的：同一个 class_id 在虫害场景下是虫子的照片。
    # 不清它，切到虫害后 0-7 号卡片还挂着叶片病的图，直到重启后端。
    species_samples.reset_cache()


def persist_default_model(config_path: Path, rel_path: str) -> None:
    """只改 `default_model:` 那一行，保留注释与其余配置；匹配不到就报错。"""
    config_path = Path(config_path)
    text = config_path.read_text(encoding="utf-8")
    pattern = re.compile(r"^(\s*default_model:\s*).*$", re.M)
    new_text, count = pattern.subn(lambda m: f"{m.group(1)}{rel_path}", text, count=1)
    if count != 1:
        raise RuntimeError(f"{config_path} 里找不到 default_model 配置项")
    # 同目录固定后缀临时文件：mkstemp 在受限目录上可能长时间阻塞（见 _atomic_copy）
    tmp = config_path.with_name(config_path.name + ".switching")
    try:
        tmp.write_text(new_text, encoding="utf-8", newline="")
        os.replace(tmp, config_path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def reconcile_active_profile(
    class_names: list[str] | tuple[str, ...],
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """把"生效场景"校准到与当前权重的类别名一致。

    背景：`label_map.json` / `species.json` / `alert_rules.yaml` 是**工作副本**，
    会随仓库一起被打包、被 `persist_default_model` 改写。换权重或重新打包时
    很容易出现"权重是 15 类害虫、标签还停在 11 类玉米病害"的错配 —— 界面和
    报告就会把虫子标成病名，且没有任何报错。

    这里在模型加载后做一次自愈（幂等、只动这三份工作副本）：
      - 找到类别名**完全相等**的 profile → 与当前生效场景不同才原子切换；
      - 找不到匹配（用户自上传的自定义权重）→ 返回 matched=False，不动文件。

    返回 {"matched", "profile", "scenario", "previous", "changed"}。
    """
    names = [str(name).strip() for name in class_names if str(name).strip()]
    profiles = available_profiles((Path(data_dir) / "profiles") if data_dir is not None else None)
    previous = knowledge.active_scenario()
    target_name: str | None = None
    target_scenario: str | None = None
    for profile_name, info in profiles.items():
        if [str(name).strip() for name in info["class_names"]] == names:
            target_name = profile_name
            target_scenario = str(info["scenario"])
            break

    if target_name is None or target_scenario is None:
        return {
            "matched": False,
            "profile": None,
            "scenario": None,
            "previous": previous,
            "changed": False,
            "class_count": len(names),
        }

    changed = target_scenario != previous
    if changed:
        switch_profile(target_name, data_dir)
    return {
        "matched": True,
        "profile": target_name,
        "scenario": target_scenario,
        "previous": previous,
        "changed": changed,
        "class_count": len(names),
    }
