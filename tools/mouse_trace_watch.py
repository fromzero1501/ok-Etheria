"""真实鼠标时间轴记录器：用于对照「脚本点击被判成拖动/滑动」。

为什么用轮询 GetCursorPos 而不是 pynput 钩子：
- 钩子（WH_MOUSE_LL）在游戏窗口提权时会受 UIPI 影响，可能一条都收不到；
- GetCursorPos 是纯读取，进程权限高低都能读到，5ms 采样足以覆盖一次点击
  按住的那 20-40 毫秒窗口。

只写两类记录（其他时间不落盘，文件很小）：
  move: 真实光标位置发生变化
  btn : 真实左键按下/抬起（注意：脚本的 PostMessage 点击不会改变这里的按键状态，
        所以这里出现的 down/up 只可能是物理鼠标）

用法：
    python tools/mouse_trace_watch.py            # 一直录，Ctrl+C 结束
    python tools/mouse_trace_watch.py --seconds 30
"""
import argparse
import ctypes
import json
import os
import sys
import time
from datetime import datetime


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


user32 = ctypes.windll.user32
VK_LBUTTON = 0x01


def get_pos():
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def left_down():
    return bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)


def stamp(ts):
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--interval', type=float, default=0.005, help='采样间隔（秒），默认 0.005')
    parser.add_argument('--seconds', type=float, default=0, help='录多少秒后自动停，0=一直录')
    parser.add_argument('--out', default='', help='输出文件，默认 logs/mouse_trace_<时间>.jsonl')
    args = parser.parse_args()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if args.out:
        out = args.out if os.path.isabs(args.out) else os.path.join(root, args.out)
    else:
        name = 'mouse_trace_' + time.strftime('%Y%m%d_%H%M%S') + '.jsonl'
        out = os.path.join(root, 'logs', name)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    interval = max(0.001, args.interval)
    start = time.time()
    deadline = start + args.seconds if args.seconds > 0 else None

    last_xy = get_pos()
    last_btn = left_down()
    moves = 0
    btns = 0
    max_step = (0, 0, 0, 0.0)  # dist, x0,y0, ts
    total_dist = 0.0
    last_tick = start + 5.0

    print('开始记录真实鼠标时间轴')
    print('  日志：', out)
    print('  采样：', interval, '秒  结束方式：Ctrl+C 或直接关闭本窗口')
    print('  现在去跑软件里的脚本，复现「点击变拖动/滑动」，复现完回来按 Ctrl+C。')
    print('-' * 60)
    sys.stdout.flush()

    try:
        with open(out, 'w', encoding='utf-8') as f:
            while True:
                now = time.time()
                if deadline and now >= deadline:
                    break
                xy = get_pos()
                btn = left_down()
                if xy != last_xy:
                    moved = abs(xy[0] - last_xy[0]) + abs(xy[1] - last_xy[1])
                    total_dist += moved
                    if moved > max_step[0]:
                        max_step = (moved, xy[0], xy[1], now)
                    moves += 1
                    f.write(json.dumps({'t': round(now, 6), 'kind': 'move',
                                        'x': xy[0], 'y': xy[1],
                                        'dx': xy[0] - last_xy[0], 'dy': xy[1] - last_xy[1]},
                                       ensure_ascii=False) + '\n')
                    last_xy = xy
                if btn != last_btn:
                    btns += 1
                    f.write(json.dumps({'t': round(now, 6), 'kind': 'btn',
                                        'x': xy[0], 'y': xy[1],
                                        'down': bool(btn)}, ensure_ascii=False) + '\n')
                    print(f'  [{stamp(now)}] 真实左键 {"按下" if btn else "抬起"} @ ({xy[0]}, {xy[1]})')
                    sys.stdout.flush()
                    last_btn = btn
                if now >= last_tick:
                    f.flush()
                    print(f'  [{stamp(now)}] 已录 {moves} 条移动 / {btns} 次按键，当前 ({xy[0]}, {xy[1]})')
                    sys.stdout.flush()
                    last_tick = now + 5.0
                time.sleep(interval)
    except KeyboardInterrupt:
        print('\n收到 Ctrl+C，停止记录。')

    end = time.time()
    print('-' * 60)
    print(f'结束：共 {moves} 条移动、{btns} 次真实按键，时长 {end - start:.1f} 秒')
    if moves:
        print(f'  位移总和 {total_dist:.0f} px；最大单步 {max_step[0]} px '
              f'（{stamp(max_step[3])} 在 ({max_step[1]}, {max_step[2]})）')
    else:
        print('  全程光标没有动过——如果这时候仍出现「点击变拖动」，就不是真实光标位移造成的。')
    print('  日志文件：', out)
    print('  把这个文件连同 logs\\ok-script.log 一起给我，我来对时间轴。')
    sys.stdout.flush()


if __name__ == '__main__':
    main()
