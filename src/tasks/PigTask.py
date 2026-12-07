"""鸿运金猪（活动页砸金猪）：领任务票券 → 连点「砸一下」→ 一直点到「福运彩券不足」。

流程、坐标、文案全部来自 2026-12-06 23:27:43–23:28:23 的界面采样
（screenshots/samples/20261206_232743，105 帧 / 29 次点击 / 2 次拖拽 / 30 次滚轮），
关键文案另用 _probe_ocr_frame.py 逐帧核对过 OCR 是否真读得到：

  主城左列「活动」(0.087, 0.178) → 活动页左列纵向标签列表
  → 纵向滑动（采样：滚轮向下 14 格 + 两次上拖 0.767→0.605 / 0.751→0.564）
    直到左侧读到「鸿运金猪」（标签中心实测 x≈0.108）
  → 点标签 → 鸿运金猪页：右上大标题「鸿运金猪」(中心 0.860, 0.157) +「剩余时间」，
    中间金色「砸一下」(点 0.497, 0.699)，右侧三行任务：
    领取每日进度奖励5次 / 完成凶影追缉战斗10次 / 完成熔断禁区战斗10次
  → 右侧票券图标列（x≈0.795）逐行点一次领票，弹「获得物品：福运彩券」，
    同一点再点一次关掉弹窗；领掉的那一行会变灰并沉到列表底部
  → 「砸一下」反复点：每次弹「获得物品：伊瑟币 ×N / 累积获取」，同一点即关
  → 票耗尽后再点「砸一下」，屏幕中部（0.443–0.556, 0.472–0.529）弹「福运彩券不足」
  → 左上返回回主城

用户口径（2026-12-06）：
  - 「不需要管它显示什么，就一直点，一直点，一直点到出现彩票不足为止」
  - 「最多点几次、最多滑动几次，都不需要设置。点就一直点到彩券不足，滑就一直滑到标签出现」
    → 点击次数与滑动次数都**没有**做成配置项，出口只有「读到提示」与「标签出现」；
      另留两个卡死出口（不是可调项）：连点期间彻底没动静 / 列表滑到底也不再动。
  - 「这个脚本需要滑动活动页面，所以要提到前台」→ 全程前台真实鼠标事件。

节奏（AGENTS.md：按采样 P25 定量）：
  砸一下连点 21 次相邻间隔 P25 = 0.607 s（中位 0.887，最小 0.46），单次按压中位 0.091 s。
  本脚本每次点击后要把中带 OCR 一遍才知道有没有出提示，实际约 1.0 s 一下，比采样慢；
  票本来只有 5 张，不抢这一点时间，换来的是「提示一定读得到」。
"""

from ok import CannotFindException, TaskDisabledException

from src.tasks.BaseEtheriaTask import BaseEtheriaTask, contains
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask

TASK_NAME = '鸿运金猪'

# ---------------- 坐标（0–1 相对值，按 1412×794 客户区、逐帧 OCR 实测） ----------------
MAIN_ACTIVITY_AREA = (0.02, 0.10, 0.16, 0.28)   # 主城左列「活动」
MAIN_ACTIVITY_POINT = (0.087, 0.178)            # 读不到文字时的兜底入口
ACTIVITY_LIST_AREA = (0.05, 0.10, 0.20, 0.95)   # 活动页左列纵向标签列表（右上大标题在 0.77+，不重叠）
PIG_TAG = '鸿运金猪'
PIG_TAG_CLICK_X = 0.152                         # 标签行右半部（采样点 0.1544, 0.7028）
PIG_TITLE_AREA = (0.72, 0.09, 0.98, 0.25)       # 金猪页右上「鸿运金猪」(0.774–0.946, 0.111–0.204)
SMASH_AREA = (0.40, 0.66, 0.52, 0.74)            # 「砸一下」文字 (0.430–0.475, 0.680–0.713)
SMASH_POINT = (0.497, 0.699)                    # 采样 21 次连点都落在这点（按钮比文字宽）
BACK_POINT = (0.072, 0.055)                     # 左上返回

