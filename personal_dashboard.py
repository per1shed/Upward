"""Личный дашборд Пашка: три полноширинные карточки Carbon."""
from __future__ import annotations

import asyncio
import calendar
import datetime as dt
import io
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Circle, PathPatch
from matplotlib.path import Path as MplPath
from PIL import ImageFont

from database import DayEntry, get_entry, get_month_entries
from keyboards import MONTH_NAMES
from timezone_utils import today_local

W, H = 2400, 1800
BG = "#101114"
CARD = "#1A1D21"
EDGE = "#36393F"
INK = "#F3F4F6"
MUTED = "#A1A1AA"
GRID = "#303238"
GRAY = "#9CA3AF"
ORANGE = "#F59E0B"
GREEN = "#22C55E"
PURPLE = "#A855F7"
WEEKEND = "#F87171"
GOLD = "#FBBF24"
FUTURE = "#6B7280"
NORM = 480

PAD = 32
GAP = 24
INSET = 32
RADIUS = 28
BORDER = 2.0

MONTH_GENITIVE = (
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)
WEEK_FULL = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
WEEK_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def _fonts() -> dict[str, font_manager.FontProperties]:
    folder = Path(__file__).resolve().parent / "assets" / "fonts"
    files = {
        "regular": "Inter-Regular.ttf",
        "medium": "Inter-Medium.ttf",
        "semibold": "Inter-SemiBold.ttf",
        "bold": "Inter-Bold.ttf",
    }
    loaded: dict[str, font_manager.FontProperties] = {}
    for weight, name in files.items():
        path = folder / name
        if path.exists():
            loaded[weight] = font_manager.FontProperties(fname=str(path))
        else:
            loaded[weight] = font_manager.FontProperties(
                family="DejaVu Sans",
                weight="bold" if weight in {"semibold", "bold"} else "regular",
            )
    return loaded


FONTS = _fonts()


def _minutes(hours: float) -> int:
    return int(round(max(0.0, hours) * 60))


def _fmt(minutes: int) -> str:
    hours, mins = divmod(int(minutes), 60)
    if hours and mins:
        return f"{hours}ч {mins}м"
    if hours:
        return f"{hours}ч"
    return f"{mins}м"


def _fmt_compact(minutes: int) -> str:
    hours, mins = divmod(int(minutes), 60)
    if mins == 0:
        return f"{hours}ч"
    return f"{hours}:{mins:02d}"


def _percent(minutes: int) -> int:
    return int(round(minutes / NORM * 100))


def _bar_color(minutes: int) -> str:
    if minutes < 240:
        return GRAY
    if minutes < NORM:
        return ORANGE
    return GREEN


def _days_word(count: int) -> str:
    remainder = abs(count) % 100
    if 11 <= remainder <= 14:
        return "дней"
    last = remainder % 10
    if last == 1:
        return "день"
    if last in (2, 3, 4):
        return "дня"
    return "дней"


def _active_average(values: list[int]) -> int:
    active = [value for value in values if value > 0]
    if not active:
        return 0
    return int(round(sum(active) / len(active)))


def _streak(values: list[tuple[dt.date, int, bool]], today: dt.date, *, current: bool) -> int:
    seq = [(day, minutes, rest) for day, minutes, rest in values if day <= today]
    if current and seq and seq[-1][0] == today and seq[-1][1] < NORM:
        seq = seq[:-1]
    count = 0
    for _day, minutes, rest in reversed(seq):
        if rest and minutes < NORM:
            continue
        if minutes >= NORM:
            count += 1
            continue
        break
    return count


def _text_width(value: str, size: float, weight: str) -> float:
    path = FONTS[weight].get_file()
    font = ImageFont.truetype(path, max(1, int(round(size * 100 / 72))))
    return float(font.getlength(value))


