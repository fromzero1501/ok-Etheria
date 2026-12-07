"""画面有没有变：全项目唯一判据。

1/8 采样的灰度均值差 ≥ FRAME_CHANGE_MIN_DIFF 就算换了画面；取不到帧、形状不同一律算「变了」，
不让调用方靠猜放弃（「不知道」被当成「没变」，会让脚本在一个已经变了的页面上补按第二次）。

出处：YES-BD2 src/utils/screen_unchanged.py。抽出来是为了让 press_confirm / press_next /
frozen_screen / recovery 共用同一把尺，而不是各自写一个阈值。
"""

import numpy as np

# 1/8 灰度缩略的均值差阈值
FRAME_CHANGE_MIN_DIFF = 8.0


def small_screen(frame):
    """1/8 采样的灰度图；没有画面时返回 None。"""
    if frame is None or getattr(frame, 'size', 0) == 0 or getattr(frame, 'ndim', 0) < 2:
        return None
    if frame.ndim == 2:
        return frame[::8, ::8].astype(np.float32)
    return frame[::8, ::8, :3].mean(axis=2)


def screen_changed(before, after):
    """after 是不是另一屏画面。不知道（缺帧/尺寸不同）一律算「变了」。"""
    if before is None or after is None or before.shape != after.shape:
        return True
    return float(np.abs(before - after).mean()) >= FRAME_CHANGE_MIN_DIFF
