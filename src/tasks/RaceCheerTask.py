"""协会全球赛助威（后台点击，整个任务不需要把游戏切到前台）。

采样来源：screenshots/samples/20261207_000821
（2026-12-07 00:08:21–00:08:46，1412×794，15 次点击，对应本次脚本的完整链路）

用户口径（2026-12-07 00:19）：
  「这个脚本不需要前台。助威就点榜一。」
  → 全程走 PostMessage 合成点击（self.click），不做 bring_game_front / pin_game_top / tap_real；
  → 助威对象固定为「协会名单」榜单第一张卡（榜一），不按名字找卡，也不做成配置项。

流程（括号里是采样点击时间戳，rel 坐标 = 1412×794 客户区归一值；帧号对应 clicks.jsonl 的 file 字段）：
  1) 主城顶栏「协会全球赛」→ 侧边卡片（t=22.98，落点在标签上方图标 0.3562,0.073；帧 5–10）
  2) 卡片底部按钮 → 直接到「开赛预告」页（t=24.77，0.7712,0.67；帧 12 起右栏出现「协会名单」）。
     卡片按钮文案就是「进入赛事」，点下去没有独立赛事落地页；采样里 t=26.51 又在同一相对位置点了
     一下（那一刻画面还没切走，帧 10 仍是主城卡片），属于人工连点，脚本不照抄——点完等判据即可。
  3) 右栏页签「协会名单」→ 协会榜单页（t=29.67，0.9051,0.4194；帧 19/20 是加载中的半成品，
     顶栏计数从 1/3 爬到 3/3，帧 21 起左上出现「2026 EWCS」才算就绪）
  4) 榜单第一张协会卡（榜一）→ 「战绩信息」面板（t=32.80，0.1877,0.3652；帧 27 点，帧 28 面板 3/3）
  5) 面板右下「助威」连点（t=35.18/36.06/36.58/37.26/37.79/38.52，同一个点 0.596×0.790）：
     奇数次打在「助威」上出奖励弹窗，偶数次落在弹窗外的面板空白把弹窗关掉；
     面板「今日助威:3/3」与顶栏「今日助威次数」同步递减，0/3 是正常出口
  6) 面板右上 X 关面板（t=40.95，0.847,0.185）→ 左上返回（t=42.18）回「开赛预告」
     → 再返回一次（t=43.16）回主城
  采样最后一次点击（t=45.94，0.9766,0.1083）点后帧 65/66 只有背景人物动画差异
  （6582 px 散在 0.057–0.607 × 0.024–0.986 整个人物区），判为无效点击，不写入脚本。

节奏（AGENTS.md「点击节奏必须沿用采样」）：
  相邻点击间隔排序 [0.52,0.53,0.68,0.73,0.88,0.98,1.23,1.74,2.38,2.43,2.78,3.13,3.16]
  → P25 = 0.68 s，换算口径 max(0.30, min(1.20, P25)) = 0.68 s，覆盖到类属性 HUMAN_CLICK_GAP；
  按压时长中位 0.106 s（最小 0.066），合成点击 down_time 取 0.06 s。
  点完一律「判据轮询 + 明确出口」，不写固定长 sleep；卡片是侧边滑入的浮层，
  点它之前先等「剩余时间」读数稳定（连续两次中心差 ≤ STABLE_PX = 8 px）。
"""

import re

from ok import CannotFindException, TaskDisabledException

from src.tasks.BaseEtheriaTask import BaseEtheriaTask, contains, exact
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask

TASK_NAME = '全球赛助威'

# ---------------- 节奏（采样标定，见文件头） ----------------
SAMPLE_CLICK_GAP = 0.68          # 采样 P25（唯一来源：20261207_000821）
CLICK_DOWN = 0.06                # 采样按压时长中位 0.106 s 的一半以上，且 ≥ 0.03
STABLE_PX = 8                    # 浮层/列表停稳判据（与 ArenaTask 同口径）
STABLE_TRIES = 6
STABLE_GAP = 0.30                # 必须 > BaseEtheriaTask.OCR_CACHE_TTL(0.25)，否则两次读数命中同一帧缓存