def _round_points(x: float, y: float, w: float, h: float, radius: float, *, top: bool, bottom: bool) -> list[tuple[float, float]]:
    radius = min(max(radius, 0), w / 2)
    if top and bottom:
        radius = min(radius, h / 2)
    elif top or bottom:
        radius = min(radius, h)
    else:
        radius = 0

    def arc(cx: float, cy: float, start: float, end: float) -> list[tuple[float, float]]:
        steps = 8
        return [
            (
                cx + radius * math.cos(start + (end - start) * i / steps),
                cy + radius * math.sin(start + (end - start) * i / steps),
            )
            for i in range(steps + 1)
        ]

    if radius <= 0.4:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    points: list[tuple[float, float]] = []
    if bottom:
        points += arc(x + radius, y + radius, math.pi, 1.5 * math.pi)
        points += arc(x + w - radius, y + radius, 1.5 * math.pi, 2 * math.pi)[1:]
    else:
        points += [(x, y), (x + w, y)]
    if top:
        points += arc(x + w - radius, y + h - radius, 0, math.pi / 2)[1:]
        points += arc(x + radius, y + h - radius, math.pi / 2, math.pi)[1:]
    else:
        points += [(x + w, y + h), (x, y + h)]
    return points


def _patch(ax, x, y, w, h, radius, face, edge="none", lw=0, z=1, top=True, bottom=True):
    points = _round_points(x, y, w, h, radius, top=top, bottom=bottom)
    path = MplPath(
        points + [points[0]],
        [MplPath.MOVETO, *([MplPath.LINETO] * (len(points) - 1)), MplPath.CLOSEPOLY],
    )
    patch = PathPatch(path, facecolor=face, edgecolor=edge, linewidth=lw, zorder=z, joinstyle="round")
    ax.add_patch(patch)
    return patch


def _card(ax, x, y, w, h):
    return _patch(ax, x, y, w, h, RADIUS, CARD, EDGE, lw=BORDER, z=2)


def _text(ax, x, y, value, size, weight="regular", color=INK, ha="left", va="center"):
    ax.text(
        x,
        y,
        value,
        fontproperties=FONTS[weight],
        fontsize=size,
        color=color,
        ha=ha,
        va=va,
        zorder=9,
        clip_on=False,
    )


def _stroke(ax, origin, size, points, color, sw, close=False):
    ox, oy = origin
    mapped = [(ox + px / 24 * size, oy + py / 24 * size) for px, py in points]
    if close:
        mapped.append(mapped[0])
    xs, ys = zip(*mapped)
    ax.plot(xs, ys, color=color, linewidth=sw, solid_capstyle="round", solid_joinstyle="round", zorder=10)


def _icon(ax, name: str, x: float, y: float, size: float, color=INK) -> None:
    sw = max(1.8, size * 0.09)

    def circle(cx, cy, r):
        ax.add_patch(
            Circle(
                (x + cx / 24 * size, y + cy / 24 * size),
                r / 24 * size,
                fill=False,
                edgecolor=color,
                linewidth=sw,
                zorder=10,
            )
        )

    if name == "calendar":
        _stroke(ax, (x, y), size, [(5, 4.5), (19, 4.5), (19, 16.5), (5, 16.5)], color, sw, close=True)
        _stroke(ax, (x, y), size, [(5, 12.5), (19, 12.5)], color, sw)
        _stroke(ax, (x, y), size, [(9, 16.5), (9, 20)], color, sw)
        _stroke(ax, (x, y), size, [(15, 16.5), (15, 20)], color, sw)
    elif name == "bars":
        _stroke(ax, (x, y), size, [(6, 5), (6, 12)], color, sw)
        _stroke(ax, (x, y), size, [(12, 5), (12, 19)], color, sw)
        _stroke(ax, (x, y), size, [(18, 5), (18, 10)], color, sw)
    elif name == "analytics":
        _stroke(ax, (x, y), size, [(4, 5), (4, 19)], color, sw)
        _stroke(ax, (x, y), size, [(4, 5), (20, 5)], color, sw)
        _stroke(ax, (x, y), size, [(7, 9), (11, 14), (15, 11), (20, 18)], color, sw)
    elif name == "case":
        sw = max(2.4, size * 0.11)
        _stroke(ax, (x, y), size, [(2, 2), (22, 2), (22, 14), (2, 14)], color, sw, close=True)
        _stroke(ax, (x, y), size, [(2, 9), (22, 9)], color, sw)
        _stroke(ax, (x, y), size, [(7, 14), (7, 21), (17, 21), (17, 14)], color, sw)
    elif name == "trophy":
        sw = max(2.4, size * 0.11)
        _stroke(ax, (x, y), size, [(6, 20), (6, 13), (8, 10), (16, 10), (18, 13), (18, 20)], color, sw)
        _stroke(ax, (x, y), size, [(6, 18), (2, 18), (2, 14), (6, 14)], color, sw)
        _stroke(ax, (x, y), size, [(18, 18), (22, 18), (22, 14), (18, 14)], color, sw)
        _stroke(ax, (x, y), size, [(12, 10), (12, 6)], color, sw)
        _stroke(ax, (x, y), size, [(7, 4), (17, 4)], color, sw)
    elif name == "flame":
        sw = max(2.4, size * 0.11)
        _stroke(
            ax,
            (x, y),
            size,
            [(12, 21), (16, 15), (14, 13), (17, 8), (13, 4), (11, 4), (7, 8), (10, 13), (8, 15)],
            color,
            sw,
            close=True,
        )


