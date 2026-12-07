"""小框读空 → 加边 + 放大，再读一次。

为什么不是「把阈值调低」：阈值低会把别的字也认成目标，判据就从「读到了」变成「随便读到了」。
为什么不是「区域一次开很大」：区域开大会串味（旁边的标题、聊天栏），也会把 OCR 拖慢一倍。

这里的做法是「读不到才付第二次钱」：
1. 先用调用方给的窄框读一次；
2. 空了就把框四边外扩（`ocr_size.GROW_RATIO`），同时把这块图放大到 2× / 3× 屏高再读；
3. 只接受「这次读到的文本」——放大后识别置信度通常更高，误读反而更少；
4. 同一个区域 1 秒内不重复重读（`REREAD_COOLDOWN_SECONDS`），防止每个判据都付两次 OCR。

出处：YES-BD2 src/utils/ocr_reread.py。判定逻辑抽成纯函数，便于单测。
"""

import time

from .ocr_size import GROW_RATIO, REREAD_COOLDOWN_SECONDS, REREAD_SCALES, grow_area

# 按区域缓存「上次重读时间」，避免每个判据都重读
_last_reread = {}


def reread_plan(area, screen_height, scales=REREAD_SCALES, grow=GROW_RATIO):
    """返回 [(放宽后的区域, 目标高度), ...]；screen_height 为 0 时不做放大。"""
    if not area:
        return []
    plan = []
    wider = grow_area(area, grow)
    for scale in scales:
        height = int(screen_height * float(scale)) if screen_height else 0
        plan.append((wider, height))
    return plan


def cooled(area, now=None, cooldown=REREAD_COOLDOWN_SECONDS):
    """这个区域现在允许重读吗（读一次就登记）。"""
    now = time.monotonic() if now is None else now
    key = tuple(round(float(v), 3) for v in area)
    last = _last_reread.get(key)
    if last is not None and (now - last) < cooldown:
        return False
    _last_reread[key] = now
    return True


def reset():
    """测试用 / 换页后想立刻允许重读。"""
    _last_reread.clear()
