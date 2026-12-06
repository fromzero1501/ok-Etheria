"""参照 YES-BD2 的样式层：颜色令牌、尺寸令牌、形状令牌与全局样式表。

来源：``YES-BD2-main/src/ui/shell/theme.py``（476 行）。这里只搬**样式相关**的
部分，业务（跑商、跑图、塔洛斯…）一律不取：

* ``LIGHT`` / ``DARK`` 两套色板（淡紫 / 深色），键名与原项目完全一致；
* ``SIZES`` / ``SHAPES`` 两套几何令牌；
* ``style_sheet()`` 那份全局 QSS —— 靠**属性选择器**驱动（``QLabel[role="h1"]``、
  ``QPushButton[kind="primary"]``、``QFrame[card="true"]`` …），所以控件只要打上
  同名属性就能拿到样式，不用逐个 setStyleSheet；
* ``BOLD_MIN_PX = 20`` 那条铁律：中文 20px 以下不加粗（笔画会糊）。

与原项目唯一的差别是暗色判定：那边用 ``qfluentwidgets.isDarkTheme()``，本项目
没有那个依赖，改读 ok-script kit 的窗口 token 亮度。
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont

# 任务图标的分组（原项目用它给图标配彩色圆底；这里保留键名以便照抄样式）。
KINDS = ("claim", "fight", "grow", "trade", "week", "map", "plain")

_LAV = "#7467C4"
_LAV_SOFT = "#EFEDF6"


def _mix(colour: str, base: str, amount: float) -> str:
    """把 ``colour`` 以 ``amount`` 不透明度压在 ``base`` 上，返回 #RRGGBB。"""
    top, bottom = QColor(colour), QColor(base)
    mixed = QColor(
        round(bottom.red() + (top.red() - bottom.red()) * amount),
        round(bottom.green() + (top.green() - bottom.green()) * amount),
        round(bottom.blue() + (top.blue() - bottom.blue()) * amount),
    )
    return mixed.name().upper()