def _month_days(year: int, month: int) -> list[dt.date]:
    count = calendar.monthrange(year, month)[1]
    return [dt.date(year, month, day) for day in range(1, count + 1)]


def _scale_top(peak: int) -> int:
    top = 12
    while top * 60 < peak + 40:
        top += 2
    return top


def _progress_bar(ax, x, y, w, h, minutes: int) -> None:
    _patch(ax, x, y, w, h, h / 2, GRID, z=5)
    if minutes <= 0:
        return
    fraction = min(minutes / NORM, 1)
    fill = min(w, w * fraction)
    if fill < 2:
        return
    color = GRAY if minutes < 240 else ORANGE if minutes < NORM else GREEN
    _patch(ax, x, y, fill, h, min(h / 2, fill / 2), color, z=6)


def _today_block(ax, x, y, w, h, today: dt.date, minutes: int) -> None:
    _card(ax, x, y, w, h)
    icon = 28
    _icon(ax, "calendar", x + INSET, y + h - INSET - icon, icon)
    _text(ax, x + INSET + icon + 14, y + h - INSET - icon / 2, "Сегодня", 26, "semibold")
    stamp = f"{today.day} {MONTH_GENITIVE[today.month]}  ·  {WEEK_FULL[today.weekday()]}"
    _text(ax, x + w - INSET, y + h - INSET - icon / 2, stamp, 22, "medium", MUTED, ha="right")

    shown = _fmt(minutes) if minutes else "0ч"
    value_y = y + h * 0.56
    _text(ax, x + INSET, value_y, shown, 42, "bold")
    _text(ax, x + INSET + _text_width(shown, 42, "bold") + 12, value_y, "/ 8ч", 24, "medium", MUTED)
    _text(ax, x + w - INSET, value_y, f"{_percent(minutes)}%", 32, "semibold", ha="right")

    bar_h = 18
    bar_y = y + 78
    _progress_bar(ax, x + INSET, bar_y, w - INSET * 2, bar_h, minutes)
    if minutes < NORM:
        note, color = f"Осталось {_fmt(NORM - minutes)}", MUTED
    elif minutes == NORM:
        note, color = "Норма выполнена", GREEN
    else:
        note, color = f"+{_fmt(minutes - NORM)} сверх нормы", PURPLE
    _text(ax, x + INSET, y + 40, note, 20, "medium", color)