STEP_WAIT = 9.0                  # 单步认页上限：点完轮询判据，不为「加载中」预设固定等待
POPUP_WAIT = 3.0                 # 点「助威」后等奖励弹窗
COUNT_WAIT = 6.0                 # 面板打开后等「今日助威:X/3」可读
COUNT_MISS_LIMIT = 3             # 连读三次都没有 → 判读屏失败，不当 0 处理
IDLE_LIMIT = 2                   # 连点两次计数不动 → 卡死出口
MAX_CHEER_ROUNDS = 14            # 3 次助威 × 2 击 + 弹窗遮住计数时的重读余量

# ---------------- 文案锚点 ----------------
TOP_ENTRY_TEXT = '协会全球赛'
CARD_TIME_PATTERN = '剩余时间'
EVENT_ENTER_TEXT = '进入赛事'
PREVIEW_TITLE_TEXT = '开赛预告'
RAIL_TEXT = '协会名单'
ROSTER_TABS_TEXT = '国服协会'
ROSTER_COUNT_TEXT = '今日助威次数'
PANEL_TITLE_TEXT = '战绩信息'
PANEL_COUNT_PATTERN = '今日助威'
REWARD_TITLE_TEXT = '获得物品'
REWARD_TIP_TEXT = '点击空白处继续'

# ---------------- 坐标（0–1 相对值，按 1412×794 客户区逐帧 OCR 实测） ----------------
TOP_ENTRY_AREA = (0.29, 0.06, 0.45, 0.13)       # 主城顶栏标签中心 (0.359,0.102)
TOP_ENTRY_POINT = (0.3562, 0.073)               # 采样 t=22.98

CARD_TITLE_AREA = (0.66, 0.34, 0.90, 0.39)      # 侧边卡片标题中心 (0.727,0.364)
CARD_TIME_AREA = (0.61, 0.395, 0.93, 0.44)      # 「剩余时间：27天23小时」中心 (0.749,0.418)
CARD_BTN_POINT = (0.7712, 0.67)                 # 卡片底部按钮，采样 t=24.77

EVENT_ENTER_AREA = (0.70, 0.62, 0.85, 0.72)     # 赛事页「进入赛事」中心 (0.766,0.67)
EVENT_ENTER_POINT = (0.7712, 0.67)              # 采样 t=26.51（与卡片按钮同一相对位置）
# 20261207 00:53 真机实测（cache/_live/preview_stuck.png，1412×794）：
#   同一页面整体比采样帧的 y 小约 0.07（「开赛预告」0.187→0.116、「协会名单」0.421→0.349），
#   采样时期这条链路被严格按采样 y 写的区域全部落空 → 真机卡在「开赛预告」页。
#   下面这些区域一律按「采样值 ∪ 真机值」放宽，判据文本本身页内独有，放宽不会误判。
EVENT_HEADER_AREA = (0.84, 0.00, 0.99, 0.10)    # 榜单页左上「2026 EWCS」（采样 (0.914,0.046)，真机同）

PREVIEW_TITLE_AREA = (0.82, 0.08, 0.97, 0.22)   # 「开赛预告」：真机 x0.863–0.943 / y0.097–0.135，采样 (0.899,0.187)
RAIL_AREA = (0.84, 0.28, 0.99, 0.50)            # 右栏「协会名单」：真机 x0.870–0.949 / y0.320–0.378（中心 0.909,0.349），采样 (0.910,0.421)
RAIL_POINT = (0.909, 0.349)                     # 找不到文本时的兜底点＝真机实测中心

