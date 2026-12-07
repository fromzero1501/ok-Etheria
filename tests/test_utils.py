"""框架层原语的最小单测：只测纯逻辑，不启动游戏、不实例化任务。

跑法（项目根）：
    <python> -m unittest discover -s tests -v

覆盖：共识点击、等待预算、按后确认、退路清单、现场摘要、原因措辞、原子写 JSON。
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.compat import safe_json
from src.utils import failure_reason, near_miss, ocr_reread, ocr_size, press_confirm, problem_report, recovery
from src.utils import stable_point, wait_limits


class TestConsensus(unittest.TestCase):
    def test_six_still_frames_agree(self):
        samples = [(500, 300)] * 5 + [(502, 301)]
        result = stable_point.consensus(samples, screen_width=1920)
        self.assertTrue(result.ok, result.why)
        self.assertAlmostEqual(result.center[0], 500.0, delta=1.0)
        self.assertAlmostEqual(result.center[1], 300.0, delta=1.0)

    def test_tail_still_moving(self):
        # 前 4 帧在左边、最后 2 帧跳右边：命中数够，但最近还在动
        samples = [(500, 300)] * 4 + [(760, 300)] * 2
        result = stable_point.consensus(samples, screen_width=1920)
        self.assertFalse(result.ok)

    def test_too_few_hits(self):
        samples = [(500, 300), None, None, (500, 300), None, None]
        result = stable_point.consensus(samples, screen_width=1920)
        self.assertFalse(result.ok)
        self.assertIn('帧', result.why)

    def test_wobble_beyond_spread(self):
        # 每帧都挪 30px：命中数够、尾帧也在附近，但散布超限
        samples = [(500 + 30 * i, 300) for i in range(6)]
        result = stable_point.consensus(samples, screen_width=1920)
        self.assertFalse(result.ok)


class TestWaitLimits(unittest.TestCase):
    def _frame(self, value):
        return np.full((72, 128, 3), value, dtype=np.uint8)

    def test_changed_frame_counts_as_moved(self):
        before = self._frame(20)
        budget = wait_limits.ProgressWait(before, stuck=5.0, loading=30.0, popups=0)
        self.assertTrue(budget.moved() is False)
        budget.done(self._frame(200), now=0.0)
        self.assertTrue(budget.moved())

    def test_dark_frame_is_loading_not_stuck(self):
        frame = self._frame(10)
        budget = wait_limits.ProgressWait(frame, stuck=1.0, loading=30.0, popups=0)
        budget.done(frame, now=0.0)
        budget.done(frame, now=5.0)
        self.assertTrue(budget.loaded())
        self.assertFalse(budget.stuck())


class TestPressConfirm(unittest.TestCase):
    def test_confirmed_after_retry(self):
        seen = {'n': 0}

        def press():
            seen['n'] += 1

        def confirmed():
            return seen['n'] >= 2

        outcome = press_confirm.press_and_confirm(
            '确定', press, confirmed, sleep=lambda s: None, time_out=0.0,
            retry_after=0.0, poll=0.0, retries=1)
        self.assertTrue(outcome.confirmed)
        self.assertEqual(outcome.presses, 2)

    def test_not_confirmed_counts_presses(self):
        outcome = press_confirm.press_and_confirm(
            '确定', lambda: None, lambda: False, sleep=lambda s: None,
            time_out=0.0, retry_after=0.0, poll=0.0, retries=0)
        self.assertFalse(outcome.confirmed)
        self.assertEqual(outcome.presses, 1)
        self.assertEqual(outcome.reason, 'not-confirmed')


class TestRecovery(unittest.TestCase):
    def test_plan_order(self):
        plan = recovery.steps(escapes=2, backs=2, top_right=1)
        self.assertEqual(plan[0], recovery.POPUP)
        self.assertEqual(plan.count(recovery.BACK), 2)
        self.assertLess(plan.index(recovery.HOME_KEY), plan.index(recovery.ESCAPE))

    def test_attempts_stop_at_limit(self):
        attempts = recovery.Attempts(2)
        self.assertTrue(attempts.next_round())
        self.assertTrue(attempts.next_round())
        self.assertFalse(attempts.next_round())
        self.assertTrue(attempts.exhausted())


class TestReport(unittest.TestCase):
    def test_fold_same_text_different_numbers(self):
        folded = problem_report.fold(['等 3 秒', '等 5 秒', '完成'])
        self.assertEqual(len(folded), 2)
        self.assertIn('×2', folded[0])

    def test_scrub_removes_username(self):
        os.environ['USERNAME'] = 'tester'
        self.assertNotIn('tester', problem_report.scrub('C:/Users/tester/a.png'))

    def test_started_only(self):
        self.assertTrue(failure_reason.started_only('启动 副本挑战'))
        self.assertFalse(failure_reason.started_only('点挑战按钮 3 秒没反应'))


class TestSafeJson(unittest.TestCase):
    def test_roundtrip_and_corrupt_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'a.json'
            self.assertTrue(safe_json.save(path, {'x': 1}))
            self.assertEqual(safe_json.load(path), {'x': 1})
            path.write_text('{坏掉了', encoding='utf-8')
            self.assertEqual(safe_json.load(path, default={'x': 2}), {'x': 2})
            self.assertTrue(path.with_suffix('.json.corrupt').exists())


class TestOcrReread(unittest.TestCase):
    def setUp(self):
        ocr_reread.reset()

    def test_plan_grows_and_scales(self):
        plan = ocr_reread.reread_plan((0.4, 0.5, 0.6, 0.55), 1080)
        self.assertEqual(len(plan), 2)
        wider, first = plan[0]
        self.assertLess(wider[0], 0.4)
        self.assertGreater(wider[2], 0.6)
        self.assertEqual(first, 2160)
        self.assertEqual(plan[1][1], 3240)

    def test_no_screen_height_means_no_scale(self):
        plan = ocr_reread.reread_plan((0.1, 0.1, 0.2, 0.2), 0)
        self.assertEqual([height for _, height in plan], [0, 0])

    def test_cooldown_blocks_second_read(self):
        area = (0.1, 0.1, 0.2, 0.2)
        self.assertTrue(ocr_reread.cooled(area, now=100.0))
        self.assertFalse(ocr_reread.cooled(area, now=100.5))
        self.assertTrue(ocr_reread.cooled(area, now=101.5))

    def test_grow_keeps_area_inside_screen(self):
        wider = ocr_size.grow_area((0.0, 0.0, 0.05, 0.05), 0.02)
        self.assertAlmostEqual(wider[0], 0.0)
        self.assertAlmostEqual(wider[1], 0.0)
        self.assertAlmostEqual(wider[2], 0.07)
        edge = ocr_size.grow_area((0.9, 0.9, 1.0, 1.0), 0.02)
        self.assertAlmostEqual(edge[2], 1.0)
        self.assertAlmostEqual(edge[3], 1.0)


if __name__ == '__main__':
    unittest.main()

class TestNearMiss(unittest.TestCase):
    """差一点对上：只记录，不改判定。"""

    def setUp(self):
        near_miss.reset()

    def test_near_matches_short_by_one_char(self):
        self.assertTrue(near_miss.is_near('挑战', '挑戦'))

    def test_far_text_is_not_near(self):
        self.assertFalse(near_miss.is_near('挑战', '返回主界面'))

    def test_closest_picks_best(self):
        seen = ['返回', '挑战对手', '挑战']
        self.assertEqual(near_miss.closest('挑战', seen), '挑战')

    def test_note_keeps_and_takes(self):
        near_miss.note('挑战', '挑戦', '底部')
        self.assertEqual(len(near_miss.take()), 1)
        self.assertEqual(near_miss.take(), [])