def _chart_block(
    ax,
    x,
    y,
    w,
    h,
    days: list[dt.date],
    minutes: list[int],
    rest: list[bool],
    breakthrough: list[bool],
    today: dt.date,
    year: int,
    month: int,
) -> None:
    _card(ax, x, y, w, h)
    icon = 26
    _icon(ax, "bars", x + INSET, y + h - INSET - icon + 2, icon)
    _text(ax, x + INSET + icon + 12, y + h - INSET - icon / 2 + 2, "Прогресс по дням", 26, "semibold")
    _text(ax, x + w - INSET, y + h - INSET - icon / 2 + 2, f"{MONTH_NAMES[month]} {year}", 22, "medium", MUTED, ha="right")

    peak = max(minutes, default=0)
    top_hours = _scale_top(peak)
    legend_h = 52
    plot_left = x + 108
    plot_right = x + w - INSET
    plot_bottom = y + legend_h + 78
    plot_top = y + h - 92

    def y_of(value: int) -> float:
        return plot_bottom + value / (top_hours * 60) * (plot_top - plot_bottom)

    for hour in range(0, top_hours + 1, 2):
        yy = y_of(hour * 60)
        if hour == 0:
            _text(ax, plot_left - 16, yy + 11, f"{hour}ч", 16, "medium", MUTED, ha="right", va="bottom")
        else:
            _text(ax, plot_left - 16, yy, f"{hour}ч", 16, "medium", MUTED, ha="right")
        ax.plot([plot_left, plot_right], [yy, yy], color=GRID, linewidth=1.1, zorder=4, solid_capstyle="butt")
    ax.plot(
        [plot_left, plot_right],
        [y_of(NORM), y_of(NORM)],
        color=GREEN,
        linewidth=1.6,
        linestyle=(0, (8, 7)),
        zorder=5,
        solid_capstyle="butt",
    )

    count = len(days)
    slot = (plot_right - plot_left) / count
    bar_w = slot * 0.62
    radius = min(bar_w * 0.15, 8)
    time_size = 15 if slot >= 64 else 12
    pct_size = 13 if slot >= 64 else 11
    date_size = 15
    badge_w = _text_width("31", date_size, "semibold") + 16
    badge_h = 24
    for index, day in enumerate(days):
        center = plot_left + slot * index + slot / 2
        value = minutes[index]
        future = day > today
        weekend = day.weekday() >= 5
        if day == today:
            _patch(
                ax,
                center - slot * 0.4,
                y + legend_h + 16,
                slot * 0.8,
                plot_top - (y + legend_h + 16),
                14,
                (1, 1, 1, 0.045),
                z=3,
            )
        left = center - bar_w / 2
        if rest[index]:
            _patch(
                ax,
                left,
                plot_bottom,
                bar_w,
                y_of(NORM) - plot_bottom,
                radius,
                (0, 0, 0, 0),
                GRAY,
                lw=2.6,
                z=6,
            )
        if value > 0:
            tip = y_of(value)
            if value > NORM:
                extra = max(tip - y_of(NORM), 8)
                tip = y_of(NORM) + extra
                _patch(ax, left, plot_bottom, bar_w, y_of(NORM) - plot_bottom, radius, GREEN, z=7, top=False, bottom=True)
                _patch(ax, left, y_of(NORM), bar_w, extra, radius, PURPLE, z=7, top=True, bottom=False)
            else:
                _patch(ax, left, plot_bottom, bar_w, tip - plot_bottom, radius, _bar_color(value), z=7)
            line = y_of(NORM)
            pct_px = pct_size * 100 / 72
            time_px = time_size * 100 / 72
            pct_bottom = tip + 12
            if value <= NORM and pct_bottom < line + 6 and pct_bottom + pct_px + time_px + 4 > line - 2:
                pct_bottom = line + 8
            _text(ax, center, pct_bottom, f"{_percent(value)}%", pct_size, "medium", MUTED, ha="center", va="bottom")
            _text(ax, center, pct_bottom + pct_px + 4, _fmt_compact(value), time_size, "semibold", ha="center", va="bottom")
        number_y = plot_bottom - 24
        if breakthrough[index]:
            _patch(
                ax,
                center - badge_w / 2,
                number_y - badge_h / 2,
                badge_w,
                badge_h,
                8,
                GOLD,
                z=8,
            )
            _text(ax, center, number_y, str(day.day), date_size, "semibold", BG, ha="center")
            _text(ax, center, plot_bottom - 46, WEEK_SHORT[day.weekday()], 13, "regular", GOLD, ha="center")
        else:
            number_color = WEEKEND if weekend else (FUTURE if future else INK)
            week_color = WEEKEND if weekend else (FUTURE if future else MUTED)
            _text(ax, center, number_y, str(day.day), date_size, "semibold", number_color, ha="center")
            _text(ax, center, plot_bottom - 46, WEEK_SHORT[day.weekday()], 13, "regular", week_color, ha="center")

    line_y = y + legend_h + 8
    ax.plot([x + INSET, x + w - INSET], [line_y, line_y], color=EDGE, linewidth=1.4, zorder=6)
    _legend(ax, x, y, w, legend_h)


