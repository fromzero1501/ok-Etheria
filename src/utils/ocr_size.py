"""OCR 读之前把区域放多大：不缩，只放宽。

缩图会直接读错字：720 高时「戰鬥→戰門」「經營→經营」「地下祕密拍賣場→地下部密拍周場」
（YES-BD2 实测，所以那边 READ_HEIGHT 恒为 0）。我们这边同理——只把区域往外放，
让 OCR 自己按 det_limit_side_len 去缩，而不是我们先把字缩没了。
"""

# 预缩放高度：0 = 不缩（保持原分辨率）
READ_HEIGHT = 0

# 小框读空时，往外放宽多少（相对坐标的比例）
GROW_RATIO = 0.02
# 放大重读的倍率（相对当前屏高），按顺序试
REREAD_SCALES = (2.0, 3.0)
# 同一个区域两次重读之间的冷却，避免每次都多花一张图的推理时间
REREAD_COOLDOWN_SECONDS = 1.0


def grow_area(area, grow=GROW_RATIO):
    """把 (x1, y1, x2, y2) 四边各外扩 grow，并夹在 0–1 内。"""
    x1, y1, x2, y2 = area
    if isinstance(grow, (int, float)):
        grow = (grow, grow, grow, grow)
    left, top, right, bottom = grow
    return (max(0.0, x1 - left), max(0.0, y1 - top),
            min(1.0, x2 + right), min(1.0, y2 + bottom))
