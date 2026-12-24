#!/usr/bin/env python
"""打一个可离线交付的压缩包（默认 release/insect-monitor-<日期>.zip）。

只收「跑起来需要的东西」：
- 后端源码 + 根配置 + 启动脚本
- 前端构建产物 dist（不再需要 node_modules）
- 模型权重（--no-weights 可跳过）
- 部署脚本、文档

明确排除：.venv、node_modules、datasets、outputs、uploads、backend/data（含
密钥与运行库）、.git、缓存、logs。运行时目录会在首次启动时自动创建。
"""
from __future__ import annotations

import argparse
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

INCLUDE_FILES = [
    "README.md", "README.en.md", "LICENSE", "config.yaml", "start_all.py",
    "requirements.txt", "requirements-torch.txt",
]
INCLUDE_DIRS = ["backend/app", "vue-frontend/dist", "deploy", "scripts", "docs"]
WEIGHT_DIR = "weights"
EXCLUDE_SUFFIX = {".pyc", ".pyo", ".log", ".tmp", ".switching"}
EXCLUDE_DIR_NAMES = {"__pycache__", ".git", ".venv", "node_modules", ".pytest_cache", "logs"}


def iter_files(base: Path):
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        if any(part in EXCLUDE_DIR_NAMES for part in p.parts):
            continue
        if p.suffix in EXCLUDE_SUFFIX:
            continue
        yield p


def main() -> int:
    ap = argparse.ArgumentParser(description="生成离线交付包")
    ap.add_argument("--out", default="", help="输出 zip 路径（默认 release/insect-monitor-<日期>.zip）")
    ap.add_argument("--no-weights", action="store_true", help="不打包 weights/")
    ap.add_argument("--with-datasets", action="store_true", help="连 datasets/ 一起打（很大）")
    args = ap.parse_args()

    stamp = datetime.now().strftime("%Y%m%d")
    out = Path(args.out) if args.out else ROOT / "release" / f"insect-monitor-{stamp}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)

    if not (ROOT / "vue-frontend" / "dist" / "index.html").is_file():
        print(
            "[失败] 找不到 vue-frontend/dist/index.html —— 离线包必须带前端构建产物。\n"
            "       请先执行：cd vue-frontend && npm ci && npm run build"
        )
        return 1
    if not args.no_weights:
        weight_files = [
            p for p in (ROOT / WEIGHT_DIR).rglob("*") if p.suffix.lower() in {".pt", ".onnx"}
        ] if (ROOT / WEIGHT_DIR).is_dir() else []
        if not weight_files:
            print(
                "[失败] weights/ 下没有模型权重 —— 离线包会跑不起来。\n"
                "       请先放入权重（或从 Releases 下载 weights-<日期>.zip 解压到项目根）；\n"
                "       确实要打不含权重的包请显式加 --no-weights。"
            )
            return 1

    dirs = list(INCLUDE_DIRS)
    if not args.no_weights:
        dirs.append(WEIGHT_DIR)
    if args.with_datasets:
        dirs.append("datasets")

    added = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name in INCLUDE_FILES:
            p = ROOT / name
            if p.is_file():
                zf.write(p, name)
                added += 1
        for name in dirs:
            base = ROOT / name
            if not base.exists():
                print(f"[跳过] {name} 不存在")
                continue
            for p in iter_files(base):
                zf.write(p, p.relative_to(ROOT).as_posix())
                added += 1
        # 运行时目录占位：解压后无需手建
        for d in ("backend/data", "outputs", "uploads"):
            zf.writestr(f"{d}/.gitkeep", "")

    size_mb = out.stat().st_size / 1024 / 1024
    print(f"已生成 {out}（{added} 个文件，{size_mb:.1f} MB）")
    print(
        "解压后：默认模型（PyTorch .pt）执行 python -m pip install -r requirements-torch.txt；"
        "改用 ONNX 则执行 python -m pip install -r requirements.txt 并修改 config.yaml 的 default_model → python start_all.py"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