def _legend(ax, x, y, w, h) -> None:
    size = 16
    labels = ("До 4ч", "4–8ч", "8ч", "Сверх 8ч", "Отдых", "Прорыв")
    icon_w = (14, 14, 14, 14, 13, 22)
    text_gap = 8
    widths = [icon_w[i] + text_gap + _text_width(label, size, "medium") for i, label in enumerate(labels)]
    gap = 28
    total = sum(widths) + gap * (len(labels) - 1)
    limit = w - INSET * 2
    if total > limit:
        gap = (limit - sum(widths)) / (len(labels) - 1)
        total = sum(widths) + gap * (len(labels) - 1)
    cursor = x + (w - total) / 2
    cy = y + h / 2 + 2
    colors = (GRAY, ORANGE, GREEN, PURPLE)
    for index, label in enumerate(labels):
        if index < 4:
            ax.add_patch(Circle((cursor + 7, cy), 7, facecolor=colors[index], edgecolor="none", zorder=7))
        elif index == 4:
            _patch(ax, cursor, cy - 8, 13, 16, 3.5, (0, 0, 0, 0), GRAY, lw=1.8, z=7)
        else:
            _patch(ax, cursor, cy - 8, 22, 16, 5, GOLD, z=7)
            _text(ax, cursor + 11, cy, "1", 11, "bold", BG, ha="center")
        _text(ax, cursor + icon_w[index] + text_gap, cy, label, size, "medium", MUTED)
        cursor += widths[index] + gap


def _font_px(size: float) -> float:
    return size * 100 / 72


def _totals_layout() -> dict[str, float]:
    title, name, value, note, caption = 26, 22, 46, 20, 19
    icon, note_icon, bar_h = 26, 34, 14
    pad_top, pad_bottom = 16, 16
    gap_head, gap_rule, gap_name, gap_value, gap_note, gap_bar = 12, 16, 8, 10, 14, 8
    name_c = pad_bottom + _font_px(caption) + gap_bar + bar_h + gap_note + note_icon + gap_value + _font_px(value) + gap_name + _font_px(name) / 2
    value_c = name_c - _font_px(name) / 2 - gap_name - _font_px(value) / 2
    note_c = value_c - _font_px(value) / 2 - gap_value - note_icon / 2
    bar_c = note_c - note_icon / 2 - gap_note - bar_h / 2
    caption_c = bar_c - bar_h / 2 - gap_bar - _font_px(caption) / 2
    rule = name_c + _font_px(name) / 2 + gap_rule
    head_c = rule + gap_head + icon / 2
    height = head_c + icon / 2 + pad_top
    return {
        "height": height,
        "title": title,
        "name": name,
        "value": value,
        "note": note,
        "caption": caption,
        "icon": icon,
        "note_icon": note_icon,
        "bar_h": bar_h,
        "name_c": name_c,
        "value_c": value_c,
        "note_c": note_c,
        "bar_c": bar_c,
        "caption_c": caption_c,
        "rule": rule,
        "head_c": head_c,
        "inset": 18,
    }


def _centered_icon_text(ax, cx: float, cy: float, icon: str, label: str, size: float, icon_color: str, icon_size: float) -> None:
    gap = 10
    text_w = _text_width(label, size, "medium")
    left = cx - (icon_size + gap + text_w) / 2
    _icon(ax, icon, left, cy - icon_size / 2, icon_size, icon_color)
    _text(ax, left + icon_size + gap, cy, label, size, "medium", MUTED)


def _meter(ax, x: float, y: float, w: float, h: float, percent: float, color: str) -> None:
    _patch(ax, x, y, w, h, h / 2, GRID, z=5)
    fraction = max(0.0, min(percent / 100, 1.0))
    fill = w * fraction
    if fill < 2:
        return
    _patch(ax, x, y, fill, h, min(h / 2, fill / 2), color, z=6)


