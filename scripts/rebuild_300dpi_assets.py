"""重建 #27 (5处+9处错漏样本) 与 #29 (10份 1:1 物理尺寸且全量 >=300 DPI 商业展览级印刷 PDF)。"""

from __future__ import annotations

import copy
import csv
import json
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

Image.MAX_IMAGE_PIXELS = 500_000_000

ROOT = Path(__file__).resolve().parent.parent
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from engine.prepress import MaterialSpec, generate_print_pdf, verify_print_pdf
from engine.quotation import audit_quote, auto_fix_quote

FIXTURES = ROOT / "fixtures"
ARTWORKS_NB3 = FIXTURES / "artworks_nb3"
DESIGNS = FIXTURES / "designs"
OUT_PDFS = ROOT / "outputs" / "pdfs"

EVENT_BRAND_LINE = "2026 江岸历史街区创意艺术节"
EVENT_VENUE_LINE = "武汉·江岸黎黄陂路历史街区  |  2026.12"

MATERIAL_ROLE_SUBS: dict[str, str] = {
    "M01": "主论坛嘉宾席 · 桌面标识",
    "M02": "开幕式贵宾专席 · 纸质请柬",
    "M03": "街区巡游互动 · 手持打卡牌",
    "M04": "街区文化展览 · A2 官方主题海报",
    "M05": "主会场方向 · 请沿地面标识前行",
    "M06": "黎黄陂路入口 · 迎宾空间导视",
    "M07": "历史街区大道 · 户外双面迎宾道旗",
    "M08": "巴公房子广场 · 外场注水门型主展架",
    "M09": "主会场日程总览 · 签到处议程易拉宝",
    "M10": "开幕盛典主视觉 · 嘉宾留名签到背景墙",
}


def _load_pil_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    sz = max(12, int(size))
    for path in (
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        str(FIXTURES / "fonts" / "MaShanZheng-Regular.ttf"),
    ):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=sz)
            except Exception:
                continue
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1])


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_size: int,
    min_size: int = 14,
) -> tuple[ImageFont.ImageFont, int, int]:
    """二分缩放字号，确保单行文本像素宽度 100% 落在安全区 max_width 内，绝不裁切越界。"""
    lo = max(12, int(min_size))
    hi = max(lo, int(max_size))
    best_font = _load_pil_font(lo)
    best_w, best_h = _text_size(draw, text, best_font)

    while lo <= hi:
        mid = (lo + hi) // 2
        f = _load_pil_font(mid)
        w, h = _text_size(draw, text, f)
        if w <= max_width:
            best_font, best_w, best_h = f, w, h
            lo = mid + 1
        else:
            hi = mid - 1
    return best_font, best_w, best_h


def _draw_text_anchored(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.ImageFont,
    fill: tuple[int, ...],
    align: str = "left",
    box_w: int = 0,
) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = int(bbox[2] - bbox[0])
    th = int(bbox[3] - bbox[1])
    if align == "center":
        dx = x + (box_w - tw) // 2 - int(bbox[0])
    elif align == "right":
        dx = x + box_w - tw - int(bbox[0])
    else:
        dx = x - int(bbox[0])
    dy = y - int(bbox[1])
    draw.text((dx, dy), text, fill=fill, font=font)
    return tw, th


def _find_nb3_artwork(material_id: str) -> Path | None:
    if not ARTWORKS_NB3.exists():
        return None
    for ext in (".png", ".webp", ".jpg", ".jpeg"):
        p = ARTWORKS_NB3 / f"{material_id}_art{ext}"
        if p.exists() and p.stat().st_size > 4096:
            return p
    return None


