"""Дашборд Carbon: личные карточки и общий график по дням."""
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

from access import color_for, display_name_for, sort_users
from database import DayEntry, get_entry, get_month_entries, get_registered_users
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

# Имя, цвет, минуты, отдых, прорыв — по каждому дню месяца.
MemberSeries = tuple[str, str, list[int], list[bool], list[bool]]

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
    elif name == "check":
        circle(12, 12, 8.2)
        _stroke(ax, (x, y), size, [(7.5, 12.2), (10.6, 9.2), (16.6, 15.2)], color, sw)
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
    members: list[MemberSeries] | None = None,
) -> None:
    _card(ax, x, y, w, h)
    icon = 26
    _icon(ax, "bars", x + INSET, y + h - INSET - icon + 2, icon)
    _text(ax, x + INSET + icon + 12, y + h - INSET - icon / 2 + 2, "Прогресс по дням", 26, "semibold")
    _text(ax, x + w - INSET, y + h - INSET - icon / 2 + 2, f"{MONTH_NAMES[month]} {year}", 22, "medium", MUTED, ha="right")

    if members:
        peak = max((value for _name, _color, series, _rest, _mark in members for value in series), default=0)
    else:
        peak = max(minutes, default=0)
    top_hours = _scale_top(peak)
    legend_h = 96 if members else 52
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
    if members:
        _draw_member_days(
            ax,
            days,
            members,
            breakthrough,
            today,
            y_of,
            plot_left,
            plot_bottom,
            plot_top,
            y,
            legend_h,
            slot,
        )
        line_y = y + legend_h + 8
        ax.plot([x + INSET, x + w - INSET], [line_y, line_y], color=EDGE, linewidth=1.4, zorder=6)
        _names_line(ax, x, y + 50, w, members)
        _legend(ax, x, y, w, 46)
        return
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


def _member_time(
    ax, cx, tip, value, time_size, y_of, placed: list[tuple[float, float, float, float]], color: str
) -> None:
    label = _fmt_compact(value)
    text_w = _text_width(label, time_size, "semibold")
    time_px = time_size * 100 / 72
    bottom = tip + 8
    line = y_of(NORM)
    if value <= NORM and bottom < line + 6 and bottom + time_px > line - 4:
        bottom = line + 8
    for _ in range(8):
        hit = False
        for other_x, other_y, other_w, other_h in placed:
            if abs(cx - other_x) >= (text_w + other_w) / 2 + 4:
                continue
            if bottom < other_y + other_h + 3 and bottom + time_px > other_y - 3:
                bottom = other_y + other_h + 4
                hit = True
        if not hit:
            break
    placed.append((cx, bottom, text_w, time_px))
    _text(ax, cx, bottom, label, time_size, "semibold", color, ha="center", va="bottom")


