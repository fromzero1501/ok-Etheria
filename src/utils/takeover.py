"""玩家一动手，脚本就停：低级鼠标/键盘钩子（只监听，不吞事件）。

为什么需要它：任务正在跑，玩家想自己点两下看看，脚本却在同一块屏幕上又点又拖，
两边抢鼠标，最后谁都点不准，还容易把列表拖走。BD2 的做法是——玩家按下的
第一下就认输，暂停当前这一轮，把屏幕交还给人。

几条规矩（照 BD2 的实证结论）：
- **只认人按的**：脚本自己发的事件带 INJECTED 标记，一律忽略，否则自己点一下就停。
- **功能键不算**：F1–F24、PrintScreen 放行（这些是工具/录屏用的，玩家不是在操作游戏）。
- **不吞事件**：钩子回调一律 `CallNextHookEx`，绝不返回 1——吞掉一个鼠标抬起的
  后果是游戏以为还按着，下一帧就变成拖动。
- **装不上就不拦**：没有钩子权限 / 非 Windows 时 `start()` 返回 False，调用方当没有这回事。

出处 YES-BD2 `src/tasks/takeover.py` + `src/utils/mouse_guard.py`。
"""

import ctypes
import ctypes.wintypes as wintypes
import threading
import time

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
MOUSE_DOWN_MESSAGES = (0x0201, 0x0204, 0x0207)   # 左/右/中 按下
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01
FUNCTION_KEYS = range(0x70, 0x88)                # F1..F24
PRINT_SCREEN = 0x2C
# 只把游戏切到前台会用到的那几个键：不算动手
SWITCH_KEYS = (0x12, 0x91, 0x09, 0x1B)           # Alt / ScrollLock / Tab / Esc

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', POINT), ('mouseData', wintypes.DWORD), ('flags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_void_p)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wintypes.DWORD), ('scanCode', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_void_p)]


class TakeoverMonitor:
    """后台线程装两个低级钩子；玩家动手后 `took_over` 变 True。"""

    def __init__(self, ignore_keys=SWITCH_KEYS):
        self.ignore_keys = set(ignore_keys or ())
        self.took_over = False
        self.point = None
        self.since = 0.0
        self.reason = ''
        self._thread = None
        self._thread_id = None
        self._mouse_proc = None
        self._key_proc = None
        self._mouse_hook = None
        self._key_hook = None
        self._stop = threading.Event()

    # ---- 生命周期 ----

    def start(self, wait=1.0):
        """装钩子。装上返回 True；装不上返回 False，调用方当没有这回事。"""
        if self._thread is not None:
            return True
        self._thread = threading.Thread(target=self._run, name='takeover-hook', daemon=True)
        self._thread.start()
        deadline = time.time() + max(0.1, float(wait))
        while time.time() < deadline and self._thread_id is None and not self._failed:
            time.sleep(0.02)
        return self._thread_id is not None

    @property
    def _failed(self):
        return getattr(self, '_install_failed', False)

    def stop(self, wait=1.0):
        self._stop.set()
        if self._thread_id:
            try:
                user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=max(0.1, float(wait)))
        self._thread = None
        self._thread_id = None

    def reset(self):
        """新一轮开始时清掉接管标记。"""
        self.took_over = False
        self.point = None
        self.since = 0.0
        self.reason = ''

    # ---- 钩子 ----

    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()
        self._mouse_proc = HOOKPROC(self._on_mouse)
        self._key_proc = HOOKPROC(self._on_key)
        try:
            self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, None, 0)
            self._key_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._key_proc, None, 0)
        except Exception:
            self._mouse_hook = self._key_hook = None
        if not self._mouse_hook and not self._key_hook:
            self._install_failed = True
            self._thread_id = None
            return
        self._install_failed = False
        message = wintypes.MSG()
        while not self._stop.is_set():
            got = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
            if got in (0, -1):
                break
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
        self._unhook()

    def _unhook(self):
        for attr in ('_mouse_hook', '_key_hook'):
            handle = getattr(self, attr, None)
            if handle:
                try:
                    user32.UnhookWindowsHookEx(handle)
                except Exception:
                    pass
                setattr(self, attr, None)

    def _mark(self, reason, point=None):
        if self.took_over:
            return
        self.took_over = True
        self.since = time.time()
        self.reason = reason
        self.point = point

    def _on_mouse(self, code, message, data):
        try:
            if code >= 0 and message in MOUSE_DOWN_MESSAGES and not self.took_over:
                info = ctypes.cast(data, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not (info.flags & LLMHF_INJECTED):
                    self._mark('鼠标', (int(info.pt.x), int(info.pt.y)))
        except Exception:
            pass
        return user32.CallNextHookEx(None, code, message, data)

    def _on_key(self, code, message, data):
        try:
            if code >= 0 and message in (WM_KEYDOWN, WM_SYSKEYDOWN) and not self.took_over:
                info = ctypes.cast(data, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(info.vkCode)
                injected = bool(info.flags & LLKHF_INJECTED)
                if not injected and vk not in FUNCTION_KEYS and vk != PRINT_SCREEN \
                        and vk not in self.ignore_keys:
                    self._mark(f'键盘 0x{vk:02X}')
        except Exception:
            pass
        return user32.CallNextHookEx(None, code, message, data)
