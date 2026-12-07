"""通行证日常：主城右上菜单 → 【先看蓝点】→ 同行纪事 / 同行赠礼 一键领取。

链路来自 2026-12-05 22:02 的界面采样（会话 20261205_220219，61 帧 + 12 次点击）：
  主城右上菜单按钮 → 菜单第 3 行第 4 格「通行证」（格右上角带青点）→ 通行证页
  → 「同行纪事」页签（本周 / 本期任务，右侧粉色「领取」）→ 一键领取 ×N
  → 「同行赠礼」页签（10–20 级奖励条）→ 一键领取 ×N → 左上返回 → 关菜单回主城。

判据取舍：
  - 执行前闸门是用户口径：「通行证」格右上角的蓝点必须在，没有就整单不执行。
    实测 bbox rel x 0.9153–0.9287 / y 0.3923–0.4151；紧凑框青色占比菜单展开 0.172、主城 0.000。
    主城右上菜单按钮自己上方那颗菱形前后帧都在，是按钮装饰，不作判据。
  - 青点只能在菜单完全不透明之后测：淡入帧（00003）同框占比 0.000，会把「有」判成「没有」，
    所以先等菜单文本命中，再多等 0.3 秒才抓帧。
  - 通行证页的一键领取领完不变灰（一直亮金色），不能用助理小恰那套变色判据；
    这里用「右列还有没有『领取』」+「点完有没有弹『获得物品』」两条。
  - 两页的一键领取按钮同位置（rel 0.879, 0.823）：仍按文本定位优先、坐标兜底。
"""

import numpy as np

from ok import CannotFindException

from src.tasks.BaseEtheriaTask import BaseEtheriaTask, RIGHT_BOTTOM, contains, exact
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask

CONF_BACK_MAIN = '结束后回主城'
CONF_MAX_CLAIM = '每页最多点几次一键领取'

# ---------------- 坐标（0–1 相对客户区，按 2026-12-05 采样帧量取） ----------------

# 主城右上角菜单按钮（四方块 + Tab 提示，图标无文字，只能固定坐标）
MENU_BTN = (0.928, 0.043)
# 菜单右侧区域：找「通行证」格子文本用
MENU_AREA = (0.56, 0.15, 1.0, 0.75)
# 「通行证」格子中心（采样里真实点中的点，文本在格子下部，这里取格子中部偏上）
PASS_CELL_POINT = (0.892, 0.455)
# 关菜单：点主城空白处
MENU_CLOSE_POINT = (0.558, 0.627)
# 蓝点检测框：只覆盖通行证格右上角，避开上一行「挑战」格与右侧边缘
PASS_BLUE_AREA = (0.908, 0.385, 0.936, 0.422)

# 页签行（y≈0.269），左「同行赠礼」、右「同行纪事」
PASS_TAB_AREA = (0.02, 0.19, 0.98, 0.32)
TAB_ZENGLI_POINT = (0.507, 0.269)
TAB_JISHI_POINT = (0.805, 0.269)

# 一键领取按钮（纪事页 / 赠礼页同位置）
CLAIM_BTN_POINT = (0.879, 0.818)
# 纪事页右侧「领取 / 未完成」那一列：只在这一列找精确文本「领取」
CLAIM_COL = (0.84, 0.30, 0.95, 0.72)
# 关奖励弹窗的落点：页面底部正中，两页都是空白
POPUP_DISMISS_POINT = (0.500, 0.900)
# 通行证页左上返回
BACK_BTN = (0.081, 0.053)

# ---------------- 文案 ----------------

PASS_TEXT = '通行证'
# 菜单独有格子文案：任一再命中才说明这层菜单确实铺开了（通行证页里也含「通行证」三字，不能用它单独判）
MENU_HINTS = ('成就', '图鉴', '邮件')
# 通行证页独有文案（OCR 稳定 1.00，其余页面为 0 次）
PASS_PAGE_HINTS = ('解锁尊享',)
PASS_ANCHOR = '一键领取'
POPUP_HINTS = ('获得物品', '点击空白处继续')
# 领完时屏中央闪一句提示（可能一闪而过，只当软信号）
ALL_CLAIMED_TEXT = '已全部领'

# ---------------- 颜色判据（BGR） ----------------

