# -*- coding: utf-8 -*-
"""滚轮 + 点击标定器：只旁听，不点击、不抢焦点。

用途：在协战页手动「从上滚到下、再从下滚到上、中间点几个 boss」，
      工具记录每一次滚动的格数、每一次点击的坐标，以及每次事件后的画面，
      并当场用模板匹配量出「列表这一下到底走了多少像素」，
      从而得出「一格 = 多少像素」「一屏 = 多少格」。

输出目录（默认 logs/wheel_probe_<时间戳>/）：
  events.jsonl  每条：t / kind(wheel|click) / x,y / rel_x,rel_y / dy / shift_px / frame
  e0001.jpg ... 每次事件后的客户区截图（JPEG 88）
  summary.txt   结束时打印的汇总

用法（项目 venv 的 python）：
  python tools/wheel_probe_watch.py --seconds 180
  python tools/wheel_probe_watch.py --seconds 0        # 一直跑到 Ctrl+C
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime

import cv2
import numpy as np

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 列表区域（客户区相对坐标）：只在这个带子里量位移，避开右侧详情面板与底部按钮
LIST_BAND = (0.02, 0.55, 0.36, 0.95)
GRAB_MIN_GAP = 0.06  # 两次抓帧的最小间隔，防止滚轮连发时把磁盘写爆


def find_game_rect():
    import win32gui
    import win32process
    import psutil

    pids = {p.pid for p in psutil.process_iter(['name'])
            if (p.info.get('name') or '').lower() == 'gameue_cpp-win64-shipping.exe'}
    if not pids:
        return None
    found = []

    def enum(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in pids:
                _, _, width, height = win32gui.GetClientRect(hwnd)
                if width > 200 and height > 200:
                    found.append((width * height, hwnd))
        except Exception:
            pass
        return True

    win32gui.EnumWindows(enum, None)
    if not found:
        return None
    hwnd = max(found)[1]
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    _, _, width, height = win32gui.GetClientRect(hwnd)
    return [left, top, left + width, top + height]


def grab(rect):
    from PIL import ImageGrab
    image = ImageGrab.grab(bbox=tuple(rect), all_screens=True)
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


def band_of(frame):
    height, width = frame.shape[:2]
    x0, y0, x1, y1 = LIST_BAND
    return frame[int(y0 * height):int(y1 * height), int(x0 * width):int(x1 * width)]


def shift_between(prev, cur):
    """在当前帧里找上一帧的列表带子，返回竖直位移像素（正=内容往上走，列表在往下滚）。"""
    if prev is None or cur is None:
        return None
    a = cv2.cvtColor(band_of(prev), cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(band_of(cur), cv2.COLOR_BGR2GRAY)
    # 取上一条带子的中段当模板（避开上下边缘的裁切）
    h, w = a.shape[:2]
    template = a[int(h * 0.25):int(h * 0.55), int(w * 0.15):int(w * 0.85)]
    if template.size == 0 or template.shape[0] >= b.shape[0]:
        return None
    result = cv2.matchTemplate(b, template, cv2.TM_CCOEFF_NORMED)
    score = float(result.max())
    _, _, _, loc = cv2.minMaxLoc(result)
    base = int(h * 0.25)
    return score, base - loc[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seconds', type=float, default=180, help='0 = 跑到 Ctrl+C')
    parser.add_argument('--out', default='', help='输出目录')
    parser.add_argument('--list-band', default='', help='可选：x0,y0,x1,y1 覆盖列表区域')
    args = parser.parse_args()

    global LIST_BAND
    if args.list_band:
        LIST_BAND = tuple(float(part) for part in args.list_band.split(','))

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    out_dir = args.out or os.path.join(PROJECT_DIR, 'logs', f'wheel_probe_{stamp}')
    os.makedirs(out_dir, exist_ok=True)
    events_path = os.path.join(out_dir, 'events.jsonl')

    rect = find_game_rect()
    if not rect:
        print('没找到游戏窗口（GameUE_cpp-Win64-Shipping.exe / UnrealWindow），先启动游戏再跑')
        return 1
    print(f'游戏客户区 {rect} → {rect[2] - rect[0]}x{rect[3] - rect[1]}')
    print(f'输出 {out_dir}')

    state = {'seq': 0, 'prev_frame': None, 'last_grab': 0.0, 'wheel_notches': 0,
             'down': 0, 'up': 0, 'clicks': [], 'shifts': []}

    def write(record):
        with open(events_path, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')

    def snapshot(now):
        nonlocal rect
        frame = grab(rect)
        state['seq'] += 1
        name = f'e{state["seq"]:04d}.jpg'
        ok, buffer = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if ok:
            buffer.tofile(os.path.join(out_dir, name))
        shift = shift_between(state['prev_frame'], frame)
        state['prev_frame'] = frame
        state['last_grab'] = now
        if shift:
            state['shifts'].append({'frame': name, 'score': round(shift[0], 3), 'shift_px': shift[1]})
        return name, shift

    def on_scroll(x, y, dx, dy):
        try:
            state['wheel_notches'] += int(dy)
            if dy < 0:
                state['down'] += -int(dy)
            elif dy > 0:
                state['up'] += int(dy)
            now = time.time()
            record = {
                't': datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
                'kind': 'wheel', 'x': int(x), 'y': int(y),
                'rel_x': round((int(x) - rect[0]) / (rect[2] - rect[0]), 4),
                'rel_y': round((int(y) - rect[1]) / (rect[3] - rect[1]), 4),
                'dx': int(dx), 'dy': int(dy),
            }
            if now - state['last_grab'] >= GRAB_MIN_GAP:
                name, shift = snapshot(now)
                record['frame'] = name
                if shift:
                    record['match'] = round(shift[0], 3)
                    record['shift_px'] = shift[1]
            write(record)
            print(f'滚轮 dy={int(dy):+d} 指针({int(x)},{int(y)})'
                  + (f' 位移 {record["shift_px"]}px' if 'shift_px' in record else ''), flush=True)
        except Exception as error:
            print('on_scroll 异常', error, flush=True)

    def on_click(x, y, button, pressed):
        try:
            from pynput.mouse import Button
            if button != Button.left or not pressed:
                return
            now = time.time()
            record = {
                't': datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
                'kind': 'click', 'pressed': True,
                'x': int(x), 'y': int(y),
                'rel_x': round((int(x) - rect[0]) / (rect[2] - rect[0]), 4),
                'rel_y': round((int(y) - rect[1]) / (rect[3] - rect[1]), 4),
            }
            name, shift = snapshot(now)
            record['frame'] = name
            if shift:
                record['match'] = round(shift[0], 3)
                record['shift_px'] = shift[1]
            write(record)
            state['clicks'].append(record)
            print(f'点击 ({int(x)},{int(y)}) rel=({record["rel_x"]},{record["rel_y"]})', flush=True)
        except Exception as error:
            print('on_click 异常', error, flush=True)

    from pynput import mouse
    listener = mouse.Listener(on_scroll=on_scroll, on_click=on_click)
    listener.daemon = True
    listener.start()
    print('开始监听：现在请手动把 boss 列表从上滚到下、再从下滚到上，中间点几个 boss；Ctrl+C 结束', flush=True)

    started = time.time()
    try:
        while True:
            time.sleep(0.2)
            if args.seconds and time.time() - started >= args.seconds:
                break
            if not listener.running:
                print('监听线程已停止', flush=True)
                break
    except KeyboardInterrupt:
        print('收到 Ctrl+C', flush=True)
    finally:
        try:
            listener.stop()
        except Exception:
            pass

    valid = [s for s in state['shifts'] if s['score'] >= 0.6]
    per_notch = ''
    if valid and state['wheel_notches']:
        total_px = sum(s['shift_px'] for s in valid)
        per_notch = f'{total_px / abs(state["wheel_notches"]):.1f} px/格'
    summary = [
        f'滚动总格数 {state["wheel_notches"]}（向下 {state["down"]}，向上 {state["up"]}）',
        f'位移样本 {len(valid)}/{len(state["shifts"])} 条可信（匹配分 ≥0.6）',
        f'平均 {per_notch}' if per_notch else '位移样本不足，算不出 px/格',
        '点击 ' + str(len(state['clicks'])) + ' 次：' + ', '.join(
            f'({c["rel_x"]},{c["rel_y"]})' for c in state['clicks']),
        f'明细 {events_path}',
    ]
    text = '\n'.join(summary)
    with open(os.path.join(out_dir, 'summary.txt'), 'w', encoding='utf-8') as handle:
        handle.write(text + '\n')
    print('\n' + text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