def _draw_member_days(
    ax,
    days: list[dt.date],
    members: list[MemberSeries],
    breakthrough: list[bool],
    today: dt.date,
    y_of,
    plot_left: float,
    plot_bottom: float,
    plot_top: float,
    card_y: float,
    legend_h: float,
    slot: float,
) -> None:
    """Столбцы только тех, кто отметил день. Один человек занимает всю ширину дня."""
    date_size = 15
    badge_w = _text_width("31", date_size, "semibold") + 16
    badge_h = 24
    placed: list[tuple[float, float, float, float]] = []
    for index, day in enumerate(days):
        center = plot_left + slot * index + slot / 2
        future = day > today
        weekend = day.weekday() >= 5
        if day == today:
            wash_bottom = card_y + legend_h + 16
            _patch(
                ax,
                center - slot * 0.4,
                wash_bottom,
                slot * 0.8,
                plot_top - wash_bottom,
                14,
                (1, 1, 1, 0.045),
                z=3,
            )
        if not future:
            present: list[tuple[str, int, bool, bool]] = []
            for _name, color, series, rest, marks in members:
                value = series[index]
                is_rest = bool(rest[index])
                marked = bool(marks[index])
                if value > 0 or is_rest or marked:
                    present.append((color, value, is_rest, marked))
            count = len(present)
            if count:
                span = slot * 0.86
                gap = 6.0 if count > 1 else 0.0
                bar_w = (span - gap * (count - 1)) / count
                radius = min(max(bar_w * 0.15, 2.0), 8.0)
                start = center - span / 2
                time_size = 15 if count == 1 else (12 if count == 2 else 11)
                for offset, (person, value, is_rest, marked) in enumerate(present):
                    left = start + offset * (bar_w + gap)
                    if is_rest:
                        _patch(
                            ax,
                            left,
                            plot_bottom,
                            bar_w,
                            y_of(NORM) - plot_bottom,
                            radius,
                            (0, 0, 0, 0),
                            GOLD if marked else person,
                            lw=2.4,
                            z=6,
                        )
                    if value > 0:
                        tip = y_of(value)
                        edge = GOLD if marked else "none"
                        width = 2.2 if marked else 0
                        if value > NORM:
                            extra = max(tip - y_of(NORM), 8)
                            tip = y_of(NORM) + extra
                            _patch(
                                ax, left, plot_bottom, bar_w, y_of(NORM) - plot_bottom,
                                radius, GREEN, edge, lw=width, z=7, top=False, bottom=True,
                            )
                            _patch(
                                ax, left, y_of(NORM), bar_w, extra,
                                radius, PURPLE, edge, lw=width, z=7, top=True, bottom=False,
                            )
                        else:
                            _patch(
                                ax, left, plot_bottom, bar_w, tip - plot_bottom,
                                radius, _bar_color(value), edge, lw=width, z=7,
                            )
                        _member_time(ax, left + bar_w / 2, tip, value, time_size, y_of, placed, person)
                    elif marked and not is_rest:
                        _patch(
                            ax,
                            left,
                            plot_bottom,
                            bar_w,
                            16,
                            radius,
                            (0, 0, 0, 0),
                            GOLD,
                            lw=2.2,
                            z=7,
                        )
        number_y = plot_bottom - 24
        if breakthrough[index]:
            _patch(ax, center - badge_w / 2, number_y - badge_h / 2, badge_w, badge_h, 8, GOLD, z=8)
            _text(ax, center, number_y, str(day.day), date_size, "semibold", BG, ha="center")
            _text(ax, center, plot_bottom - 46, WEEK_SHORT[day.weekday()], 13, "regular", GOLD, ha="center")
        else:
            number_color = WEEKEND if weekend else (FUTURE if future else INK)
            week_color = WEEKEND if weekend else (FUTURE if future else MUTED)
            _text(ax, center, number_y, str(day.day), date_size, "semibold", number_color, ha="center")
            _text(ax, center, plot_bottom - 46, WEEK_SHORT[day.weekday()], 13, "regular", week_color, ha="center")


def _names_line(ax, x, y, w, members: list[MemberSeries]) -> None:
    size = 16
    items = [(name, color) for name, color, _series, _rest, _marks in members]
    widths = [16 + 10 + _text_width(name, size, "medium") for name, _color in items]
    gap = 36
    total = sum(widths) + gap * (len(widths) - 1 if len(widths) > 1 else 0)
    cursor = x + (w - total) / 2
    for (name, color), width in zip(items, widths):
        ax.add_patch(Circle((cursor + 7, y), 7, facecolor=color, edgecolor="none", zorder=7))
        _text(ax, cursor + 20, y, name, size, "medium", INK)
        cursor += width + gap


