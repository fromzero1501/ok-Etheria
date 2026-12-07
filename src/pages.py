"""页面层：一页的定义（判据 + 出口）与「按页面走」的移动原语。

为什么要这一层
--------------
坐标和判据原来散在各个任务里：左上「返回」在 4 个任务各声明一次，底栏 y 在基类写两遍，
「我现在在哪一页」从来没人显式表达——于是「等某段字出现」成了唯一手段，字读不到就静默等到超时
（pitfall #2 / #5 / #15 都是这个形状）。

这一层只做两件事：

  1 认页。一条判据必须「本页有、别的页没有」（独有文本）或「多句组合」，来源是
    tools/check_judgement.py 的双向反证：上界查别的页是否也读得到（太宽会误判），
    下界查本页是否真读得到、area 是否把字框压住（恒假会静默等待）。
    每个 Req 可以各自带 area——「主城的底栏」和「大厅右下角的挑战」是同一段字、
    不同位置，靠范围区分，而不是靠裁窄到只剩文字框。

  2 走页。页面之间的移动写成出口表，按下后必须看到目标页的判据才算到达，没到达就重试，
    重试还不行就带着当时屏幕文本显式报错，绝不「等下去看会不会自己好」。

纪律（与 docs/knowledge/pitfalls.md 一致）
  - area 只在「同帧出现多处同文案」时用来按框中心过滤，绝不裁像素；默认全屏 OCR。
  - 判据里禁止出现「本页本来就有」的功能性名词（如准备页的「波次」）。
  - 业务动作（选第几个对手、开关置位、刷新次数）不属于页面层，留在任务里；
    但每一步前后都要 require_page 显式断言当前页。
"""

import time

# 这两个区域与 src/tasks/BaseEtheriaTask.py 里的同名常量必须一致。
# 不直接 import 的原因：src.tasks 的 __init__ 会导入各任务，而任务要 import 本模块，
# 跨包引用会形成循环导入。一致性由 tools/probe_pages.py 机械断言（不等就红）。
BOTTOM_NAV = (0.0, 0.85, 1.0, 1.0)
RIGHT_BOTTOM = (0.55, 0.70, 1.0, 1.0)

# ---------------- 页键 ----------------
# 用字符串常量而不是枚举：任务里写 PAGE_OPPONENT_LIST 比写枚举成员短，也不怕序列化。

PAGE_MAIN = 'main'
PAGE_ARENA_PARK = 'arena_park'      # 竞技之域落地页（三张卡：竞技场 / 巅峰竞技场 / 赛季）
PAGE_ARENA_LOBBY = 'arena_lobby'    # 竞技场大厅（右下「挑战」）
PAGE_OPPONENT_LIST = 'opponent_list'
PAGE_BATTLE_PREP = 'battle_prep'
PAGE_BATTLE = 'battle'
PAGE_RESULT = 'result'

# 主城判定必须收紧：竞技场大厅右下的「挑战」在 y≈0.87，用整条底栏（0.85）会把它误判成主城
# （pitfall #1，竞技场任务收尾曾因此停在竞技场大厅）
BOTTOM_NAV_STRICT = (0.0, 0.90, 1.0, 1.0)

# 左下聊天栏 / 世界频道：自由文本源，玩家说什么都可能出现（S55 就是被一句「【巅峰竞技场直播分」
# 把竞技场大厅判据否掉的）。判页一律不看这块区域的字——它既不能证明是某页，也不能证明不是某页。
CHAT_AREA = (0.0, 0.86, 0.55, 1.0)


def box_center_in(box, area, width, height):
    """框中心是否落在 area（rel 四元组）内；取不到框/尺寸时按「不在」处理。"""
    try:
        cx = (float(getattr(box, 'x', 0)) + float(getattr(box, 'width', 0)) / 2.0) / float(width)
        cy = (float(getattr(box, 'y', 0)) + float(getattr(box, 'height', 0)) / 2.0) / float(height)
    except Exception:
        return False
    x1, y1, x2, y2 = area
    return x1 <= cx <= x2 and y1 <= cy <= y2