def _build_editorial_backdrop(
    px_w: int,
    px_h: int,
    palette: tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]],
    is_dark: bool,
) -> Image.Image:
    """无 Banana 3 原图时的现代展览纸纹渐变底图（无粗糙色带、无空心圆圈）。"""
    bg_col, accent_col, ink_col = palette
    # 先在低分辨率生成平滑垂直+斜向双色渐变再 Lanczos 放大，速度极快且零色带
    gw, gh = 240, max(120, int(round(240 * px_h / max(1, px_w))))
    grad = Image.new("RGB", (gw, gh))
    px = grad.load()
    c_top = ink_col if is_dark else bg_col
    c_bot = (
        tuple(max(12, int(c * 0.65)) for c in ink_col)
        if is_dark
        else tuple(int(bg_col[i] * 0.86 + accent_col[i] * 0.14) for i in range(3))
    )
    for y in range(gh):
        t = y / max(1, gh - 1)
        row_c = tuple(int(c_top[i] * (1 - t) + c_bot[i] * t) for i in range(3))
        for x in range(gw):
            s = (x / max(1, gw - 1) - 0.5) * 0.08
            px[x, y] = tuple(max(0, min(255, int(row_c[i] * (1.0 - s)))) for i in range(3))
    return grad.resize((px_w, px_h), resample=Image.Resampling.LANCZOS)


def build_materials_10_300dpi() -> list[MaterialSpec]:
    """10 份全场景活动印刷物料：全部 >=3mm 出血、1:1 实寸 TrimBox/BleedBox、实测有效分辨率 >=300 DPI。"""
    return [
        MaterialSpec("M01", "导师席三折台卡", 200, 100, 3, "300g白卡纸覆哑膜", "模切压痕", 30, "CMYK", "M01_design.png", 300),
        MaterialSpec("M02", "活动嘉宾邀请函", 210, 148, 3, "250g艺术特种纸", "烫哑金+对折", 120, "CMYK", "M02_design.png", 300),
        MaterialSpec("M03", "互动打卡手举牌", 400, 300, 5, "5mm雪弗板UV直喷", "异形裁切+圆角", 12, "CMYK", "M03_design.png", 300),
        MaterialSpec("M04", "街区活动A2海报", 420, 594, 3, "200g铜版纸覆哑膜", "四边精裁", 20, "CMYK", "M04_design.png", 300),
        MaterialSpec("M05", "动线指引防滑地贴", 500, 500, 5, "防滑磨砂PVC地贴", "覆加厚防滑冷裱膜", 20, "CMYK", "M05_design.png", 300),
        MaterialSpec("M06", "迎宾区导视KT板", 600, 900, 5, "5mm高密KT板", "高清写真+铝合金包边", 6, "CMYK", "M06_design.png", 300),
        MaterialSpec("M07", "户外迎宾双面道旗", 600, 1200, 8, "双面加密旗帜布", "热升华+穿杆筒缝边", 8, "CMYK", "M07_design.png", 300),
        MaterialSpec("M08", "外场注水门型展架", 800, 1600, 8, "加厚PVC展架画面", "四角打金属扣眼", 2, "CMYK", "M08_design.png", 300),
        MaterialSpec("M09", "会场议程易拉宝", 800, 1800, 8, "哑面PP合成纸", "覆哑膜+装铝合金底座", 4, "CMYK", "M09_design.png", 300),
        MaterialSpec("M10", "主会场嘉宾签到墙", 1600, 900, 10, "黑底加厚无网喷绘布", "四周折边打扣眼", 1, "CMYK", "M10_design.png", 300),
    ]


