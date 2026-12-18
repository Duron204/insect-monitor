# -*- coding: utf-8 -*-
"""检测报告导出：xlsx / docx / html / pdf。

报告包含：任务元信息、虫数汇总（框数 vs 去重虫数）、分类计数、
命中类别的植保知识、标注图，以及框级明细（前若干行）。
生成位置在任务产物目录，随任务一起删除。
"""
from __future__ import annotations

import base64
import html
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from ..models import Task
from . import imaging
from .detector import out_of_scope_policy, supported_classes
from .storage import task_dir

# 明细写入报告的行数上限，避免报告变成几十万行
MAX_DETAIL_ROWS = 500


def _boundary_note() -> str:
    """能力边界声明（报告是脱离系统单独阅读的产物，必须自带范围声明）。

    报告会被导出、转发给农户/管理者，脱离界面上下文后就是一份
    "看似权威却未声明范围"的文档。此注与 /api/health 的
    out_of_scope_policy 同源（label_map.json），保证两处口径一致。
    """
    names = "、".join(f"{item['zh']}" for item in supported_classes() if item["zh"])
    policy = out_of_scope_policy()
    return f"检测范围说明：{policy}{'（类别：' + names + '）' if names else ''}"


def _task_meta_rows(task: Task, counts: dict[str, int]) -> list[tuple[str, str]]:
    return [
        ("任务编号", str(task.id)),
        ("检测模式", task.mode),
        ("来源", task.source_name or "-"),
        ("状态", task.status),
        ("置信度阈值", f"{task.conf:.2f}"),
        ("IOU 阈值", f"{task.iou:.2f}"),
        ("开始时间", task.started_at.strftime("%Y-%m-%d %H:%M:%S") if task.started_at else "-"),
        ("结束时间", task.finished_at.strftime("%Y-%m-%d %H:%M:%S") if task.finished_at else "-"),
        ("耗时(ms)", str(task.duration_ms) if task.duration_ms is not None else "-"),
        ("处理帧数", str(task.frame_count)),
        ("检出框总数", str(task.total_objects)),
        ("去重虫数", str(task.unique_objects)),
        ("涉及类别数", str(len(counts))),
    ]


def _report_basename(task: Task) -> str:
    # 固定文件名（可覆盖）：原来用秒级时间戳，每点一次导出就多一个文件，
    # 同任务反复导出会把产物目录堆满，而且旧文件永远没人删。
    return f"report_{task.id:06d}"


_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "[::1]")


def _is_loopback(text: str) -> bool:
    low = (text or "").lower()
    return any(h in low for h in _LOOPBACK_HOSTS)


def _report_target(settings: Any, task: Task, suffix: str) -> Path:
    """同任务同格式固定路径；顺带清掉旧时间戳命名的遗留报告。"""
    directory = task_dir(settings, task.id)
    for stale in directory.glob(f"{_report_basename(task)}_*{suffix}"):
        try:
            stale.unlink()
        except OSError:  # pragma: no cover - 被占用/只读时不影响本次导出
            pass
    return directory / f"{_report_basename(task)}{suffix}"


#: HTML 报告是单文件下发的（FileResponse），外部相对路径必然 404，
#: 只能把标注图内联成 data URI。下面两个上限防止报告变成几十 MB。
_INLINE_IMAGE_MAX_BYTES = 1_500_000
_INLINE_IMAGE_MAX_SIDE = 1600


def _inline_image_block(annotated_path: Path | None) -> str:
    """把标注图内联成 `data:image/jpeg;base64,...`。"""
    if annotated_path is None or not annotated_path.exists():
        return ""
    try:
        image = imaging.decode_image(annotated_path.read_bytes())
    except OSError:
        return ""
    if image is None:
        return ""
    height, width = image.shape[:2]
    if max(height, width) > _INLINE_IMAGE_MAX_SIDE:
        image = imaging.resize_keep_ratio(image, _INLINE_IMAGE_MAX_SIDE)
    try:
        jpeg = imaging.encode_jpeg(image, 70)
    except Exception:  # noqa: BLE001 - 少张图不该让整份报告失败
        return ""
    if len(jpeg) > _INLINE_IMAGE_MAX_BYTES:
        return ""
    encoded = base64.b64encode(jpeg).decode("ascii")
    return (
        "<h2>标注图</h2>"
        f"<img class='shot' src='data:image/jpeg;base64,{encoded}' alt='标注图'>"
    )


