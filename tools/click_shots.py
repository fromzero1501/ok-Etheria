"""盯 ok-script.log，命中指定点击后连拍游戏客户区。

用途：给「点击变成滑动」这类时序问题留视觉证据——脚本点了哪一下、之后
0.3/0.55/0.8…秒画面到底变成什么样。

    python tools/click_shots.py --match 超异象狂潮 --frames 10 --interval 0.25

只读日志 + 截屏，不认游戏、不发消息，不干扰正在跑的任务。
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import time
from datetime import datetime
from pathlib import Path

from PIL import ImageGrab

USER32 = ctypes.WinDLL("user32", use_last_error=True)
USER32.SetProcessDPIAware()

GAME_CLASS = "UnrealWindow"


def find_game_hwnd() -> int:
    found: list[int] = []
    proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        USER32.GetClassNameW(hwnd, buf, 256)
        if buf.value == GAME_CLASS:
            found.append(hwnd)
        return True

    USER32.EnumWindows(proto(cb), 0)
    if not found:
        raise SystemExit(f"没找到 class={GAME_CLASS} 的窗口")
    return found[0]


def client_rect_on_screen(hwnd: int) -> tuple[int, int, int, int]:
    """客户区在屏幕上的 bbox（左上右下）。"""
    rect = wt.RECT()
    USER32.GetClientRect(hwnd, ctypes.byref(rect))
    pt = wt.POINT(0, 0)
    USER32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, pt.x + rect.right, pt.y + rect.bottom


def grab(hwnd: int):
    bbox = client_rect_on_screen(hwnd)
    return ImageGrab.grab(bbox=bbox, all_screens=True), bbox


def tail_lines(path: Path):
    """从文件末尾开始增量读，返回 (迭代用的 state)。"""
    pos = path.stat().st_size if path.exists() else 0
    return pos


def read_new(path: Path, pos: int) -> tuple[list[str], int]:
    with path.open("rb") as fh:
        fh.seek(pos)
        data = fh.read()
    text = data.decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines, pos + len(data)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="logs/ok-script.log")
    ap.add_argument("--match", default="超异象狂潮")
    ap.add_argument("--frames", type=int, default=10)
    ap.add_argument("--interval", type=float, default=0.25)
    ap.add_argument("--pre", type=float, default=0.15, help="命中后先等多久再拍第一张")
    ap.add_argument("--out", default="logs/click_shots")
    ap.add_argument("--seconds", type=float, default=0, help="0=一直盯")
    ap.add_argument("--once", action="store_true", help="立刻拍一张就退出（测通路）")
    args = ap.parse_args()

    hwnd = find_game_hwnd()
    img, bbox = grab(hwnd)
    print(f"窗口 hwnd={hwnd} 客户区={bbox} 尺寸={img.size}")

    if args.once:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        p = out / "probe_once.png"
        img.save(p)
        print(f"已保存 {p.resolve()}")
        return 0

    log_path = Path(args.log)
    pos = tail_lines(log_path)
    deadline = time.time() + args.seconds if args.seconds else None
    print(f"盯 {log_path.resolve()} 里的「{args.match}」，命中后连拍 {args.frames} 张。Ctrl+C 结束。")

    shots = 0
    while True:
        if deadline and time.time() > deadline:
            print(f"到点退出，共连拍 {shots} 张")
            return 0
        lines, pos = read_new(log_path, pos)
        hit = [ln for ln in lines if "left_click" in ln and args.match in ln]
        for line in hit:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            folder = Path(args.out) / stamp
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "click.txt").write_text(line, encoding="utf-8")
            print(f"\n[{stamp}] 命中：{line[:120]}")
            time.sleep(args.pre)
            t0 = time.time()
            for i in range(args.frames):
                img, _ = grab(hwnd)
                rel = time.time() - t0 + args.pre
                img.save(folder / f"{i:02d}_{rel:.2f}s.png")
                print(f"    +{rel:.2f}s  {img.size}")
                shots += 1
                time.sleep(args.interval)
            print(f"  已写入 {folder.resolve()}")
        time.sleep(0.05)


if __name__ == "__main__":
    raise SystemExit(main())
