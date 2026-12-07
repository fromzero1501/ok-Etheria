"""ok-Etheria 入口。

运行方式（开发期）：
    .venv\\Scripts\\python.exe main.py

启动顺序（照 YES-BD2 main.py 的因果顺序裁到本项目用得上的部分）：
1. 崩溃兜底先开（faulthandler 写 logs/crash.log，线程卡死也能看到栈）；
2. 未捕获异常写 logs/uncaught.log（GUI 里的异常常常只弹一下就没了）；
3. 只允许开一个（第二个实例把已经开着的那份叫到前面，不抢游戏窗口）；
4. 打包后切工作目录，再起 OK。
"""

import faulthandler
import multiprocessing
import os
import sys
import time
import traceback

# faulthandler 要拿到一个一直开着的文件对象，不能让它在 _prepare 里被回收
_CRASH_FILE = None


def base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _prepare_runtime():
    """崩溃、异常、账本目录——都先于业务代码准备好。"""
    global _CRASH_FILE
    logs = os.path.join(base_dir(), 'logs')
    try:
        os.makedirs(logs, exist_ok=True)
        _CRASH_FILE = open(os.path.join(logs, 'crash.log'), 'a', encoding='utf-8')
        faulthandler.enable(file=_CRASH_FILE, all_threads=True)
    except Exception:
        pass

    def hook(exc_type, exc, tb):
        text = ''.join(traceback.format_exception(exc_type, exc, tb))
        try:
            with open(os.path.join(logs, 'uncaught.log'), 'a', encoding='utf-8') as handle:
                handle.write(time.strftime('%Y-%m-%d %H:%M:%S', time.localtime()) + '\n')
                handle.write(text + '\n')
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def main():
    multiprocessing.freeze_support()
    _prepare_runtime()

    # 打包后以 exe 所在目录为工作目录，保证 configs/ 与 assets/ 能被找到
    if getattr(sys, 'frozen', False):
        os.chdir(base_dir())

    from src.compat import single_instance

    if not single_instance.acquire():
        single_instance.show_existing()
        print('已经开着一个了，这次不再启动；已把原来的窗口叫到前面。')
        return 0

    from ok import OK

    from src.config import config

    ok_instance = OK(config)
    ok_instance.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
