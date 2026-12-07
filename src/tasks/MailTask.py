"""邮件日常：主城右上菜单 → 【先看邮件格右上角有没有蓝点】→ 全部领取 → 关奖励弹窗 → 回主城。

链路来自 2026-12-07 00:10:17–00:10:28 的界面采样
（screenshots/samples/20261207_001017，34 帧 / 6 次点击）：

  主城右上菜单按钮 → 右侧菜单第 4 行第 4 格「邮件」（格右上角青点）
  → 邮件页（左列表 / 右详情，底部「删除已读」「全部领取」，左下「容量: 41/100」）
  → 点「全部领取」→ 约 1.4 s 后弹「获得物品」全屏遮罩
    （伊瑟币 / 留影·橙 / 协会币 / 改异骰子 / 协会旗帜：幻金战旗 / 幻金勋徽）
  → 点「点击空白处继续」关掉 → 列表全变「兑换成功」
  → 左上返回回主城（侧边菜单还开着）→ 点主城空白关菜单

判据取舍：
  - 入口闸门是用户口径（2026-12-07）：「邮件右上角有蓝点才继续执行」。指的是侧边菜单
    「邮件」格右上角那颗青点。实测该点 bbox rel x 0.9207–0.9285 / y 0.5088–0.5315；
    紧框 (0.908, 0.498, 0.938, 0.540) 的青色占比：有蓝点 0.134、领完 0.000、主城 0.000。
    没有蓝点就整单不执行，直接退回主城。
  - 青点只能在菜单完全不透明之后测：菜单是淡入的，动画帧会把「有」判成「没有」，
    所以先等菜单文本命中，再多等 0.3 s 才抓帧（与 PassTask 同一条教训）。
  - 「全部领取」领完仍亮红色、不变灰，不能用颜色当判据；也不能用「页面里还有没有
    『全部领取』」判断领完——奖励弹窗是半透明遮罩，底下这行字照样读得到。
    这里用「点完有没有弹『获得物品』」作为唯一有效信号。
  - 采样里「全部领取」只点了一次就清空，但仍按轮询写：一次点完没弹就算没得领，
    连续两次即收工；上限 MAX_CLAIM 只是卡死出口，不是可调项。

节奏（AGENTS.md：按采样 P25 定量）：
  采样 6 次点击的相邻间隔 P25 = 1.663 s（1.663/1.802/1.916/2.227/3.339），单次按压中位 0.101 s。
  基类 click() 已内置「识别到 → 点击」前 0.4 s 人速闸，这里动作前再显式 sleep 1.2 s，
  合计约 1.6 s 一下，贴着采样 P25；点后一律走判据轮询，不用固定等待。
"""

import numpy as np

from ok import CannotFindException

from src.tasks.BaseEtheriaTask import BaseEtheriaTask, contains
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask

TASK_NAME = '领取邮件'
CONF_BACK_MAIN = '结束后回主城'

# ---------------- 坐标（0–1 相对客户区，按 2026-12-07 采样 1412×794 量取） ----------------

# 主城右上角菜单按钮（四方块，图标无文字，只能固定坐标；与 PassTask 同一点）
MENU_BTN = (0.928, 0.043)
# 右侧菜单区域：找「邮件」格子文本用
MENU_AREA = (0.56, 0.15, 1.0, 0.75)
# 「邮件」格中心：OCR 文本实测 [0.8846, 0.5793, 0.9086, 0.6083]，采样真实点击点 (0.8924, 0.563)
MAIL_CELL_POINT = (0.8924, 0.563)
# 蓝点检测框：只覆盖「邮件」格右上角，避开上一行「通行证」格与右侧面板边缘
MAIL_BLUE_AREA = (0.908, 0.498, 0.938, 0.540)
# 关菜单：点主城空白处（同 PassTask）
MENU_CLOSE_POINT = (0.558, 0.627)
# 邮件页左上返回（采样点 0.0751, 0.0529）
BACK_BTN = (0.075, 0.053)

# 邮件页底部「全部领取」：文本实测 [0.2387, 0.8866, 0.3031, 0.9307]，采样点 0.2797, 0.9106
CLAIM_AREA = (0.10, 0.84, 0.46, 0.97)
CLAIM_BTN_POINT = (0.271, 0.909)
# 奖励弹窗「点击空白处继续」实测 [0.4455, 0.8275, 0.5545, 0.8678]
POPUP_TIP_AREA = (0.38, 0.79, 0.62, 0.90)
POPUP_DISMISS_POINT = (0.500, 0.900)

# ---------------- 文案 ----------------

MAIL_TEXT = '邮件'
# 菜单独有格子文案：任一再命中才说明这层菜单确实铺开了（邮件页里没有这几句）
MENU_HINTS = ('成就', '图鉴', '通行证')
# 邮件页独有文案（OCR 稳定 1.00 / 0.998，别的页面为 0 次）
MAIL_PAGE_HINTS = ('全部领取', '删除已读')
CLAIM_ANCHOR = '全部领取'
POPUP_HINTS = ('获得物品', '点击空白处继续')

