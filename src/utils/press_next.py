"""按一下之后不要只盯一个判据，而是「认画面 → 按表处理 → 才补救」。

卡住的常见形态：点了个按钮，然后 `wait_until(某文案出现, 20s)`。只要这一刻画面不是
「目标页」也不是「没反应」，而是第三种东西——弹窗、加载、被主线引导强制切页、每日提示——
那条等待就会一直空转到超时，然后脚本按「失败了」处理，而它其实只需要按一下「知道了」。

press_next 把等待换成分类：

    press_next('进入副本', press, nexts=[
        Next('每日提示', matches=has_daily_tip, handle=close_daily_tip),
        Next('加载中',   matches=is_loading),                     # 没有 handle = 合法的等待态
    ], observe=self.page_state, ...)

纪律（出处 YES-BD2 src/utils/press_next.py）：
- 认得出的页面按表处理，**每次最多处理 HANDLE_LIMIT 次**，防止关一个弹窗又弹另一个死循环；
- 认不出的画面不猜，按「未知」交回调用方（它才知道该怎么办）；
- 补救顺序固定：多等几帧 → 处理已知页面 → 补按一次 → 游戏热键 → 固定位置；
- 会花钱/会改状态的按钮 `harmless=False`，只做「多等 + 处理已知页面」，绝不补按。
"""

HANDLE_LIMIT = 2
NOTHING_LISTED = '认不出的画面'


class Next:
    """一个「这种画面该怎么办」的条目。

    `matches(payload)` 判断当前画面是不是它；`handle()` 可选——没有 handle 表示这种画面
    只需要等（例如加载中），有 handle 表示要动手（关弹窗、点确定）。
    """

    __slots__ = ('label', 'matches', 'handle')

    def __init__(self, label, matches, handle=None):
        self.label = label
        self.matches = matches
        self.handle = handle

    def __repr__(self):
        return f'Next({self.label}{"" if self.handle else ", idle"})'


class NextOutcome:
    """`outcome`：arrived / handled / retried / key / fixed / unknown / gave-up。"""

    __slots__ = ('outcome', 'tries', 'handled', 'listing')

    def __init__(self, outcome, tries=0, handled=0, listing=None):
        self.outcome = outcome
        self.tries = int(tries)
        self.handled = int(handled)
        self.listing = list(listing or [])

    def __bool__(self):
        return self.outcome in ('arrived', 'handled')

    def __repr__(self):
        return f'NextOutcome({self.outcome}, tries={self.tries}, handled={self.handled})'


def per_frame(read, nexts):
    """一帧只读一次：先问「到了吗」，再问「这是哪种画面」。

    `read()` 返回 payload（任意值，通常是一屏文字或一个状态对象）；返回
    `(arrived, matched_next)`。
    """
    payload = read()
    matched = None
    for item in nexts:
        try:
            if item.matches(payload):
                matched = item
                break
        except Exception:
            continue
    return payload, matched


def press_next(label, press, nexts, *, read, arrived=None, sleep, log=None,
               key=None, fixed=None, handle_limit=HANDLE_LIMIT, harmless=True,
               polls=3, poll=0.6):
    """按一下，然后用「认画面」代替「等一个判据」。

    read()      → 当前画面 payload（一帧文字清单/状态对象）
    arrived(payload) → 目标页到了吗（None 表示没有目标页，只判「有东西需要处理」）
    key()       → 游戏内热键兜底（例如按 ESC 回主城）
    fixed()     → 固定位置兜底（例如点右上角关闭）
    """
    handled = 0
    listed = [item.label for item in nexts]
    press()

    def look_once():
        nonlocal handled
        payload = None
        try:
            payload = read()
        except Exception:
            payload = None
        if arrived is not None:
            try:
                if arrived(payload):
                    return 'arrived'
            except Exception:
                pass
        for item in nexts:
            try:
                if not item.matches(payload):
                    continue
            except Exception:
                continue
            if item.handle is None:
                return 'idle'          # 合法的等待态（加载中/过场），继续看
            if handled >= handle_limit:
                return 'gave-up'
            handled += 1
            try:
                ok = item.handle()
            except Exception:
                ok = False
            if log:
                log(f'{label}：处理「{item.label}」{"成功" if ok else "未成功"}')
            return 'handled' if ok else 'unknown'
        return 'unknown'

    # 1) 先看几帧：可能已经生效，或弹了需要处理的页面
    for _ in range(max(1, polls)):
        state = look_once()
        if state == 'arrived':
            return NextOutcome('arrived', handled=handled, listing=listed)
        if state == 'gave-up':
            return NextOutcome('gave-up', handled=handled, listing=listed)
        if state == 'handled':
            continue
        if state == 'idle':
            sleep(poll)
            continue
        break

    if not harmless:
        return NextOutcome('unknown', handled=handled, listing=listed)

    # 2) 画面没动 → 补按一次（前提是还认得出画面；认不出就不盲按）
    if log:
        log(f'{label}：按了没反应，补按一次')
    press()
    for _ in range(max(1, polls)):
        state = look_once()
        if state == 'arrived':
            return NextOutcome('retried', handled=handled, listing=listed)
        if state == 'handled' or state == 'gave-up':
            break
        sleep(poll)

    # 3) 游戏热键
    if key is not None:
        if log:
            log(f'{label}：补按无效，改用游戏热键')
        try:
            key()
        except Exception:
            pass
        for _ in range(max(1, polls)):
            if look_once() == 'arrived':
                return NextOutcome('key', handled=handled, listing=listed)
            sleep(poll)

    # 4) 固定位置
    if fixed is not None:
        if log:
            log(f'{label}：热键无效，按固定位置兜底')
        try:
            fixed()
        except Exception:
            pass
        for _ in range(max(1, polls)):
            if look_once() == 'arrived':
                return NextOutcome('fixed', handled=handled, listing=listed)
            sleep(poll)

    return NextOutcome('unknown', handled=handled, listing=listed)
