"""等待预算：把「等多久」从常量改成「按画面在干什么算」。

卡住的绝大多数形态不是「超时太短」也不是「超时太长」，而是**所有等待共用一个死数字**：
- 游戏在加载（转圈/黑屏/NowLoading）时，30 秒也可能不够；
- 页面早换了（人已经走开），再等 30 秒纯属浪费；
- 弹窗盖着（要按一下才继续），等多久都不会自己消失。

所以这里的等待不是 `sleep(n)`，而是一个可反复问的预算对象：

    p = ProgressWait.before(self.grab())
    while not p.done(frame):
        ...

`done()` 返回三态：True=可以走、False=还得等、None=认不出（交给调用方兜底）。
判定顺序（与 YES-BD2 src/utils/wait_limits.py 一致）：
  1. 画面在变 → 还在动，给 STUCK_SECONDS 一轮的预算，每变一次续一次；
  2. 画面不变 + 在读加载 → 给 LOADING_MAX_SECONDS 的加载预算；
  3. 画面不变 + 不在加载 → STUCK_SECONDS 到点就算卡住（就是「它停在某页不动了」这个信号）；
  4. 期间允许关弹窗（POPUP_CLOSES_MAX 次），关完重新计时。

出处：YES-BD2 src/utils/wait_limits.py（STUCK_SECONDS / LOADING_MAX_SECONDS /
CHANGED_LOAD_SECONDS / ProgressWait / load_wait / StillTimer / HeldFor / MotionWatch）。
"""

import time

import numpy as np

from .screen_unchanged import small_screen

# 画面完全不动时，最多容忍多久（这是「卡住」的定义，不是加载上限）
STUCK_SECONDS = 10.0
# 判据一直在读「加载中」时，最多等多久（游戏自己的加载，慢机器可能二三十秒）
LOADING_MAX_SECONDS = 45.0
# 画面在变、但读到的又是加载：按加载算，但给个更紧的上限，防止「一直在动其实是在放动画」
CHANGED_LOAD_SECONDS = 20.0
# 整帧 p95 亮度低于它、且画面不动 → 判「黑屏加载」（转场遮罩）
LOADING_DARK_P95 = 40.0
# 一帧的 1/8 缩略平均差 ≥ 它算「画面在动」（比 screen_changed 的 8.0 更灵敏，只用于判动）
SCENE_MOVE_MIN_DIFF = 3.0
# 单次漏读的宽限：判据一瞬间读不到（OCR 抖动/动画闪一下）不算「断了」
MISS_GRACE_SECONDS = 3.0
# 等弹窗出现/关闭时，每轮看多久
POPUP_LOOK_SECONDS = 4.0
# 一次等待里最多关几次弹窗（关不完说明这个弹窗不是已知的那种）
POPUP_CLOSES_MAX = 3


def capped(seconds, limit=STUCK_SECONDS):
    """把调用方给的秒数压进「一次等待」的合理区间。"""
    if seconds is None or seconds <= 0:
        return limit
    return min(float(seconds), float(limit))


def is_loading_dark(frame, threshold=LOADING_DARK_P95):
    """整帧几乎全黑（转场遮罩）：p95 都很低，说明屏上没有正常画面。"""
    thumb = small_screen(frame)
    if thumb is None:
        return False
    return float(np.percentile(thumb, 95)) < float(threshold)


class StillTimer:
    """画面从什么时候开始不动的。

    用法：`timer = StillTimer(); ... timer.still_for(frame, now)` 返回「已经静止多少秒」。
    画面一变就归零；第一次调用返回 0。
    """

    def __init__(self, min_diff=SCENE_MOVE_MIN_DIFF):
        self.min_diff = float(min_diff)
        self._last = None
        self._since = None

    def still_for(self, frame, now=None):
        now = time.monotonic() if now is None else now
        thumb = small_screen(frame)
        if thumb is None:
            return 0.0
        if self._last is None or self._last.shape != thumb.shape:
            self._last, self._since = thumb, now
            return 0.0
        moved = float(np.abs(thumb - self._last).mean()) >= self.min_diff
        self._last = thumb
        if moved:
            self._since = now
            return 0.0
        if self._since is None:
            self._since = now
        return now - self._since


class HeldFor:
    """判据是否「连续成立」够久了。

    比 `if check(): ...` 硬的地方：单次读不到不清零，只要 MISS_GRACE_SECONDS 内再读到，
    这一段就算连着（OCR 在动画中间会漏一帧，硬判会把「一直在的按钮」判成「刚出现」）。
    """

    def __init__(self, seconds, grace=MISS_GRACE_SECONDS):
        self.seconds = float(seconds)
        self.grace = float(grace)
        self._since = None
        self._last_hit = None

    def look(self, shown, now=None):
        now = time.monotonic() if now is None else now
        if shown:
            if self._since is None or (self._last_hit is not None
                                       and now - self._last_hit > self.grace):
                self._since = now
            self._last_hit = now
            return (now - self._since) >= self.seconds
        if self._last_hit is not None and now - self._last_hit <= self.grace:
            return False          # 还在宽限里，不算断
        self._since = None
        self._last_hit = None
        return False

    def reset(self):
        self._since = None
        self._last_hit = None


