"""外壳机制的离线验证：不导入 ok 包，用 AST 把基类里的真实函数取出来跑。

为什么这样测：本机没有 ok-script 运行环境（`import ok` 不可用），但 `__init_subclass__`
会把**所有**子类的 run 都包一层，风险最高，必须证明：

1. 子类的 run 被换成外壳（且只换一次，继承的子类不重复包）；
2. 业务异常仍然原样抛出（外壳不吞异常，否则框架的停止/报错逻辑失效）；
3. 异常时确实落了现场、写了原因。

用的是源码里的真实函数体，不是抄一份；只把外部依赖打成桩。
"""

import ast
import functools
import inspect
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.utils import failure_reason, problem_report, run_history, takeover, wait_limits

BASE = Path(__file__).resolve().parents[1] / 'src' / 'tasks' / 'BaseEtheriaTask.py'


class _StubStop(Exception):
    pass


class _StubNotFound(Exception):
    pass


class _StubFrozen(Exception):
    pass


class _SuperWithClass(ast.NodeTransformer):
    """把零参 `super()` 改成 `super(cls)`——exec 出去的函数没有 `__class__` 单元格。"""

    def visit_Call(self, node):
        self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id == 'super' and not node.args:
            node.args = [ast.Name(id='cls', ctx=ast.Load())]
        return node


def _pick(source_file, class_name, names):
    """从源码里取出指定类中的几个方法节点，编译成模块级函数。"""
    tree = ast.parse(source_file.read_text(encoding='utf-8'))
    target = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    found = {}
    for node in target.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            node.decorator_list = []
            node = _SuperWithClass().visit(node)
            module = ast.Module(body=[node], type_ignores=[])
            ast.fix_missing_locations(module)
            namespace = {
                'functools': functools,
                'inspect': inspect,
                'time': time,
                'problem_report': problem_report,
                'failure_reason': failure_reason,
                'wait_limits': wait_limits,
                'run_history': run_history,
                'takeover': takeover,
                'TaskDisabledException': _StubStop,
                'CannotFindException': _StubNotFound,
                'FrozenScreenException': _StubFrozen,
                'RECOGNITION_SETTLE_KEY': '识别后等待秒数',
                'OLD_RECOGNITION_SETTLE_KEY': '识别成功后等待秒数',
                'RECOGNITION_SETTLE_SECONDS': 0.3,
                'RECOVERY_ROUNDS': 3,
            }
            exec(compile(module, str(source_file), 'exec'), namespace)
            found[node.name] = namespace[node.name]
    missing = set(names) - set(found)
    if missing:
        raise AssertionError(f'源码里找不到方法：{missing}')
    return found


class Dummy:
    start_from_home = False
    recover_home_on_failure = True

    def is_main(self):
        return True

    def go_to_main(self):
        return True

    def recover_home(self):
        return True

    def log_error(self, message, **kwargs):
        self.errors = getattr(self, 'errors', [])
        self.errors.append(message)

    def log_info(self, message, **kwargs):
        pass

    def log_debug(self, message, **kwargs):
        pass

    def info_get(self, key):
        return getattr(self, '_info', {}).get(key)

    def info_set(self, key, value):
        self._info = getattr(self, '_info', {})
        self._info[key] = value

    def get_config(self, key, default=None):
        return default

    def sleep(self, seconds):
        pass

    def next_frame(self):
        return None

    def stop_requested(self):
        # _run_once 末尾用它在「任务自己吞掉停止」时补记 STOPPED
        return getattr(self, '_stopped', False)

    def record_failure(self, error):
        """与 EtheriaOneTimeTask.record_failure 同义：只记、不抛。"""
        self._run_failure = error


    def _maybe_clean_history(self, task):
        pass        # 账本清理是旁路，单测里什么都不做

