"""相性图标识别：把「相性」行里的图标认成 火/水/草/光/暗。

做法是「模板匹配 + 颜色复核」：
1. 模板来自 `assets/attrs/*.png`（2026-12-03 从 1386x780 截图裁的 21x21 块），多尺度匹配；
2. 只靠形状会把 水 误认成 火（实测 0.911），所以匹配到之后还要看那块图标的色相是否对得上；
3. 形状分 ≥ 0.85 且色相落在该属性的区间内才算命中。

实测结果：皮耶娜=草+光、莎朗=火+水+草、光特谛听=水+草+暗、闪萝（仅能上阵同相性异格者）=无图标。
"""

import os

import cv2
import numpy as np

from src.utils.imgio import imread

ATTR_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        'assets', 'attrs')

ATTRS = ['火', '水', '草', '光', '暗']

# 每个属性的「允许色相」（OpenCV H 0–179）与上下浮动
HUE_RANGES = {
    '火': [(0, 14), (166, 180)],
    '水': [(90, 132)],
    '草': [(40, 95)],
    '光': [(15, 40)],
    '暗': [(128, 168)],
}
HUE_TOLERANCE = 6
SHAPE_THRESHOLD = 0.60  # 区域里只有相性图标、没有别的可混淆对象，形状分只用来定位；
                          # 属性由色相决定。0.85 时换分辨率会整块丢图标（见 2026-12-06 漏认「水」）。
SCALES = (0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15, 1.2)

_cache = {}


def load_templates():
    if _cache:
        return _cache
    for name in ATTRS:
        path = os.path.join(ATTR_DIR, name + '.png')
        image = imread(path)
        if image is None:
            continue
        _cache[name] = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return _cache


def hue_ok(attr, hue_values):
    if hue_values.size == 0:
        return False
    for low, high in HUE_RANGES.get(attr, []):
        low = max(0, low - HUE_TOLERANCE)
        high = min(180, high + HUE_TOLERANCE)
        if np.any((hue_values >= low) & (hue_values < high)):
            ratio = float(np.mean((hue_values >= low) & (hue_values < high)))
            if ratio >= 0.25:
                return True
    return False


def match_one(band_bgr, attr, template_gray):
    """在带子里找这个图标；返回 (分数, 位置) 或 (0, None)。"""
    gray = cv2.cvtColor(band_bgr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(band_bgr, cv2.COLOR_BGR2HSV)
    best = (0.0, None)
    for scale in SCALES:
        t = cv2.resize(template_gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        height, width = t.shape[:2]
        if min(height, width) < 6 or height >= gray.shape[0] or width >= gray.shape[1]:
            continue
        result = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
        score = float(result.max())
        if score < SHAPE_THRESHOLD or score <= best[0]:
            continue
        _, _, _, loc = cv2.minMaxLoc(result)
        x, y = loc
        patch_hsv = hsv[y:y + height, x:x + width]
        sat = patch_hsv[:, :, 1].astype(np.int16)
        bright = sat > 90
        hues = patch_hsv[:, :, 0][bright]
        if not hue_ok(attr, hues):
            continue
        best = (score, {'x': int(x), 'y': int(y), 'scale': scale, 'hue_ok': True})
    return best


def detect_attributes(band_bgr):
    """返回 (属性列表, 明细)。属性按固定顺序输出，便于日志比对。"""
    if band_bgr is None or band_bgr.size == 0:
        return [], []
    templates = load_templates()
    details = []
    for attr in ATTRS:
        template = templates.get(attr)
        if template is None:
            continue
        score, info = match_one(band_bgr, attr, template)
        if score:
            details.append({'attr': attr, 'score': round(score, 3), 'x': info['x'], 'scale': info['scale']})
    details = _drop_overlaps(details)
    found = {d['attr'] for d in details}
    return [a for a in ATTRS if a in found], details


OVERLAP_PX = 6


def _drop_overlaps(details):
    """同一个图标被两个模板都命中时，只留分高的那个。"""
    kept = []
    for item in sorted(details, key=lambda d: -d['score']):
        if any(abs(item['x'] - other['x']) <= OVERLAP_PX for other in kept):
            continue
        kept.append(item)
    return sorted(kept, key=lambda d: d['x'])


def cut_band(frame_bgr, label_box, pad_left=40, pad_right=140, pad_y=8):
    """按 OCR 标签框切出「标签 + 右侧图标」这条带子。

    pad_left 故意小：实测图标紧贴文字右端，而左侧的黄色 ⚠ 不能被算进去（它形状像 光）。
    """
    height, width = frame_bgr.shape[:2]
    x0 = max(0, int(label_box[0]) - pad_left)
    x1 = min(width, int(label_box[2]) + pad_right)
    y0 = max(0, int(label_box[1]) - pad_y)
    y1 = min(height, int(label_box[3]) + pad_y)
    return frame_bgr[y0:y1, x0:x1]