class MotionWatch:
    """画面是不是「一直在动」（角色在走、列表在滚）。连续两次都在动才算。"""

    def __init__(self, min_diff=SCENE_MOVE_MIN_DIFF):
        self.min_diff = float(min_diff)
        self._last = None
        self._moving = False

    def moving(self, frame):
        thumb = small_screen(frame)
        if thumb is None:
            return False
        if self._last is not None and self._last.shape == thumb.shape:
            self._moving = float(np.abs(thumb - self._last).mean()) >= self.min_diff
        else:
            self._moving = False
        self._last = thumb
        return self._moving


# ---------------- 加载与弹窗：「每次等待都能顺手判一下」 ----------------
# 模块级挂钩：任务在 run 开始时挂上自己的读法，等待期间由预算对象调用。
# 单任务单线程使用（ok-script 的 execute 只有一条执行线程），不跨线程共享。
_loading_reader = None
_popup_closer = None


def set_loading_reader(reader):
    global _loading_reader
    _loading_reader = reader


def read_loading_sign(frame):
    """读「这一帧像是加载中」的迹象；没挂读法或读不出返回 None。"""
    if _loading_reader is None:
        return None
    try:
        return _loading_reader(frame)
    except Exception:
        return None


def set_popup_closer(closer):
    global _popup_closer
    _popup_closer = closer


def close_popup():
    """关一次已知弹窗；没挂或关不掉返回 False。"""
    if _popup_closer is None:
        return False
    try:
        return bool(_popup_closer())
    except Exception:
        return False


class ProgressWait:
    """一次「等某个画面出现/消失」的预算。

    三种结局由调用方读属性区分，绝不把「超时」和「已经走开」混成一件事：
      - `stuck()`  画面一直不动、也不加载 → 它卡住了（该回主页/该报错）
      - `loaded()` 一直读到加载 → 游戏在慢慢加载（还能等）
      - `moved()`  画面已经离开起点 → 页面换了（多半是我们要的那页，去确认判据）
    """

    def __init__(self, before, *, stuck=STUCK_SECONDS, loading=LOADING_MAX_SECONDS,
                 changed_loading=CHANGED_LOAD_SECONDS, popups=POPUP_CLOSES_MAX):
        self._before = small_screen(before)
        self._start = time.monotonic()
        self._still = StillTimer()
        self._still_since = self._start
        self._moved_at = None
        self._loaded_since = None
        self._popups_left = int(popups)
        self._closed = 0
        self.stuck_seconds = float(stuck)
        self.loading_seconds = float(loading)
        self.changed_loading_seconds = float(changed_loading)
        self.last_sign = None
        self.last_state = 'waiting'

    def moved(self):
        """画面已经离开起点（页面确实换了）。"""
        return self._moved_at is not None

    def loaded(self):
        return self.last_state == 'loading'

    def stuck(self):
        return self.last_state == 'stuck'

    def done(self, frame, now=None):
        """该不该结束等待：True=结束、False=继续。结束原因看 stuck()/moved()/loaded()。"""
        now = time.monotonic() if now is None else now
        still_for = self._still.still_for(frame, now)
        if still_for <= 0.0:
            self._still_since = now
        sign = read_loading_sign(frame)
        self.last_sign = sign
        moving = still_for <= 0.0 or still_for < 0.5
        if self._before is not None:
            thumb = small_screen(frame)
            if thumb is not None and thumb.shape == self._before.shape:
                if float(np.abs(thumb - self._before).mean()) >= SCENE_MOVE_MIN_DIFF:
                    if self._moved_at is None:
                        self._moved_at = now

        if sign or is_loading_dark(frame):
            if self._loaded_since is None:
                self._loaded_since = now
            budget = self.changed_loading_seconds if moving else self.loading_seconds
            self.last_state = 'loading'
            return (now - self._loaded_since) >= budget
        self._loaded_since = None

        if self._moved_at is not None and (now - self._moved_at) < self.stuck_seconds:
            self.last_state = 'moving'
            return False

        quiet_for = now - self._still_since
        if quiet_for < self.stuck_seconds:
            self.last_state = 'moving' if moving else 'waiting'
            return False
        # 卡住了：还允许关一次已知弹窗，关完重新计时
        if self._closed < self._popups_left and close_popup():
            self._closed += 1
            self._still_since = time.monotonic()
            self.last_state = 'popup'
            return False
        self.last_state = 'stuck'
        return True

    def why(self):
        """一句人话，写日志用。"""
        waited = time.monotonic() - self._start
        return {
            'stuck': f'画面 {self.stuck_seconds:g}s 没动，判定卡住（共等 {waited:.1f}s）',
            'loading': f'一直在加载，等到加载上限（共等 {waited:.1f}s）',
            'moving': f'画面在动但没到目标（共等 {waited:.1f}s）',
            'waiting': f'还在等（共等 {waited:.1f}s）',
            'popup': f'关了一次弹窗，重新计时（已关 {self._closed} 次）',
        }.get(self.last_state, f'还在等（共等 {waited:.1f}s）')


def load_wait(before=None, seconds=LOADING_MAX_SECONDS, popups=POPUP_CLOSES_MAX):
    """纯加载等待的快捷构造：没有「页面有没有换」的语义，只有加载与卡住。"""
    return ProgressWait(before, stuck=STUCK_SECONDS, loading=seconds,
                        changed_loading=seconds, popups=popups)