class Req:
    """判据的一项：alternatives 里任一命中即满足；给了 area 就只看这个范围内的文字。

    默认不给 area（全屏），只有在「同一段字在多处出现、位置才是区分点」时才给——
    这是 pitfall #1 的正式写法，不是为了省像素。
    """

    def __init__(self, *alternatives, area=None):
        if not alternatives:
            raise ValueError('Req 至少要一个候选文案')
        self.alternatives = tuple(alternatives)
        self.area = area

    def satisfied(self, texts_all, texts_in_area):
        pool = texts_all if self.area is None else texts_in_area(self.area)
        if pool is None:
            # 有范围要求却没有框可过滤（回放/单测只给了文本）：按「不满足」处理。
            # 认不出比误判便宜——误判会让任务在错的页上继续点。
            return False
        return any(alt in text for alt in self.alternatives for text in pool)

    def describe(self):
        text = ' 或 '.join(self.alternatives)
        return f'{text}@{self.area}' if self.area else text


class Judge:
    """一页的判据：requires 全部满足才算本页；forbids 命中任意一个就排除（先排后判）。"""

    def __init__(self, requires=(), forbids=(), note=''):
        self.requires = tuple(requires)
        self.forbids = tuple(forbids)
        self.note = note

    def satisfied(self, texts_all, texts_in_area):
        for bad in self.forbids:
            if any(bad in text for text in texts_all):
                return False
        if not self.requires:
            return False
        return all(req.satisfied(texts_all, texts_in_area) for req in self.requires)

    def describe(self):
        text = ' 且 '.join(f'[{req.describe()}]' for req in self.requires) or '（空）'
        if self.forbids:
            text += '（且不含 ' + ' / '.join(self.forbids) + '）'
        return text


class Exit:
    """一个出口：按什么、走到哪一页、怎么确认到了。

    press='text'  按 OCR 命中 text 的文字（area 收窄，找不到时用 point 兜底）
    press='point' 直接按相对坐标（无文字可点的箭头一类）
    """

    def __init__(self, action, dst, press='text', text=None, area=None, point=None,
                 expect=None, timeout=8.0, note=''):
        self.action = action
        self.dst = dst
        self.press = press
        self.text = text
        self.area = area
        self.point = point
        self.expect = tuple(expect or ())
        self.timeout = timeout
        self.note = note

    def __repr__(self):
        how = f'文字「{self.text}」' if self.press == 'text' else f'坐标 {self.point}'
        return f'<{self.action}: {how} → {self.dst}>'


class Page:
    def __init__(self, key, name, judge, exits=(), verified=False, note=''):
        self.key = key
        self.name = name
        self.judge = judge
        self.exits = {e.action: e for e in exits}
        # verified=True 表示这页的判据有采样帧反证过（tools/check_judgement.py 结论）；
        # False 表示「按代码里现有判据整理，尚无采样佐证」，真机首跑要盯一眼。
        self.verified = verified
        self.note = note

    def __repr__(self):
        return f'<Page {self.key} {self.name}>'