# 淡紫（原项目 2026-10-05 定稿的浅色主题）。
LIGHT = {
    "bg": "#F4F3F9",
    # 侧栏是浮在底色上的圆角面板（由侧栏自己绘制）
    "side": "#EEECF6",
    "side_line": "transparent",
    "card": "#FFFFFF",
    # 卡片靠投影浮起，不描边
    "card_line": "#FFFFFF",
    "inset": "#F6F5FA",
    "line": "#EEECF6",
    "line2": "#DEDBEA",
    "track": "#EEECF6",
    # 凹槽：开关轨道、选项行、键帽；拇指浮起；用发丝线代替描边
    "well": "#ECEAF3",
    "well2": "#DCD9E8",
    "raised": "#FFFFFF",
    "knob": "#FFFFFF",
    "fill": "#ECEAF3",
    "fill_hover": "#DCD9E8",
    # 提示气泡：深底浅字
    "inverse": "#1F1D29",
    "on_inverse": "#F4F3F9",
    "hair": _mix("#1F1D29", "#FFFFFF", 0.08),
    "hair2": _mix("#1F1D29", "#FFFFFF", 0.16),
    "ink": "#1F1D29",
    "ink2": "#4A4759",
    "ink3": "#5C596B",
    "primary": _LAV,
    "primary_hover": "#675AB5",
    "on_primary": "#FFFFFF",
    "ghost_ink": "#5B4FB0",
    "ghost_line": "#DEDBEA",
    "accent": _LAV,
    "accent_soft": _LAV_SOFT,
    "on_accent": "#FFFFFF",
    "run": _LAV,
    "run_bar": _LAV,
    # 偏冷的绿与灰玫瑰：更亮的颜色在紫色旁边会跳出来
    "ok": "#2E7A70",
    "ok_soft": "#E4F1EF",
    "warn": "#B98012",
    "warn_soft": "#FAF0D7",
    "bad": "#D4788C",
    "bad_soft": "#FAEBEF",
    "skip": "#C9C5D8",
    "done_line": "#FFFFFF",
    "shot": "#1B1A26",
    "shadow": "#4A3F8C",
    # 侧栏：圆描边图标；选中项是白胶囊，图标圆填紫
    "nav_icon": "#4F4B60",
    "nav_on": "#FFFFFF",
    "nav_on_line": "transparent",
    "nav_on_ink": "#1F1D29",
    "nav_on_icon": "#FFFFFF",
    "nav_on_circle": _LAV,
    "ring": "#DEDBEA",
    # 侧栏右侧的计数是小软筹码
    "badge": _LAV_SOFT,
    "badge_ink": "#5C596B",
    "badge_on": _LAV_SOFT,
    "badge_on_ink": "#5B4FB0",
    "badge_run": _LAV_SOFT,
    "badge_run_ink": _LAV,
    "badge_ok": "#E4F1EF",
    "badge_must": "#FAEBEF",
    "badge_must_ink": "#BF5F78",
    "box": "#FFFFFF",
    "box_line": "#FFFFFF",
    "row_on": _LAV_SOFT,
    "row_on_bar": "transparent",
    "pill": "#F1EFF7",
    "pill_line": "#F1EFF7",
    "pill_run": _LAV_SOFT,
    "pill_run_ink": _LAV,
    "tag": _LAV_SOFT,
    "tag_ink": _LAV,
    "dish_on_line": "transparent",
    "dish_badge": _LAV,
    "dish_badge_ink": "#FFFFFF",
    "map_done": _LAV,
    "today": _LAV_SOFT,
    "today_ink": _LAV,
    "pick": _LAV,
    "pick_bg": _LAV_SOFT,
    "slime_yellow": "#D9A521",
    "slime_blue": "#4C8FD6",
    "slime_red": "#D2605C",
    **{f"kind_{kind}": _LAV for kind in KINDS},
    **{f"kind_{kind}_bg": _LAV_SOFT for kind in KINDS},
}

# 深色：同一套观感，底色换成紫黑，卡片略浅，选中与按钮仍用紫。
_NIGHT = "#7467C4"
_NIGHT_CARD = "#23222E"
_NIGHT_SOFT = "#2C2A3B"