# ---------------- 颜色判据（BGR） ----------------

CYAN_BLUE_MIN = 150
CYAN_GREEN_MIN = 120
CYAN_RED_MAX = 110
CYAN_DIFF_MIN = 80
# 实测有蓝点 0.134 / 领完 0.000 / 主城 0.000，取 0.03 留抗 JPEG 噪点余量
MAIL_BLUE_MIN = 0.03

# ---------------- 节奏与出口 ----------------

MENU_SETTLE = 0.3        # 菜单淡入后再等这么久才测蓝点
MENU_WAIT = 6.0
PAGE_WAIT = 8.0
POPUP_WAIT = 5.0         # 采样里「全部领取」到弹窗约 1.4 s，留余量
POPUP_GONE_WAIT = 3.0
MAX_CLAIM = 6            # 卡死出口（不是配置项）：正常一次就清空
ACTION_GAP = 1.2         # 采样 P25 = 1.663 s，min(1.20, P25) = 1.20；加基类 0.4 s ≈ 1.6 s


class MailTask(EtheriaOneTimeTask, BaseEtheriaTask):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）
    failure_retry = 1        # 领奖类幂等

    # 业务接入框架（YES-BD2 外壳类属性）：纯领取：同上
    start_from_home = True
    frozen_retry = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = TASK_NAME
        self.description = ('主城右上菜单 → 邮件（格子右上角有蓝点才进）→ 全部领取、'
                            '关掉「获得物品」→ 回主城')
        self.default_config.update({
            CONF_BACK_MAIN: True,
        })
        self.config_description.update({
            CONF_BACK_MAIN: '领完点返回退回主城；关掉则停在邮件页',
        })

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        try:
            self.do_run()
        except CannotFindException as error:
            self.record_failure(error)
            self.log_error('邮件任务中断', error)
        except Exception as error:
            self.record_failure(error)
            self.log_error('邮件任务异常结束', error)

    def do_run(self):
        # 进任务时如果侧边菜单已经开着，go_to_main 的 ESC 会把菜单当弹窗关，
        # 干脆先按菜单自己的关法收掉，再走标准回城。
        self.stage(type(self).__name__ + ' · 开始')
        if self.menu_visible():
            self.log_info('进入时侧边菜单已展开，先关掉')
            self._pause()
            self.click_rel(*MENU_CLOSE_POINT, after_sleep=0.4, name='关菜单')
            self.sleep(0.2)
        if not self.go_to_main():
            raise CannotFindException('没能回到主城')
        if not self.open_menu():
            raise CannotFindException('没能打开主城右上角菜单')

        # 蓝点判据依赖菜单完全不透明（淡入帧会把「有」判成「没有」）
        self.sleep(MENU_SETTLE)
        if not self.menu_open():
            self.log_warning('菜单格子文案没读全，蓝点判据可能落在淡入帧上（继续测，日志留证）')
        if not self.blue_dot_present():
            self.log_info('邮件格右上角没有蓝点：本次不执行领取')
            self.exit_to_main()
            return

        if not self.enter_mail():
            raise CannotFindException('点了「邮件」没进邮件页')

        claimed = self.claim_loop()

        if self.config.get(CONF_BACK_MAIN, True):
            if self.popup_open():
                self.log_warning('收尾时奖励弹窗还在，再关一次')
                self.dismiss_popup()
            self.exit_to_main()
        self.log_info(f'邮件任务结束：领到 {claimed} 次奖励')

    # ---------------- 菜单与蓝点 ----------------

    def menu_visible(self):
        """侧边菜单在不在：只认「邮件」二字。

        主城（菜单关）与邮件页里都没有「邮件」这两个字（实测 00005 邮件页 OCR 无此行），
        菜单展开动画期间先读到「邮件」也不会误关——这是比 PassTask 的
        「命中格子文案 + 任一菜单独有格」更宽松的一档，专门用来躲动画中间帧。
        """
        return self.has_text(contains(MAIL_TEXT))

    def menu_open(self):
        """严格一档：命中「邮件」且命中任一菜单独有格子文案（日志/兜底用）。"""
        return self.has_text(contains(MAIL_TEXT)) and self.has_any(MENU_HINTS)

    def open_menu(self):
        if self.menu_visible():
            return True
        self._pause()
        self.click_rel(*MENU_BTN, after_sleep=0.4, name='右上菜单')
        if self.wait_until(self.menu_visible, time_out=MENU_WAIT):
            return True
        # 上一轮可能本来开着、被这一下关掉了：再点一次
        self.log_info('菜单没展开，再点一次右上菜单按钮')
        self._pause()
        self.click_rel(*MENU_BTN, after_sleep=0.4, name='右上菜单(重试)')
        if self.wait_until(self.menu_visible, time_out=MENU_WAIT):
            return True
        self.dump_texts('菜单没展开，当前屏幕文本')
        return False

    def blue_dot_present(self):
        ratio = self.blue_ratio()
        if ratio is None:
            self.log_warning('取不到彩色帧，判不了蓝点，按「没有蓝点」处理')
            return False
        self.log_info(f'邮件格右上角青色占比 {ratio:.3f}（阈值 {MAIL_BLUE_MIN}）')
        return ratio >= MAIL_BLUE_MIN

    def blue_ratio(self):
        """蓝点框里青色像素占比；取不到彩色帧返回 None。"""
        frame = self.grab()
        if frame is None or getattr(frame, 'size', 0) == 0 or frame.ndim == 2:
            return None
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = MAIL_BLUE_AREA
        patch = frame[int(y1 * height):int(y2 * height), int(x1 * width):int(x2 * width)]
        if patch.size == 0:
            return None
        bgr = patch.astype(np.int16)
        blue = bgr[:, :, 0]
        green = bgr[:, :, 1]
        red = bgr[:, :, 2]
        cyan = ((blue > CYAN_BLUE_MIN) & (green > CYAN_GREEN_MIN)
                & (red < CYAN_RED_MAX) & (blue - red > CYAN_DIFF_MIN))
        return float(cyan.sum()) / float(cyan.size)

    # ---------------- 邮件页 ----------------

    def mail_page_open(self):
        return self.has_any(MAIL_PAGE_HINTS)

    def enter_mail(self):
        if self.mail_page_open():
            return True
        box = self.find_text(contains(MAIL_TEXT), area=MENU_AREA)
        self._pause()
        if box is not None:
            self.click(box, after_sleep=0.4, name='邮件')
        else:
            self.log_info('菜单里没读到「邮件」，用兜底坐标')
            self.click_rel(*MAIL_CELL_POINT, after_sleep=0.4, name='邮件(坐标)')
        if self.wait_until(self.mail_page_open, time_out=PAGE_WAIT):
            return True
        self.dump_texts('没进邮件页，当前屏幕文本')
        return False

    # ---------------- 领取 ----------------

    def claim_loop(self):
        """点「全部领取」直到不再弹奖励；连续两次没弹就收工。"""
        claimed = 0
        quiet = 0
        for _ in range(MAX_CLAIM):
            if not self.mail_page_open():
                self.log_warning('已经不在邮件页，停止领取')
                break
            self._pause()
            self.click_claim()
            if self.wait_until(self.popup_open, time_out=POPUP_WAIT):
                if not self.dismiss_popup():
                    self.log_warning('奖励弹窗没关掉，停止领取，避免叠着点')
                    break
                claimed += 1
                quiet = 0
                continue
            quiet += 1
            self.log_info(f'点了「全部领取」没弹奖励（第 {quiet} 次）')
            if quiet >= 2:
                break
        if claimed:
            self.log_info(f'邮件：领到 {claimed} 次奖励')
        else:
            self.log_info('邮件：没有弹任何奖励，判没得领')
        return claimed

    def click_claim(self):
        box = self.find_text(contains(CLAIM_ANCHOR), area=CLAIM_AREA)
        if box is not None:
            self.click(box, after_sleep=0.4, name='全部领取')
        else:
            self.click_rel(*CLAIM_BTN_POINT, after_sleep=0.4, name='全部领取(坐标)')

    def popup_open(self):
        return self.has_any(POPUP_HINTS)

    def dismiss_popup(self):
        """点掉奖励弹窗；一次没关掉就补按一次（走 `press_and_confirm`，不手写第二份重试）。"""
        self._pause()
        box = self.find_text(contains('点击空白处继续'), area=POPUP_TIP_AREA)
        if box is not None:
            press = lambda: self.click(box, after_sleep=0.4, name='关奖励弹窗')
        else:
            press = lambda: self.click_rel(*POPUP_DISMISS_POINT, after_sleep=0.4, name='关奖励弹窗(兜底)')
        reason = self.press_and_confirm(
            '关奖励弹窗', press, lambda: not self.popup_open(),
            time_out=POPUP_GONE_WAIT, retries=1, poll=0.25,
            still_before=lambda: self.popup_open())
        return reason in ('confirmed', 'confirmed-after-retry', 'late')

    # ---------------- 收尾 ----------------

    def _pause(self):
        """识别到 → 点击之间留人速：采样 P25 1.663 s，取 1.20 s（基类另加 0.4 s）。"""
        self.sleep(ACTION_GAP)

    def exit_to_main(self):
        for _ in range(4):
            if self.menu_visible():
                self._pause()
                self.click_rel(*MENU_CLOSE_POINT, after_sleep=0.4, name='关菜单')
                self.sleep(0.2)
                continue
            if self.is_main():
                return True
            self._pause()
            self.click_rel(*BACK_BTN, after_sleep=0.4, name='返回')
            self.sleep(0.2)
        if not self.is_main():
            self.log_info('点返回没回到主城，改用 go_to_main 兜底')
            return self.go_to_main()
        return True