# ---------------------------------------------------------------- xlsx
def build_xlsx(
    task: Task,
    settings: Any,
    counts: dict[str, int],
    detections: Sequence[Any],
    species: dict[str, dict[str, Any]],
    annotated_path: Path | None,
) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()

    # --- 概览 ---
    sheet = workbook.active
    sheet.title = "检测概览"
    title_font = Font(size=14, bold=True)
    head_fill = PatternFill("solid", fgColor="D9EAD3")

    sheet["A1"] = "病虫害检测报告"
    sheet["A1"].font = title_font
    row = 3
    for label, value in _task_meta_rows(task, counts):
        sheet.cell(row=row, column=1, value=label).font = Font(bold=True)
        sheet.cell(row=row, column=2, value=value)
        row += 1

    row += 1
    sheet.cell(row=row, column=1, value="分类计数").font = title_font
    row += 1
    for column, header in enumerate(("类别", "数量", "占比"), start=1):
        cell = sheet.cell(row=row, column=column, value=header)
        cell.font = Font(bold=True)
        cell.fill = head_fill
    total = sum(counts.values()) or 1
    for name, count in sorted(counts.items(), key=lambda item: -item[1]):
        row += 1
        sheet.cell(row=row, column=1, value=name)
        sheet.cell(row=row, column=2, value=count)
        sheet.cell(row=row, column=3, value=f"{count / total * 100:.1f}%")

    for column, width in zip("ABC", (24, 12, 10)):
        sheet.column_dimensions[column].width = width

    # --- 植保知识 ---
    if species:
        knowledge = workbook.create_sheet("植保知识")
        headers = ("类别", "寄主作物", "症状与危害", "防治建议", "发生提示")
        for column, header in enumerate(headers, start=1):
            cell = knowledge.cell(row=1, column=column, value=header)
            cell.font = Font(bold=True)
            cell.fill = head_fill
        for index, (name, item) in enumerate(species.items(), start=2):
            knowledge.cell(row=index, column=1, value=name)
            knowledge.cell(row=index, column=2, value=item.get("host_crops") or "")
            knowledge.cell(row=index, column=3, value=item.get("damage") or "")
            knowledge.cell(row=index, column=4, value=item.get("control") or "")
            knowledge.cell(row=index, column=5, value=item.get("threshold_desc") or "")
        for column, width in zip("ABCDE", (16, 28, 50, 60, 30)):
            knowledge.column_dimensions[column].width = width
        for row_index in range(2, len(species) + 2):
            for column in range(1, 6):
                knowledge.cell(row=row_index, column=column).alignment = Alignment(
                    wrap_text=True, vertical="top"
                )

    # --- 明细 ---
    if detections:
        detail = workbook.create_sheet("检测明细")
        headers = ("序号", "帧号", "中文名", "置信度", "x1", "y1", "x2", "y2", "轨迹ID")
        for column, header in enumerate(headers, start=1):
            cell = detail.cell(row=1, column=column, value=header)
            cell.font = Font(bold=True)
            cell.fill = head_fill
        for index, det in enumerate(detections[:MAX_DETAIL_ROWS], start=2):
            detail.cell(row=index, column=1, value=index - 1)
            detail.cell(row=index, column=2, value=getattr(det, "frame_index", 1))
            detail.cell(row=index, column=3, value=getattr(det, "zh_name", "") or getattr(det, "class_name", ""))
            detail.cell(row=index, column=4, value=round(float(getattr(det, "score", 0.0)), 4))
            detail.cell(row=index, column=5, value=getattr(det, "x1", 0))
            detail.cell(row=index, column=6, value=getattr(det, "y1", 0))
            detail.cell(row=index, column=7, value=getattr(det, "x2", 0))
            detail.cell(row=index, column=8, value=getattr(det, "y2", 0))
            detail.cell(row=index, column=9, value=getattr(det, "track_id", None))
        for column in range(1, len(headers) + 1):
            detail.column_dimensions[get_column_letter(column)].width = 12

    # --- 标注图 ---
    if annotated_path is not None and annotated_path.exists():
        try:
            from openpyxl.drawing.image import Image as XLImage

            sheet.add_image(XLImage(str(annotated_path)), "E3")
        except Exception:  # noqa: BLE001 - 图片嵌入失败不应导致报告失败
            pass

    # --- 边界声明（报告脱离系统单独阅读，必须自带范围说明） ---
    row += 2
    note_cell = sheet.cell(row=row, column=1, value=_boundary_note())
    note_cell.font = Font(size=9)

    target = _report_target(settings, task, ".xlsx")
    workbook.save(str(target))
    return target


