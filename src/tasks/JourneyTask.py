"""异界纪行：活动 → 异界奇遇记 → 异界纪行 → 签当天一次 → 退回主城。

链路来自 2026-12-05 22:18 的界面采样（会话 20261205_221839，46 帧 + 8 次点击，离线逐帧对齐）：
  主城左列「活动」→ 活动页左列「异界奇遇记」→ 异界奇遇记主页右侧竖排「异界纪行」
  → CHECK-IN 面板（DAY01–07 七格）→ 当天格底部「签到」→ 弹「获得物品」
  →「点击空白处继续」→ 当天格变「已领取」→ 点面板外空白关掉浮层 → 左上返回箭头回主城。

范围（用户 2026-12-05 明确）：只签当天一次，不做补签；签到即领奖，没有单独的领取步骤。

判据取舍：
  - 活动列表必须限定左列（x 0.05–0.22）：hub 底部大标题也叫「异界奇遇记」(0.58,0.85)，
    不限定范围会把 hub 当成活动页。
  - 入口「异界纪行」限定右侧竖排（x 0.86–1.0 / y 0.21–0.31）：签到页左侧艺术字同名 (0.19,0.70)。
  - 签到页独有「本周剩余时间」（hub 只有「剩余时间」，没有「本周」）；弹窗盖上来时
    「已领取 / 待签到」会被压暗读不到，但这一句仍在，所以它当主判据。
  - 「签到」用 exact 且限定 DAY 卡行（y 0.60–0.72）：用 contains 会命中未来天的「待签到」。
  - 成功判据是「已领取」条数 +1（状态变化），不信点击返回；弹窗没关掉前不校验，
    因为压暗层会让 OCR 读不到「已领取」。
"""

from ok import CannotFindException

from src.tasks.BaseEtheriaTask import BaseEtheriaTask, contains, exact
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask

CONF_BACK_MAIN = '结束后回主城'

# ---------------- 坐标（0–1 相对值，按 2026-12-05 采样帧量取） ----------------

# 主城左列「活动」图标（标签中心 0.079,0.217；采样实际点在图标上 0.087,0.178）
MAIN_ACTIVITY_AREA = (0.02, 0.10, 0.16, 0.28)
MAIN_ACTIVITY_POINT = (0.087, 0.178)
# 活动页左列活动卡（异界奇遇记实测中心 0.114,0.305）
ACTIVITY_LIST_AREA = (0.05, 0.14, 0.22, 0.90)
# 异界奇遇记主页右侧竖排入口：异界纪行实测中心 0.921,0.260（图标在上、文字在下，两块都能点）
JOURNEY_ICON_AREA = (0.86, 0.21, 1.0, 0.31)
JOURNEY_ICON_POINT = (0.919, 0.224)
# 2026-12-05 23:50 那次点不动是「点早了」：进 hub 后 1.58 秒就点，右侧入口还没就绪，点击被吞。
# 用户 2026-12-06 反馈「文字也一样能点开」，所以现在按文字框中心点，只保留重试兜底。
# DAY 卡行（七格按钮 y 0.647–0.678，签到实测中心 0.598,0.662）
DAY_CARD_AREA = (0.32, 0.60, 0.88, 0.72)
# 面板外空白：采样实测点这里能关掉签到浮层
CLOSE_OUTSIDE = (0.615, 0.798)
# 各页左上返回箭头
BACK_BTN = (0.072, 0.050)
# 奖励弹窗底部「点击空白处继续」的兜底落点
POPUP_TIP = (0.50, 0.855)

# ---------------- 文案 ----------------

ACTIVITY_ENTRY = '活动'
ACTIVITY_ANCHOR = '异界奇遇记'
JOURNEY_ENTRY = '异界纪行'
CHECKIN_ANCHOR = '本周剩余时间'
CHECKIN_STATE_TEXTS = ('已领取', '待签到', '签到')
CLAIM_TEXT = '签到'
CLAIMED_TEXT = '已领取'
POPUP_ANCHOR = '获得物品'
POPUP_CONTINUE = '点击空白处继续'

ENTRY_WAIT = 15.0
JOURNEY_CLICK_WAIT = 5.0
JOURNEY_CLICK_TRIES = 3
POPUP_WAIT = 6.0
CLAIM_WAIT = 8.0