ROSTER_COUNT_AREA = (0.86, 0.00, 0.99, 0.17)    # 榜单页右上「今日助威次数」(0.925,0.092) + 「X/3」(0.944,0.126)，按 0.07 偏移放宽
ROSTER_TABS_AREA = (0.13, 0.09, 0.87, 0.28)     # 国服协会 / 国际服协会 / 东亚服协会，按 0.07 偏移放宽
FIRST_CARD_AREA = (0.09, 0.30, 0.29, 0.47)      # 首卡协会名（采样「七六五弹豆传媒」(0.188,0.412)，含 0.07 偏移余量）
TOP_CARD_POINT = (0.1877, 0.3652)               # 榜单第一张卡（榜一）图标区，采样 t=32.80
CARD_ICON_DY = 0.047                            # 采样里「首卡图标区 y 0.3652」减去「首卡名 y 0.412」＝ -0.047

PANEL_TITLE_AREA = (0.36, 0.08, 0.64, 0.28)     # 「战绩信息」中心 (0.499,0.183)，按 0.07 偏移放宽
PANEL_COUNT_AREA = (0.66, 0.66, 0.88, 0.90)     # 面板右下「今日助威:X/3」中心 (0.735,0.786)，按 0.07 偏移放宽
PANEL_CLOSE_POINT = (0.847, 0.185)              # 面板右上 X，采样 t=40.95
CHEER_AREA = (0.50, 0.66, 0.70, 0.90)           # 「助威」按钮（文本定位优先）；右侧「今日助威:X/3」在 x≥0.70，不在本区
CHEER_POINT = (0.596, 0.790)                    # 「助威」按钮中心 (0.597,0.784)，采样同一个点交替切两次
REWARD_TITLE_AREA = (0.36, 0.08, 0.64, 0.28)    # 奖励弹窗「获得物品」中心 (0.499,0.182)
REWARD_TIP_AREA = (0.33, 0.74, 0.67, 0.95)      # 弹窗底部「点击空白处继续」中心 (0.498,0.850)
BACK_POINT = (0.0722, 0.0479)                   # 左上返回，采样 t=42.18 / 43.16

COUNT_PATTERN = re.compile(r'(\d)\s*[/／|]\s*(\d)')
COUNT_LOOSE = re.compile(r'(\d)\D{0,2}(\d)')