class TestGuard(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.saved_root = problem_report.ROOT
        problem_report.ROOT = Path(self.temp.name)
        problem_report._last_written.clear()
        funcs = _pick(BASE, 'BaseEtheriaTask',
                      {'__init_subclass__', '_guarded_run', '_run_once', '_back_home_quietly',
                       '_game_connected', '_finish_failed', 'current_step', 'fail',
                       '_start_takeover', '_stop_takeover', '_log_run'})
        Dummy.__init_subclass__ = classmethod(funcs['__init_subclass__'])
        Dummy._guarded_run = funcs['_guarded_run']
        Dummy._run_once = funcs['_run_once']
        Dummy._back_home_quietly = funcs['_back_home_quietly']
        Dummy._game_connected = funcs['_game_connected']
        Dummy._finish_failed = funcs['_finish_failed']
        Dummy.current_step = funcs['current_step']
        Dummy.fail = funcs['fail']
        Dummy._start_takeover = funcs['_start_takeover']
        Dummy._stop_takeover = funcs['_stop_takeover']
        Dummy._log_run = funcs['_log_run']
        Dummy._history_root = Path(self.temp.name)

    def tearDown(self):
        problem_report.ROOT = self.saved_root
        problem_report._last_written.clear()
        self.temp.cleanup()

    def test_run_wrapped_once(self):
        class Child(Dummy):
            def run(self):
                return 'done'

        self.assertTrue(getattr(Child.run, '__guarded__', False))

        class GrandChild(Child):
            pass

        # 继承来的 run 已经是外壳，不能再包一层
        self.assertIs(GrandChild.run, Child.run)

    def test_business_error_still_raises_and_reports(self):
        class Child(Dummy):
            def run(self):
                raise ValueError('点挑战没反应')

        task = Child()
        with self.assertRaises(ValueError):
            task.run()
        self.assertTrue(task.errors, '失败时必须写一句原因到日志')
        written = list(Path(self.temp.name).rglob('summary.txt'))
        self.assertTrue(written, '失败时必须留下现场摘要')
        text = written[0].read_text(encoding='utf-8')
        self.assertIn('ValueError', text)

    def test_stop_passes_through_without_problem_record(self):
        class Child(Dummy):
            def run(self):
                raise _StubStop('用户停止')

        task = Child()
        with self.assertRaises(_StubStop):
            task.run()
        self.assertFalse(list(Path(self.temp.name).rglob('summary.txt')), '正常停止不算故障，不留现场')


    def test_frozen_retry_runs_once_more(self):
        calls = []

        class Child(Dummy):
            frozen_retry = True

            def run(self):
                calls.append(1)
                if len(calls) == 1:
                    raise _StubFrozen('画面 20 秒没有变化')
                return 'second'

        task = Child()
        self.assertEqual(task.run(), 'second')
        self.assertEqual(len(calls), 2, '冻结后应退回主界面再跑一次')

    def test_failure_retry_respects_count(self):
        calls = []

        class Child(Dummy):
            failure_retry = 1

            def run(self):
                calls.append(1)
                raise _StubNotFound('没找到挑战')

        task = Child()
        with self.assertRaises(_StubNotFound):
            task.run()
        self.assertEqual(len(calls), 2, 'failure_retry=1 是「再试一次」，不是无限重试')

    def test_fail_keeps_scene_even_when_run_returns(self):
        class Child(Dummy):
            def run(self):
                self.fail('点挑战 3 秒没反应')
                return False

        task = Child()
        self.assertFalse(task.run())
        written = list(Path(self.temp.name).rglob('summary.txt'))
        self.assertTrue(written, 'fail() 之后正常 return 也必须留现场')
        self.assertIn('点挑战', written[0].read_text(encoding='utf-8'))

    def test_start_from_home_waits_for_game_connection(self):
        calls = []

        class Child(Dummy):
            start_from_home = True

            def _game_connected(self):
                return False

            def is_main(self):
                return False

            def go_to_main(self):
                calls.append('go')
                return True

            def run(self):
                return 'ran'

        task = Child()
        self.assertEqual(task.run(), 'ran')
        self.assertEqual(calls, [], '游戏没连上时不许先回主城，否则「没连上」会被记成任务失败')

    def test_start_from_home_returns_when_not_in_main(self):
        calls = []

        class Child(Dummy):
            start_from_home = True

            def _game_connected(self):
                return True

            def is_main(self):
                return False

            def go_to_main(self):
                calls.append('go')
                return True

            def run(self):
                return 'ran'

        task = Child()
        task.run()
        self.assertEqual(calls, ['go'], '连上了但不在主城，外壳要先拉回主城再跑业务')

    def test_swallowed_failure_becomes_failed(self):
        """任务自己 catch 住异常、只调 record_failure() 时，外壳必须记失败，不能记成完成。

        十三个任务的 run 都是这个写法；没有这层收口，problem_report 不存现场、账本记 DONE。
        """
        class Child(Dummy):
            def run(self):
                self.record_failure(RuntimeError('连续战斗点了没反应'))
                return 'done'

        task = Child()
        self.assertEqual(task.run(), 'done')
        written = list(Path(self.temp.name).rglob('summary.txt'))
        self.assertTrue(written, 'record_failure() 之后也必须留现场')
        self.assertIn('连续战斗点了没反应', written[0].read_text(encoding='utf-8'))

    def test_swallowed_stop_is_stopped_not_done(self):
        """任务把「用户停止」也 catch 住只记一行日志时，外壳按停止记账，不是完成。"""
        class Child(Dummy):
            def run(self):
                self._stopped = True
                return None

        task = Child()
        with self.assertRaises(_StubStop):
            task.run()
        written = list(Path(self.temp.name).rglob('summary.txt'))
        self.assertFalse(written, '用户主动停止不留现场，也不要被记成完成')

    def test_tap_box_real_uses_box_center(self):
        """点框必须落在框中心：用左上角会让长文本框整体点偏半个框宽（S55）。"""
        from types import SimpleNamespace

        method = _pick(BASE, 'BaseEtheriaTask', {'tap_box_real'})['tap_box_real']
        calls = []

        class T(Dummy):
            width = 1920
            height = 1080

            def tap_real(self, x, y, **kwargs):
                calls.append((x, y))

        T.tap_box_real = method
        box = SimpleNamespace(x=100.0, y=200.0, width=80.0, height=20.0)
        T().tap_box_real(box)
        self.assertAlmostEqual(calls[0][0], 140.0 / 1920, places=4)
        self.assertAlmostEqual(calls[0][1], 210.0 / 1080, places=4)


if __name__ == '__main__':
    unittest.main()
