"""boss 列表翻页与选中测试。"""

import io
import os

from src.tasks.BaseEtheriaTask import contains
from src.tasks.DungeonTask import (AVATAR_DIFF_THRESHOLD, LIST_AREA, WHEEL_ONE_ROW,
                                   DungeonTask)

METHOD_ORDER = ['真实拖拽', '前台滚轮', '拖拽', '消息滚轮', '翻页键']
RESULT_NAME = 'scroll_probe_result.txt'


class ScrollProbeTask(DungeonTask):

    # 探针：测的是「眼前这一页能不能滚动」，不能被外壳先拉回主城，否则测的不是它想测的页
    start_from_home = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '滚动测试(只滑不挑战)'
        self.description = '只对 boss 列表做翻页与选中测试，不点挑战、不进战斗'
        self.default_config = {
            '每种手段尝试次数': 2,
            '选中测试步数': 3,
        }
        self.config_type = {
            '每种手段尝试次数': {'min': 1, 'max': 5},
            '选中测试步数': {'min': 1, 'max': 8},
        }
        self.lines = []

    # ---------- 记录 ----------
    def record(self, text):
        self.log_info(text)
        self.lines.append(text)

    def flush(self):
        path = os.path.join(os.getcwd(), RESULT_NAME)
        try:
            with io.open(path, 'w', encoding='utf-8') as handle:
                handle.write('\n'.join(self.lines) + '\n')
        except Exception as error:
            self.log_info(f'写结果文件失败（{error!r}）')

    def save_frame(self, name):
        try:
            from src.utils.imgio import imwrite
            frame = self.frame
            if frame is None:
                self.record('抓不到帧（frame 为空）')
                return
            path = os.path.join(os.getcwd(), 'screenshots', name)
            imwrite(path, frame)
            self.record(f'已存帧：{path}')
        except Exception as error:
            self.record(f'存帧失败（{error!r}）')

    def diff(self, before, after):
        return self.signature_diff(before, after)

    # ---------- 测试 ----------
    def use_scroll_method(self, name, step, clicks):
        """探针自带一份：正式流程已改成只用滚轮，这里保留各手段以便逐个对比。"""
        if name == '前台滚轮':
            self.activate_game()
            self.wheel_real(clicks)
        elif name == '真实拖拽':
            self.activate_game()
            self.drag_real(step)
        elif name == '拖拽':
            self.activate_game()
            self.drag_list(step)
        elif name == '消息滚轮':
            self.wheel_post(clicks)
        elif name == '翻页键':
            self.activate_game()
            self.send_key('pagedown' if step > 0 else 'pageup', after_sleep=0.2)

    def run(self):
        # 探针结果只保留本轮：lines 是实例属性，同一对象连跑两次会把上一轮的记录
        # 一起写进结果文件（2026-12-07 全量检查）。
        self.lines = []
        try:
            self.probe()
        except Exception as error:
            self.log_error('滚动测试异常', error)
        finally:
            self.flush()
        return True

    def noise_baseline(self, samples=3, gap=0.5):
        """不碰鼠标，连续取样，量出「头像呼吸动画」本身带来的像素差。"""
        values = []
        previous = self.list_signature()
        for _ in range(samples):
            self.sleep(gap)
            current = self.list_signature()
            values.append(self.diff(previous, current))
            previous = current
        self.record('静止噪声基线：' + ', '.join(f'{value:.1f}' for value in values))
        return max(values) if values else 0.0

    def foreground_info(self):
        """当前前台窗口是谁——滚轮只发给前台/焦点窗口，这一行用来证明激活到底成没成。"""
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            return f'hwnd={hwnd} title={win32gui.GetWindowText(hwnd)!r}'
        except Exception as error:
            return f'读取失败（{error!r}）'

    def probe(self):
        self.record('=== 滚动测试开始 ===')
        self.record('激活前前台：' + self.foreground_info())
        self.activate_game()
        self.sleep(0.6)
        self.record('激活后前台：' + self.foreground_info())
        self.record('游戏窗口 hwnd：' + repr(self.game_hwnd()))
        self.sleep(0.5)
        self.save_frame('probe_frame.png')
        if not self.has_text(contains('追查异象')):
            self.record('当前画面看不到「追查异象」，不是协战页；把游戏切到该页面再跑')
            self.dump_texts('当前画面文本')
            self.record('=== 滚动测试结束 ===')
            return
        rows = self.list_rows()
        self.record(f'识别到 {len(rows)} 行：'
                    + ', '.join(f'({x:.2f}, {y:.3f})' for x, y in rows))
        noise = self.noise_baseline()
        self.record(f'位移阈值 {AVATAR_DIFF_THRESHOLD:.1f}（静止噪声 {noise:.1f}）')

        rounds = int(self.config.get('每种手段尝试次数', 2) or 2)
        for name in METHOD_ORDER:
            for index in range(1, rounds + 1):
                self.activate_game()
                before = self.list_signature()
                try:
                    self.use_scroll_method(name, 1, WHEEL_ONE_ROW)
                except Exception as error:
                    self.record(f'[{name}] 第 {index} 次抛异常：{error!r}')
                    continue
                self.sleep(0.6)
                difference = self.diff(before, self.list_signature())
                moved = difference >= AVATAR_DIFF_THRESHOLD
                self.record(f'[{name}] 第 {index} 次：'
                            f'{"有位移" if moved else "无位移"} 差值 {difference:.1f}')
                if moved:
                    break

        steps = int(self.config.get('选中测试步数', 3) or 3)
        for step in range(1, steps + 1):
            self.activate_game()
            before = self.list_signature()
            moved = self.scroll_list(direction=1, one_row=True)
            difference = self.diff(before, self.list_signature())
            self.record(f'[一格一选] 第 {step} 步：{"有位移" if moved else "无位移"} 差值 {difference:.1f}')
            if not moved:
                break
            rows = self.list_rows()
            self.record(f'[一格一选] 第 {step} 步识别到 {len(rows)} 行：'
                        + ', '.join(f'({x:.2f}, {y:.3f})' for x, y in rows))
            if not rows:
                continue
            target = rows[-1]
            self.click_rel(target[0], target[1], after_sleep=0.9,
                           name=f'选中第 {step} 步新行')
            info = self.read_boss()
            name = info.get('name') or self.read_boss_name()
            self.record(f'[一格一选] 第 {step} 步选中结果：name={name!r}'
                        f' remain={info.get("remain")}/{info.get("total")}'
                        f' attrs={info.get("attrs")}')
        self.record('=== 滚动测试结束 ===')