def _pct_one(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _pct_whole(value: float) -> str:
    return str(int(round(value)))


def _totals_block(ax, x, y, w, stats: dict) -> float:
    layout = _totals_layout()
    height = layout["height"]
    _card(ax, x, y, w, height)
    title = "Итоги месяца"
    icon = layout["icon"]
    title_w = _text_width(title, layout["title"], "semibold")
    head_left = x + (w - (icon + 12 + title_w)) / 2
    _icon(ax, "analytics", head_left, y + layout["head_c"] - icon / 2, icon)
    _text(ax, head_left + icon + 12, y + layout["head_c"], title, layout["title"], "semibold")
    rule = y + layout["rule"]
    ax.plot([x + INSET, x + w - INSET], [rule, rule], color=EDGE, linewidth=1.5, zorder=4, solid_capstyle="butt")
    inset = layout["inset"]
    ax.plot(
        [x + w / 3, x + w / 3],
        [y + inset, rule - inset],
        color="#40434A",
        linewidth=1.6,
        zorder=4,
        solid_capstyle="round",
    )
    ax.plot(
        [x + 2 * w / 3, x + 2 * w / 3],
        [y + inset, rule - inset],
        color="#40434A",
        linewidth=1.6,
        zorder=4,
        solid_capstyle="round",
    )
    columns = (
        (
            "Всего часов",
            _fmt(stats["total"]) if stats["total"] else "0ч",
            "case",
            INK,
            _workdays(stats["equivalent"]),
            stats["month_percent"],
            GRAY,
            f"{_pct_one(stats['month_percent'])}% месячной нормы",
        ),
        (
            "Среднее в день",
            _fmt(stats["average"]) if stats["average"] else "0ч",
            "trophy",
            GOLD,
            f"Рекорд: {_fmt(stats['best']) if stats['best'] else '0ч'}",
            stats["day_percent"],
            _bar_color(stats["average"]) if stats["average"] else GRAY,
            f"{_pct_whole(stats['day_percent'])}% дневной нормы",
        ),
        (
            "Дней с нормой 8ч",
            f"{stats['met']} / {stats['active']}",
            "flame",
            INK,
            f"Серия: {stats['streak']} {_days_word(stats['streak'])}",
            stats["regularity"],
            GREEN,
            f"{_pct_whole(stats['regularity'])}% активных дней",
        ),
    )
    col_w = w / 3
    bar_w = col_w * 0.92
    for index, (name, value, icon_name, icon_color, note, percent, color, caption) in enumerate(columns):
        cx = x + col_w * index + col_w / 2
        _text(ax, cx, y + layout["name_c"], name, layout["name"], "medium", MUTED, ha="center")
        _text(ax, cx, y + layout["value_c"], value, layout["value"], "bold", ha="center")
        _centered_icon_text(ax, cx, y + layout["note_c"], icon_name, note, layout["note"], icon_color, layout["note_icon"])
        _meter(ax, cx - bar_w / 2, y + layout["bar_c"] - layout["bar_h"] / 2, bar_w, layout["bar_h"], percent, color)
        _text(ax, cx, y + layout["caption_c"], caption, layout["caption"], "regular", MUTED, ha="center")
    return height


def _workdays(value: float) -> str:
    text = f"{value:.2f}".replace(".", ",")
    if value == 0:
        return "0 рабочих дней"
    return f"{text} рабочих дня"


def _ratio_percent(part: float, whole: float) -> float:
    if whole <= 0:
        return 0.0
    return part / whole * 100


def _stats(days, minutes, rest, today, year, month) -> dict:
    total = sum(minutes)
    active = [value for value in minutes if value > 0]
    met = sum(1 for value in minutes if value >= NORM)
    active_count = len(active)
    average = _active_average(minutes)
    month_norm = max(len(days) - sum(1 for flag in rest if flag), 0) * NORM
    return {
        "total": total,
        "best": max(minutes, default=0),
        "average": average,
        "met": met,
        "active": active_count,
        "equivalent": total / NORM,
        "streak": _streak(list(zip(days, minutes, rest)), today, current=(year, month) == (today.year, today.month)),
        "month_percent": _ratio_percent(total, month_norm),
        "day_percent": _ratio_percent(average, NORM),
        "regularity": _ratio_percent(met, active_count),
    }


def render_personal_dashboard(
    entries: dict[dt.date, DayEntry],
    year: int,
    month: int,
    today: dt.date,
    today_entry: DayEntry | None,
) -> bytes:
    days = _month_days(year, month)
    minutes: list[int] = []
    rest: list[bool] = []
    breakthrough: list[bool] = []
    for day in days:
        entry = entries.get(day)
        minutes.append(_minutes(entry.hours) if entry else 0)
        rest.append(bool(entry.is_rest) if entry else False)
        breakthrough.append(bool(entry.is_breakthrough) if entry else False)
    if today in entries:
        today_minutes = _minutes(entries[today].hours)
    elif today_entry is not None:
        today_minutes = _minutes(today_entry.hours)
    else:
        today_minutes = 0
    stats = _stats(days, minutes, rest, today, year, month)

    inner_h = H - PAD * 2 - GAP * 2
    today_h = inner_h * 0.20
    chart_h = inner_h * 0.55
    totals_h = _totals_layout()["height"]
    height = PAD + totals_h + GAP + chart_h + GAP + today_h + PAD
    fig = plt.figure(figsize=(W / 100, height / 100), dpi=100, facecolor=BG)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, W)
    ax.set_ylim(0, height)
    ax.axis("off")
    ax.autoscale(False)
    ax.add_patch(plt.Rectangle((0, 0), W, height, facecolor=BG, edgecolor="none", zorder=0))

    width = W - PAD * 2
    today_y = height - PAD - today_h
    chart_y = today_y - GAP - chart_h
    totals_y = PAD
    _today_block(ax, PAD, today_y, width, today_h, today, today_minutes)
    _chart_block(ax, PAD, chart_y, width, chart_h, days, minutes, rest, breakthrough, today, year, month)
    _totals_block(ax, PAD, totals_y, width, stats)

    ax.set_xlim(0, W)
    ax.set_ylim(0, height)
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=100, facecolor=fig.get_facecolor())
    plt.close(fig)
    buffer.seek(0)
    return buffer.read()


