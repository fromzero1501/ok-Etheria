"""「这是不是主界面」的补充证据：亮度与白标签。

OCR 判据（底部导航两组各命中一个）已经是主判据，这里只提供两条**便宜的旁证**，
用来在 OCR 抖动时缩小误判，或在页面被压暗/过曝时提示「这帧不可信」：

1. `left_column_whiteness()`：主界面左侧竖排白标签（菜单名）在整屏里只占几个百分点，
   所以要用 **p99** 而不是 p95 —— p95 会被壁纸吃掉（YES-BD2 实测：白标签占 4–6%）。
2. `screen_whitest()` / `relative_to_whitest()`：屏幕最白处的亮度。HDR、滤镜、显卡色彩配置
   会把整屏压灰或提亮，判据里写死的绝对亮度会漂；按「最白处」归一再比，才跨机器可比。

约束（重要）：**阈值必须来自采样**。这里只给算法与默认的「明显异常」边界，默认不参与判定；
真机采样到手后，把 `dimmed()` 的 p95 传进来再用。
"""

import numpy as np

# 整帧压暗的粗判：p95 低于它基本可以认为画面被遮罩盖住（不是正常游戏画面）
DIMMED_P95_DEFAULT = 185.0
# 屏幕最白的下限：低于它说明这帧几乎没有高光（黑屏/过场/截图失败）
WHITEST_MIN = 90.0
# 「白」的判定线
WHITE_SEEN = 235


def _gray(frame):
    if frame is None or getattr(frame, 'size', 0) == 0 or getattr(frame, 'ndim', 0) < 2:
        return None
    return frame if frame.ndim == 2 else frame[:, :, :3].mean(axis=2)


def p_of(frame, percent):
    gray = _gray(frame)
    if gray is None:
        return None
    return float(np.percentile(gray, percent))


def left_column_whiteness(frame, area):
    """左列区域里「白」像素的占比（0–1）；取不到返回 None。"""
    gray = _gray(frame)
    if gray is None:
        return None
    height, width = gray.shape[:2]
    x1, y1, x2, y2 = area
    crop = gray[int(y1 * height):int(y2 * height), int(x1 * width):int(x2 * width)]
    if crop.size == 0:
        return None
    return float((crop >= WHITE_SEEN).mean())


def screen_whitest(frame, step=2):
    """屏幕最白处（每 step 个像素采一次）；取不到返回 None。"""
    gray = _gray(frame)
    if gray is None:
        return None
    sample = gray[::step, ::step]
    if sample.size == 0:
        return None
    return float(sample.max())


def relative_to_whitest(frame, whitest=None, floor=WHITEST_MIN):
    """按屏上最白处归一后的亮度（0–1）；太暗（< floor）返回 None，表示这帧不可信。"""
    whitest = screen_whitest(frame) if whitest is None else whitest
    gray = _gray(frame)
    if whitest is None or gray is None or whitest < floor:
        return None
    return gray / whitest


def dimmed(frame, p95=None):
    """整帧像不像被遮罩压暗了。"""
    value = p_of(frame, 95)
    if value is None:
        return False
    return value < (DIMMED_P95_DEFAULT if p95 is None else float(p95))


def nav_hits(names, groups):
    """每组关键词命中几个（每组只算命中/未命中）。"""
    names = list(names or [])
    return [1 if any(word in name for word in group for name in names) else 0 for group in groups]


def looks_like_home(nav_groups_hit, required=2, whiteness=None, whiteness_min=None):
    """综合判断：导航命中数够 + （可选）白标签/亮度旁证。

    白标签旁证只有在 `whiteness_min` 给定时才参与（阈值必须来自采样）。
    """
    if nav_groups_hit < required:
        return False
    if whiteness_min is None or whiteness is None:
        return True
    return whiteness >= float(whiteness_min)