# 右侧任务行：三行行名的实测中心 y = 0.6215 / 0.7387 / 0.8564，行距约 0.117
TICKET_ROW_AREA = (0.68, 0.56, 0.94, 0.90)
TICKET_ROW_TEXTS = ('领取每日进度奖励', '完成凶影追缉战斗', '完成熔断禁区战斗')
TICKET_X = 0.795                                # 票券图标列（三行图标中心实测 0.787 / 0.800 / 0.793）
TICKET_ROW_DY = 0.010                           # 采样点比行名中心低约 0.013，落在行内偏下更稳
TICKET_TEXT_Y = (0.6215, 0.7387, 0.8564)        # 读不到行名时按这三行兜底
TICKET_TRIES = 2                                # 同一行点两次都没弹奖励 → 判已领过

# 屏幕中带：票不足提示、领票弹窗物件名、砸票弹窗物件名 **全都**落在这条带里，
# 所以每次点击后只做这一次局部 OCR，就能同时判「出没出提示」「出没出奖励」
MID_BAND = (0.34, 0.42, 0.66, 0.60)
SHORT_TEXT = '福运彩券不足'
SHORT_MARK = '不足'
REWARD_MARKS = ('福运彩券不足', '福运彩券', '伊瑟币', '累积获取')
POPUP_TIP_AREA = (0.38, 0.82, 0.62, 0.92)       # 「点击空白处继续」(中心 0.500, 0.849)

# 纵向滑动：真机上「滚轮滑不动这个活动页」，只能拖拽。
# 照抄副本挑战的列表拖法（DungeonTask.py drag_list → swipe_relative，参数同名同值）。
# duration 单位是秒：swipe_relative → 基类 swipe 里 ms = int(duration * 1000)，0.6 就是 600 ms。
LIST_DRAG_X = 0.15
LIST_DRAG_Y_BOTTOM = 0.80
LIST_DRAG_Y_TOP = 0.66
LIST_DRAG_DURATION = 0.6

# 活动标签名（左列读到任意一个就算在活动页；鸿运金猪页也在这页里叠着，所以不看页面本身）
KNOWN_TAGS = (
    '新赛季前瞻', '异界奇遇记', '异象试锋芒', '自异界的来访者', '原质突破', '源器工坊',
    '盈满的挽留', '异星通行证', '源格觉醒', PIG_TAG, '源器回收协议', '回归邀约', '超链之邀',
)

# ---------------- 节奏 ----------------
CLICK_GAP = 0.6          # 砸一下连点采样 P25 = 0.607 s
CLAIM_GAP = 0.7          # 领票那组间隔实测 0.558–0.893 s
READ_DELAY = 0.25        # 点完等这么久再读中带（提示只亮约 1 秒，别拖到它消失）
POPUP_POLL_WAIT = 1.2    # 等奖励弹窗出现的上限
POPUP_POLL = 0.3
SCROLL_SETTLE = 0.9      # 滑完等列表停稳再读；读的是停稳后的框，不是入场动画中间帧
IDLE_LIMIT = 30          # 连点这么多次既没奖励也没提示 → 判界面异常（卡死出口，不是配置项）
STUCK_ROUNDS = 3         # 连续这么多轮滑动列表文本都没变 → 判滑到底（同上）
PIG_WAIT = 8.0
HOME_WAIT = 8.0
POLL = 0.4


