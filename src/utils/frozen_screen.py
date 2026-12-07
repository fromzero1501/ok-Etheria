"""画面冻住了没有：卡住的第一手证据。

「它不动了」这件事不能靠调用方的判据推断（判据可能只是没读对），要有一条与业务无关的监视：

- 每隔一段时间取一帧，缩成 192×108 灰度，和上一帧比；
- 相邻两帧几乎没有像素在变（`CHANGED_PIXELS` / `PIXEL_DIFF`）→ 记为「静」；
- 连续静够 `FROZEN_SCREEN_SECONDS` → 判冻结；
- 但「加载中」不算冻结：右下角的加载环在转、屏幕上写「载入中」时，画面本来就几乎不变
  （转圈是局部小动画，缩略后差不到阈值），这时给加载预算，不判卡死；
- 另一种卡死是「按了却完全没反应」：同一位置连按 `INEFFECTIVE_PRESSES` 次画面还一模一样，
  也算冻结——这比等判据超时早得多。

出处：YES-BD2 src/utils/frozen_screen.py。这里保留阈值与三判据，去掉业务词表依赖，
「加载词」由调用方把整屏文本喂进来（`look(frame, texts=[...])`）。
"""

import time

import numpy as np

# 判「冻结」需要连续静止多久
FROZEN_SCREEN_SECONDS = 10.0
# 两次比较之间的最小间隔（比这更密的帧不比，省 CPU）
FROZEN_GAP_SECONDS = 5.0
# 比较用的缩略尺寸
THUMB_SIZE = (192, 108)
# 单像素差 ≥ 它算「变了」
PIXEL_DIFF = 6
# 一帧里至少这么多像素变了才算「画面在动」（4 个像素 = 一个 2×2 的小点，转圈够用）
CHANGED_PIXELS = 4
# 同一点连按几次都没反应 → 判冻结
INEFFECTIVE_PRESSES = 3
# 按了也没用：按完之后画面还得静止多久才算「按了无效」
PRESSED_STILL_SECONDS = 3 * FROZEN_SCREEN_SECONDS
PRESSED_STILL_MIN_PRESSES = 3

# 加载文案（简中 + 繁中 + 英文），由调用方把整屏文本传进来
LOADING_WORDS = ('nowloading', 'loading', '加载', '载入', '读取中', '连接中', '连线中', '通信中', '请稍候')
# 右下角加载环：命中它说明屏上正在转圈
LOADING_RING_ROI = (1770 / 1920, 930 / 1080, 1910 / 1920, 1070 / 1080)


def _thumb(frame):
    if frame is None or getattr(frame, 'size', 0) == 0 or getattr(frame, 'ndim', 0) < 2:
        return None
    height, width = frame.shape[:2]
    gray = frame if frame.ndim == 2 else frame[:, :, :3].mean(axis=2)
    target_w, target_h = THUMB_SIZE
    ys = np.linspace(0, height - 1, target_h).astype(int)
    xs = np.linspace(0, width - 1, target_w).astype(int)
    return gray[np.ix_(ys, xs)].astype(np.float32)


def changed_pixels(before, after, diff=PIXEL_DIFF):
    """两帧里有多少像素变化超过 diff；拿不到帧返回 None。"""
    if before is None or after is None or before.shape != after.shape:
        return None
    return int(np.count_nonzero(np.abs(before - after) >= diff))


def is_loading_text(texts):
    if not texts:
        return False
    joined = ' '.join(str(t).lower() for t in texts)
    return any(word in joined for word in LOADING_WORDS)


def loading_ring(frame):
    """右下角那块有没有在转的亮环（不需要 OCR）。"""
    if frame is None or getattr(frame, 'ndim', 0) < 3:
        return False
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = LOADING_RING_ROI
    crop = frame[int(y1 * height):int(y2 * height), int(x1 * width):int(x2 * width)]
    if crop.size == 0:
        return False
    gray = crop[:, :, :3].mean(axis=2)
    bright = float((gray > 120).mean())
    return bright > 0.05


class FrozenWatch:
    """画面冻结监视器。任务开跑时 new 一个，`look()` 每帧都调（很便宜）。"""

    def __init__(self, frozen_seconds=FROZEN_SCREEN_SECONDS, gap=FROZEN_GAP_SECONDS,
                 ineffective_presses=INEFFECTIVE_PRESSES):
        self.frozen_seconds = float(frozen_seconds)
        self.gap = float(gap)
        self.ineffective_presses = int(ineffective_presses)
        self._last = None
        self._last_at = 0.0
        self._still_since = None
        self._press_at = None
        self._press_frame = None
        self._presses = 0
        self.state = 'unknown'
        self.why = ''

    def press_seen(self, frame=None):
        """记一次「刚刚按了这一处」：按完画面还一模一样，就是在卡。"""
        self._press_at = time.monotonic()
        self._press_frame = _thumb(frame) if frame is not None else self._last
        self._presses = 0

    def look(self, frame, texts=None, now=None):
        """返回 'moving' / 'loading' / 'frozen' / 'unknown'；同时更新 why。"""
        now = time.monotonic() if now is None else now
        thumb = _thumb(frame)
        if thumb is None:
            self.state = 'unknown'
            self.why = '取不到画面'
            return self.state

        loading = is_loading_text(texts) or loading_ring(frame)

        if self._last is None:
            self._last, self._last_at, self._still_since = thumb, now, now
            self.state = 'unknown'
            self.why = '第一帧'
            return self.state

        moved = changed_pixels(self._last, thumb)
        if moved is None or moved > CHANGED_PIXELS:
            self._still_since = now
        self._last, self._last_at = thumb, now

        if loading:
            # 加载中：不判冻结，但按了没反应也要记（加载环在转的时候点按钮本来就没用）
            self.state = 'loading'
            self.why = '屏上在加载'
            return self.state

        still_for = now - (self._still_since or now)

        # 按了没反应：距上次按压已过窗口，且画面与按压时一模一样
        if self._press_at is not None and (now - self._press_at) >= PRESSED_STILL_SECONDS:
            same = changed_pixels(self._press_frame, thumb)
            if same is not None and same <= CHANGED_PIXELS:
                self._presses += 1
            else:
                self._presses = 0
            self._press_at = now
            self._press_frame = thumb
            if self._presses >= self.ineffective_presses:
                self.state = 'frozen'
                self.why = f'连按 {self._presses} 次画面完全没变'
                return self.state

        if still_for >= self.frozen_seconds:
            self.state = 'frozen'
            self.why = f'画面 {still_for:.0f}s 没有像素变化'
            return self.state

        self.state = 'moving'
        self.why = '画面在动'
        return self.state

    def frozen(self):
        return self.state == 'frozen'

    @property
    def still_seconds(self):
        """画面已经多久没变了（秒）；0 表示刚变过或还没开始看。"""
        if self._still_since is None:
            return 0.0
        return max(0.0, time.monotonic() - self._still_since)

    def reset(self):
        self._last = None
        self._still_since = None
        self._presses = 0
        self.state = 'unknown'