class RaceCheerTask(EtheriaOneTimeTask, BaseEtheriaTask):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）

    # 业务接入框架（YES-BD2 外壳类属性）：应援有次数，不自动重试
    start_from_home = True
    frozen_retry = False

    # 本页采样 P25 = 0.68 s；基类默认 0.4 s 来自竞技场采样，这里按本页覆盖
    HUMAN_CLICK_GAP = SAMPLE_CLICK_GAP

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = TASK_NAME
        self._last_cheer_point = None   # 助威按钮实测落点，关弹窗时复用同一个点
        # 全程后台点击，没有任何可调参数
        self.description = ('主城顶栏「协会全球赛」→ 卡片按钮 → 「进入赛事」→ 右栏「协会名单」'
                            '→ 点榜单第一张协会卡 → 「助威」连点到「今日助威:0/3」为止'
                            '（后台点击，不需要前台）')

    # ---------------- 生命周期 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        # 用户口径：不需要前台。这里不调 bring_game_front / pin_game_top。
        self.log_info(f'全球赛助威按后台方式运行（点击间隔沿用采样 P25={self.HUMAN_CLICK_GAP:.2f}s）')
        try:
            self.do_run()
        except TaskDisabledException:
            raise
            self.log_info('任务被手动停止')
        except Exception as error:
            self.record_failure(error)
            self.log_error('全球赛助威任务异常结束', error)

    def do_run(self):
        self.stage(type(self).__name__ + ' · 开始')
        if not self.go_to_main():
            raise CannotFindException('开始时没有回到主城')
        self.open_event_card()
        self.enter_preview()
        self.open_roster()
        if self.count_left() == 0:
            # 重复运行时今日次数已用完：不用再点开面板，直接收尾（榜单顶栏计数与面板同源）
            self.log_info('榜单显示今日助威次数已用完（0/3），本次不再打开战绩面板')
            self.back_to_main()
            return
        self.open_top_card()
        clicks = self.cheer_until_exhausted()
        self.log_info(f'助威结束：点「助威」{clicks} 次，计数已到 0/3')
        self.back_to_main()

    # ---------------- 基础动作 ----------------

    def tap_rel(self, rel_x, rel_y, name=None):
        """相对坐标点击：换算成像素后统一走 self.click（内含 HUMAN_CLICK_GAP 与 down_time 下限）。"""
        self.click(int(self.width * rel_x), int(self.height * rel_y),
                   name=name, down_time=CLICK_DOWN)
        self.invalidate_ocr()

    def stable_box(self, pattern, area, what):
        """等浮层停稳再取框：走基类 `consensus_box`（YES-BD2 多点共识，最后几帧必须同簇）。

        旧版是「连续两次读数中心差 ≤8 px」，浮层滑入时常常正好有一对读数凑巧靠得近，
        于是点的还是动画中间帧；现在要求 6 帧里 5 帧同簇、最后 3 帧都在簇内。
        一直动就按最后一次读数走，与旧行为一致。
        """
        seen = []

        def look():
            box = self.find_text(pattern, area)
            if box is not None:
                seen.append(box)
            return box

        result = self.consensus_box(look, label=what)
        if result and seen:
            return seen[-1]
        if seen:
            self.log_warning(f'{what}一直没停稳，按最后一次读数点')
            return seen[-1]
        return None

    def region_stable(self, area, what):
        """列表/浮层入场动画期不点：同一区域连续两次读到的文案完全一致才算停稳。

        榜单是可滚动的卡片列表，入场时卡片位置还在动；连续两次读一致才认坐标
        （对应项目 AGENTS.md「动画/列表类控件必须先判位置稳定」）。
        """
        previous = None
        for _ in range(STABLE_TRIES):
            self.invalidate_ocr()
            texts = tuple(self.ocr_texts(area))
            if texts and texts == previous:
                return texts
            if previous is not None:
                self.log_info(f'{what}内容还在变（{previous} → {texts}），等它停稳')
            previous = texts
            self.sleep(STABLE_GAP)
        if previous:
            self.log_warning(f'{what}等了 {STABLE_TRIES} 次仍在变，按当前读数点')
        return previous

    @staticmethod
    def _parse_count(texts):
        """从一块区域的文本里解析「X/Y」：只认「数字 + 分隔符 + 数字」，不认带字母的标题。

        排行榜右上区域里「2026 EWCS」这类标题也含数字（真机放宽区域后它正好落在区内），
        旧实现用 COUNT_LOOSE 去拼全文，会把 2026 读成 2/X —— 所以先按单框严格匹配，
        再退到「单框两位数字」，最后才退到「两框分离」的 OCR 掉分隔符情形。
        """
        for text in texts:
            match = COUNT_PATTERN.search(text)
            if match is not None:
                left, total = int(match.group(1)), int(match.group(2))
                if 0 <= left <= total <= 9:
                    return left
        for text in texts:
            digits = re.findall(r'\d', text)
            if len(digits) == 2 and len(text) <= 4:
                left, total = int(digits[0]), int(digits[1])
                if 0 <= left <= total <= 9:
                    return left
        for index, text in enumerate(texts):
            if not re.fullmatch(r'\d{1,2}', text):
                continue
            for follower in texts[index + 1:index + 2]:
                pair = re.findall(r'\d', text + follower)
                if len(pair) == 2:
                    left, total = int(pair[0]), int(pair[1])
                    if 0 <= left <= total <= 9:
                        return left
        return None

    def count_left(self):
        """读「今日助威:X/3」的剩余次数：先读面板右下，再退回顶栏右上；读不到回 None（不当 0）。

        只在战绩面板或协会榜单上读：真帧里「开赛预告」页右上也有个孤立数字，
        不加页面闸门时会被当成计数（20261207_000821 帧 19/20 实测读到 1/3）。
        奖励弹窗盖住面板时计数也读不到，此时回 None，由调用方等面板重现再读。
        """
        if self.panel_visible():
            areas = (PANEL_COUNT_AREA,)
        elif self.roster_visible():
            areas = (ROSTER_COUNT_AREA,)
        else:
            return None
        for area in areas:
            texts = self.ocr_texts(area)
            if not texts:
                continue
            left = self._parse_count(texts)
            if left is not None:
                return left
        return None

    # ---------------- 页面判据 ----------------

    def card_visible(self):
        return (self.has_text(contains(CARD_TIME_PATTERN), CARD_TIME_AREA)
                or self.has_text(contains('全球赛'), CARD_TITLE_AREA))

    def enter_visible(self):
        return self.has_text(contains(EVENT_ENTER_TEXT), EVENT_ENTER_AREA)

    def event_page_visible(self):
        """赛事页（EWCS）判据：左上「2026 EWCS」。卡片弹窗与开赛预告页也带这行标题。"""
        return self.has_text(contains('EWCS'), EVENT_HEADER_AREA)

    def preview_visible(self):
        return self.has_text(contains(PREVIEW_TITLE_TEXT), PREVIEW_TITLE_AREA)

    def roster_visible(self):
        """协会榜单就绪：左上「2026 EWCS」+ 顶栏计数（或三服页签），且没有战绩面板压在上面。

        两个反例都来自 20261207_000821：帧 19/20 是加载中的半成品页（只有「今日助威次数」、
        计数还在 1/3 → 3/3 地爬），没有 EWCS 标题，不能算就绪，否则会在加载动画里点；
        帧 28 起榜单一栏被战绩面板盖住，此时「榜单可见」也不再成立。
        """
        if self.panel_visible() or not self.event_page_visible():
            return False
        return (self.has_text(contains(ROSTER_COUNT_TEXT), ROSTER_COUNT_AREA)
                or self.has_text(contains(ROSTER_TABS_TEXT), ROSTER_TABS_AREA))

    def panel_visible(self):
        return (self.has_text(contains(PANEL_TITLE_TEXT), PANEL_TITLE_AREA)
                or self.has_text(contains(PANEL_COUNT_PATTERN), PANEL_COUNT_AREA))

    def reward_visible(self):
        return (self.has_text(contains(REWARD_TIP_TEXT), REWARD_TIP_AREA)
                or self.has_text(contains(REWARD_TITLE_TEXT), REWARD_TITLE_AREA))

    # ---------------- 逐段推进 ----------------

    def open_event_card(self):
        """主城顶栏「协会全球赛」→ 侧边卡片（卡片从右侧滑入，停稳后才点按钮）。"""
        box = self.find_text(contains(TOP_ENTRY_TEXT), TOP_ENTRY_AREA)
        if box is not None:
            self.click(box, name=f'顶栏「{TOP_ENTRY_TEXT}」', down_time=CLICK_DOWN)
        else:
            self.log_warning(f'顶栏没读到「{TOP_ENTRY_TEXT}」，按采样坐标 {TOP_ENTRY_POINT} 点')
            self.tap_rel(*TOP_ENTRY_POINT, name=f'顶栏「{TOP_ENTRY_TEXT}」(兜底坐标)')
        self.invalidate_ocr()
        if not self.wait_for(self.card_visible, time_out=STEP_WAIT, poll=0.35):
            raise CannotFindException('点了顶栏「协会全球赛」没等到侧边卡片')
        self.stable_box(contains(CARD_TIME_PATTERN), CARD_TIME_AREA, '侧边卡片')
        self.log_info('侧边卡片已展开并停稳')

    def enter_preview(self):
        """卡片按钮 → 赛事页「进入赛事」→ 「开赛预告」页。

        采样里这两下点在同一个相对位置（0.7712,0.67），而且两处按钮文案都叫「进入赛事」
        （卡片底部按钮 = 赛事页金色按钮，帧 5–10 实测：卡片开着时 enter 判据已为真）。
        所以先点一下卡片按钮、认赛事页标题，再点「进入赛事」，最后以「开赛预告」为到达判据；
        真没到才补一下，不靠固定等待硬撑。
        """
        self.tap_rel(*CARD_BTN_POINT, name='卡片底部按钮')
        if not self.wait_for(lambda: self.event_page_visible() or self.preview_visible(),
                             time_out=STEP_WAIT, poll=0.35):
            raise CannotFindException('点了卡片底部按钮没进赛事页')
        if not self.preview_visible():
            self.click_enter_button()
            if not self.wait_for(self.preview_visible, time_out=STEP_WAIT, poll=0.35):
                self.log_warning(f'点了「{EVENT_ENTER_TEXT}」还没到「{PREVIEW_TITLE_TEXT}」，补点一次')
                self.click_enter_button()
                if not self.wait_for(self.preview_visible, time_out=STEP_WAIT, poll=0.35):
                    raise CannotFindException('点了「进入赛事」没到「开赛预告」页')
        self.log_info('已进入「开赛预告」')

    def click_enter_button(self):
        box = self.find_text(contains(EVENT_ENTER_TEXT), EVENT_ENTER_AREA)
        if box is not None:
            self.click(box, name=f'「{EVENT_ENTER_TEXT}」', down_time=CLICK_DOWN)
        else:
            self.tap_rel(*EVENT_ENTER_POINT, name=f'「{EVENT_ENTER_TEXT}」(兜底坐标)')
        self.invalidate_ocr()

    def open_roster(self):
        """右栏页签「协会名单」→ 协会榜单页。"""
        box = self.find_text(contains(RAIL_TEXT), RAIL_AREA)
        if box is not None:
            self.click(box, name=f'右栏「{RAIL_TEXT}」', down_time=CLICK_DOWN)
        else:
            self.log_warning(f'右栏没读到「{RAIL_TEXT}」，按真机实测坐标 {RAIL_POINT} 点')
            self.tap_rel(*RAIL_POINT, name=f'右栏「{RAIL_TEXT}」(兜底坐标)')
        self.invalidate_ocr()
        if not self.wait_for(self.roster_visible, time_out=STEP_WAIT, poll=0.35):
            raise CannotFindException('点了「协会名单」没到榜单页')
        self.log_info('已到协会榜单页')

    def first_card_point(self):
        """榜一首卡的可点落点：用首卡名框实测中心，往上抬 CARD_ICON_DY 落到图标区。

        采样里首卡名中心 (0.188,0.412)、实际点中图标区 (0.1877,0.3652)，差 0.047；
        真机整页比采样上移约 0.07，所以不能写死坐标，按实测名框反推落点。
        """
        box = self.find_text(re.compile(r'.+'), FIRST_CARD_AREA)
        if box is None:
            return TOP_CARD_POINT
        width = float(getattr(self, 'width', 0) or 0) or 1.0
        height = float(getattr(self, 'height', 0) or 0) or 1.0
        cx = (float(box.x) + float(box.width) / 2.0) / width
        cy = (float(box.y) + float(box.height) / 2.0) / height
        return (cx, cy - CARD_ICON_DY)

    def open_top_card(self):
        """榜单第一张卡（榜一）→ 「战绩信息」面板；面板计数读得出来才算到位。

        榜单是可滚动的卡片列表，先等首卡那一行的文案连续两次读一致（列表停稳），
        再点首卡图标区——落点由首卡名框实测中心反推，不在入场动画里点。
        """
        if not self.region_stable(FIRST_CARD_AREA, '榜单首卡'):
            raise CannotFindException('协会榜单上没有读到第一张协会卡')
        point = self.first_card_point()
        self.log_info(f'点榜单第一张协会卡，落点 {point[0]:.3f},{point[1]:.3f}')
        self.tap_rel(*point, name='榜单第一张协会卡')
        if not self.wait_for(self.panel_visible, time_out=STEP_WAIT, poll=0.35):
            raise CannotFindException('点了榜单第一张卡没等到「战绩信息」面板')
        if not self.wait_for(lambda: self.count_left() is not None, time_out=COUNT_WAIT, poll=0.35):
            self.log_warning('面板已开，但「今日助威:X/3」还没读出来，先试着助威一次看计数是否变化')
        else:
            self.log_info(f'战绩面板已打开，剩余助威次数 {self.count_left()}/3')

    # ---------------- 助威 ----------------

    def cheer_point(self):
        """「助威」按钮落点：优先按文本框实测中心（真机整页比采样上移约 0.07，坐标不可写死）。"""
        box = self.find_text('助威', CHEER_AREA)
        if box is None:
            return CHEER_POINT
        width = float(getattr(self, 'width', 0) or 0) or 1.0
        height = float(getattr(self, 'height', 0) or 0) or 1.0
        return ((float(box.x) + float(box.width) / 2.0) / width,
                (float(box.y) + float(box.height) / 2.0) / height)

    def dismiss_reward(self):
        """关奖励弹窗：在「助威」按钮同一个点打第二下（弹窗外的面板空白），弹窗吃掉这一下后消失。"""
        point = getattr(self, '_last_cheer_point', None) or CHEER_POINT
        for attempt in range(2):
            self.tap_rel(*point, name='关奖励弹窗' if attempt == 0 else '关奖励弹窗(补)')
            if self.wait_for(lambda: not self.reward_visible(), time_out=2.5, poll=0.25):
                return True
            self.log_warning('奖励弹窗没关掉，再补一下空白')
        return False

    def cheer_until_exhausted(self):
        """连点「助威」到「今日助威:0/3」；计数读不到算读屏失败，连点两次不动算卡死。"""
        clicks = 0
        idle = 0
        miss = 0
        for _ in range(MAX_CHEER_ROUNDS):
            left = self.count_left()
            if left is None:
                miss += 1
                self.log_warning(f'读不到「今日助威:X/3」（第 {miss} 次）')
                if miss >= COUNT_MISS_LIMIT:
                    raise CannotFindException('战绩面板上连读三次都读不到「今日助威:X/3」')
                self.sleep(0.4)
                continue
            miss = 0
            if left <= 0:
                return clicks
            before = left
            point = self.cheer_point()
            self._last_cheer_point = point
            self.tap_rel(point[0], point[1], name='助威')
            clicks += 1
            if self.wait_for(self.reward_visible, time_out=POPUP_WAIT, poll=0.3):
                self.log_info(f'助威生效（计数 {before}/3），弹出「{REWARD_TITLE_TEXT}」')
                self.dismiss_reward()
                # 弹窗盖住面板标题与计数时不读计数，等面板重现再读
                self.wait_for(self.panel_visible, time_out=3.0, poll=0.3)
            else:
                self.log_warning(f'点了「助威」没看到奖励弹窗（计数 {before}/3），继续核对计数')
            after = self.count_left()
            if after is None:
                self.log_warning('助威后读不到计数，按已推进处理，下一轮重读')
                idle = 0
                continue
            if after >= before:
                idle += 1
                self.log_warning(f'点「助威」后计数没变（{before}/3 → {after}/3），第 {idle} 次')
                if idle >= IDLE_LIMIT:
                    raise CannotFindException('连点两次「助威」计数都没变，停住等人工确认')
            else:
                idle = 0
                self.log_info(f'助威计数 {before}/3 → {after}/3')
        raise CannotFindException(f'点了 {clicks} 次「助威」还没到 0/3')

    # ---------------- 收尾 ----------------

    def back_to_main(self):
        """关面板 → 左上返回（采样两次）→ 主城；返回按不动就交给 go_to_main 兜底。"""
        if self.panel_visible():
            self.tap_rel(*PANEL_CLOSE_POINT, name=f'关「{PANEL_TITLE_TEXT}」面板')
            if not self.wait_for(lambda: not self.panel_visible(), time_out=4.0, poll=0.3):
                self.log_warning('「战绩信息」面板没关掉，继续按返回尝试')
        for index in range(3):
            if self.is_main():
                self.log_info(f'已回到主城（返回 {index} 次）')
                return True
            self.tap_rel(*BACK_POINT, name=f'左上返回({index + 1})')
        if self.go_to_main():
            self.log_info('已通过 go_to_main 回到主城')
            return True
        self.log_warning('收尾没能回到主城，请手动退出全球赛页面')
        return False
