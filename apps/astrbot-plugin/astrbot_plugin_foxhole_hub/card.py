"""把后勤摘要画成一张 PNG。只依赖 Pillow，字体用系统里的中文字体。

AstrBot 官方 Docker 镜像自带 Pillow 和 fonts-noto-cjk。找不到中文字体时 find_fonts 返回 None，
插件改发文字，避免方块字。
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .report import PRIOS, within

REGULAR = [
    "data/font.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]
BOLD = [
    "data/font-bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
]

BG = (17, 23, 26)
PANEL = (24, 33, 37)
LINE = (38, 50, 55)
TEXT = (230, 236, 233)
MUTED = (138, 148, 143)
GOOD = (95, 191, 164)
WARN = (229, 112, 96)
COLORS = {1: (229, 72, 77), 2: (245, 165, 36), 3: (79, 143, 160)}
SCALE = 2
COLUMN = 560
ROW = 54
ICON = 38
PAD = 24


def _face(path: str) -> int:
    """.ttc 里优先选简体中文字形。"""
    if not path.lower().endswith(".ttc"):
        return 0
    for index in range(12):
        try:
            name = " ".join(ImageFont.truetype(path, 12, index=index).getname())
        except OSError:
            break
        if "SC" in name or "YaHei" in name or "简" in name:
            return index
    return 0


# 列表里没有时，在这些目录里按文件名找中文字体。
FONT_DIRS = ["data/fonts", "data", "/usr/share/fonts", "/usr/local/share/fonts", "~/.fonts",
             "~/.local/share/fonts", "C:/Windows/Fonts", "/System/Library/Fonts", "/Library/Fonts"]  # fmt: skip
CJK = re.compile(
    r"notosanscjk|notosanssc|notosans-?sc|sourcehansans|wqy|droidsansfallback|msyh|simhei|pingfang",
    re.IGNORECASE,
)


def _scan() -> list[Path]:
    found = []
    for root in FONT_DIRS:
        base = Path(root).expanduser()
        if not base.is_dir():
            continue
        try:
            found += [
                p
                for p in base.rglob("*")
                if p.suffix.lower() in (".ttf", ".ttc", ".otf") and CJK.search(p.name)
            ]
        except OSError:
            continue
    return sorted(
        found, key=lambda p: (not re.search("regular", p.name, re.IGNORECASE), len(p.name))
    )


def find_fonts(custom: str = "", extra: str = "") -> tuple[tuple[str, int], tuple[str, int]] | None:
    """返回 (常规, 粗体) 的 (路径, ttc 序号)。粗体缺失时用常规字体。extra 为插件下载的字体。"""
    listed = [p for p in [custom, *REGULAR, extra] if p and Path(p).is_file()]
    scanned = [] if listed else _scan()
    regular = str(listed[0]) if listed else str(scanned[0]) if scanned else None
    if not regular:
        return None
    bold = regular
    if not custom and regular in REGULAR:
        bold = next((p for p in BOLD if Path(p).is_file()), regular)
    elif scanned:
        bold = next((str(p) for p in scanned if re.search("bold", p.name, re.IGNORECASE)), regular)
    return (regular, _face(regular)), (bold, _face(bold))


def check_font(body: bytes):
    """下载的字体能被 Pillow 打开，并且包含中文字形，否则抛出 OSError。"""
    font = ImageFont.truetype(io.BytesIO(body), 24)
    if font.getmask("后勤").getbbox() is None:
        raise OSError("字体不含中文")


class Pen:
    def __init__(self, image: Image.Image, fonts):
        self.draw = ImageDraw.Draw(image)
        self.fonts = fonts
        self.cache = {}
        # 只有一个字重时，粗体用描边模拟。
        self.fake_bold = fonts[0] == fonts[1]

    def font(self, size: int, bold=False):
        key = (size, bold)
        if key not in self.cache:
            path, index = self.fonts[1 if bold else 0]
            self.cache[key] = ImageFont.truetype(path, size * SCALE, index=index)
        return self.cache[key]

    def width(self, text: str, size: int, bold=False) -> float:
        extra = 2 if bold and self.fake_bold else 0
        return (self.draw.textlength(text, font=self.font(size, bold)) + extra) / SCALE

    def fit(self, text: str, size: int, room: float, bold=False) -> str:
        if self.width(text, size, bold) <= room:
            return text
        while text and self.width(text + "…", size, bold) > room:
            text = text[:-1]
        return text + "…"

    def text(self, x, y, text, size, color=TEXT, bold=False, anchor="la"):
        stroke = 1 if bold and self.fake_bold else 0
        self.draw.text(
            (x * SCALE, y * SCALE), text, fill=color, font=self.font(size, bold), anchor=anchor,
            stroke_width=stroke, stroke_fill=color,
        )  # fmt: skip

    def box(self, x0, y0, x1, y1, color, radius=0):
        self.draw.rounded_rectangle(
            (x0 * SCALE, y0 * SCALE, x1 * SCALE, y1 * SCALE), radius=radius * SCALE, fill=color
        )


def _icon(image: Image.Image, data: bytes | None, x: float, y: float):
    if not data:
        return
    try:
        icon = Image.open(io.BytesIO(data)).convert("RGBA")
    except OSError:
        return
    icon.thumbnail((ICON * SCALE, ICON * SCALE), Image.LANCZOS)
    left = int((x + (ICON - icon.width / SCALE) / 2) * SCALE)
    top = int((y + (ICON - icon.height / SCALE) / 2) * SCALE)
    image.paste(icon, (left, top), icon)


def _chip(pen: Pen, x: float, y: float, prio: int) -> float:
    """优先级标签，返回占用的宽度。"""
    if prio not in PRIOS:
        return 0
    label = PRIOS[prio]
    w = pen.width(label, 12, True) + 12
    pen.box(x, y, x + w, y + 20, COLORS[prio], radius=4)
    pen.text(x + w / 2, y + 10, label, 12, BG, True, "mm")
    return w + 8


def _make_row(pen: Pen, image, r: dict, x: float, y: float, icons):
    _icon(image, icons.get(r.get("icon")), x, y + (ROW - ICON) / 2)
    left = x + ICON + 12
    chip = _chip(pen, left, y + 8, r["prio"])
    right = x + COLUMN - 3 * PAD
    pen.text(left + chip, y + 6, pen.fit(r["name"], 17, right - 170 - left - chip), 17)
    pen.text(left, y + 31, r["source"], 13, MUTED)
    # 进度条：已有占需求的比例。
    bar_x, bar_w = left + 80, right - 170 - left - 80
    pen.box(bar_x, y + 37, bar_x + bar_w, y + 41, LINE, radius=2)
    done = min(1, r["have"] / r["need"]) if r["need"] else 0
    if done:
        pen.box(bar_x, y + 37, bar_x + max(4, bar_w * done), y + 41, GOOD, radius=2)
    pen.text(right, y + 6, f"缺 {r['short']} {r['unit']}", 18, WARN, True, "ra")
    pen.text(right, y + 31, f"现 {r['have']} / 需 {r['need']}", 13, MUTED, anchor="ra")


def _ship_row(pen: Pen, image, r: dict, x: float, y: float, icons):
    _icon(image, icons.get(r.get("icon")), x, y + (ROW - ICON) / 2)
    left = x + ICON + 12
    chip = _chip(pen, left, y + 8, r["prio"])
    right = x + COLUMN - 3 * PAD
    pen.text(left + chip, y + 6, pen.fit(r["name"], 17, right - 170 - left - chip), 17)
    pen.text(left, y + 31, f"前线 {r['front']} / 需 {r['front_need']}", 13, MUTED)
    if r["ship"]:
        pen.text(right, y + 6, f"运 {r['ship']} {r['unit']}", 18, GOOD, True, "ra")
        parts = [f"中转 {r['from_transit']}"] if r["from_transit"] else []
        if r["from_rear"]:
            parts.append(f"后勤 {r['from_rear']}")
        if r["missing"]:
            parts.append(f"后方缺 {r['missing']}")
        pen.text(right, y + 31, " · ".join(parts), 13, WARN if r["missing"] else MUTED, anchor="ra")
    else:
        pen.text(right, y + 6, f"后方缺 {r['missing']} {r['unit']}", 18, WARN, True, "ra")
        pen.text(right, y + 31, "中转和后勤都没有", 13, MUTED, anchor="ra")


def _panel(pen, image, x, y, title, rows, total, row: Callable, icons, height, columns):
    """一个面板，rows 按顺序先排满左列再排右列。"""
    pen.box(x, y, x + columns * COLUMN - PAD, y + height, PANEL, radius=10)
    pen.text(x + PAD, y + 18, title, 20, TEXT, True)
    pen.text(x + PAD + pen.width(title, 20, True) + 10, y + 23, f"{total} 项", 14, MUTED)
    top = y + 58
    if not rows:
        pen.text(
            x + (columns * COLUMN - PAD) / 2, top + 30, "没有需要处理的物资", 15, MUTED, anchor="mm"
        )
    per = max(1, -(-len(rows) // columns))
    for n, r in enumerate(rows):
        column, line = divmod(n, per)
        left, y0 = x + column * COLUMN, top + line * ROW
        if line:
            pen.box(left + PAD, y0, left + COLUMN - 2 * PAD, y0 + 1, LINE)
        row(pen, image, r, left + PAD, y0, icons)
    for column in range(1, columns):
        if len(rows) > column * per:
            edge = x + column * COLUMN - PAD / 2
            pen.box(edge, top + 8, edge + 1, top + per * ROW - 8, LINE)
    if total > len(rows):
        pen.text(
            x + PAD,
            top + per * ROW + 10,
            f"另有 {total - len(rows)} 项，请到网页查看",
            13,
            MUTED,
        )


def render_png(
    data: dict,
    fonts,
    *,
    icons: dict[str, bytes] | None = None,
    kind: str = "make",
    limit: int = 20,
    min_prio: int = 0,
    title: str = "后勤需求",
    stamp: str = "",
) -> bytes:
    """kind 为 make（缺货待造，分两列）或 ship（待运前线，一列）。

    limit 是每列最多几项。icons 以摘要里的 icon 路径为键。
    """
    icons = icons or {}
    if kind == "ship":
        name, row, columns, rows = "待运前线", _ship_row, 1, within(data["ship"], min_prio)
    else:
        name, row, columns, rows = "缺货待造", _make_row, 2, within(data["make"], min_prio)
    total, rows = len(rows), rows[: limit * columns]
    longest = -(-len(rows) // columns)
    body = 58 + max(1, longest) * ROW + (34 if total > len(rows) else 12)
    width = PAD + COLUMN * columns
    height = 96 + body + 48
    image = Image.new("RGB", (int(width * SCALE), int(height * SCALE)), BG)
    pen = Pen(image, fonts)

    pen.text(PAD, 24, title, 26, TEXT, True)
    parts = []
    if data.get("war_day"):
        parts.append(f"战争第 {data['war_day']} 天")
    if data.get("templates"):
        parts.append("模板：" + "、".join(data["templates"]))
    if min_prio:
        parts.append("只列" + "、".join(PRIOS[p] for p in range(1, min_prio + 1)))
    pen.text(PAD, 62, pen.fit(" · ".join(parts), 14, width - 2 * PAD - 160), 14, MUTED)
    if stamp:
        pen.text(width - PAD, 62, stamp, 14, MUTED, anchor="ra")
    _panel(pen, image, PAD, 96, name, rows, total, row, icons, body, columns)
    pen.text(width - PAD, height - 30, "Foxhole Hub", 13, MUTED, anchor="ra")
    out = io.BytesIO()
    # 界面颜色很少，转成 256 色调色板后体积约为原来的三分之一，QQ 上传更快。
    image.quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(
        out, "PNG", optimize=True
    )
    return out.getvalue()
