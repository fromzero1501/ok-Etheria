"""离线回放器：拿采样录像当屏幕，把任务的 do_run() 在几秒内跑完。

为什么要有它
------------
真机验证一趟 5–15 分钟，还要人亲自开跑，一轮只能验一条路径。而卡死/点偏这类问题
在录像上就能复现——因为录像里既有「屏幕长什么样」，也有「人当时点了哪」。

它怎么工作
----------
1. 屏幕 = 采样帧。虚拟时钟从录像第一帧开始走，`next_frame()` 按虚拟时刻返回当刻那一帧。
2. 文本 = pages.json 里该画面簇的 OCR 结果（PID 级缓存，回放里**不再跑 OCR**，所以快）。
3. 点击 = 只记账。脚本点 (x,y) 时，到录像里找一个时间不小于当前、位置最近、偏差
   在 TOL_PX 内的真实点击；找得到就按录像跳到那一刻的画面，找不到就记
   `click-unrecorded`（这就是「点偏了/这一步根本没有这个出口」）。
4. 时间 = 虚拟。`time.sleep` / `time.monotonic` 全被换掉，等待不再真等。

它抓什么、不抓什么
------------------
抓：判据永不成立（等到预算耗尽）、判据太松（刚进准备页就判已进战斗）、等待无上界、
    点击落空、异常提前结束。
不抓：点下去游戏到底有没有响应（只能证明录像里那个位置当时有人点过）、
      手感类动作（Win32 拖动/滚轮的**该不该滚**能验，滚得准不准不能）、
      录像没走到的分支（会明确报「录像无此分支」）。

用法
----
  python tools/replay.py --session 20261205_023338 --task ArenaTask
  python tools/replay.py --session ... --task ArenaTask --config '{"挑战场次": 2}'
  python tools/replay.py --session ... --task ArenaTask --wait-budget 60
"""

import argparse
import importlib
import json
import os
import re
import sys
import time as _time_mod

import cv2
import numpy as np

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(PROJECT_DIR, 'cache', 'analysis')
SAMPLE_ROOT = os.path.join(PROJECT_DIR, 'screenshots', 'samples')

TOL_PX = 48.0           # 点击与录像点击的位置容忍（1487 宽下约 3%，覆盖「点字中心 vs 点框内」的差）
LOOSE_PX = 220.0        # 宽容锚点（如「点空白处继续」）走这一档：位置不重要，只要求同一屏确实有人点过
LOOSE_WINDOW = 6.0      # 宽容匹配的时间窗（秒）
# 脚本自己声明「位置无所谓」的点击：点空白处继续 / 关闭弹窗 之类。这类点位在真机上
# 只要落在可点区域就行，回放时按「同一时刻有人点过」放行，并把偏了多少记下来。
LENIENT_NAME_HINTS = ('空白', '继续', '任意', '随便')
DEFAULT_WAIT_BUDGET = 30.0   # wait_until 没给时限时的虚拟预算（对齐 pitfall #15 的意图）