class JourneyTask(EtheriaOneTimeTask, BaseEtheriaTask):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）
    failure_retry = 1        # 领奖类幂等

    # 业务接入框架（YES-BD2 外壳类属性）：纯签到：同上
    start_from_home = True
    frozen_retry = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '异界纪行'
        self.description = '活动 → 异界奇遇记 → 异界纪行：签当天一次并领掉奖励，签完退回主城'
        self.default_config.update({
            CONF_BACK_MAIN: True,
        })
        self.config_description.update({
            CONF_BACK_MAIN: '签完点返回退回主城；关掉则停在异界奇遇记主页',
        })

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        try:
            self.do_run()
        except CannotFindException as error:
            self.record_failure(error)
            self.log_error('异界纪行任务中断', error)
        except Exception as error:
            self.record_failure(error)
            self.log_error('异界纪行任务异常结束', error)

    def do_run(self):
        self.stage(type(self).__name__ + ' · 开始')
        self.go_to_main()
        self.open_checkin()
        error = None
        claimed = False
        try:
            claimed = self.claim_today()
        except Exception as exc:      # 签到失败也要把浮层关掉、回主城，再把异常抛给 run()
            error = exc
        self.close_checkin()
        if self.config.get(CONF_BACK_MAIN, True):
            self.exit_to_main()
        if error is not None:
            raise error
        if claimed:
            self.log_info('异界纪行任务结束：今天的签到已领取')
        else:
            # 已签过 / 还没到天数：这一环今天不用做，账本记「跳过」而不是「没做成」
            self.done_already('今天没有可签到的格子（已签过或还没到天数）')

    # ---------------- 认页 ----------------

    def on_checkin(self):
        """签到浮层是否在：主判据「本周剩余时间」，兜底「已领取/待签到 + DAY」组合。"""
        if self.has_text(contains(CHECKIN_ANCHOR)):
            return True
        boxes = self._screen_boxes()
        names = self.names_in(None, boxes)
        has_state = any(text in name for text in ('已领取', '待签到') for name in names)
        has_day = any('DAY' in name for name in names)
        return has_state and has_day

    def on_activity_page(self):
        """活动页（还没选活动或已选中），靠左列活动卡区分：hub 底部大标题不在这个范围里。"""
        return self.has_text(contains(ACTIVITY_ANCHOR), area=ACTIVITY_LIST_AREA)

    def _box_in(self, pattern, area):
        """在同一次读屏里按框中心落在 area 里找文本，不走裁像素 OCR。"""
        boxes = self._screen_boxes()
        width = float(getattr(self, 'width', 0) or 0) or 1.0
        height = float(getattr(self, 'height', 0) or 0) or 1.0
        x1, y1, x2, y2 = area
        for box in boxes:
            if not pattern.search(getattr(box, 'name', '') or ''):
                continue
            cx = (float(getattr(box, 'x', 0) or 0) + float(getattr(box, 'width', 0) or 0) / 2.0) / width
            cy = (float(getattr(box, 'y', 0) or 0) + float(getattr(box, 'height', 0) or 0) / 2.0) / height
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                return box
        return None

    # ---------------- 进签到页 ----------------

    def open_checkin(self):
        if self.on_checkin():
            return True
        if not self.on_activity_page():
            if not self.is_main():
                self.go_to_main()
            box = self._box_in(exact(ACTIVITY_ENTRY), MAIN_ACTIVITY_AREA)
            if box is not None:
                self.click(box, after_sleep=1.0, name='主城活动')
            else:
                self.log_info('主城左列没读到「活动」，用兜底坐标点入口')
                self.click_rel(*MAIN_ACTIVITY_POINT, after_sleep=1.0, name='主城活动(坐标)')
            self.invalidate_ocr()
            if not self.wait_until(self.on_activity_page, time_out=ENTRY_WAIT):
                self.dump_texts('没进活动页，当前屏幕文本')
                raise CannotFindException('点「活动」后没看到活动列表')

        box = self._box_in(contains(ACTIVITY_ANCHOR), ACTIVITY_LIST_AREA)
        if box is None:
            self.dump_texts('活动列表没读到「异界奇遇记」，当前屏幕文本')
            raise CannotFindException('活动列表没找到「异界奇遇记」（可能被滚动走了）')
        self.click(box, after_sleep=1.0, name='异界奇遇记')
        self.invalidate_ocr()

        if not self.wait_until(lambda: self._box_in(contains(JOURNEY_ENTRY), JOURNEY_ICON_AREA) is not None,
                               time_out=ENTRY_WAIT):
            self.dump_texts('异界奇遇记主页没读到「异界纪行」，当前屏幕文本')
            raise CannotFindException('异界奇遇记主页右侧没出现「异界纪行」入口')

        box = self._box_in(contains(JOURNEY_ENTRY), JOURNEY_ICON_AREA)
        width = float(getattr(self, 'width', 0) or 0) or 1.0
        height = float(getattr(self, 'height', 0) or 0) or 1.0

        # 入口是「图标 + 文字」两块，两块都能点 → 按文字框中心点（文本优先，抗改版）。
        # 唯一要防的是「点太早」：hub 刚切过来时右侧入口还没就绪，点下去会被吞掉，
        # 所以读不到判据就重读一次位置重点，最多 JOURNEY_CLICK_TRIES 次。
        for attempt in range(1, JOURNEY_CLICK_TRIES + 1):
            box = self._box_in(contains(JOURNEY_ENTRY), JOURNEY_ICON_AREA)
            if box is not None:
                px = (float(box.x) + float(box.width) / 2.0) / width
                py = (float(box.y) + float(box.height) / 2.0) / height
                name = f'异界纪行(第{attempt}次)' if attempt > 1 else '异界纪行'
            else:
                px, py = JOURNEY_ICON_POINT
                name = f'异界纪行(坐标,第{attempt}次)'
                if attempt == 1:
                    self.log_info('右侧没读到「异界纪行」文字框，用兜底坐标点入口')
            self.click_rel(px, py, after_sleep=1.0, name=name)
            if self.wait_until(self.on_checkin, time_out=JOURNEY_CLICK_WAIT):
                if attempt > 1:
                    self.log_info(f'第 {attempt} 次才点开签到面板：上一次点下去时入口还没就绪（不是坐标问题）')
                return True

        self.dump_texts('没打开签到面板，当前屏幕文本')
        raise CannotFindException('点「异界纪行」后没出现 CHECK-IN 签到面板')
        return True

    # ---------------- 签到 ----------------

    def count_claimed(self):
        names = self.names_in(DAY_CARD_AREA)
        return sum(1 for name in names if name.replace(' ', '') == CLAIMED_TEXT)

    def claim_today(self):
        box = self._box_in(exact(CLAIM_TEXT), DAY_CARD_AREA)
        if box is None:
            self.log_info('DAY 卡里没有「签到」：今天已签过或还没到天数，跳过')
            return False

        before = self.count_claimed()
        self.log_info(f'找到当天「签到」，当前已领取 {before} 格')
        self.click(box, after_sleep=0.6, name='签到')
        self.invalidate_ocr()

        if not self.wait_until(self.popup_open, time_out=POPUP_WAIT):
            # 只补点一次：可能第一次被弹窗动画吃掉，也可能确实点空了
            box = self._box_in(exact(CLAIM_TEXT), DAY_CARD_AREA)
            if box is None:
                self.log_info('补点前「签到」已经消失，按已领取处理')
            else:
                self.log_info(f'点签到后 {POPUP_WAIT:g} 秒没弹「获得物品」，补点一次')
                self.click(box, after_sleep=0.6, name='签到(重试)')
                self.invalidate_ocr()
            if not self.wait_until(self.popup_open, time_out=POPUP_WAIT):
                self.dump_texts('签到点了没反应，当前屏幕文本')
                raise CannotFindException('点「签到」后没弹出「获得物品」奖励弹窗')

        if not self.close_popup():
            self.dump_texts('奖励弹窗关不掉，当前屏幕文本')
            raise CannotFindException('点「点击空白处继续」后奖励弹窗仍在')

        if not self.wait_until(lambda: self.count_claimed() > before, time_out=CLAIM_WAIT):
            self.dump_texts('签到后 DAY 卡没变成已领取，当前屏幕文本')
            raise CannotFindException(f'签到后「已领取」没有增加（点前 {before} 格）')
        if self.has_text(exact(CLAIM_TEXT), DAY_CARD_AREA):
            self.log_warning('「已领取」增加了，但「签到」按钮还在：可能还有别的可签格子（本次按用户口径只签一次）')
        self.log_info(f'签到成功：已领取 {self.count_claimed()} 格')
        return True

    def popup_open(self):
        boxes = self._screen_boxes()
        names = self.names_in(None, boxes)
        return any(POPUP_ANCHOR in name or POPUP_CONTINUE in name for name in names)

    def close_popup(self):
        """奖励弹窗「获得物品 / 点击空白处继续」：出现就点掉，点不干净重来，最多三遍。"""
        for _ in range(3):
            if not self.popup_open():
                return True
            box = self._box_in(contains(POPUP_CONTINUE), (0.0, 0.0, 1.0, 1.0))
            if box is not None:
                self.click(box, after_sleep=0.3, name='点击空白处继续')
            else:
                self.click_rel(*POPUP_TIP, after_sleep=0.3, name='关奖励弹窗(坐标)')
            # 点完直接等弹窗消失（通常 0.3 秒），不再固定睡 1.1 秒。
            if self.wait_until(lambda: not self.popup_open(), time_out=2.0, settle_time=0):
                return True
            self.invalidate_ocr()
        return not self.popup_open()

    # ---------------- 收尾 ----------------

    def close_checkin(self):
        for _ in range(3):
            if not self.on_checkin():
                return True
            self.click_rel(*CLOSE_OUTSIDE, after_sleep=0.9, name='关签到浮层')
            if self.wait_until(lambda: not self.on_checkin(), time_out=4):
                return True
        self.log_warning('点面板外空白没关掉签到浮层，改按 ESC')
        self.send_key('esc')
        self.wait_until(lambda: not self.on_checkin(), time_out=2.0, settle_time=0)
        return not self.on_checkin()

    def exit_to_main(self):
        for _ in range(4):
            if self.is_main():
                return True
            self.click_rel(*BACK_BTN, after_sleep=1.2, name='返回')
            self.sleep(0.3)
        if not self.is_main():
            self.log_info('点返回没回到主城，改用 go_to_main 兜底')
            return self.go_to_main()
        return True