def _people_legend(ax, x, y, w, h, members: list[MemberSeries]) -> None:
    size = 18
    names = [name for name, _color, _series, _rest, _marks in members]
    widths = [14 + 12 + _text_width(name, size, "medium") for name in names]
    gap = 40
    total = sum(widths) + gap * (len(widths) - 1 if widths else 0)
    limit = w - INSET * 2
    if len(widths) > 1 and total > limit:
        gap = max(12, (limit - sum(widths)) / (len(widths) - 1))
        total = sum(widths) + gap * (len(widths) - 1)
    cursor = x + (w - total) / 2
    cy = y + h / 2 + 2
    for (name, color, _series, _rest, _marks), width in zip(members, widths):
        ax.add_patch(Circle((cursor + 7, cy), 7, facecolor=color, edgecolor="none", zorder=7))
        _text(ax, cursor + 26, cy, name, size, "medium", INK)
        cursor += width + gap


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


def _active_phrase(count: int) -> str:
    remainder = abs(count) % 100
    if 11 <= remainder <= 14:
        return f"{count} активных дней"
    last = remainder % 10
    if last == 1:
        return f"{count} активный день"
    if last in (2, 3, 4):
        return f"{count} активных дня"
    return f"{count} активных дней"


def _totals_layout() -> dict[str, float]:
    title, name, value, note = 26, 20, 44, 18
    icon, pill_h = 26, 48
    pad_top, pad_bottom = 18, 18
    gap_head, gap_rule, gap_name, gap_value, gap_pills = 12, 16, 10, 12, 20
    note_c = pad_bottom + pill_h + gap_pills + _font_px(note) / 2
    value_c = note_c + _font_px(note) / 2 + gap_value + _font_px(value) / 2
    name_c = value_c + _font_px(value) / 2 + gap_name + _font_px(name) / 2
    rule = name_c + _font_px(name) / 2 + gap_rule
    head_c = rule + gap_head + icon / 2
    height = head_c + icon / 2 + pad_top
    return {
        "height": height,
        "title": title,
        "name": name,
        "value": value,
        "note": note,
        "icon": icon,
        "pill_h": pill_h,
        "name_c": name_c,
        "value_c": value_c,
        "note_c": note_c,
        "rule": rule,
        "head_c": head_c,
        "pad_bottom": pad_bottom,
        "gap_pills": gap_pills,
    }


def _pill_width(label: str) -> float:
    return 16 + 22 + 8 + _text_width(label, 17, "medium") + 18


def _pill(ax, x: float, y: float, w: float, h: float, icon: str, label: str) -> None:
    _patch(ax, x, y, w, h, h / 2, "#25282D", "#40434A", lw=1.6, z=5)
    icon_size = 22
    _icon(ax, icon, x + 16, y + (h - icon_size) / 2, icon_size, "#D1D5DB")
    _text(ax, x + 16 + icon_size + 8, y + h / 2, label, 17, "medium", "#D1D5DB")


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
    pill_top = y + layout["pad_bottom"] + layout["pill_h"]
    divider_bottom = pill_top + 16
    divider_top = rule - 16
    for shift in (w / 3, 2 * w / 3):
        ax.plot(
            [x + shift, x + shift],
            [divider_bottom, divider_top],
            color=EDGE,
            linewidth=1.5,
            zorder=4,
            solid_capstyle="round",
        )
    best = _fmt(stats["best"]) if stats["best"] else "0ч"
    columns = (
        ("Всего за месяц", _fmt(stats["total"]) if stats["total"] else "0ч", _active_phrase(stats["active"])),
        ("Среднее в день", _fmt(stats["average"]) if stats["average"] else "0ч", f"Рекорд: {best}"),
        (
            "Дней с нормой 8ч",
            f"{stats['met']} из {stats['active']}",
            f"Серия нормы: {stats['streak']} {_days_word(stats['streak'])}",
        ),
    )
    col_w = w / 3
    for index, (name, value, note) in enumerate(columns):
        cx = x + col_w * index + col_w / 2
        _text(ax, cx, y + layout["name_c"], name, layout["name"], "medium", MUTED, ha="center")
        _text(ax, cx, y + layout["value_c"], value, layout["value"], "bold", ha="center")
        _text(ax, cx, y + layout["note_c"], note, layout["note"], "medium", MUTED, ha="center")
    pills = (
        ("calendar", _active_phrase(stats["active"])),
        ("trophy", f"Рекорд {best}"),
        ("check", f"{stats['met']} {_days_word(stats['met'])} с нормой"),
        ("flame", f"Серия {stats['streak']} {_days_word(stats['streak'])}"),
    )
    gap = 16
    widths = [_pill_width(label) for _icon_name, label in pills]
    total = sum(widths) + gap * (len(pills) - 1)
    cursor = x + (w - total) / 2
    pill_y = y + layout["pad_bottom"]
    for (icon_name, label), pill_w in zip(pills, widths):
        _pill(ax, cursor, pill_y, pill_w, layout["pill_h"], icon_name, label)
        cursor += pill_w + gap
    return height