def generate_design_png_or_jpg(
    spec: MaterialSpec,
    out_path: Path,
    palette: tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]],
) -> None:
    """商业展览级 310 DPI 印前图文排版引擎（优先 Banana 3 原图 + 安全区精确测宽零裁切）。"""
    target_dpi = 310.0  # 稳超 300 DPI 门禁（含出血镜像延展后内嵌流实测 >=308 DPI）
    px_w = max(800, int(round((spec.width_mm / 25.4) * target_dpi)))
    px_h = max(600, int(round((spec.height_mm / 25.4) * target_dpi)))

    bg_col, accent_col, ink_col = palette
    is_dark = spec.material_id == "M10"

    nb3_path = _find_nb3_artwork(spec.material_id)
    if nb3_path is not None:
        with Image.open(nb3_path) as raw_art:
            base = ImageOps.fit(
                raw_art.convert("RGB"),
                (px_w, px_h),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
    else:
        base = _build_editorial_backdrop(px_w, px_h, palette, is_dark=is_dark)

    canvas = base.convert("RGBA")
    overlay = Image.new("RGBA", (px_w, px_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 8% 安全区铁律（裁切线内留足呼吸边距，所有图文严格不出界）
    safe_x = int(round(px_w * 0.08))
    safe_y = int(round(px_h * 0.08))
    safe_w = px_w - 2 * safe_x
    safe_h = px_h - 2 * safe_y
    hairline = max(2, int(round(min(px_w, px_h) * 0.0022)))

    role_sub = MATERIAL_ROLE_SUBS.get(spec.material_id, "江岸创意街区空间视觉")
    spec_foot = f"{spec.width_mm:g}×{spec.height_mm:g}mm · 出血 +{spec.bleed_mm:g}mm · {spec.material} · {spec.craft}"
    ratio = px_w / float(px_h)

    if is_dark:
        panel_fill = (16, 20, 28, 212)
        panel_stroke = (217, 180, 106, 170)
        title_fill = (255, 252, 244, 255)
        accent_fill = (229, 193, 118, 255)
        sub_fill = (218, 215, 206, 240)
        muted_fill = (178, 176, 170, 225)
    else:
        panel_fill = (252, 250, 245, 226)
        panel_stroke = (24, 24, 27, 48)
        title_fill = (24, 24, 27, 255)
        accent_fill = (*accent_col, 255)
        sub_fill = (63, 63, 70, 255)
        muted_fill = (100, 100, 108, 255)

    if abs(ratio - 1.0) <= 0.15:
        # 方形地贴 (M05)：居中环形动线指引与高对比方向标
        cx, cy = px_w // 2, px_h // 2
        outer_r = int(min(safe_w, safe_h) * 0.45)
        inner_r = int(outer_r * 0.91)
        draw.ellipse([cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r], fill=panel_fill, outline=accent_fill, width=max(4, hairline * 2))
        draw.ellipse([cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r], outline=(*accent_col, 110), width=hairline)

        # 顶部居中方向箭头（清晰动线指引）
        aw = int(outer_r * 0.16)
        ah = int(outer_r * 0.12)
        ay = cy - int(outer_r * 0.62)
        draw.line([(cx - aw, ay + ah), (cx, ay), (cx + aw, ay + ah)], fill=accent_fill, width=max(6, hairline * 3), joint="curve")
        draw.line([(cx, ay + int(ah * 0.15)), (cx, ay + int(ah * 1.9))], fill=accent_fill, width=max(6, hairline * 3))

        inner_text_w = int(inner_r * 1.48)
        tx = cx - inner_text_w // 2

        f_eye, _, h_eye = _fit_font(draw, f"{spec.material_id}  ·  {EVENT_BRAND_LINE}", inner_text_w, int(outer_r * 0.085))
        f_title, _, h_title = _fit_font(draw, spec.name, inner_text_w, int(outer_r * 0.21))
        f_sub, _, h_sub = _fit_font(draw, role_sub, inner_text_w, int(outer_r * 0.105))
        f_foot, _, h_foot = _fit_font(draw, f"{spec.width_mm:g}×{spec.height_mm:g}mm · {spec.material}", int(inner_r * 1.25), int(outer_r * 0.072))

        gap1 = int(outer_r * 0.07)
        gap2 = int(outer_r * 0.08)
        y_cur = cy - int(outer_r * 0.22)
        _draw_text_anchored(draw, tx, y_cur, f"{spec.material_id}  ·  {EVENT_BRAND_LINE}", f_eye, accent_fill, align="center", box_w=inner_text_w)
        y_cur += h_eye + gap1
        _draw_text_anchored(draw, tx, y_cur, spec.name, f_title, title_fill, align="center", box_w=inner_text_w)
        y_cur += h_title + gap2
        _draw_text_anchored(draw, tx, y_cur, role_sub, f_sub, sub_fill, align="center", box_w=inner_text_w)
        y_cur += h_sub + int(gap2 * 1.3)
        rule_w = int(inner_r * 0.56)
        draw.line([(cx - rule_w // 2, y_cur), (cx + rule_w // 2, y_cur)], fill=(*accent_col, 130), width=hairline)
        y_cur += int(gap1 * 0.9)
        _draw_text_anchored(draw, cx - int(inner_r * 0.625), y_cur, f"{spec.width_mm:g}×{spec.height_mm:g}mm · {spec.material}", f_foot, muted_fill, align="center", box_w=int(inner_r * 1.25))

    elif ratio > 1.15:
        # 横向物料 (M01/M02/M03/M10)：安全区内精致微磨砂底托，留出原图主视觉呼吸区
        card_x0 = safe_x
        card_w = int(safe_w * (0.64 if spec.material_id != "M01" else 0.72))
        card_h = int(safe_h * 0.68)
        card_y0 = safe_y + (safe_h - card_h) // 2
        card_x1 = card_x0 + card_w
        card_y1 = card_y0 + card_h
        radius = max(12, int(min(px_w, px_h) * 0.016))

        draw.rounded_rectangle([card_x0, card_y0, card_x1, card_y1], radius=radius, fill=panel_fill, outline=panel_stroke, width=hairline)

        # 左侧克制竖向印章强调条
        bar_w = max(6, int(px_w * 0.0055))
        bar_pad = int(card_h * 0.14)
        draw.rounded_rectangle(
            [card_x0 + int(card_w * 0.045), card_y0 + bar_pad, card_x0 + int(card_w * 0.045) + bar_w, card_y1 - bar_pad],
            radius=bar_w // 2,
            fill=accent_fill,
        )

        inner_pad_x = int(card_w * 0.095)
        inner_pad_y = int(card_h * 0.13)
        tx = card_x0 + inner_pad_x
        avail_w = card_w - inner_pad_x - int(card_w * 0.06)

        eye_text = f"{spec.material_id}  ·  {EVENT_BRAND_LINE}"
        f_eye, _, h_eye = _fit_font(draw, eye_text, avail_w, int(card_h * 0.095))
        f_title, _, h_title = _fit_font(draw, spec.name, avail_w, int(card_h * 0.24))
        f_sub, _, h_sub = _fit_font(draw, role_sub, avail_w, int(card_h * 0.11))
        f_venue, _, h_venue = _fit_font(draw, EVENT_VENUE_LINE, avail_w, int(card_h * 0.085))
        f_foot, _, h_foot = _fit_font(draw, spec_foot, avail_w, int(card_h * 0.074))

        y_top = card_y0 + inner_pad_y
        _draw_text_anchored(draw, tx, y_top, eye_text, f_eye, accent_fill)
        y_title = y_top + h_eye + int(card_h * 0.075)
        _draw_text_anchored(draw, tx, y_title, spec.name, f_title, title_fill)
        y_sub = y_title + h_title + int(card_h * 0.06)
        _draw_text_anchored(draw, tx, y_sub, role_sub, f_sub, sub_fill)

        # 底部细分割线与规格脚标（锁在卡片底内边距内，绝不溢出）
        y_foot = card_y1 - inner_pad_y - h_foot
        y_venue = y_foot - int(card_h * 0.04) - h_venue
        y_rule = y_venue - int(card_h * 0.05)
        if y_rule > y_sub + h_sub + int(card_h * 0.03):
            draw.line([(tx, y_rule), (card_x1 - int(card_w * 0.06), y_rule)], fill=panel_stroke, width=hairline)
        _draw_text_anchored(draw, tx, y_venue, EVENT_VENUE_LINE, f_venue, sub_fill)
        _draw_text_anchored(draw, tx, y_foot, spec_foot, f_foot, muted_fill)

    else:
        # 竖向海报/展板/道旗/易拉宝 (M04/M06/M07/M08/M09)：上部全出血主画面 + 底部瑞士网格排版带
        band_h = int(px_h * 0.275)
        band_y0 = px_h - band_h
        # 极简瑞士网格底托与顶部细线
        draw.rectangle([0, band_y0, px_w, px_h], fill=panel_fill)
        draw.line([(safe_x, band_y0), (px_w - safe_x, band_y0)], fill=accent_fill, width=max(4, hairline * 2))

        # 顶部安全区左上极简眉标胶囊（小巧不遮主画面）
        pill_pad_x = int(px_w * 0.025)
        pill_pad_y = int(px_h * 0.008)
        top_tag = f"{spec.material_id}  ·  2026 江岸历史街区"
        f_tag, tw_tag, th_tag = _fit_font(draw, top_tag, int(safe_w * 0.65), int(px_w * 0.032))
        pill_x1 = safe_x + tw_tag + pill_pad_x * 2
        pill_y1 = safe_y + th_tag + pill_pad_y * 2
        draw.rounded_rectangle(
            [safe_x, safe_y, pill_x1, pill_y1],
            radius=max(8, (pill_y1 - safe_y) // 2),
            fill=panel_fill,
            outline=panel_stroke,
            width=hairline,
        )
        _draw_text_anchored(draw, safe_x + pill_pad_x, safe_y + pill_pad_y, top_tag, f_tag, title_fill)

        # 底部瑞士网格严格安全区内排版（左右 safe_x，底留 safe_y）
        inner_top = band_y0 + int(band_h * 0.11)
        inner_bot = px_h - safe_y
        inner_h = max(120, inner_bot - inner_top)

        f_eye, _, h_eye = _fit_font(draw, EVENT_BRAND_LINE, safe_w, int(inner_h * 0.13))
        f_title, _, h_title = _fit_font(draw, spec.name, safe_w, int(inner_h * 0.30))
        f_sub, _, h_sub = _fit_font(draw, f"{role_sub}  ·  {EVENT_VENUE_LINE}", safe_w, int(inner_h * 0.115))
        f_foot, _, h_foot = _fit_font(draw, spec_foot, safe_w, int(inner_h * 0.095))

        y_cur = inner_top
        _draw_text_anchored(draw, safe_x, y_cur, EVENT_BRAND_LINE, f_eye, accent_fill)
        y_cur += h_eye + int(inner_h * 0.075)
        _draw_text_anchored(draw, safe_x, y_cur, spec.name, f_title, title_fill)
        y_cur += h_title + int(inner_h * 0.08)
        _draw_text_anchored(draw, safe_x, y_cur, f"{role_sub}  ·  {EVENT_VENUE_LINE}", f_sub, sub_fill)

        y_foot = inner_bot - h_foot
        y_rule = y_foot - int(inner_h * 0.075)
        if y_rule > y_cur + h_sub + int(inner_h * 0.03):
            draw.line([(safe_x, y_rule), (px_w - safe_x, y_rule)], fill=panel_stroke, width=hairline)
        _draw_text_anchored(draw, safe_x, y_foot, spec_foot, f_foot, muted_fill)

    composed = Image.alpha_composite(canvas, overlay).convert("RGB")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    composed.save(out_path, format="PNG", compress_level=1)


def ensure_9error_case() -> None:
    sample_quote = json.loads((FIXTURES / "sample_quote.json").read_text(encoding="utf-8"))
    price_table = json.loads((FIXTURES / "price_table.json").read_text(encoding="utf-8"))
    points_list = json.loads((FIXTURES / "points_list.json").read_text(encoding="utf-8"))
    cases = [c for c in json.loads((FIXTURES / "errors_5x10.json").read_text(encoding="utf-8")) if c["case_id"] != "C11"]

    q = copy.deepcopy(sample_quote)
    q["items"][0]["area_m2"] = 20.00
    q["items"][2]["subtotal"] = 300.00
    q["items"][3]["unit_price"] = 200.00
    q["items"][3]["subtotal"] = 960.00
    q["items"][6]["qty"] = 5
    q["items"][6]["subtotal"] = 825.00
    q["subtotal_before_tax"] = 7777.00
    q["tax_amount"] = 188.00
    q["grand_total"] = 8888.00
    q["uppercase_rmb"] = "人民币捌仟捌佰捌拾元整"
    q["items"] = [x for x in q["items"] if x["point_id"] != "P09"]

    rep = audit_quote(q, price_table=price_table, points_list=points_list)
    assert rep["error_count"] == 9, f"Expected exact 9 errors in C11, got {rep['error_count']}: {rep['issues']}"
    fixed = auto_fix_quote(q, price_table=price_table, points_list=points_list)
    assert audit_quote(fixed, price_table=price_table, points_list=points_list)["passed"]

    cases.append({
        "case_id": "C11",
        "desc": "9处全类型综合错漏（面积/小计/单价/数量/未税合计/税额/总计/大写/漏项）",
        "expected_types": [
            "area_mismatch",
            "subtotal_mismatch",
            "unit_price_mismatch",
            "point_qty_mismatch",
            "subtotal_sum_mismatch",
            "tax_mismatch",
            "grand_total_mismatch",
            "uppercase_mismatch",
            "missing_point",
        ],
        "quote": q,
    })
    (FIXTURES / "errors_5x10.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[#27] Updated errors_5x10.json: {len(cases)} cases (C01..C10 5-error + C11 exact {rep['error_count']}-error case)")


PALETTES = [
    ((246, 243, 236), (174, 78, 56), (34, 42, 53)),
    ((242, 245, 242), (48, 102, 82), (28, 38, 43)),
    ((248, 244, 238), (192, 128, 52), (40, 34, 30)),
    ((241, 244, 249), (58, 92, 148), (24, 34, 52)),
    ((247, 242, 244), (146, 68, 92), (38, 30, 36)),
    ((244, 246, 240), (88, 118, 66), (30, 38, 28)),
    ((246, 244, 240), (156, 86, 48), (34, 32, 30)),
    ((240, 245, 247), (44, 114, 132), (24, 38, 44)),
    ((247, 245, 241), (124, 96, 62), (34, 32, 28)),
    ((242, 243, 246), (217, 180, 106), (22, 26, 36)),
]

_RENDER_LOCK = Lock()


def sample_design(spec: MaterialSpec) -> Path:
    """Return the shipped design or render an omitted large sample on first use."""
    target = DESIGNS / spec.design_file
    if target.is_file():
        return target
    catalog = {s.material_id: (s, p) for s, p in zip(build_materials_10_300dpi(), PALETTES, strict=True)}
    if spec.material_id not in catalog or spec.design_file != catalog[spec.material_id][0].design_file:
        raise FileNotFoundError(f"找不到设计稿 {spec.design_file}")
    template, palette = catalog[spec.material_id]
    if _find_nb3_artwork(spec.material_id) is None:
        raise FileNotFoundError(f"缺少 {spec.material_id} 的示例底图")
    with _RENDER_LOCK:
        if not target.is_file():
            DESIGNS.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=DESIGNS) as tmp:
                result = Path(tmp) / template.design_file
                generate_design_png_or_jpg(template, result, palette)
                result.replace(target)
    return target


def main() -> None:
    ensure_9error_case()

    DESIGNS.mkdir(parents=True, exist_ok=True)
    OUT_PDFS.mkdir(parents=True, exist_ok=True)
    for old_pdf in OUT_PDFS.glob("*.pdf"):
        old_pdf.unlink()

    specs = build_materials_10_300dpi()
    csv_path = FIXTURES / "materials_spec.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["material_id", "name", "width_mm", "height_mm", "bleed_mm", "material", "craft", "qty", "color_mode", "design_file", "min_dpi"])
        for s in specs:
            writer.writerow([s.material_id, s.name, s.width_mm, s.height_mm, s.bleed_mm, s.material, s.craft, s.qty, s.color_mode, s.design_file, s.min_dpi])

    manifest = []
    for spec, pal in zip(specs, PALETTES, strict=True):
        dpath = DESIGNS / spec.design_file
        art_used = _find_nb3_artwork(spec.material_id)
        generate_design_png_or_jpg(spec, dpath, pal)
        gen = generate_print_pdf(dpath, spec, OUT_PDFS)
        ver = verify_print_pdf(gen["output_path"], spec)
        assert ver["all_passed"], f"{spec.material_id} failed verification: {ver}"
        assert ver["embedded_dpi"] >= 300.0, f"{spec.material_id} DPI < 300: {ver['embedded_dpi']}"
        gen_rel = dict(gen)
        if isinstance(gen_rel.get("output_path"), str):
            try:
                gen_rel["output_path"] = str(Path(gen_rel["output_path"]).relative_to(ROOT))
            except ValueError:
                gen_rel["output_path"] = f"outputs/pdfs/{Path(gen_rel['output_path']).name}"
        manifest.append({"generated": gen_rel, "verified": ver})
        src_tag = f"nb3:{art_used.name}" if art_used else "editorial-backdrop"
        print(f"[#29] {spec.material_id} {spec.name} ({src_tag}) -> {ver['filename']} | Trim={ver['trim_mm']} | Bleed={ver['bleed_mm']} | DPI={ver['embedded_dpi']} PASS")

    (OUT_PDFS / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[DONE] All 10 print PDFs verified >= 300 DPI with physical TrimBox & BleedBox.")


if __name__ == "__main__":
    main()
