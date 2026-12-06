"""页面层最小单测：判据在真实/构造文本上会不会误判。

只测最小单元，不跑真机、不跑 OCR：
  1 构造七页各自的典型文本 → 必须认对；
  2 主城 vs 竞技场大厅（同一段「挑战」、不同位置）→ 必须靠 area 分开，不能互相误判；
  3 采样录像里的真实页面文本 → 不能误判成主城这类高频页（误判比认不出更贵）。
"""

import importlib
import json
import os
import sys

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_DIR)


class Box:
    def __init__(self, name, x, y, width, height):
        self.name = name
        self.x = x
        self.y = y
        self.width = width
        self.height = height


class Harness:
    """只提供 PageLayer 需要的方法，不实例化真任务。"""

    WIDTH = 1485
    HEIGHT = 800

    def __init__(self):
        self.width = self.WIDTH
        self.height = self.HEIGHT
        self.boxes = []
        self.logs = []

    def ocr(self, *args, **kwargs):
        return list(self.boxes)

    def ocr_texts(self, area=None):
        return [b.name for b in self.boxes]

    def dump_texts(self, tag='', area=None):
        self.logs.append(tag)

    def log_info(self, *args, **kwargs):
        self.logs.append(args[0] if args else '')

    def log_warning(self, *args, **kwargs):
        self.logs.append(args[0] if args else '')

    def sleep(self, *args, **kwargs):
        return None


def make_boxes(rows):
    """rows: [(文案, 中心x比例, 中心y比例)] → 造 40×20 的框。"""
    out = []
    for text, cx, cy in rows:
        out.append(Box(text, cx * Harness.WIDTH - 20, cy * Harness.HEIGHT - 10, 40, 20))
    return out


def main():
    pages = importlib.import_module('src.pages')
    base = importlib.import_module('src.tasks.BaseEtheriaTask')
    drift = [f'{name}: pages={getattr(pages, name)} base={getattr(base, name)}'
             for name in ('BOTTOM_NAV', 'RIGHT_BOTTOM')
             if getattr(pages, name, None) != getattr(base, name, None)]
    if drift:
        print('区域常量与基类不一致（改一处忘另一处）：')
        for item in drift:
            print('  - ' + item)
        return 1
    harness = Harness()
    task = pages.PageLayer()
    for attr, value in (('width', harness.WIDTH), ('height', harness.HEIGHT)):
        setattr(task, attr, value)
    task.ocr = harness.ocr
    task.log_info = harness.log_info
    task.log_warning = harness.log_warning
    task.dump_texts = harness.dump_texts
    task.sleep = harness.sleep

    cases = [
        ('主城', pages.PAGE_MAIN, [('主线', 0.30, 0.935), ('竞技之域', 0.60, 0.935)]),
        ('竞技场大厅（挑战在右下）', pages.PAGE_ARENA_LOBBY,
         [('赛季剩余 12天', 0.40, 0.36), ('积分 1200', 0.55, 0.30), ('挑战', 0.895, 0.89)]),
        ('竞技之域落地页', pages.PAGE_ARENA_PARK,
         [('赛季剩余 12天', 0.40, 0.36), ('竞技场', 0.20, 0.60), ('巅峰竞技场', 0.20, 0.75)]),
        ('选对手页', pages.PAGE_OPPONENT_LIST,
         [('请选择挑战对手', 0.47, 0.10), ('胜利积分', 0.15, 0.26), ('刷新 5/5', 0.88, 0.93)]),
        ('战斗准备页', pages.PAGE_BATTLE_PREP,
         [('快捷战斗', 0.61, 0.70), ('可上阵人数 3/3', 0.27, 0.75), ('波次 1/1', 0.54, 0.50)]),
        ('战斗界面', pages.PAGE_BATTLE, [('X100', 0.13, 0.10), ('自动', 0.20, 0.10)]),
        ('结算页', pages.PAGE_RESULT, [('战斗胜利', 0.40, 0.25), ('获得奖励', 0.40, 0.40)]),
        ('挑战落在屏幕中部，不算主城（底栏里没有主城文案）', None,
         [('挑战', 0.62, 0.60)]),
        ('只有文本没有框时，需要范围的判据一律按不满足处理', None, None),
    ]

    failures = []
    for label, expect, rows in cases:
        if rows is None:
            harness.boxes = []
            got = task.page_key(boxes=[], texts=['主线', '竞技之域'])
            status = 'ok' if got is None else 'FAIL'
            if status == 'FAIL':
                failures.append(f'{label}：期望 None，实际 {got}')
            print(f'[{status}] {label}: {got}')
            continue
        harness.boxes = make_boxes(rows)
        got = task.page_key()
        status = 'ok' if got == expect else 'FAIL'
        if status == 'FAIL':
            failures.append(f'{label}：期望 {expect}，实际 {got}')
        print(f'[{status}] {label}: {got}')

    # 3 真实采样文本（只有文本、没有框）不能误判成主城
    session = '20261205_023338'
    path = os.path.join(PROJECT_DIR, 'cache', 'analysis', session, 'pages.json')
    if os.path.isfile(path):
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        print(f'\n真实采样（{session}）逐页识别：')
        for page in data.get('logical_pages') or []:
            texts = list(page.get('stable') or [])
            got = task.page_key(boxes=[], texts=texts)
            flag = '' if got is None else f'  ← 误判成 {got}'
            if got is not None:
                failures.append(f'采样页 {page["id"]} 被误判成 {got}')
            print(f'  采样页 {page["id"]:>2}（{len(texts)} 条）→ {got}{flag}')

    print()
    if failures:
        print(f'{len(failures)} 处不合格：')
        for item in failures:
            print('  - ' + item)
        return 1
    print(f'{len(cases)} 个构造用例 + 采样页全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