# ---------------------------------------------------------------- docx
def build_docx(
    task: Task,
    settings: Any,
    counts: dict[str, int],
    detections: Sequence[Any],
    species: dict[str, dict[str, Any]],
    annotated_path: Path | None,
) -> Path:
    from docx import Document
    from docx.shared import Inches, Pt

    document = Document()
    heading = document.add_heading("病虫害检测报告", level=1)
    heading.alignment = 1

    table = document.add_table(rows=0, cols=2)
    table.style = "Light Grid Accent 1"
    for label, value in _task_meta_rows(task, counts):
        cells = table.add_row().cells
        cells[0].text = label
        cells[1].text = value

    document.add_paragraph()
    document.add_heading("分类计数", level=2)
    count_table = document.add_table(rows=1, cols=3)
    count_table.style = "Light Grid Accent 1"
    for cell, text in zip(count_table.rows[0].cells, ("类别", "数量", "占比")):
        cell.text = text
    total = sum(counts.values()) or 1
    for name, count in sorted(counts.items(), key=lambda item: -item[1]):
        cells = count_table.add_row().cells
        cells[0].text = name
        cells[1].text = str(count)
        cells[2].text = f"{count / total * 100:.1f}%"

    if annotated_path is not None and annotated_path.exists():
        document.add_paragraph()
        document.add_heading("标注图", level=2)
        try:
            document.add_picture(str(annotated_path), width=Inches(5.8))
        except Exception:  # noqa: BLE001
            pass

    if species:
        document.add_heading("植保知识", level=2)
        for name, item in species.items():
            document.add_heading(name, level=3)
            for label, key in (
                ("寄主作物", "host_crops"),
                ("危害特征", "damage"),
                ("防治建议", "control"),
                ("防治参考阈值", "threshold_desc"),
            ):
                paragraph = document.add_paragraph()
                run = paragraph.add_run(f"{label}：")
                run.bold = True
                run.font.size = Pt(10.5)
                paragraph.add_run(item.get(key) or "-")

    if detections:
        document.add_heading("检测明细（前 %d 条）" % min(len(detections), MAX_DETAIL_ROWS), level=2)
        detail = document.add_table(rows=1, cols=6)
        detail.style = "Light Grid Accent 1"
        for cell, text in zip(detail.rows[0].cells, ("帧号", "类别", "置信度", "x1", "y1", "x2/y2")):
            cell.text = text
        for det in detections[:MAX_DETAIL_ROWS]:
            cells = detail.add_row().cells
            cells[0].text = str(getattr(det, "frame_index", 1))
            cells[1].text = getattr(det, "zh_name", "") or getattr(det, "class_name", "")
            cells[2].text = f"{float(getattr(det, 'score', 0.0)):.2f}"
            cells[3].text = str(getattr(det, "x1", 0))
            cells[4].text = str(getattr(det, "y1", 0))
            cells[5].text = f"{getattr(det, 'x2', 0)}/{getattr(det, 'y2', 0)}"

    document.add_paragraph()
    note = document.add_paragraph()
    note_run = note.add_run(
        f"{_boundary_note()}\n"
        "说明：防治建议为通用植保常识，具体用药请遵循当地植保部门指导与农药标签。"
    )
    note_run.font.size = Pt(9)

    target = _report_target(settings, task, ".docx")
    document.save(str(target))
    return target


