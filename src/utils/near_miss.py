"""差一点对上：判据没命中时，把「读到的哪一行最像它」记下来。

为什么不直接把判据放宽：放宽会引入误命中——S12 就是「主城判据任一字命中」被聊天里
滚出来的「主线」点亮，整段流程带着错的前提往下跑。这里只做记录，判据还是原来的判据，
但出问题时能一眼分清是「文案改了/OCR 切了半个字」还是「页面根本没到」。

出处 YES-BD2 src/utils/near_miss.py（68 行，只记录不改判定，喂 i18n 词典）。
"""

NEAR_MISS_LABEL = '差一点对上'
# 允许差几个字：一个字（OCR 把字切掉半个）或两个字（粘上了旁边的字）
MAX_SHORT = 2
# 记录的文本长度上限，避免把整屏长句塞进日志
_TEXT_LIMIT = 160
# 内存里最多留多少条，外壳写现场时取走
_KEEP = 50

_notes = []


def _common(need, got):
    """need 里有多少个字出现在 got 里（不要求连续，也不要求顺序）。"""
    pool = list(got)
    hit = 0
    for char in need:
        if char in pool:
            pool.remove(char)
            hit += 1
    return hit


def is_near(need, got):
    """这一行算不算「差一点」：共同字够多，且长度不相差太远。"""
    need, got = str(need or ''), str(got or '')
    if not need or not got:
        return False
    if abs(len(need) - len(got)) > MAX_SHORT + 2:
        return False
    return _common(need, got) >= max(1, len(need) - MAX_SHORT)


def closest(need, seen):
    """从一屏文字里挑出最像 need 的那一行；配不上返回 None。

    命中字数相同时取长度更接近的——「挑战」比「挑战对手」更像要找的「挑战」。
    """
    best, best_key = None, None
    for text in list(seen or []):
        if not is_near(need, text):
            continue
        key = (_common(need, text), -abs(len(str(need)) - len(str(text))))
        if best_key is None or key > best_key:
            best, best_key = text, key
    return best


def note(need, got, where=''):
    """记一条「差一点」：只进列表，不改任何判定。"""
    entry = (str(need), str(got)[:_TEXT_LIMIT], str(where))
    _notes.append(entry)
    if len(_notes) > _KEEP:
        del _notes[:-_KEEP]
    return entry


def take():
    """取走并清空（外壳写现场时用）。"""
    out = list(_notes)
    _notes.clear()
    return out


def reset():
    _notes.clear()