def _ratio_percent(part: float, whole: float) -> float:
    if whole <= 0:
        return 0.0
    return part / whole * 100


def _combined_stats(members: list[MemberSeries], days: list[dt.date], today: dt.date, year: int, month: int) -> dict:
    """Итоги общего графика: сумма дней всех участников."""
    pooled_days: list[dt.date] = []
    pooled_minutes: list[int] = []
    pooled_rest: list[bool] = []
    streaks: list[int] = []
    current = (year, month) == (today.year, today.month)
    for _name, _color, minutes, rest, _marks in members:
        pooled_days.extend(days)
        pooled_minutes.extend(minutes)
        pooled_rest.extend(rest)
        streaks.append(_streak(list(zip(days, minutes, rest)), today, current=current))
    stats = _stats(pooled_days, pooled_minutes, pooled_rest, today, year, month)
    stats["streak"] = max(streaks, default=0)
    return stats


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
    members: list[MemberSeries] | None = None,
    team_totals: bool = False,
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
    if team_totals and members:
        stats = _combined_stats(members, days, today, year, month)
    else:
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
    _chart_block(
        ax,
        PAD,
        chart_y,
        width,
        chart_h,
        days,
        minutes,
        rest,
        breakthrough,
        today,
        year,
        month,
        members,
    )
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


def _series(days: list[dt.date], entries: dict[dt.date, DayEntry]) -> tuple[list[int], list[bool], list[bool]]:
    minutes: list[int] = []
    rest: list[bool] = []
    breakthrough: list[bool] = []
    for day in days:
        entry = entries.get(day)
        minutes.append(_minutes(entry.hours) if entry else 0)
        rest.append(bool(entry.is_rest) if entry else False)
        breakthrough.append(bool(entry.is_breakthrough) if entry else False)
    return minutes, rest, breakthrough


async def build_shared_dashboard(user_id: int, year: int, month: int) -> tuple[bytes, str]:
    """Сегодня — свои, столбцы и итоги месяца — все участники."""
    today = today_local()
    users = await get_registered_users()
    if not any(uid == user_id for uid, _name in users):
        users = sort_users([*users, (user_id, display_name_for(user_id, "Я"))])
    days = _month_days(year, month)
    members: list[MemberSeries] = []
    viewer_entries: dict[dt.date, DayEntry] = {}
    for index, (uid, stored_name) in enumerate(users):
        entries = await get_month_entries(uid, year, month)
        if uid == user_id:
            viewer_entries = entries
        minutes, rest, breakthrough = _series(days, entries)
        members.append((display_name_for(uid, stored_name), color_for(uid, index), minutes, rest, breakthrough))
    today_entry = None
    if (today.year, today.month) != (year, month):
        today_entry = await get_entry(user_id, today)
    png = await asyncio.to_thread(
        render_personal_dashboard,
        viewer_entries,
        year,
        month,
        today,
        today_entry,
        members,
        True,
    )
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