# 青色：B/G 高、R 低、蓝红通道差大；菜单格子本身的浅灰白卡片 R≈219，不会被判成青
CYAN_BLUE_MIN = 150
CYAN_GREEN_MIN = 120
CYAN_RED_MAX = 110
CYAN_DIFF_MIN = 80
# 实测有蓝点 0.172 / 主城 0.000，取 0.03 留抗 JPEG 噪点余量
PASS_BLUE_MIN = 0.03

MENU_SETTLE = 0.3
MENU_WAIT = 6.0
PAGE_WAIT = 8.0


class PassTask(EtheriaOneTimeTask, BaseEtheriaTask):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）
    failure_retry = 1        # 领奖类幂等

    # 业务接入框架（YES-BD2 外壳类属性）：纯领取：同上
    start_from_home = True
    frozen_retry = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '通行证'
        self.description = ('主城右上菜单 → 通行证（格子右上角有蓝点才进）'
                            '→ 同行纪事 / 同行赠礼一键领取，领完回主城')
        self.default_config.update({
            CONF_BACK_MAIN: True,
            CONF_MAX_CLAIM: 4,
        })
        self.config_description.update({
            CONF_BACK_MAIN: '领完点返回退回主城；关掉则停在通行证页',
            CONF_MAX_CLAIM: '每个页签最多点几次一键领取，防止死循环',
        })

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        try:
            self.do_run()
        except CannotFindException as error:
            self.record_failure(error)
            self.log_error('通行证任务中断', error)
        except Exception as error:
            self.record_failure(error)
            self.log_error('通行证任务异常结束', error)

    def do_run(self):
        self.stage(type(self).__name__ + ' · 开始')
        self.go_to_main()
        if not self.open_menu():
            raise CannotFindException('没能打开主城右上角菜单')

        # 蓝点判据依赖菜单完全不透明（淡入帧会把「有」判成「没有」）
        self.sleep(MENU_SETTLE)
        if not self.blue_dot_present():
            self.log_info('通行证格右上角没有蓝点：本次不执行领取')
            self.exit_to_main()
            return

        if not self.enter_pass():
            raise CannotFindException('点了「通行证」没进通行证页')

        total = 0
        self.go_tab('同行纪事', TAB_JISHI_POINT, '同行纪事页签')
        total += self.claim_loop('同行纪事', need_claimable=True)
        self.go_tab('同行赠礼', TAB_ZENGLI_POINT, '同行赠礼页签')
        total += self.claim_loop('同行赠礼', need_claimable=False)

        if self.config.get(CONF_BACK_MAIN, True):
            self.exit_to_main()
        self.log_info(f'通行证任务结束：共领到 {total} 次奖励')

    # ---------------- 菜单与蓝点 ----------------

    def menu_open(self):
        """这层右侧菜单是否铺开：命中「通行证」且命中任一菜单独有格子文案。"""
        return self.has_text(contains(PASS_TEXT)) and self.has_any(MENU_HINTS)

    def open_menu(self):
        if self.menu_open():
            return True
        self.click_rel(*MENU_BTN, after_sleep=0.8, name='右上菜单')
        if self.wait_until(self.menu_open, time_out=MENU_WAIT):
            return True
        # 上一轮可能本来开着、被这一下关掉了：再点一次
        self.log_info('菜单没展开，再点一次右上菜单按钮')
        self.click_rel(*MENU_BTN, after_sleep=0.8, name='右上菜单(重试)')
        if self.wait_until(self.menu_open, time_out=MENU_WAIT):
            return True
        self.dump_texts('菜单没展开，当前屏幕文本')
        return False

    def blue_dot_present(self):
        ratio = self.blue_ratio()
        if ratio is None:
            self.log_warning('取不到彩色帧，判不了蓝点，按「没有蓝点」处理')
            return False
        self.log_info(f'通行证格右上角青色占比 {ratio:.3f}（阈值 {PASS_BLUE_MIN}）')
        return ratio >= PASS_BLUE_MIN

    def blue_ratio(self):
        """蓝点框里青色像素占比；取不到彩色帧返回 None。"""
        frame = self.grab()
        if frame is None or getattr(frame, 'size', 0) == 0 or frame.ndim == 2:
            return None
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = PASS_BLUE_AREA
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

    # ---------------- 通行证页 ----------------

    def pass_page_open(self):
        return self.has_any(PASS_PAGE_HINTS) and self.has_text(contains(PASS_ANCHOR))

    def enter_pass(self):
        if self.pass_page_open():
            return True
        box = self.find_text(contains(PASS_TEXT), area=MENU_AREA)
        if box is not None:
            self.click(box, after_sleep=0.8, name='通行证')
        else:
            self.log_info('菜单里没读到「通行证」，用兜底坐标')
            self.click_rel(*PASS_CELL_POINT, after_sleep=0.8, name='通行证(坐标)')
        if self.wait_until(self.pass_page_open, time_out=PAGE_WAIT):
            return True
        self.dump_texts('没进通行证页，当前屏幕文本')
        return False

    def go_tab(self, text, point, name):
        """切页签：已在该页签时点它也无副作用。"""
        box = self.find_text(contains(text), area=PASS_TAB_AREA)
        if box is not None:
            self.click(box, after_sleep=0.7, name=name)
        else:
            self.log_info(f'页签行没读到「{text}」，用兜底坐标')
            self.click_rel(*point, after_sleep=0.7, name=f'{name}(坐标)')

    # ---------------- 领取 ----------------

    def claim_loop(self, label, need_claimable):
        """点一键领取直到不再弹奖励；need_claimable=True 时先看右列还有没有「领取」。"""
        claimed = 0
        quiet = 0
        limit = max(1, int(self.config.get(CONF_MAX_CLAIM, 4) or 4))
        for _ in range(limit):
            if need_claimable and not self.has_claimable():
                self.log_info(f'{label}：右列已经没有「领取」，不点了')
                break
            if self.has_text(contains(ALL_CLAIMED_TEXT)):
                self.log_info(f'{label}：屏幕提示已全部领取，收工')
                break

            self.click_claim()
            if self.wait_until(self.popup_open, time_out=3):
                self.dismiss_popup()
                claimed += 1
                quiet = 0
                self.sleep(0.3)
                continue

            quiet += 1
            self.log_info(f'{label}：点了一键领取没弹奖励（第 {quiet} 次）')
            if quiet >= 2:
                break
            self.sleep(0.3)

        if claimed:
            self.log_info(f'{label}：领到 {claimed} 次奖励')
        else:
            self.log_info(f'{label}：没有可领奖励')
        return claimed

    def has_claimable(self):
        """纪事页右列是否还有可点的「领取」；只认精确文本，避免命中「一键领取」。"""
        return self.has_text(exact('领取'), area=CLAIM_COL)

    def click_claim(self):
        box = self.find_text(contains(PASS_ANCHOR), area=RIGHT_BOTTOM)
        if box is not None:
            self.click(box, after_sleep=0.2, name='一键领取')
        else:
            self.click_rel(*CLAIM_BTN_POINT, after_sleep=0.2, name='一键领取(坐标)')

    def popup_open(self):
        return self.has_any(POPUP_HINTS)

    def dismiss_popup(self):
        """点掉奖励弹窗；一次没关掉就补按一次（走 `press_and_confirm`，不手写第二份重试）。"""
        box = self.find_text(contains('点击空白处继续'))
        if box is not None:
            press = lambda: self.click(box, after_sleep=0.6, name='关奖励弹窗')
        else:
            press = lambda: self.click_rel(*POPUP_DISMISS_POINT, after_sleep=0.6, name='关奖励弹窗(兜底)')
        reason = self.press_and_confirm(
            '关奖励弹窗', press, lambda: not self.popup_open(),
            time_out=3.0, retries=1, poll=0.25,
            still_before=lambda: self.popup_open())
        if reason not in ('confirmed', 'confirmed-after-retry', 'late'):
            self.log_warning('奖励弹窗没关掉，继续往下走')

    # ---------------- 收尾 ----------------

    def exit_to_main(self):
        for _ in range(4):
            if self.menu_open():
                self.click_rel(*MENU_CLOSE_POINT, after_sleep=0.8, name='关菜单')
                self.sleep(0.2)
                continue
            if self.is_main():
                return True
            self.click_rel(*BACK_BTN, after_sleep=1.0, name='返回')
            self.sleep(0.2)
        if not self.is_main():
            self.log_info('点返回没回到主城，改用 go_to_main 兜底')
            return self.go_to_main()
        return True
