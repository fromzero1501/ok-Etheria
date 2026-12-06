"""ok-Etheria 入口。

运行方式（开发期）：
    .venv\\Scripts\\python.exe main.py
"""

import multiprocessing
import os
import sys


def main():
    multiprocessing.freeze_support()

    # 打包后以 exe 所在目录为工作目录，保证 configs/ 与 assets/ 能被找到
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(os.path.abspath(sys.executable)))

    from ok import OK

    from src.config import config

    ok_instance = OK(config)
    ok_instance.start()


if __name__ == "__main__":
    main()