DARK = {
    "bg": "#16151D",
    "side": "#2B2A37",
    "side_line": "transparent",
    "card": _NIGHT_CARD,
    "card_line": _NIGHT_CARD,
    "inset": "#1E1D27",
    "line": "#2B2A37",
    "line2": "#383646",
    "track": "#2B2A37",
    "well": "#1A1922",
    "well2": "#3A3849",
    "raised": "#3A3849",
    "knob": "#FFFFFF",
    "fill": "#33313F",
    "fill_hover": "#3F3D4D",
    "inverse": "#ECEAF4",
    "on_inverse": "#1F1D29",
    "hair": _mix("#FFFFFF", _NIGHT_CARD, 0.08),
    "hair2": _mix("#FFFFFF", _NIGHT_CARD, 0.16),
    "ink": "#ECEAF4",
    "ink2": "#B5B2C4",
    "ink3": "#9B98AD",
    "primary": _NIGHT,
    "primary_hover": "#8A80D8",
    "on_primary": "#FFFFFF",
    "ghost_ink": "#B4ABF6",
    "ghost_line": "#383646",
    "accent": _NIGHT,
    "accent_soft": _NIGHT_SOFT,
    "on_accent": "#FFFFFF",
    "run": "#B4ABF6",
    "run_bar": _NIGHT,
    "ok": "#93CFC5",
    "ok_soft": "#1F3534",
    "warn": "#E3B04B",
    "warn_soft": _mix("#E3B04B", _NIGHT_CARD, 0.16),
    "bad": "#D4788C",
    "bad_soft": _mix("#D4788C", _NIGHT_CARD, 0.16),
    "skip": "#4C4A5B",
    "done_line": _NIGHT_CARD,
    "shot": "#0E0D13",
    "shadow": "#000000",
    "nav_icon": "#C6C3D5",
    "nav_on": _NIGHT_CARD,
    "nav_on_line": "transparent",
    "nav_on_ink": "#ECEAF4",
    "nav_on_icon": "#FFFFFF",
    "nav_on_circle": _NIGHT,
    "ring": "#383646",
    "badge": _NIGHT_SOFT,
    "badge_ink": "#9B98AD",
    "badge_on": _NIGHT_SOFT,
    "badge_on_ink": "#B4ABF6",
    "badge_run": _NIGHT_SOFT,
    "badge_run_ink": "#B4ABF6",
    "badge_ok": "#1F3534",
    "badge_must": _mix("#D4788C", _NIGHT_CARD, 0.18),
    "badge_must_ink": "#E597A8",
    "box": _NIGHT_CARD,
    "box_line": _NIGHT_CARD,
    "row_on": _NIGHT_SOFT,
    "row_on_bar": "transparent",
    "pill": "#262532",
    "pill_line": "#262532",
    "pill_run": _NIGHT_SOFT,
    "pill_run_ink": "#B4ABF6",
    "tag": _NIGHT_SOFT,
    "tag_ink": "#B4ABF6",
    "dish_on_line": "transparent",
    "dish_badge": _NIGHT,
    "dish_badge_ink": "#FFFFFF",
    "map_done": _NIGHT,
    "today": _NIGHT_SOFT,
    "today_ink": "#B4ABF6",
    "pick": _NIGHT,
    "pick_bg": _NIGHT_SOFT,
    "slime_yellow": "#E3B04B",
    "slime_blue": "#6BA6E6",
    "slime_red": "#E07B77",
    **{f"kind_{kind}": "#9A8FEA" for kind in KINDS},
    **{f"kind_{kind}_bg": _NIGHT_SOFT for kind in KINDS},
}

# 一套设计语言：并排的控件共用高度（sm 28 / md 32 / lg 38），凡是用手按的
# 都是全圆，装内容的用卡片圆角，小方块用 8px 圆角；间距走 4px 栅格。
SIZES = {
    "control_sm": 28,
    "control_md": 32,
    "control_lg": 38,
    "corner_small": 8,
    "check": 22,
    "toggle_w": 44,
    "toggle_h": 26,
    "toggle_sm_w": 36,
    "toggle_sm_h": 22,
    "slider_track": 6,
    "slider_knob": 18,
    "gap_xs": 4,
    "gap_sm": 8,
    "gap_md": 12,
    "gap_lg": 16,
    "text_xs": 11,
    "text_sm": 12,
    "text_md": 13,
    "text_lg": 14,
}

SHAPES = {
    "card": 20,
    "button": 0,
    "inset": 14,
    "scale": 2.6,
    "round_icons": True,
    "side_inset": 10,
    # 卡片投影的总不透明度，分摊在各层上
    "shadow": 0.11,
}


def size(name: str) -> int:
    return SIZES[name]


def shape(name: str):
    return SHAPES[name]


def radius() -> int:
    """卡片与带框盒子的圆角。"""
    return int(shape("card"))


def corner(base: float, cap: float | None = None) -> float:
    value = base * float(shape("scale"))
    return min(value, cap) if cap is not None else value


def seg_item_radius(height: float) -> float:
    """分段控件里选中项的圆角（与样式表一致）。"""
    return min(13.0, height / 2) if shape("button") == 0 else 4.0


def is_dark() -> bool:
    """当前是否深色：读 ok-script kit 的窗口 token 亮度，没有就按浅色。"""
    try:
        from ok.ui.qt.kit import theme as kit_theme

        return QColor(kit_theme.tokens()["window"]).lightness() < 128
    except Exception:
        return False