PAGES = {
    PAGE_MAIN: Page(
        PAGE_MAIN, '主城',
        Judge(requires=(Req('超链协会', '超链终端', '异格者', area=BOTTOM_NAV_STRICT),
                        Req('竞技之域', '挑战', '主线', area=BOTTOM_NAV_STRICT)),
              forbids=('赛季剩余', '周结算', '请选择挑战对手'),
              note='底栏收紧到 y≥0.90，且必须两组底栏文案同时命中。'
                   '左下【模拟战】聊天栏会滚出「主线」「挑战」等词（pitfall #20），'
                   '单条「任一命中」判据会被聊天字命中，把选对手页误判成主城；'
                   '「请选择挑战对手」直接排除选对手页'),
        exits=[
            Exit('进入竞技之域', PAGE_ARENA_PARK, text='竞技之域', area=BOTTOM_NAV,
                 point=(0.685, 0.909), note='底栏 9 个图标；点了没开落地页就用坐标兜底'),
        ],
        verified=True,
    ),
    PAGE_ARENA_PARK: Page(
        PAGE_ARENA_PARK, '竞技之域落地页',
        Judge(requires=(Req('竞技徽章', '竞技空间', '战场设置'),),   # 右侧竖排三项：本页不变项（用户实测口径）
              forbids=('赛季剩余',),
              note='用右侧竖排「竞技徽章/竞技空间/战场设置」认落地页，三项任一读到即成立（漏读一项不致命）；'
                   '「赛季剩余」只出现在竞技场大厅，用它排除大厅。'
                   '不再要求同时读到「巅峰竞技场/无畏竞技场」：那是多余的严格性，会让 OCR 漏读一次就认不出页'
                   '（pitfall #17：把下一跳的判据写在这一跳上，曾导致纬度重点后直接失败退出）'),
        exits=[
            Exit('进入竞技场', PAGE_ARENA_LOBBY, text='竞技场', area=(0.12, 0.24, 0.44, 0.86),
                 point=(0.289, 0.578), note='左起第一张卡；OCR 把卡名切碎时退化用坐标'),
            Exit('返回', PAGE_MAIN, press='point', point=(0.072, 0.055), timeout=10.0,
                 note='左上返回箭头无文字，只能按坐标'),
        ],
        verified=False,
    ),
    PAGE_ARENA_LOBBY: Page(
        PAGE_ARENA_LOBBY, '竞技场大厅',
        Judge(requires=(Req('赛季剩余', '积分'), Req('挑战', area=RIGHT_BOTTOM)),
              forbids=('巅峰竞技场', '无畏竞技场'),
              note='「挑战」必须落在右下；落地页没有这个按钮，两者靠这一条分开'),
        exits=[
            Exit('进入选对手', PAGE_OPPONENT_LIST, text='挑战', area=RIGHT_BOTTOM, timeout=10.0,
                 note='点了没进选对手页会重点一次（click_text_checked 自带一次重试）'),
            Exit('返回', PAGE_ARENA_PARK, press='point', point=(0.072, 0.055), timeout=10.0),
        ],
        verified=False,
    ),
    PAGE_OPPONENT_LIST: Page(
        PAGE_OPPONENT_LIST, '选对手页',
        Judge(requires=(Req('请选择挑战对手'),),
              note='这一句是选对手页独有的；对手卡上的「胜利积分」不用来判页，用来实测卡位'),
        verified=True,
    ),
    PAGE_BATTLE_PREP: Page(
        PAGE_BATTLE_PREP, '战斗准备页',
        Judge(requires=(Req('快捷战斗'), Req('可上阵人数', '波次')),
              note='「波次」在准备页本身就有，绝不能单独拿来判「已进战斗」（pitfall #2）'),
        verified=True,
    ),
    PAGE_BATTLE: Page(
        PAGE_BATTLE, '战斗界面',
        Judge(requires=(Req('X100', '自动'),), forbids=('快捷战斗',),
              note='准备页也可能有「自动」，所以用「快捷战斗消失」做排除'),
        verified=False,
    ),
    PAGE_RESULT: Page(
        PAGE_RESULT, '结算页',
        Judge(requires=(Req('战斗胜利', '战斗失败', '获得奖励'),), note='胜负都算结算'),
        verified=True,
    ),
}