class PigTask(EtheriaOneTimeTask, BaseEtheriaTask):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）

    # 业务接入框架（YES-BD2 外壳类属性）：砸票到券不足为止，重来没有意义，不自动重试
    start_from_home = True
    frozen_retry = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = TASK_NAME
        # 两个上限按用户要求不做成配置项：任务没有任何可调参数
        self.description = ('活动 → 左列滑到「鸿运金猪」→ 领三行任务票券 → 连点「砸一下」，'
                            '一直点到「福运彩券不足」为止（前台任务：运行期间别把游戏切到后台）')
        self._ticket_miss = {}

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        # 活动左列是纵向滚动列表，合成点击与消息滚轮在窗口失焦时会被 UE 丢掉（采样走的也是全局鼠标）
        self.bring_game_front()
        self.log_info('鸿运金猪按前台方式运行：活动列表要滑动，掉到后台滑不动')
        try:
            if not self.ensure_foreground():
                self.log_warning('游戏没拿到前台：活动列表只能前台拖拽，这时候拖大概率没动静'
                                 '（任务开始时已提前台，只有中途被抢走才这样）')
            self.do_run()
        except TaskDisabledException:
            raise
            self.log_info('任务被手动停止')
        except Exception as error:
            self.record_failure(error)
            self.log_error('鸿运金猪任务异常结束', error)
        finally:
            self.pin_game_top(False)

    def do_run(self):
        self.stage(type(self).__name__ + ' · 开始')
        self.go_to_main()
        self.open_pig_page()
        claimed = self.claim_tickets()
        self.log_info(f'领票结束：本次领到 {claimed} 张福运彩券')
        clicks = self.smash_until_empty()
        self.log_info(f'砸票结束：共点「砸一下」{clicks} 次，读到了「{SHORT_TEXT}」')
        self.back_to_main()
        self.log_info(f'{TASK_NAME}任务结束')

    # ---------------- 读屏小工具 ----------------

    def _rel_center(self, box):
        width = float(getattr(self, 'width', 0) or 0) or 1.0
        height = float(getattr(self, 'height', 0) or 0) or 1.0
        cx = (float(getattr(box, 'x', 0) or 0) + float(getattr(box, 'width', 0) or 0) / 2.0) / width
        cy = (float(getattr(box, 'y', 0) or 0) + float(getattr(box, 'height', 0) or 0) / 2.0) / height
        return cx, cy

    def band_texts(self):
        """读屏幕中带，一次局部 OCR。

        全屏 OCR 约 0.6 秒，连点几十次就是几十秒白等；中带只有屏幕的 12%，
        而「福运彩券不足」「福运彩券」「伊瑟币」「累积获取」全都落在这条带里
        （逐帧实测中心 y：0.501 / 0.572 / 0.518 / 0.578）。
        """
        try:
            boxes = self.ocr(box=self.box_of_screen(*MID_BAND)) or []
        except Exception as error:
            self.log_debug(f'中带 OCR 失败（{error!r}）')
            return []
        return [getattr(box, 'name', '') or '' for box in boxes]

    def ticket_short(self, names):
        """票不足提示。注意页面说明文字写的是「福运彩卷」（卷），提示是「福运彩券不足」，只认后者。"""
        return any(SHORT_MARK in name for name in names)

    def reward_popup(self, names):
        """奖励弹窗：物件名「福运彩券」/「伊瑟币」/「累积获取」出现即认为弹窗打开了。"""
        for name in names:
            if SHORT_MARK in name:
                continue                      # 「福运彩券不足」是提示，不是弹窗物件名
            if any(mark in name for mark in REWARD_MARKS):
                return True
        return False

    def wait_reward_popup(self, time_out=POPUP_POLL_WAIT):
        return self.wait_for(lambda: self.reward_popup(self.band_texts()),
                             time_out=time_out, poll=POPUP_POLL)

    def popup_tip_visible(self):
        """底部「点击空白处继续」——奖励弹窗的另一半判据，中带读不到时用它确认。"""
        return bool(self.find_text(contains('点击空白处继续'), POPUP_TIP_AREA))

    # ---------------- 认页 ----------------

    def on_activity_page(self):
        """活动页：左列读到任意一个已知活动标签（鸿运金猪页也叠在这页里）。

        一次读屏后本地匹配，不按标签逐个跑 OCR（13 个标签 = 13 次裁图 OCR 就白等十几秒）。
        """
        names = self.names_in(ACTIVITY_LIST_AREA)
        return any(tag in name for tag in KNOWN_TAGS for name in names)

    def on_pig_page(self):
        """鸿运金猪页：右上大标题「鸿运金猪」，或中间「砸一下」。"""
        return bool(self.find_text(contains(PIG_TAG), PIG_TITLE_AREA)
                    or self.find_text(contains('砸一下'), SMASH_AREA))

    def pig_page_visible(self):
        """兜底认页：标题/按钮被弹窗盖住时，靠右侧三行任务名认（金猪页专属内容）。"""
        return self.on_pig_page() or bool(self.ticket_rows())

    # ---------------- 走进鸿运金猪 ----------------

    def open_pig_page(self):
        if self.on_pig_page():
            self.log_info('已经在鸿运金猪页')
            return
        if not self.on_activity_page():
            self.click_activity_entry()
        if not self.on_activity_page():
            self.dump_texts('点「活动」后没看到活动列表，当前屏幕文本')
            raise CannotFindException('点「活动」后没进活动页')
        self.scroll_to_pig()
        self.click_pig_tag()
        if not self.wait_for(self.on_pig_page, time_out=PIG_WAIT, poll=POLL):
            self.dump_texts('点「鸿运金猪」后没进活动页，当前屏幕文本')
            raise CannotFindException('点「鸿运金猪」后没进鸿运金猪页')

    def click_activity_entry(self):
        box = self.find_text(contains('活动'), MAIN_ACTIVITY_AREA)
        if box is not None:
            cx, cy = self._rel_center(box)
            self.tap_real(cx, cy, after_sleep=1.0, name='主城活动')
        else:
            self.log_info('主城左列没读到「活动」，用兜底坐标点入口')
            self.tap_real(*MAIN_ACTIVITY_POINT, after_sleep=1.0, name='主城活动(坐标)')
        if not self.wait_for(self.on_activity_page, time_out=HOME_WAIT, poll=POLL):
            self.log_warning('点「活动」后左列还没读到活动标签，继续往下走，滑一次再看')

    def scroll_to_pig(self):
        """一直往下滑左侧标签列表，直到读到「鸿运金猪」。

        用户口径：「滑就一直滑到标签出现」——不设滑动次数上限。
        出口：标签出现；或列表到底（连续 STUCK_ROUNDS 轮左列文本完全不变）。
        """
        box = self.find_text(contains(PIG_TAG), ACTIVITY_LIST_AREA)
        if box is not None:
            self.log_info('活动列表里已经能看到「鸿运金猪」，不用滑')
            return box
        before = ''
        stuck = 0
        rounds = 0
        while not self.stop_requested():
            rounds += 1
            moved = self.drag_list_once()
            self.sleep(SCROLL_SETTLE)
            box = self.find_text(contains(PIG_TAG), ACTIVITY_LIST_AREA)
            if box is not None:
                self.log_info(f'第 {rounds} 次滑动后看到「鸿运金猪」')
                return box
            now = '|'.join(self.ocr_texts(ACTIVITY_LIST_AREA))
            # 读空也算「没变」：原写法 `if now and now == before` 在读空时短路，
            # 列表一旦整列读不出来就永远不计数，滑到天荒地老（2026-12-07 抽查）。
            if now == before or not moved:
                stuck += 1
                # 滑不动先怀疑「没拿到前台」：合成拖拽在后台会被 UE 丢掉，
                # 这时候判「到底」是错的，先拉一次前台再滑。
                if stuck < STUCK_ROUNDS and not self.ensure_foreground():
                    self.log_warning('列表滑动没反应，且游戏不在前台；这一轮可能白滑')
                if stuck >= STUCK_ROUNDS:
                    self.dump_texts(f'滑了 {rounds} 次也没看到「鸿运金猪」', ACTIVITY_LIST_AREA)
                    raise CannotFindException('活动列表滑到底也没找到「鸿运金猪」')
            else:
                stuck = 0
            before = now
            if rounds % 3 == 0:
                self.log_info(f'已滑动 {rounds} 次，左列当前文本：{now}')

        if self.stop_requested():
            raise TaskDisabledException('用户停止')
    def ensure_foreground(self, tries=3):
        """拖拽只在游戏前台才落到游戏身上：拿到前台返回 True，拿不到就如实说明。

        照抄 DungeonTask 的做法（先激活、隔 0.3 s 再激活一次、仍失败只告警），
        差别是这里重试次数可传，且日志里写清第几次没拿到。
        """
        for attempt in range(1, tries + 1):
            if self.activate_game():
                if attempt > 1:
                    self.log_info(f'第 {attempt} 次激活后拿到了游戏前台')
                return True
            self.log_warning(f'第 {attempt} 次没能把游戏切到前台，重试')
            self.sleep(0.4)
        return False

    def drag_list_once(self):
        """上拖一次：照抄副本挑战（DungeonTask.drag_list → swipe_relative）的同一写法。

        走 post_swipe（内部就是 swipe_relative 那条 PostMessage 通路；duration 单位秒，
        0.6 → 600 ms）；窗口不在前台时合成消息不会被消费，所以先确认真拿到了前台。
        返回这一拖是否真的发出去了：没拿到前台时只告警，由调用方按「无效滑」处理。
        """
        if not self.ensure_foreground():
            self.log_warning('没拿到游戏前台：这一拖大概率不会落到游戏上')
            return False
        moved = self.post_swipe(LIST_DRAG_X, LIST_DRAG_Y_BOTTOM,
                                LIST_DRAG_X, LIST_DRAG_Y_TOP,
                                duration=LIST_DRAG_DURATION, settle_time=0.3)
        self.sleep(0.5)
        self.invalidate_ocr()
        return bool(moved)

    def click_pig_tag(self):
        for attempt in range(1, 4):
            box = self.find_text(contains(PIG_TAG), ACTIVITY_LIST_AREA)
            if box is not None:
                _, cy = self._rel_center(box)
                self.tap_real(PIG_TAG_CLICK_X, cy, after_sleep=0.9,
                              name='鸿运金猪标签' + ('' if attempt == 1 else f'(第{attempt}次)'))
            else:
                self.log_info('没读到「鸿运金猪」文字框，用采样坐标点标签')
                self.tap_real(PIG_TAG_CLICK_X, 0.70, after_sleep=0.9,
                              name=f'鸿运金猪(坐标,第{attempt}次)')
            if self.wait_for(self.on_pig_page, time_out=PIG_WAIT, poll=POLL):
                return
        raise CannotFindException('点了三次「鸿运金猪」也没进页面')

    # ---------------- 领票 ----------------

    def ticket_rows(self):
        """读右侧任务行：[(行名, 行名中心 y)]，按 y 从小到大（最上面那行优先）。

        领掉的行会变灰并沉到底部，所以每领一张都重新读一次，永远点最上面那条还没领的。
        """
        try:
            boxes = self.ocr(box=self.box_of_screen(*TICKET_ROW_AREA)) or []
        except Exception as error:
            self.log_debug(f'任务行 OCR 失败（{error!r}）')
            return []
        rows = []
        for box in boxes:
            text = (getattr(box, 'name', '') or '').strip()
            for hint in TICKET_ROW_TEXTS:
                if hint in text:
                    _, cy = self._rel_center(box)
                    rows.append((hint, cy))
                    break
        rows.sort(key=lambda item: item[1])
        return rows

    def claim_tickets(self):
        """把三行任务里能领的票券都领掉。

        采样：点票券图标 → 弹「获得物品：福运彩券」→ 同一点再点一次关掉。
        领到的行下沉，行名不变（只是变灰），所以用行名当已领标记，不做颜色判断。
        """
        done = set()
        # 「这一行点过两次没弹奖励」只对本轮有效：同一个任务对象跑第二次时，
        # 上一轮的 miss 计数会让三行全部被当成「已领过」而一张票都不领（2026-12-07 抽查）。
        self._ticket_miss.clear()
        fallback_used = False
        claimed = 0
        while not self.stop_requested():
            rows = self.ticket_rows()
            if rows:
                todo = [(name, cy) for name, cy in rows if name not in done]
            elif not fallback_used:
                fallback_used = True
                self.log_info('读不到任务行文字，退回固定三行坐标各试一次')
                todo = [(f'固定行{i + 1}', y) for i, y in enumerate(TICKET_TEXT_Y) if f'固定行{i + 1}' not in done]
            else:
                todo = []
            if not todo:
                break
            name, cy = todo[0]
            y = cy + TICKET_ROW_DY
            self.tap_real(TICKET_X, y, after_sleep=READ_DELAY, name=f'票券图标（{name}）')
            if self.wait_reward_popup() or self.popup_tip_visible():
                claimed += 1
                self.log_info(f'领到 1 张福运彩券（{name}），本次累计 {claimed}')
                self.tap_real(TICKET_X, y, after_sleep=CLAIM_GAP, name=f'关奖励弹窗（{name}）')
                done.add(name)
                continue
            miss = self._ticket_miss.get(name, 0) + 1
            self._ticket_miss[name] = miss
            if miss >= TICKET_TRIES:
                done.add(name)
                self.log_info(f'「{name}」点了 {miss} 次都没弹奖励，按已领过处理')
            else:
                self.log_info(f'「{name}」这次没弹奖励，再点一次确认')
        if self.stop_requested():
            raise TaskDisabledException('用户停止')
        return claimed

    # ---------------- 砸到底 ----------------

    def smash_until_empty(self):
        """连点「砸一下」，一直点到读出「福运彩券不足」。

        采样里「砸一下」按钮与「获得物品／点击空白处继续」遮罩落在同一位置 (0.497, 0.699)，
        所以对这一点连点就同时完成「砸」与「关弹窗」，不需要分支（用户口径也是「不管它显示什么」）。
        """
        clicks = 0
        rewards = 0
        idle = 0
        while not self.stop_requested():
            self.tap_real(*SMASH_POINT, after_sleep=READ_DELAY, name='砸一下')
            clicks += 1
            names = self.band_texts()
            if self.ticket_short(names):
                self.log_info(f'读到「{SHORT_TEXT}」，连点结束（共 {clicks} 次，读到奖励 {rewards} 次）')
                return clicks
            reward = self.reward_popup(names)
            if reward:
                rewards += 1
                idle = 0
            else:
                idle += 1
                self.log_debug(f'第 {clicks} 次点击没读到奖励弹窗（连续 {idle} 次）')
                if idle >= IDLE_LIMIT:
                    # 弹窗文字有时读不全（实测 00066 帧中带只剩一个「福」），先确认人还在金猪页再收手
                    if self.pig_page_visible():
                        self.log_debug(f'连续 {idle} 次没读到奖励弹窗，但屏幕上仍是鸿运金猪页，继续点')
                        idle = 0
                    else:
                        self.dump_texts('连点既没奖励弹窗也没提示，当前屏幕文本')
                        raise CannotFindException(
                            f'连点 {clicks} 次都没读到奖励或「{SHORT_TEXT}」，界面可能已经不在鸿运金猪页')
            # 奖励弹窗会盖住标题与按钮（实测 00061 帧两处都读不到），所以只在没弹窗时才复查页面
            if not reward and clicks % 20 == 0:
                self.log_info(f'已连点 {clicks} 次（读到奖励 {rewards} 次），继续')
                if not self.on_pig_page():
                    raise CannotFindException('连点期间已离开鸿运金猪页')
            self.sleep(CLICK_GAP)

        if self.stop_requested():
            raise TaskDisabledException('用户停止')
    # ---------------- 回主城 ----------------

    def back_to_main(self):
        for attempt in range(1, 4):
            if self.is_main():
                self.log_info('已经回到主城')
                return True
            self.tap_real(*BACK_POINT, after_sleep=0.9, name=f'返回(第{attempt}次)')
            if self.wait_for(self.is_main, time_out=4.0, poll=POLL):
                self.log_info('已回到主城')
                return True
        self.log_info('连点返回没回主城，交给 go_to_main 兜底')
        return self.go_to_main()
