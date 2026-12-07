"""只允许开一个：第二次启动直接退出，把已经开着的那份叫到前面来。

为什么不 kill 掉旧的：玩家可能正在跑任务，杀掉等于毁掉现场；而且两次启动的
配置可能不一样，把旧的那份顶掉会让人以为设置没生效。

出处 YES-BD2 `src/compat/single_instance.py`（那里的做法是 Local\\ 命名互斥 +
FindWindow 把旧窗口叫到前面，绝不强杀）。
"""

import ctypes
import ctypes.wintypes as wintypes

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
user32 = ctypes.WinDLL('user32', use_last_error=True)

ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9

_handle = None


def acquire(name='EtheriaOneKey'):
    """拿全局互斥。返回 True 表示这是第一个实例。"""
    global _handle
    if _handle is not None:
        return True
    try:
        _handle = kernel32.CreateMutexW(None, False, 'Local\\' + str(name))
        if not _handle:
            # 拿不到句柄就当第一个（宁可不拦，也不要把人挡在外面）
            return True
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            return False
        return True
    except Exception:
        return True


def show_existing(title='伊瑟'):
    """把已经开着的那份叫到前面（找不到就什么都不做）。"""
    try:
        hwnd = user32.FindWindowW(None, str(title))
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def release():
    global _handle
    try:
        if _handle:
            kernel32.CloseHandle(_handle)
    except Exception:
        pass
    _handle = None
