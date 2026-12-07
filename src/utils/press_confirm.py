"""按一下 → 确认它生效；没生效才补按一次。

纪律（全项目统一，出处 YES-BD2 src/utils/press_confirm.py）：
1. **不盲点**：补按前必须先看一眼——慢机器上第一下可能已经生效（返回 'late'）；
2. **不盲等**：等待期间「画面已经离开按之前的样子」就立刻交回调用方（'moved-on'），
   不再等满超时，也不补按；
3. **代价分级**：会消耗次数/会改状态的按钮传 `retries=0`，永不补按；
4. `check` 至少看一次（`time_out=0` 也看），避免「没看就说没有」。

这里只放判定逻辑，取帧/等待/日志都从调用方注入，便于单测（不碰游戏）。
"""

import time

from .screen_unchanged import screen_changed, small_screen

# 按一下之后等确认的窗口
CONFIRM_TIMEOUT_SECONDS = 3.0
# 未确认时，补按前的那一下间隔
RETRY_AFTER_SECONDS = 1.5
# 轮询间隔
POLL_SECONDS = 0.25
# 慢机器宽限：画面没变、判据也没成，再多看一眼
SLOW_PC_GRACE_SECONDS = 5.0


class PressOutcome:
    """一次「按了没有」的结果。`confirmed` 为真表示目标状态确实达成（含迟到的）。"""

    __slots__ = ('confirmed', 'presses', 'reason')

    def __init__(self, confirmed, presses, reason):
        self.confirmed = bool(confirmed)
        self.presses = int(presses)
        self.reason = reason

    def __bool__(self):
        return self.confirmed

    def __repr__(self):
        return f'PressOutcome({self.reason}, presses={self.presses})'


def wait_for(check, *, time_out=CONFIRM_TIMEOUT_SECONDS, poll=POLL_SECONDS, sleep):
    """check 至少执行一次，再判超时。异常算「这次没读到」，继续等。"""
    deadline = time.monotonic() + max(0.0, float(time_out))
    while True:
        try:
            if check():
                return True
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return False
        sleep(poll)


def press_and_confirm(label, press, confirmed, *, sleep, log=None, still_before=None,
                      time_out=CONFIRM_TIMEOUT_SECONDS, retry_after=RETRY_AFTER_SECONDS,
                      retries=1, poll=POLL_SECONDS, grab=None, small=None):
    """按一下 → 等 confirmed；没确认、且画面还停在按之前 → 隔 retry_after 再按一次。

    `grab` 返回当前帧，`small` 把帧压成可比较的缩略（默认用 screen_unchanged.small_screen）；
    两者任一缺失就不做「画面有没有走」判断，只在超时后补按。
    """
    small = small or small_screen

    presses = 0
    baseline = None
    if grab is not None:
        try:
            baseline = small(grab()) if small is not None else small_screen(grab())
        except Exception:
            baseline = None
    if baseline is None and retries:
        if log:
            log(f'{label}：取不到画面基线，本轮按「未变化」处理（允许补按）')

    press()
    presses += 1
    if wait_for(confirmed, time_out=time_out, poll=poll, sleep=sleep):
        return PressOutcome(True, presses, 'confirmed')

    for _ in range(max(0, int(retries))):
        try:
            if confirmed():
                if log:
                    log(f'{label}：补按前已生效（慢响应）')
                return PressOutcome(True, presses, 'late')
        except Exception:
            pass
        moved = False
        if baseline is not None and grab is not None:
            try:
                now = small(grab()) if small is not None else small_screen(grab())
                moved = screen_changed(baseline, now)
            except Exception:
                moved = False
        if moved:
            if log:
                log(f'{label}：画面已离开按之前的样子但没确认到，交调用方处理')
            return PressOutcome(False, presses, 'moved-on')
        if still_before is not None:
            try:
                if not still_before():
                    if log:
                        log(f'{label}：按的前提已经不成立，不补按')
                    return PressOutcome(False, presses, 'moved-on')
            except Exception:
                pass
        sleep(retry_after)
        if log:
            log(f'{label}：{time_out:g} 秒没确认，补按一次')
        press()
        presses += 1
        if wait_for(confirmed, time_out=time_out, poll=poll, sleep=sleep):
            return PressOutcome(True, presses, 'confirmed-after-retry')
    return PressOutcome(False, presses, 'not-confirmed')