def tokens() -> dict:
    return DARK if is_dark() else LIGHT


def color(name: str, alpha: float | None = None) -> QColor:
    value = QColor(tokens()[name])
    if alpha is not None:
        value.setAlphaF(max(0.0, min(1.0, alpha)))
    return value


def rgba(name: str, alpha: float) -> str:
    value = QColor(tokens()[name])
    return f"rgba({value.red()},{value.green()},{value.blue()},{alpha:.3f})"


def kind_colours(kind: str) -> tuple[QColor, QColor]:
    """某一类任务的图标色与圆底色（未知类别按 plain 处理）。"""
    if kind not in KINDS:
        kind = "plain"
    return color(f"kind_{kind}"), color(f"kind_{kind}_bg")


# 中文到这个尺寸以下不加粗，否则笔画会粘连。
BOLD_MIN_PX = 20


def body_weight() -> QFont.Weight:
    return QFont.Weight.Normal


def strong(font: QFont, digits: bool = False) -> QFont:
    """在可读的范围内加粗：从 ``BOLD_MIN_PX`` 起，或者纯数字/拉丁字符。"""
    size_px = font.pixelSize()
    if size_px <= 0:
        size_px = round(font.pointSizeF() * 96 / 72)
    font.setBold(digits or size_px >= BOLD_MIN_PX)
    return font


def body_font(base: QFont) -> QFont:
    font = QFont(base)
    font.setWeight(body_weight())
    return font