# ---------------------------------------------------------------- html
def build_html(
    task: Task,
    settings: Any,
    counts: dict[str, int],
    detections: Sequence[Any],
    species: dict[str, dict[str, Any]],
    annotated_path: Path | None,
) -> Path:
    escape = html.escape
    total = sum(counts.values()) or 1

    meta_rows = "".join(
        f"<tr><th>{escape(label)}</th><td>{escape(value)}</td></tr>"
        for label, value in _task_meta_rows(task, counts)
    )
    count_rows = "".join(
        f"<tr><td>{escape(name)}</td><td class='num'>{count}</td><td class='num'>{count / total * 100:.1f}%</td></tr>"
        for name, count in sorted(counts.items(), key=lambda item: -item[1])
    )
    knowledge = "".join(
        "<section class='card'><h3>{zh}</h3>"
        "<p><b>寄主作物：</b>{host}</p>"
        "<p><b>危害特征：</b>{damage}</p>"
        "<p><b>防治建议：</b>{control}</p>"
        "<p><b>防治参考阈值：</b>{threshold}</p></section>".format(
            zh=escape(name),
            host=escape(item.get("host_crops") or "-"),
            damage=escape(item.get("damage") or "-"),
            control=escape(item.get("control") or "-"),
            threshold=escape(item.get("threshold_desc") or "-"),
        )
        for name, item in species.items()
    )
    detail_rows = "".join(
        "<tr><td>{i}</td><td>{frame}</td><td>{cls}</td>"
        "<td class='num'>{score:.2f}</td><td class='num'>{x1}</td><td class='num'>{y1}</td>"
        "<td class='num'>{x2}</td><td class='num'>{y2}</td><td class='num'>{track}</td></tr>".format(
            i=index + 1,
            frame=getattr(det, "frame_index", 1),
            cls=escape(str(getattr(det, "zh_name", "") or getattr(det, "class_name", ""))),
            score=float(getattr(det, "score", 0.0)),
            x1=getattr(det, "x1", 0),
            y1=getattr(det, "y1", 0),
            x2=getattr(det, "x2", 0),
            y2=getattr(det, "y2", 0),
            track=getattr(det, "track_id", None),
        )
        for index, det in enumerate(detections[:MAX_DETAIL_ROWS])
    )

    image_block = _inline_image_block(annotated_path)

    document = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>病虫害检测报告 #{task.id}</title>