class PageLayer:
    """给任务用的移动原语。混入顺序放在最后，只加方法、不改基类行为。

    只要求宿主对象有 ocr / ocr_texts / find_text / click / click_rel / click_text_checked /
    click_rel_checked / log_info / log_warning / dump_texts / width / height / sleep——
    也就是 BaseEtheriaTask 已有的那批。
    """

    PAGE_TIMEOUT = 15.0
    PAGE_POLL = 0.6

    # ---------------- 认页 ----------------

    def page_key(self, boxes=None, texts=None):
        """当前页的页键；认不出返回 None（不猜、不默认成主城）。

        texts 只给文本不给框时，带 area 的 Req 会退化成「在全部文本里找」——
        测试/回放里没有框坐标时用它；真机一律走 boxes 路径。
        """
        if boxes is None and texts is None:
            # 共用宿主（BaseEtheriaTask）的读屏缓存：page_key / page_is / page_name /
            # require_page 一步里会被问三四次，每次都自己 ocr() 就是三四张全屏图
            # （实测 1412x794 一张 0.58 s；结算收尾因此多花 1.7 s）。
            read_boxes = getattr(self, '_screen_boxes', None)
            boxes = (read_boxes() if callable(read_boxes) else self.ocr()) or []
        if boxes:
            # 聊天栏里的字不参与判页（正反都不用）：那里是玩家自由发言，出现在哪一页都正常。
            page_width = float(getattr(self, 'width', 0) or 0) or 1.0
            page_height = float(getattr(self, 'height', 0) or 0) or 1.0
            boxes = [b for b in boxes if not box_center_in(b, CHAT_AREA, page_width, page_height)]
        if texts is None:
            texts = [getattr(b, 'name', '') for b in boxes or []]

        cache = {}

        def in_area(area):
            if area in cache:
                return cache[area]
            if not boxes:
                # 没有框可就地过滤：返回 None（判据不满足），不拿全文冒充范围过滤。
                cache[area] = None
                return None
            width = float(getattr(self, 'width', 0) or 0) or 1.0
            height = float(getattr(self, 'height', 0) or 0) or 1.0
            x1, y1, x2, y2 = area
            picked = []
            for box in boxes:
                cx = float(getattr(box, 'x', 0) + getattr(box, 'width', 0) / 2.0) / width
                cy = float(getattr(box, 'y', 0) + getattr(box, 'height', 0) / 2.0) / height
                if x1 <= cx <= x2 and y1 <= cy <= y2:
                    picked.append(getattr(box, 'name', ''))
            cache[area] = picked
            return picked

        for page in PAGES.values():
            if page.judge.satisfied(texts, in_area):
                return page.key
        return None

    def page_is(self, key, boxes=None):
        return self.page_key(boxes=boxes) == key

    def page_name(self, key=None):
        if key is None:
            key = self.page_key()
        page = PAGES.get(key)
        return page.name if page else '未知页面'

    def require_page(self, key, time_out=None, dump=True):
        """等自己处在 key 这一页；等不到就返回 False（由调用方决定报错还是照原样继续）。

        比「等某段字出现」强的地方：超时时日志里有「我实际在哪一页」，不是只剩「没等到 X」。
        """
        time_out = self.PAGE_TIMEOUT if time_out is None else time_out
        deadline = time.monotonic() + max(0.0, time_out)
        while True:
            actual = self.page_key()
            if actual == key:
                return True
            if time.monotonic() >= deadline:
                if dump:
                    self.dump_texts(f'等「{self.page_name(key)}」超时，实际在「{self.page_name(actual)}」，'
                                    f'当前屏幕文本')
                self.log_warning(f'require_page：期望 {key}，实际 {actual}')
                return False
            self.sleep(self.PAGE_POLL)

    # ---------------- 走页 ----------------

    def take(self, action, src=None, after_sleep=1.5):
        """在当前页执行出口 action，并按目标页判据确认到达。到达返回 True。

        src 不给就现认一次；认错页会直接说「这一页没有这个出口」，而不是盲目乱点。
        """
        if src is None:
            src = self.page_key()
        page = PAGES.get(src)
        if page is None:
            self.log_warning(f'take：「{action}」——当前页认不出来（{src}），不敢按')
            return False
        exit_ = page.exits.get(action)
        if exit_ is None:
            self.log_warning(f'take：「{page.name}」没有出口「{action}」（可用：{list(page.exits)}）')
            return False
        expect = self._expect_of(exit_)
        name = f'{page.name} · {action}'
        if exit_.press == 'point':
            return self.click_rel_checked(*exit_.point, expect, after_sleep=after_sleep, name=name)
        return self.click_text_checked(exit_.text, expect, area=exit_.area,
                                       after_sleep=after_sleep, click_time_out=exit_.timeout,
                                       name=name)

    @staticmethod
    def _expect_of(exit_):
        """到达判据：优先用出口自带的，否则用目标页第一条判据的候选文案。"""
        if exit_.expect:
            return exit_.expect
        dst = PAGES.get(exit_.dst)
        if dst is None or not dst.judge.requires:
            return ()
        return dst.judge.requires[0].alternatives

    def goto(self, key, via=(), time_out=45.0):
        """按 via 里的出口一页页走；src 与当前页不符的步骤直接跳过（已经走过就不必回头）。"""
        if self.page_key() == key:
            return True
        for action, src in via:
            if self.page_key() != src:
                continue
            if not self.take(action, src=src):
                self.dump_texts(f'前往「{self.page_name(key)}」失败在「{action}」，当前屏幕文本')
                self.log_warning(f'goto：{action} 没生效')
                return False
        return self.require_page(key, time_out=time_out)
