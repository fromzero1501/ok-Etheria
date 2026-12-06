"""界面偏好落盘（不是任务参数）。

只存一件与界面有关、但要跨重启记住的事：某个任务是否参与首页「一键开始」。
框架的 ``task.enabled`` 只是运行态（enable 会 enqueue，跑完自动复位），
不能当持久偏好用，所以这里单独存一份。

文件：``configs/ui_prefs.json``，结构::

    {"one_key": {"协会日常": true, "竞技场": false}}

缺省视为 True（新增任务默认参与），但名字里带「采样」「测试」「探针」的调试工具类
任务缺省不参与 —— 它们不属于日常，一键开始时被顺带跑起来会抢占前台。
读写都在 GUI 线程，写盘走临时文件替换。
"""

from __future__ import annotations

import json
import os
import threading

DIR = 'configs'
FILE = os.path.join(DIR, 'ui_prefs.json')
KEY = 'one_key'

# 名字里带这些词的属于调试工具（界面采样、滚动测试…），一键开始不该顺带跑它们
DEFAULT_OFF = ('采样', '测试', '探针')

# 任务改过名：新名 → 旧名（旧偏好、旧运行记录都还挂在旧名下，读的时候一起认）
LEGACY = {
    '副本挑战': ('凶影追缉',),
    '拼图（异界邂逅）': ('异界邂逅',),
}

_lock = threading.RLock()
_cache: dict | None = None


def legacy_names(name: str) -> tuple:
    """这个任务改名前用过的名字。"""
    return tuple(LEGACY.get(str(name), ()))


def history_names(name: str) -> tuple:
    """查运行记录时要一起认的名字：现名在前，旧名在后。"""
    name = str(name)
    return (name,) + legacy_names(name)


def _load() -> dict:
    try:
        with open(FILE, 'r', encoding='utf-8') as fp:
            data = json.load(fp)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    table = data.get(KEY)
    if not isinstance(table, dict):
        data[KEY] = {}
    return data


def _data() -> dict:
    global _cache
    with _lock:
        if _cache is None:
            _cache = _load()
        return _cache


def _save(data: dict) -> None:
    with _lock:
        try:
            os.makedirs(DIR, exist_ok=True)
            temp = FILE + '.tmp'
            with open(temp, 'w', encoding='utf-8') as fp:
                json.dump(data, fp, ensure_ascii=False, indent=2)
            os.replace(temp, FILE)
        except OSError:
            pass          # 存不下来不影响本次运行，下次按缺省处理


def _default_for(name: str) -> bool:
    """没记录过时的缺省：日常任务参与，调试工具类任务不参与。"""
    return not any(word in name for word in DEFAULT_OFF)


def one_key(name: str) -> bool:
    """这个任务是否参与首页「一键开始」；没记录过就按 :func:`_default_for` 判。"""
    name = str(name)
    table = _data().get(KEY) or {}
    value = table.get(name)
    if value is not None:
        return bool(value)
    for old in legacy_names(name):
        value = table.get(old)                     # 改名前的开关照旧生效
        if value is not None:
            return bool(value)
    return _default_for(name)


def set_one_key(name: str, value: bool) -> bool:
    data = _data()
    table = data.setdefault(KEY, {})
    table[str(name)] = bool(value)
    _save(data)
    return bool(value)


def toggle_one_key(name: str) -> bool:
    return set_one_key(name, not one_key(name))


def one_key_names() -> set:
    """所有明确打开着的任务名（没记录过的任务不在其中，调用方用 one_key 兜底）。"""
    table = _data().get(KEY) or {}
    return {name for name, value in table.items() if value}


# --- 一键运行里的先后顺序（左侧列表可以拖着排，排出来就是执行顺序） -------------------

ORDER_KEY = 'one_key_order'


def one_key_order() -> list:
    """一键运行里的任务顺序；没排过的名字不在里面（调用方按原生顺序接在后面）。"""
    value = _data().get(ORDER_KEY)
    if not isinstance(value, list):
        return []
    result = []
    for name in value:
        if isinstance(name, str) and name and name not in result:
            result.append(name)
    return result


def set_one_key_order(names) -> list:
    data = _data()
    order = []
    for name in names or ():
        name = str(name)
        if name and name not in order:
            order.append(name)
    data[ORDER_KEY] = order
    _save(data)
    return order


def move_one_key_last(name: str) -> list:
    """把任务挪到一键运行的末尾：新加入的项默认排到最后。"""
    order = [item for item in one_key_order() if item != str(name)]
    order.append(str(name))
    return set_one_key_order(order)


# --- 一键运行本身的设定（任务设定页右上角 ⋯ 那张卡） ------------------------------

RUN_KEY = 'one_key_run'
CLOSE_SUCCESS = 'success'      # 全部成功才关游戏
CLOSE_ALWAYS = 'always'        # 跑失败也关
CLOSE_WHEN = (CLOSE_SUCCESS, CLOSE_ALWAYS)

RUN_DEFAULTS = {
    'continue_on_fail': True,  # 一项失败后继续跑后面的（= 改造前的行为）
    'close_game': False,       # 做完关闭游戏：默认关（改造前是不关游戏）
    'close_when': CLOSE_SUCCESS,
}


def one_key_run() -> dict:
    """一键运行的设定；缺项按缺省补，坏值一律退回缺省。"""
    table = _data().get(RUN_KEY)
    table = table if isinstance(table, dict) else {}
    result = dict(RUN_DEFAULTS)
    for key, default in RUN_DEFAULTS.items():
        value = table.get(key)
        if isinstance(default, bool):
            if isinstance(value, bool):
                result[key] = value
        elif key == 'close_when':
            if value in CLOSE_WHEN:
                result[key] = value
    return result


def set_one_key_run(**changes) -> dict:
    """改一项或几项并落盘，返回改完后的完整设定。"""
    data = _data()
    table = data.get(RUN_KEY)
    table = dict(table) if isinstance(table, dict) else {}
    for key, value in changes.items():
        if key not in RUN_DEFAULTS:
            continue
        if isinstance(RUN_DEFAULTS[key], bool):
            table[key] = bool(value)
        elif key == 'close_when' and value in CLOSE_WHEN:
            table[key] = value
    data[RUN_KEY] = table
    _save(data)
    return one_key_run()