def parse_stamp(text):
    """采样时间戳 '2026-12-05 02:33:39.017' → epoch 秒；解析不了返回 None。"""
    if not text:
        return None
    from datetime import datetime
    for fmt in ('%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    return None


class Clock:
    """虚拟时钟。单位秒，值域与采样时间戳一致（epoch 秒），便于直接和 manifest 对齐。"""

    def __init__(self, start):
        self.value = float(start)
        self.start = float(start)

    def advance(self, seconds):
        if seconds and seconds > 0:
            self.value += float(seconds)

    @property
    def elapsed(self):
        return self.value - self.start


class Timeline:
    """录像时间轴：帧序列 + 每帧所属画面簇 + 每簇的 OCR 文本。"""

    def __init__(self, session):
        analysis = os.path.join(OUT_ROOT, session, 'pages.json')
        if not os.path.isfile(analysis):
            raise SystemExit(f'没有 pages.json：{analysis}\n先跑 tools/analyze_session.py --session {session}')
        with open(analysis, encoding='utf-8') as fh:
            pages = json.load(fh)
        self.session = session
        self.dir = os.path.join(SAMPLE_ROOT, session)
        self.width, self.height = pages['frame_size']
        self.clusters = {c['id']: c for c in pages['clusters']}
        self.clicks = sorted((r for r in pages['clicks'] if r.get('t')),
                             key=lambda r: r['t'])
        stamps = []
        manifest = os.path.join(self.dir, 'manifest.jsonl')
        with open(manifest, encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                stamp = parse_stamp(row.get('t'))
                if stamp is None:
                    continue
                stamps.append((stamp, row.get('file')))
        stamps.sort()
        self.stamps = stamps
        self.frame_cluster = {}
        for c in pages['clusters']:
            for name in c['frames']:
                self.frame_cluster[name] = c['id']
        self._frame_cache = {}

    @property
    def first_time(self):
        return self.stamps[0][0] if self.stamps else 0.0

    def frame_at(self, when):
        """虚拟时刻 when 时屏幕上显示的那一帧（取不大于 when 的最后一帧）。"""
        name = self.stamps[0][1] if self.stamps else None
        for ts, candidate in self.stamps:
            if ts <= when:
                name = candidate
            else:
                break
        return name

    def cluster_at(self, when):
        return self.frame_cluster.get(self.frame_at(when))

    def image(self, name):
        if name not in self._frame_cache:
            path = os.path.join(self.dir, name)
            self._frame_cache[name] = cv2.imdecode(np.fromfile(path, dtype='uint8'), cv2.IMREAD_COLOR)
        return self._frame_cache[name]

    def texts(self, when):
        """该时刻那一屏的 OCR 文本（归一化坐标）。"""
        cluster = self.clusters.get(self.cluster_at(when))
        return (cluster or {}).get('texts') or []

    def find_click(self, when, rel_x, rel_y, tol_px=TOL_PX, loose_px=LOOSE_PX,
                   loose_window=LOOSE_WINDOW, allow_any=False):
        """在录像里找这一次点击的对应点击。

        两级：
          精确档 —— 时间不早于 when、位置在 tol_px 内，取最近的一次。
          宽容档 —— 精确档失败时，接受「同一画面簇、loose_window 秒内的任意点击」。
                    「点空白处继续」这类锚点本来就不指具体控件，人可能点屏幕任何位置；
                    但这件事必须记下来（loose=True），因为它是脚本里的脆弱点。
        返回 (row, mode, dist)。
        """
        best, best_info = None, None
        for row in self.clicks:
            row_t = self.click_time(row)
            if row_t is None or row_t < when - 0.5:
                continue
            dx = (row['rel_x'] - rel_x) * self.width
            dy = (row['rel_y'] - rel_y) * self.height
            dist = (dx * dx + dy * dy) ** 0.5
            if dist > tol_px:
                continue
            gap = (row_t - when, dist)
            if best_info is None or gap < best_info:
                best, best_info = row, gap
        if best is not None:
            return best, 'exact', best_info[1]
        cluster = self.cluster_at(when)
        for row in self.clicks:
            row_t = self.click_time(row)
            if row_t is None or row_t < when - 0.5 or row_t > when + loose_window:
                continue
            dx = (row['rel_x'] - rel_x) * self.width
            dy = (row['rel_y'] - rel_y) * self.height
            dist = (dx * dx + dy * dy) ** 0.5
            if not allow_any:
                if row.get('cluster_before') != cluster or dist > loose_px:
                    continue
            if best_info is None or dist < best_info:
                best, best_info = row, dist
        if best is not None:
            return best, 'loose', best_info
        return None, None, None

    def nearest_click(self, when, rel_x, rel_y):
        """最接近的一次（不管多远），用于把「点偏了多少」说清楚。"""
        best, best_info = None, None
        for row in self.clicks:
            row_t = self.click_time(row)
            if row_t is None or row_t < when - 0.5:
                continue
            dx = (row['rel_x'] - rel_x) * self.width
            dy = (row['rel_y'] - rel_y) * self.height
            dist = (dx * dx + dy * dy) ** 0.5
            if best_info is None or dist < best_info[0]:
                best, best_info = row, (dist, row_t - when)
        return best, best_info

    @staticmethod
    def click_time(row):
        return parse_stamp(row.get('t'))


class Replay:
    """把任务类改造成「跑在录像上」的版本：覆盖底层原语，任务逻辑一行不改。"""

    def __init__(self, task_cls, timeline, wait_budget, verbose=True):
        self.task_cls = task_cls
        self.timeline = timeline
        self.wait_budget = wait_budget
        self.verbose = verbose
        self.clock = Clock(timeline.first_time)
        # 屏幕游标与等待时钟分开：等待只推进 clock（用来量超时），画面只在**脚本点击命中
        # 录像里那次真实点击**时才前进。否则脚本点偏之后，画面会自己按录像往下飘，
        # 把后面的判决全带歪（第一版就踩了这个坑）。
        self.cursor = timeline.first_time
        self.events = []
        self.real_start = _time_mod.perf_counter()
        self.pending_clicks = 0
        self.waiting = {}

    # ---------------- 记账 ----------------

    def event(self, kind, message, **extra):
        stamp = self.clock.elapsed
        row = {'kind': kind, 'at': round(stamp, 2), 'msg': message}
        row.update(extra)
        self.events.append(row)
        if self.verbose:
            mark = {'click': '点', 'click-loose': '宽', 'click-miss': '偏', 'wait-timeout': '❗超时',
                    'wait-open': '…空等', 'error': '✗异常', 'page': '屏'}.get(kind, '·')
            print(f'[{stamp:7.2f}s] {mark} {message}', flush=True)

    def install(self):
        """替换全局时间函数：任务里 time.sleep / time.monotonic 都会落到虚拟时钟上。"""
        clock = self.clock

        def fake_sleep(seconds):
            clock.advance(seconds)

        def fake_monotonic():
            return clock.elapsed

        _time_mod.sleep = fake_sleep
        _time_mod.monotonic = fake_monotonic
        _time_mod.time = lambda: clock.value

    # ---------------- 覆盖任务原语 ----------------

    def make_self(self, task):
        replay = self
        timeline = self.timeline

        def next_frame():
            return timeline.image(timeline.frame_at(replay.cursor))

        def ocr(self, x=0, y=0, to_x=1, to_y=1, match=None, width=0, height=0, box=None, name=None, **kwargs):
            from ok.feature.Box import Box
            rows = timeline.texts(replay.cursor)
            pattern = None
            if match is not None:
                pattern = match if isinstance(match, str) else getattr(match, 'pattern', str(match))
            boxes = []
            for row in rows:
                px1, py1 = row['x1'] * timeline.width, row['y1'] * timeline.height
                px2, py2 = row['x2'] * timeline.width, row['y2'] * timeline.height
                cx, cy = (px1 + px2) / 2, (py1 + py2) / 2
                if box is not None and not (box.x <= cx <= box.x + box.width
                                            and box.y <= cy <= box.y + box.height):
                    continue
                if pattern and not re.search(pattern, row['text']):
                    continue
                boxes.append(Box(px1, py1, max(1, px2 - px1), max(1, py2 - py1),
                                 row.get('conf', 1.0), row['text']))
            return sorted(boxes, key=lambda b: (b.y, b.x))

        def click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True,
                  down_time=-1, after_sleep=0, **kwargs):
            if isinstance(x, list):
                x = x[0] if x else -1
            if hasattr(x, 'relative_with_variance'):   # Box：取框中心（与 ok 的 click_box 一致）
                name = name or getattr(x, 'name', None)
                x, y = x.relative_with_variance(0.5, 0.5)
            if isinstance(x, str) or x == -1 or y == -1:
                replay.event('click-miss',
                             f'点击 {name or x} 无法换算成坐标（x={type(x).__name__} {x!r}, y={y!r}）')
                return False
            return self_click(x, y, name=name, after_sleep=after_sleep)

        def click_relative(self, x, y, move_back=False, hcenter=False, vcenter=False,
                           move=True, after_sleep=0, name=None, **kwargs):
            return self_click(x * timeline.width, y * timeline.height,
                              name=name, after_sleep=after_sleep)

        def self_click(abs_x, abs_y, name=None, after_sleep=0):
            rel_x, rel_y = abs_x / timeline.width, abs_y / timeline.height
            lenient = any(hint in (name or '') for hint in LENIENT_NAME_HINTS)
            hit, mode, dist = timeline.find_click(replay.cursor, rel_x, rel_y, allow_any=lenient)
            label = name or f'({rel_x:.3f},{rel_y:.3f})'
            if hit is None:
                near, info = timeline.nearest_click(replay.cursor, rel_x, rel_y)
                hint = '录像里此后没有点击'
                if near is not None:
                    gap = info[0]
                    kind = '点偏' if gap <= 120 else '录像没这个出口'
                    hint = (f'{kind}：最近一次在 ({near["rel_x"]:.3f},{near["rel_y"]:.3f}) '
                            f'偏 {gap:.0f}px，晚 {info[1]:.1f}s')
                replay.event('click-miss',
                             f'点击 {label} @({rel_x:.3f},{rel_y:.3f}) 无对应点击；{hint}',
                             rel=[round(rel_x, 3), round(rel_y, 3)])
            else:
                target = timeline.click_time(hit)
                replay.cursor = max(replay.cursor, target) + 1.2
                kind = 'click-loose' if mode == 'loose' else 'click'
                if mode == 'loose':
                    replay.event(kind,
                                 f'宽容匹配：{label} @({rel_x:.3f},{rel_y:.3f}) 按同屏任意点击放行，'
                                 f'录像实际点 ({hit["rel_x"]:.3f},{hit["rel_y"]:.3f}) 偏 {dist:.0f}px'
                                 f'（这类位置不宜当唯一判据）',
                                 rel=[round(rel_x, 3), round(rel_y, 3)])
                else:
                    replay.event(kind, f'点击 {label} → 屏 {timeline.cluster_at(replay.cursor)}',
                                 rel=[round(rel_x, 3), round(rel_y, 3)],
                                 from_cluster=hit.get('cluster_before'),
                                 to_cluster=timeline.cluster_at(replay.cursor))
            replay.clock.advance(after_sleep or 0.0)
            return True

        def wait_until(self, condition, time_out=0, **kwargs):
            budget = float(time_out or 0) or replay.wait_budget
            no_budget = not time_out
            if no_budget:
                replay.event('wait-open', f'wait_until 未给时限，按虚拟预算 {budget:.0f}s 兜底')
            spent = 0.0
            poll = 0.2
            while True:
                try:
                    value = condition()
                    if value:
                        return value   # ok 的 wait_until 返回判据的返回值，任务拿它当结果（click_text 用它取 Box）
                except Exception as exc:   # 判据抛异常也算「没成」，继续等到超时
                    replay.event('error', f'判据异常：{exc!r}')
                    return False
                spent += poll
                replay.clock.advance(poll)
                if spent >= budget:
                    replay.event('wait-timeout',
                                 f'等 {budget:.0f}s 仍未满足判据（屏幕上文本：'
                                 f'{" | ".join(t["text"] for t in timeline.texts(replay.cursor)[:8])}）',
                                 wait_budget=budget)
                    return False

        def exit_is_set(self):
            return False

        def record_failure(self, error):
            replay.event('error', f'任务记录失败：{error!r}')

        def noop_log(*args, **kwargs):
            if replay.verbose and args:
                print('    ·', ' '.join(str(a) for a in args), flush=True)

        task.next_frame = next_frame.__get__(task, type(task))
        task.ocr = ocr.__get__(task, type(task))
        task.click = click.__get__(task, type(task))
        task.click_relative = click_relative.__get__(task, type(task))
        task.wait_until = wait_until.__get__(task, type(task))
        task.exit_is_set = exit_is_set.__get__(task, type(task))
        task.record_failure = record_failure.__get__(task, type(task))
        for name in ('log_info', 'log_warning', 'log_error', 'log_debug'):
            setattr(task, name, noop_log)
        task.sleep = lambda timeout=0, *a, **k: replay.clock.advance(timeout or 0)
        return task

    # ---------------- 主流程 ----------------

    def run(self, config=None, max_seconds=600.0):
        self.install()
        task = self.build_task(config)
        try:
            task.do_run()
            self.event('done', 'do_run 正常走完')
        except Exception as exc:
            self.event('error', f'do_run 抛出 {type(exc).__name__}: {exc}')
        real = _time_mod.perf_counter() - self.real_start
        return task, real

    def build_task(self, config=None):
        """照 ok 的构造签名实例化；失败就退回绕开 __init__ 的最小实例。"""
        errors = []
        for attempt in (
            lambda: self.task_cls(app=self.fake_app()),
            lambda: self.task_cls(executor=None, app=self.fake_app()),
            lambda: self.task_cls(),
            lambda: self.minimal_task(),
        ):
            try:
                task = attempt()
            except Exception as exc:
                errors.append(f'{type(exc).__name__}: {exc}')
                continue
            if config:
                task.config.update(config)
            return self.make_self(self.attach_stubs(task))
        raise SystemExit('实例化失败，尝试过：\n  ' + '\n  '.join(errors))

    def attach_stubs(self, task):
        """ok 的 Task 会摸 self._executor（executor property）、self._app；回放不需要真执行器。"""
        class FakeDeviceManager:
            # supported_ratio 被当**数值**用（* height 算 should_width），必须给真比例，
            # 否则会一路触发「画面比例不符」的缩放分支。
            supported_ratio = float(self.timeline.width) / float(self.timeline.height)
            hwnd_window = None

            @staticmethod
            def get_preferred_device():
                return None

            @staticmethod
            def adb_ensure_in_front(*args, **kwargs):
                return None

            @staticmethod
            def ensure_capture(*args, **kwargs):
                return None

            @staticmethod
            def update_capture(*args, **kwargs):
                return None

            @staticmethod
            def adb_ui_dump(*args, **kwargs):
                return ''

        class FakeMethod:
            """ok 的 executor.method 是设备/画面对象，宽高被 box_of_screen 大量使用。"""
            width = int(round(self.timeline.width))
            height = int(round(self.timeline.height))

            def click(self, *args, **kwargs):
                return True

            def swipe(self, *args, **kwargs):
                return True

        class FakeExecutor:
            device_manager = FakeDeviceManager()
            method = FakeMethod()

            def is_executor_thread(self):
                return True

            @property
            def config(self):
                return {'ocr': {}}

            def ocr_lib(self, lib=None):
                raise RuntimeError('回放不跑 OCR：文本来自 pages.json')

            def wait_scene(self, *args, **kwargs):
                return None

            def _wake_executor(self):
                pass

        for attr, factory in (('_executor', FakeExecutor), ('_app', self.fake_app)):
            try:
                if getattr(task, attr, None) is None:
                    setattr(task, attr, factory())
            except Exception:
                pass
        return task

    def minimal_task(self):
        task = self.task_cls.__new__(self.task_cls)
        task.config = dict(getattr(task, 'default_config', {}) or {})
        task.name = getattr(task, 'name', 'replay')
        for attr, value in (('_frame', None), ('executor', None), ('logger', None)):
            try:
                setattr(task, attr, value)
            except Exception:
                pass
        return task

    def fake_app(self):
        class FakeApp:
            def tr(self, text, *a, **k):
                return text

            def get_task_config(self, name):
                return {}

            def set_config(self, *a, **k):
                pass
        return FakeApp()


def load_task(name):
    module = importlib.import_module(f'src.tasks.{name}')
    return getattr(module, name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    parser.add_argument('--task', required=True)
    parser.add_argument('--config', default='{}', help='任务配置覆盖，JSON')
    parser.add_argument('--wait-budget', type=float, default=DEFAULT_WAIT_BUDGET)
    parser.add_argument('--quiet', action='store_true')
    args = parser.parse_args()

    sys.path.insert(0, PROJECT_DIR)
    timeline = Timeline(args.session)
    replay = Replay(load_task(args.task), timeline, args.wait_budget, verbose=not args.quiet)
    task, real_seconds = replay.run(json.loads(args.config))

    print('\n=== 回放结果 ===')
    print(f'录像 {args.session}（{len(timeline.stamps)} 帧）→ 虚拟耗时 {replay.clock.elapsed:.1f}s，'
          f'真实耗时 {real_seconds:.2f}s')
    counts = {}
    for row in replay.events:
        counts[row['kind']] = counts.get(row['kind'], 0) + 1
    print('事件统计: ' + '  '.join(f'{k}={v}' for k, v in sorted(counts.items())))
    bad = [r for r in replay.events
           if r['kind'] in ('click-miss', 'wait-timeout', 'wait-open', 'error', 'click-loose')]
    if bad:
        print('\n需要看的地方:')
        for row in bad:
            print(f"  [{row['at']:7.2f}s] {row['kind']}: {row['msg']}")
    out = os.path.join(OUT_ROOT, args.session, f'replay_{args.task}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump({'session': args.session, 'task': args.task,
                   'virtual_seconds': round(replay.clock.elapsed, 2),
                   'real_seconds': round(real_seconds, 2),
                   'events': replay.events}, fh, ensure_ascii=False, indent=1)
    print(f'\n落盘: {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