async def build_personal_dashboard(user_id: int, year: int, month: int) -> tuple[bytes, str]:
    today = today_local()
    entries = await get_month_entries(user_id, year, month)
    today_entry = None
    if (today.year, today.month) != (year, month):
        today_entry = await get_entry(user_id, today)
    png = await asyncio.to_thread(render_personal_dashboard, entries, year, month, today, today_entry)
    caption = f"📊 <b>{MONTH_NAMES[month]} {year}</b>"
    return png, caption


def verify_rules() -> None:
    assert calendar.monthrange(2026, 2)[1] == 28
    assert calendar.monthrange(2024, 2)[1] == 29
    assert calendar.monthrange(2026, 4)[1] == 30
    assert calendar.monthrange(2026, 12)[1] == 31
    assert _bar_color(239) == GRAY
    assert _bar_color(240) == ORANGE
    assert _bar_color(479) == ORANGE
    assert _bar_color(480) == GREEN
    assert _bar_color(481) == GREEN
    assert _percent(570) == 119
    assert _percent(720) == 150
    assert _active_average([0, 120, 0, 360]) == 240
    assert _active_average([]) == 0
    today = dt.date(2026, 12, 8)
    values = [(dt.date(2026, 12, day), 0, False) for day in range(1, 32)]
    values[4] = (dt.date(2026, 12, 5), 500, False)
    values[5] = (dt.date(2026, 12, 6), 500, False)
    values[6] = (dt.date(2026, 12, 7), 500, False)
    values[7] = (dt.date(2026, 12, 8), 100, False)
    assert _streak(values, today, current=True) == 3
    values[6] = (dt.date(2026, 12, 7), 0, True)
    assert _streak(values, today, current=True) == 2
    worked = [(dt.date(2026, 12, day), 0, False) for day in range(1, 9)]
    worked[4] = (dt.date(2026, 12, 5), 0, True)
    worked[5] = (dt.date(2026, 12, 6), 500, False)
    worked[6] = (dt.date(2026, 12, 7), 500, False)
    assert _streak(worked, today, current=True) == 2
    assert _active_average([0, 0, 120]) == 120
    assert round(_ratio_percent(2335, 31 * 480), 1) == 15.7
    assert _ratio_percent(292, 480) == 292 / 480 * 100
    assert _ratio_percent(0, 0) == 0
    assert max(31 - 1, 0) * 480 == 30 * 480
    assert _scale_top(0) == 12
    assert _scale_top(13 * 60) >= 14