<style>
 body{{font-family:"Microsoft YaHei",system-ui,sans-serif;background:#f6f8f5;color:#22301c;margin:0;padding:32px}}
 h1{{margin:0 0 4px}} h2{{margin-top:32px;border-left:4px solid #2f9e5f;padding-left:10px}}
 .sub{{color:#7a8b72;margin-bottom:24px}}
 table{{border-collapse:collapse;width:100%;background:#fff;border-radius:8px;overflow:hidden}}
 th,td{{border-bottom:1px solid #e6ece3;padding:8px 12px;text-align:left;font-size:14px}}
 th{{background:#e8f2e6;width:180px}} td.num{{text-align:right}}
 .card{{background:#fff;border-radius:8px;padding:12px 16px;margin:10px 0;border:1px solid #e6ece3}}
 .card h3{{margin:0 0 8px;color:#2f9e5f}} .card p{{margin:4px 0;font-size:14px;line-height:1.6}}
 .shot{{max-width:100%;border-radius:8px;border:1px solid #e6ece3}}
 .foot{{margin-top:28px;color:#8b9a83;font-size:12px}}
 .ev{{margin-top:8px;color:#5d7266;font-size:12px;line-height:1.7}}
</style></head><body>
<h1>病虫害检测报告</h1>
<div class="sub">任务 #{task.id} · 生成于 {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</div>
<table>{meta_rows}</table>
<h2>分类计数</h2>
<table><tr><th>类别</th><th>数量</th><th>占比</th></tr>{count_rows}</table>
{image_block}
<h2>植保知识</h2>
{knowledge or "<p>未命中已知类别。</p>"}
<h2>检测明细（前 {min(len(detections), MAX_DETAIL_ROWS)} 条）</h2>
<table><tr><th>#</th><th>帧号</th><th>中文名</th><th>置信度</th>
<th>x1</th><th>y1</th><th>x2</th><th>y2</th><th>轨迹ID</th></tr>{detail_rows}</table>
<div class="foot">{escape(_boundary_note())}<br>防治建议为通用植保常识，具体用药请遵循当地植保部门指导与农药标签说明。</div>
</body></html>"""

    target = _report_target(settings, task, ".html")
    target.write_text(document, encoding="utf-8")
    return target


# ---------------------------------------------------------------- pdf
#: 中文字体只注册一次；注册失败时降级为 reportlab 内置的 Adobe CID 字体，
#: 它在任何平台都不需要额外字体文件（Windows / 树莓派 / 安卓都能出中文）。
_PDF_FONT_NAME: str | None = None


def _pdf_font() -> str:
    global _PDF_FONT_NAME
    if _PDF_FONT_NAME:
        return _PDF_FONT_NAME
    from reportlab.pdfbase import pdfmetrics

    # 优先用系统里的黑体（字形好看）；找不到就退到 CID 字体
    for candidate in (
        Path(r"C:\Windows\Fonts\simhei.ttf"),
        Path("/usr/share/fonts/truetype/arphic/uming.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttf"),
        Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
    ):
        if not candidate.exists():
            continue
        try:
            from reportlab.pdfbase.ttfonts import TTFont

            pdfmetrics.registerFont(TTFont("InsectCJK", str(candidate)))
            _PDF_FONT_NAME = "InsectCJK"
            return _PDF_FONT_NAME
        except Exception:  # noqa: BLE001 - ttc 之类的格式试下一个
            continue

    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    _PDF_FONT_NAME = "STSong-Light"
    return _PDF_FONT_NAME


def _pdf_image(path: Path, max_width: float = 460.0):
    """把 JPG/PNG 按比例缩放到页宽内；读不出来就返回 None。"""
    from reportlab.platypus import Image as RLImage

    try:
        from PIL import Image as PILImage

        with PILImage.open(path) as image:
            width, height = image.size
    except Exception:  # noqa: BLE001
        return None
    if not width or not height:
        return None
    scale = min(1.0, max_width / width)
    return RLImage(str(path), width=width * scale, height=height * scale)


def build_pdf(
    task: Task,
    settings: Any,
    counts: dict[str, int],
    detections: Sequence[Any],
    species: dict[str, dict[str, Any]],
    annotated_path: Path | None,
) -> Path:
    """PDF 报告：适合打印/存档。

    HTML 报告能内联图片和样式，但不能直接打印成一页一页的纸；xlsx/docx 又
    依赖 Office 才能排版。PDF 是"发给别人也能原样打开"的格式，所以单独实现，
    而不是让用户先导 docx 再自己转。
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font = _pdf_font()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "InsectTitle", parent=styles["Title"], fontName=font, fontSize=22, leading=28, spaceAfter=4
    )
    sub_style = ParagraphStyle(
        "InsectSub", parent=styles["Normal"], fontName=font, fontSize=9, leading=14, textColor=colors.HexColor("#7a8b72")
    )
    h2_style = ParagraphStyle(
        "InsectH2", parent=styles["Heading2"], fontName=font, fontSize=14, leading=20,
        textColor=colors.HexColor("#2f9e5f"), spaceBefore=14, spaceAfter=6,
    )
    body_style = ParagraphStyle("InsectBody", parent=styles["Normal"], fontName=font, fontSize=9.5, leading=15)
    cell_style = ParagraphStyle("InsectCell", parent=body_style, fontSize=8.5, leading=12)
    tiny_style = ParagraphStyle(
        "InsectTiny", parent=body_style, fontSize=8, leading=12, textColor=colors.HexColor("#8b9a83")
    )

    def grid(rows: list[list[Any]], widths: list[float], header: bool = True) -> Table:
        table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
        style = [
            ("FONTNAME", (0, 0), (-1, -1), font),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#dfe8db")),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        if header:
            style += [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f2e6")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#22301c")),
            ]
        table.setStyle(TableStyle(style))
        return table

    story: list[Any] = [
        Paragraph("病虫害检测报告", title_style),
        Paragraph(
            f"任务 #{task.id} · 生成于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", sub_style
        ),
        Spacer(1, 8),
    ]

    meta_rows = [[Paragraph("项目", cell_style), Paragraph("内容", cell_style)]]
    meta_rows += [[Paragraph(label, cell_style), Paragraph(value, cell_style)] for label, value in _task_meta_rows(task, counts)]
    story.append(grid(meta_rows, [42 * mm, 100 * mm]))

    total = sum(counts.values()) or 1
    story.append(Paragraph("分类计数", h2_style))
    count_rows = [[
        Paragraph("类别", cell_style), Paragraph("数量", cell_style), Paragraph("占比", cell_style)
    ]]
    count_rows += [
        [Paragraph(name, cell_style), Paragraph(str(count), cell_style), Paragraph(f"{count / total * 100:.1f}%", cell_style)]
        for name, count in sorted(counts.items(), key=lambda item: -item[1])
    ]
    story.append(grid(count_rows, [70 * mm, 30 * mm, 30 * mm]))

    if annotated_path is not None and annotated_path.exists():
        image = _pdf_image(annotated_path)
        if image is not None:
            story.append(Paragraph("标注图", h2_style))
            story.append(image)

    if species:
        story.append(Paragraph("植保知识", h2_style))
        for name, item in species.items():
            story.append(Paragraph(f"<b>{html.escape(name)}</b>", body_style))
            for label, key in (
                ("寄主作物", "host_crops"),
                ("危害特征", "damage"),
                ("防治建议", "control"),
                ("防治参考阈值", "threshold_desc"),
            ):
                story.append(
                    Paragraph(
                        f"{label}：{html.escape(str(item.get(key) or '-'))}",
                        body_style,
                    )
                )
            story.append(Spacer(1, 4))
    else:
        story.append(Paragraph("植保知识", h2_style))
        story.append(Paragraph("未命中已知类别。", body_style))

    if detections:
        story.append(
            Paragraph(f"检测明细（前 {min(len(detections), MAX_DETAIL_ROWS)} 条）", h2_style)
        )
        detail_rows = [[
            Paragraph(text, cell_style)
            for text in ("#", "帧号", "类别", "置信度", "x1", "y1", "x2", "y2", "轨迹ID")
        ]]
        for index, det in enumerate(detections[:MAX_DETAIL_ROWS]):
            detail_rows.append([
                Paragraph(str(index + 1), cell_style),
                Paragraph(str(getattr(det, "frame_index", 1)), cell_style),
                Paragraph(
                    html.escape(str(getattr(det, "zh_name", "") or getattr(det, "class_name", ""))),
                    cell_style,
                ),
                Paragraph(f"{float(getattr(det, 'score', 0.0)):.2f}", cell_style),
                Paragraph(str(getattr(det, "x1", 0)), cell_style),
                Paragraph(str(getattr(det, "y1", 0)), cell_style),
                Paragraph(str(getattr(det, "x2", 0)), cell_style),
                Paragraph(str(getattr(det, "y2", 0)), cell_style),
                Paragraph(str(getattr(det, "track_id", None) or "-"), cell_style),
            ])
        story.append(grid(detail_rows, [10 * mm, 14 * mm, 40 * mm, 16 * mm, 15 * mm, 15 * mm, 15 * mm, 15 * mm, 16 * mm]))

    story.append(Spacer(1, 10))
    story.append(Paragraph(html.escape(_boundary_note()), tiny_style))
    story.append(
        Paragraph("防治建议为通用植保常识，具体用药请遵循当地植保部门指导与农药标签说明。", tiny_style)
    )

    target = _report_target(settings, task, ".pdf")
    document = SimpleDocTemplate(
        str(target),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"病虫害检测报告 #{task.id}",
        author="病虫害识别监测系统",
    )
    document.build(story)
    return target


# ---------------------------------------------------------------- 统一入口
def build_report(
    task: Task,
    *,
    settings: Any,
    counts: dict[str, int],
    detections: Sequence[Any],
    species: dict[str, dict[str, Any]],
    fmt: str,
) -> Path:
    """settings 显式传入，不用模块级全局持有 —— 否则多实例（例如测试）会互相串台。"""
    annotated = None
    candidate = settings.abs_outputs_dir / f"{task.id:06d}" / "annotated.jpg"
    if candidate.exists():
        annotated = candidate
    # 视频不嵌入报告，避免体积爆炸

    fmt = (fmt or "xlsx").lower()
    if fmt == "xlsx":
        return build_xlsx(task, settings, counts, detections, species, annotated)
    if fmt == "docx":
        return build_docx(task, settings, counts, detections, species, annotated)
    if fmt == "html":
        return build_html(task, settings, counts, detections, species, annotated)
    if fmt == "pdf":
        return build_pdf(task, settings, counts, detections, species, annotated)
    raise ValueError(f"不支持的报告格式：{fmt}")