def style_sheet() -> str:
    """侧栏与所有页面共用的那份样式表（与参照项目逐行对齐）。"""
    t = tokens()
    z = SIZES
    inset = int(shape("inset"))
    pill = shape("button") == 0
    # 淡紫里的胶囊按钮：圆角取各自高度的一半
    button, button_lg, button_sm = (16, 19, 14) if pill else (shape("button"),) * 3
    seg, seg_item = (16, 13) if pill else (shape("button"), 4)
    side_bg = "transparent" if shape("side_inset") else t["side"]
    body_weight_css = " font-weight: 400;"
    secondary = (
        f"background: {t['fill']}; color: {t['ink']}; border: none;"
        if pill
        else f"background: {t['card']}; color: {t['ink']}; border: 1px solid {t['line2']};"
    )
    return f"""
QWidget#shellPage, QWidget#shellView {{ background: {t["bg"]}; }}
QAbstractScrollArea[shell="true"] {{ background: {t["bg"]}; border: none; }}
QWidget#shellSide {{ background: {side_bg}; border-right: 1px solid {t["side_line"]}; }}
QLabel {{ color: {t["ink"]}; background: transparent;{body_weight_css} }}
QLabel[role="h1"] {{ font-size: 23px; font-weight: 700; }}
QLabel[role="h2"] {{ font-size: 15px; }}
QLabel[role="h3"] {{ font-size: 14px; }}
QLabel[role="sub"] {{ color: {t["ink2"]}; font-size: 13px; }}
QLabel[role="muted"] {{ color: {t["ink3"]}; font-size: 12px; }}
QLabel[role="muted"][tone="bad"] {{ color: {t["badge_must_ink"]}; }}
QLabel[role="eyebrow"] {{ color: {t["ink3"]}; font-size: 12px; }}
QLabel[role="guide"] {{ font-size: 16px; }}
QLabel[role="guide_note"] {{ color: {t["ink2"]}; font-size: 15px; }}
QLabel[role="card_title"] {{ font-size: 17px; }}
QLabel[role="card_desc"] {{ color: {t["ink2"]}; font-size: 13px; }}
QLabel[role="pill"][tone="must"] {{ color: {t["badge_must_ink"]}; background: {t["badge_must"]}; border-color: {t["badge_must"]}; }}
QLabel[role="big"] {{ font-size: 26px; font-weight: 700; }}
QLabel[role="huge"] {{ font-size: 30px; font-weight: 700; }}
QLabel[role="big"][tone="ok"] {{ color: {t["ok"]}; }}
QLabel[role="big"][tone="bad"] {{ color: {t["bad"]}; }}
QLabel[role="big"][tone="warn"] {{ color: {t["warn"]}; }}
QLabel[role="big"][tone="run"] {{ color: {t["run"]}; }}
QLabel[role="ok"] {{ color: {t["ok"]}; }}
QLabel[role="bad"] {{ color: {t["bad"]}; }}
QLabel[role="warn"] {{ color: {t["warn"]}; }}
QLabel[role="done_time"] {{ color: {t["ok"]}; font-size: 12px; }}
QLabel#tile_done_time {{ color: {t["ok"]}; font-size: 12px; font-weight: 500; }}
QLabel[role="pill"] {{ color: {t["ink2"]}; background: {t["pill"]}; border: 1px solid {t["pill_line"]};
    border-radius: 11px; padding: 2px 10px; font-size: 12px; }}
QLabel[role="pill"][tone="ok"] {{ color: {t["ok"]}; background: {t["ok_soft"]}; border-color: {t["ok_soft"]}; }}
QLabel[role="pill"][tone="run"] {{ color: {t["pill_run_ink"]}; background: {t["pill_run"]}; border-color: {t["pill_run"]}; }}
QLabel[role="pill"][tone="warn"] {{ color: {t["warn"]}; background: {t["warn_soft"]}; border-color: {t["warn_soft"]}; }}
QLabel[role="pill"][tone="bad"] {{ color: {t["bad"]}; background: {t["bad_soft"]}; border-color: {t["bad_soft"]}; }}
QLabel[role="pill"][tone="ok"], QLabel[role="pill"][tone="run"], QLabel[role="pill"][tone="warn"],
QLabel[role="pill"][tone="bad"] {{ padding-left: 20px; }}
QFrame[alert="warn"] {{ background: {t["warn_soft"]}; border: none; border-radius: {inset}px; }}
QFrame[alert="bad"] {{ background: {t["bad_soft"]}; border: none; border-radius: {inset}px; }}
QFrame[alert="ok"] {{ background: {t["ok_soft"]}; border: none; border-radius: {inset}px; }}
QFrame[alert="info"] {{ background: {t["accent_soft"]}; border: none; border-radius: {inset}px; }}
QLabel[role="tag"] {{ color: {t["tag_ink"]}; background: {t["tag"]}; border-radius: 3px;
    padding: 0px 5px; font-size: 11px; }}

QFrame[card="true"] {{ background: transparent; border: none; }}
QFrame[box="true"] {{ background: {t["box"]}; border: 1px solid {t["box_line"]}; border-radius: {inset}px; }}
QFrame[inset="true"] {{ background: {t["inset"]}; border: none; border-radius: {inset}px; }}
QFrame[inset="true"][outlined="true"] {{ border: 1px solid transparent; }}
QFrame[inset="true"][outlined="true"][bad="true"] {{ border: 1px solid {t["bad"]}; }}
QFrame[sep="true"] {{ background: {t["line"]}; border: none; max-height: 1px; min-height: 1px; }}

QPushButton {{ font-size: {z["text_md"]}px; border-radius: {button}px; min-height: {z["control_md"]}px;
    max-height: {z["control_md"]}px;
    padding: 0px 14px; }}
QPushButton[kind="primary"] {{ background: {t["primary"]}; color: {t["on_primary"]}; border: none; }}
QPushButton[kind="primary"]:hover {{ background: {t["primary_hover"]}; }}
QPushButton[kind="primary"]:disabled {{ background: {t["line2"]}; color: {t["ink3"]}; }}
QPushButton[kind="secondary"] {{ {secondary} }}
QPushButton[kind="secondary"]:hover {{ background: {t["fill_hover"] if pill else t["inset"]}; }}
QPushButton[kind="secondary"]:disabled {{ color: {t["ink3"]}; }}
QPushButton[kind="ghost"] {{ background: {t["accent_soft"] if pill else "transparent"}; color: {t["ghost_ink"]};
    border: 1px solid {"transparent" if pill else t["ghost_line"]}; }}
QPushButton[kind="ghost"]:hover {{ background: {rgba("ink", 0.06)}; }}
QPushButton[kind="ghost"]:disabled {{ color: {t["ink3"]}; }}
QPushButton[kind="danger"] {{ background: {t["card"]}; color: {t["bad"]}; border: 1px solid {t["line2"]}; }}
QPushButton[kind="danger"]:hover {{ background: {t["bad_soft"]}; }}
QPushButton[kind="icon"] {{ background: transparent; border: 1px solid {t["line2"]}; padding: 0px;
    min-width: 32px; max-width: 32px; }}
QPushButton[kind="icon"]:hover {{ background: {rgba("ink", 0.06)}; }}
QPushButton[kind="flat"] {{ background: transparent; border: none; color: {t["ink2"]}; padding: 0px 6px; }}
QPushButton[kind="flat"]:hover {{ color: {t["ink"]}; }}
QPushButton[kind="chip"] {{ background: transparent; color: {t["ink2"]}; border: 1px solid transparent; padding: 0px 8px; }}
QPushButton[kind="chip"]:hover {{ background: {t["accent_soft"]}; color: {t["accent"]}; border: 1px solid {t["accent"]}; }}
QPushButton[size="lg"] {{ min-height: {z["control_lg"]}px; max-height: {z["control_lg"]}px; font-size: {z["text_lg"]}px; padding: 0px 18px;
    border-radius: {button_lg}px; }}
QPushButton[size="sm"] {{ min-height: {z["control_sm"]}px; max-height: {z["control_sm"]}px; font-size: {z["text_sm"]}px; padding: 0px 10px;
    border-radius: {button_sm}px; }}

QFrame[segmented="true"] {{ background: {t["well"]}; border: none; border-radius: {seg}px; }}
QPushButton[seg="true"] {{ background: transparent; color: {t["ink2"]}; border: none; border-radius: {seg_item}px;
    min-height: {z["control_md"] - 6}px; max-height: 999px; padding: 0px 12px; font-size: {z["text_sm"]}px; }}
QPushButton[seg="true"]:hover {{ color: {t["ink"]}; }}
QPushButton[seg="true"]:checked {{ background: transparent; color: {t["ink"]};
    border: 1px solid transparent; }}
QPushButton[seg="true"][segAccent="true"]:checked {{ color: {t["on_accent"]}; }}

QFrame[stepper="true"] {{ background: {t["well"]}; border: none; border-radius: {z["control_md"] // 2}px; }}
QPushButton[kind="stepper"] {{ background: transparent; border: none; padding: 0px;
    min-width: {z["control_md"] - 6}px; max-width: {z["control_md"] - 6}px; min-height: {z["control_md"] - 6}px;
    max-height: {z["control_md"] - 6}px; border-radius: {(z["control_md"] - 6) // 2}px; }}
QPushButton[kind="stepper"]:hover {{ background: {t["raised"]}; }}
QLineEdit#stepperEdit {{ background: transparent; border: none; color: {t["ink"]}; font-size: {z["text_lg"]}px;
    selection-background-color: {t["accent_soft"]}; selection-color: {t["ink"]}; }}
QPushButton[kind="select"] {{ background: {t["fill"]}; color: {t["ink"]}; border: none;
    padding: 0px 36px 0px 14px; text-align: left; }}
QPushButton[kind="select"]:hover {{ background: {t["fill_hover"]}; }}

QToolTip {{ color: {t["on_inverse"]}; background: {t["inverse"]}; border: none; border-radius: 8px;
    padding: 5px 9px; }}
"""
