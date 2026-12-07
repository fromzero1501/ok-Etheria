"""异界邂逅：活动 → 异界奇遇记 → 异界邂逅 → 拼图任务逐日领取。

链路来自 2026-12-05 02:33 的界面采样（会话 20261205_023338，109 帧 + 点击记录，离线逐帧对齐）：
  主城左列「活动」→ 活动页左列「异界奇遇记」→ 异界奇遇记主页「异界邂逅」
  → 拼图页右下「任务」→「拼图任务」面板（第1天…第7天 页签，每行一个「领取」）
  → 点「领取」→ 弹「获得物品」→「点击空白处继续」→ 回面板继续领
  → 关闭面板 → 左上返回箭头逐级退回主城。

盘面与进度奖励来自 2026-12-06 00:01 的第二次采样（会话 20261206_000137，59 帧 + 9 次点击）：
  拼图页点右下「拼图」→ 底部托盘展开并列出图块（同时出现「自动」按钮）
  → 点「自动」→ 图块自动上身，托盘回到「暂无拼图」
  → 右侧进度奖励轨 6 档（100/80/60/40/20/10%）中，可领档位的图标右上角挂青色菱形
  → 点该档图标即领（无「获得物品」弹窗，图标随即变暗、菱形消失）。

文本定位优先：页签、领取、弹窗都用 OCR 文案匹配，坐标只作点击落点与兜底。
"""

import re

from ok import CannotFindException

from src.tasks.BaseEtheriaTask import BaseEtheriaTask, contains, exact
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask

CONF_DAYS = '检查天数'
CONF_MAX_CLAIM = '每天最多领取'
CONF_DO_PUZZLE = '自动拼图并领进度奖励'
CONF_BACK_MAIN = '结束后回主城'

TASK_NAME = '拼图（异界邂逅）'

# ---------------- 坐标（0–1 相对值，按 2026-12-05 采样帧量取） ----------------

# 主城左列「活动」图标
MAIN_ACTIVITY_AREA = (0.02, 0.10, 0.16, 0.28)
# 活动页左列活动卡
ACTIVITY_LIST_AREA = (0.05, 0.10, 0.24, 0.95)
# 异界奇遇记主页：三个入口（异界邂逅在中排）
HUB_AREA = (0.22, 0.42, 0.52, 0.70)
# 拼图页右下「拼图 / 任务」两个按钮
# 「拼图」二字实测 box 左缘在 0.837–0.839（2026-12-05 03:06 截图），区域左边界必须留到 0.80，
# 否则裁到半个字，OCR 只读出「图」，has_text 永远落空（曾因此卡在 wait_until 20 秒）。
TASK_BTN_AREA = (0.80, 0.87, 1.0, 0.99)
# 「拼图任务」面板：只判标题那一小块，不读整块白卡（实测全屏 293–640ms，这一块约 40ms）
PANEL_TITLE_AREA = (0.40, 0.14, 0.62, 0.22)
TAB_AREA = (0.13, 0.20, 0.89, 0.32)
# 领取按钮那一列：原先读整块面板（实测 251–368ms），收窄到这一列只要 49–116ms
CLAIM_COL = (0.70, 0.26, 0.92, 0.94)
# 面板右上关闭 X（无文字）
CLOSE_BTN = (0.847, 0.182)
# 各页左上返回箭头
BACK_BTN = (0.063, 0.052)
# 奖励弹窗：「获得物品」在上、「点击空白处继续」在下，取中间偏下一条
POPUP_AREA = (0.26, 0.50, 0.80, 0.95)
# 弹窗提示读不到时的兜底落点（沿用采样里玩家点的那一下）
POPUP_TIP = (0.50, 0.70)
# 识别→点击的人速等待：本页没有 clicks 采样，沿用同规格列表领奖页最近一次 P25
# （screenshots/samples/20261206_232743：29 次点击、相邻间隔 P25=0.61s、按压中位 0.091s）
STEP_WAIT = 0.61

# 拼图页右下「拼图」按钮（图标+文字中心，点它展开底部托盘）
PUZZLE_BTN = (0.854, 0.877)
# 托盘展开后右侧「自动」按钮
AUTO_BTN = (0.784, 0.857)
AUTO_BTN_AREA = (0.745, 0.78, 0.825, 0.93)
# 底部托盘：图块列表 + 「拖拽或点击放置图块」/「暂无拼图」提示
TRAY_AREA = (0.48, 0.72, 0.95, 1.0)

# 右侧进度奖励轨（6 档）——图标横坐标统一，各档竖排
RAIL_ICON_X = (0.862, 0.904)
RAIL_BANDS = (
    (0.188, 0.255),   # 100%
    (0.278, 0.347),   # 80%
    (0.367, 0.441),   # 60%
    (0.459, 0.525),   # 40%
    (0.547, 0.610),   # 20%
    (0.634, 0.699),   # 10%
)
# 可领标记：图标右上角的青色菱形（实测 rgb≈(76,209,226)，同位置点过后像素归零）
RAIL_DOT_X = (0.878, 0.912)
RAIL_DOT_HEIGHT = 0.040
RAIL_DOT_MIN_PIXELS = 20

# ---------------- 文案 ----------------

ACTIVITY_ANCHOR = '异界奇遇记'
HUB_ANCHOR = '超级对对碰'
MEET_TEXTS = ('拼图', '任务')
# 右下角任意一个字命中就算在拼图页：这两个标签同处一角，「且」关系会让一次 OCR 失手就整轮判负
MEET_PATTERN = re.compile('拼图|任务')
PANEL_ANCHOR = '拼图任务'
CLAIM_TEXT = '领取'
POPUP_ANCHOR = '获得物品'
POPUP_CONTINUE = '点击空白处继续'
# 弹窗判据一次小区域读屏同时认这两句
POPUP_PATTERN = re.compile('获得物品|点击空白处继续')

# 托盘：有图块时提示「拖拽或点击放置图块」，放完回「暂无拼图」
TRAY_OPEN_TEXT = '拖拽或点击放置图块'
TRAY_EMPTY_TEXT = '暂无拼图'
AUTO_TEXT = '自动'

MAX_CLAIM_DEFAULT = 8

DAY_PATTERN = r'第\s*{}\s*天'
# 面板里任意一个「第N天」页签：用来等页签行入场完成（不再靠固定 sleep）
DAY_ANY_PATTERN = re.compile(r'第\s*[1-7]\s*天')
# 该天有奖可领时页签右上角挂青色菱形（与奖励轨同一个判据）：
# 用户截帧实测第1天菱形质心 rel (0.2443, 0.2470)、宽 0.0134、高 0.0227、青色 215px；
# 其余各天按页签间距 0.1005 顺推，判定窗取 ±0.020 x / ±0.014 y，阈值 40px。
TAB_DOT_CENTERS = tuple((round(0.2443 + 0.1005 * i, 4), 0.2470) for i in range(7))
TAB_DOT_HALF_W = 0.020
TAB_DOT_HALF_H = 0.014
TAB_DOT_MIN_PIXELS = 40
# 页签文字中心：运行日志实测第2天 (421,212)/(1412x794) → rel (0.298, 0.267)，页签间距 0.1005
TAB_CENTER_Y = 0.267
TAB_DOT_TO_CENTER = 0.047


def day_pattern(day):
    return re.compile(DAY_PATTERN.format(day))


class EncounterTask(EtheriaOneTimeTask, BaseEtheriaTask):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）

    # 业务接入框架（YES-BD2 外壳类属性）：同上：从主城进奇遇
    start_from_home = True
    frozen_retry = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = TASK_NAME
        self.description = '活动 → 异界奇遇记 → 异界邂逅：领「拼图任务」各天奖励、自动拼图并领进度奖励'
        self.default_config.update({
            CONF_DAYS: 7,
            CONF_MAX_CLAIM: MAX_CLAIM_DEFAULT,
            CONF_DO_PUZZLE: True,
            CONF_BACK_MAIN: True,
        })
        self.config_type.update({
            CONF_DAYS: {'min': 1, 'max': 7},
            CONF_MAX_CLAIM: {'min': 1, 'max': 20},
        })
        self.config_description.update({
            CONF_DAYS: '要检查到第几天（1–7，逐天点页签把可领的领掉）',
            CONF_MAX_CLAIM: '单天最多点几次「领取」，防界面不刷新时死循环',
            CONF_DO_PUZZLE: '领完任务后点「拼图」→「自动」拼图，再领右侧带蓝点的进度奖励',
            CONF_BACK_MAIN: '领完关掉面板并退回主城；关掉则停在异界邂逅页',
        })

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        try:
            self.do_run()
        except CannotFindException as error:
            self.record_failure(error)
            self.log_error('异界邂逅任务中断', error)
        except Exception as error:
            self.record_failure(error)
            self.log_error('异界邂逅任务异常结束', error)

    def do_run(self):
        self.stage(type(self).__name__ + ' · 开始')
        days = int(self.config.get(CONF_DAYS, 7) or 7)
        cap = int(self.config.get(CONF_MAX_CLAIM, MAX_CLAIM_DEFAULT) or MAX_CLAIM_DEFAULT)
        self.log_info(f'开始：检查到第 {days} 天，单天最多领 {cap} 次')

        self.go_to_main()
        self.enter_meet()
        total = self.claim_days(days, cap)
        self.log_info(f'本次共领取 {total} 次奖励')

        self.close_panel()
        if self.config.get(CONF_DO_PUZZLE, True):
            self.do_puzzle()
        if self.config.get(CONF_BACK_MAIN, True):
            self.exit_to_main()
        self.log_info(f'{TASK_NAME}任务结束')

    # ---------------- 进页面 ----------------

    def on_meet_page(self):
        return self.has_text(MEET_PATTERN, TASK_BTN_AREA)

    def enter_meet(self):
        """从主城（或任意页）走到异界邂逅拼图页；已经在面板里则直接返回。"""
        if self.find_text(contains(PANEL_ANCHOR), PANEL_TITLE_AREA) is not None:
            return
        if self.on_meet_page():
            return

        if not self.has_text(contains(ACTIVITY_ANCHOR), ACTIVITY_LIST_AREA):
            if not self.is_main():
                self.go_to_main()
            self.click_text(exact('活动'), area=MAIN_ACTIVITY_AREA, time_out=10,
                            after_sleep=0.4, name='主城活动')
            if not self.wait_screen((ACTIVITY_ANCHOR,), time_out=15, area=ACTIVITY_LIST_AREA):
                self.dump_texts('没进活动页，当前屏幕文本')
                raise CannotFindException('点「活动」后没看到活动列表')

        self.click_text(contains(ACTIVITY_ANCHOR), area=ACTIVITY_LIST_AREA, time_out=10,
                        after_sleep=0.4, name='异界奇遇记')
        if not self.wait_screen((HUB_ANCHOR,), time_out=15):
            self.dump_texts('没进异界奇遇记，当前屏幕文本')
            raise CannotFindException('没进入「异界奇遇记」主页')

        self.click_text(contains('异界邂逅'), area=HUB_AREA, time_out=10,
                        after_sleep=0.4, name='异界邂逅')
        if not self.wait_until(self.on_meet_page, time_out=20):
            self.dump_texts('没进异界邂逅，当前屏幕文本')
            raise CannotFindException('没进入「异界邂逅」拼图页')

    # ---------------- 领取 ----------------

    def claim_days(self, days, cap):
        total = 0
        self.open_panel()          # 页签行只在面板里，面板没开时扫蓝点会扫到空帧
        targets = self.dotted_days()
        if targets is not None and not targets:
            self.sleep(0.4)        # 页签行可能还在画：再看一帧才认「今天没得领」
            targets = self.dotted_days()
        if targets is None:
            targets = list(range(1, days + 1))
            self.log_info('页签蓝点扫不出来，按全部天逐个点')
        elif not targets:
            self.log_info('页签上都没有蓝点，这次没有可领的每日奖励')
            return 0
        else:
            self.log_info('页签带蓝点的只有第 ' + '、'.join(str(day) for day in targets) + ' 天')
        for day in targets:
            if self.exit_is_set():
                break
            self.open_panel()
            box = self.find_tab(day)
            if box is None:
                # 蓝点告诉这天有奖，但页签文字没读出来：按蓝点几何反推页签中心点一次
                self.click_rel(TAB_DOT_CENTERS[day - 1][0] - TAB_DOT_TO_CENTER, TAB_CENTER_Y,
                               after_sleep=STEP_WAIT, name=f'第{day}天(蓝点定位)')
            else:
                self.click(box, after_sleep=STEP_WAIT, name=f'第{day}天')
            got = self.claim_current_day(day, cap)
            total += got
            self.log_info(f'第{day}天领取 {got} 次')
        return total

    def find_tab(self, day):
        """页签行还在入场时可能一行都读不到：重试两次再判「没有这天」（S17）。"""
        for _ in range(3):
            box = self.find_text(day_pattern(day), area=TAB_AREA)
            if box is not None:
                return box
            self.sleep(0.35)
        return None

    def dotted_days(self):
        """页签行里挂青色菱形的那几天；同一帧一次扫完，不逐天读屏。

        返回 None 表示这一帧判不了（退化成全部天逐个点）；返回 [] 表示扫到了且没有蓝点。
        """
        frame = self.grab()
        if frame is None or getattr(frame, 'size', 0) == 0 or frame.ndim == 2:
            return None
        height, width = frame.shape[:2]
        days = []
        for day, (x_center, y_center) in enumerate(TAB_DOT_CENTERS, start=1):
            patch = frame[int((y_center - TAB_DOT_HALF_H) * height):int((y_center + TAB_DOT_HALF_H) * height),
                          int((x_center - TAB_DOT_HALF_W) * width):int((x_center + TAB_DOT_HALF_W) * width)]
            if patch.size == 0 or patch.ndim == 2:
                continue
            blue = patch[:, :, 0].astype(int)
            green = patch[:, :, 1].astype(int)
            red = patch[:, :, 2].astype(int)
            if int(((blue > 170) & (green > 150) & (red < 130)).sum()) >= TAB_DOT_MIN_PIXELS:
                days.append(day)
        return days

    def open_panel(self):
        if self.find_text(contains(PANEL_ANCHOR), PANEL_TITLE_AREA) is not None:
            return
        self.click_text(contains('任务'), area=TASK_BTN_AREA, time_out=10,
                        after_sleep=STEP_WAIT, name='拼图任务')
        if self.find_text(contains(PANEL_ANCHOR), PANEL_TITLE_AREA) is None:
            self.dump_texts('没打开拼图任务面板，当前屏幕文本')
            raise CannotFindException('点「任务」后没出现「拼图任务」面板')
        # 页签行入场：等到任意一个「第N天」读得出来再往下走，不靠固定 sleep（S17 的直接教训）
        if not self.wait_until(lambda: self.find_text(DAY_ANY_PATTERN, TAB_AREA) is not None, time_out=6):
            self.log_warning('面板打开了但读不到任何「第N天」页签')

    def claim_current_day(self, day, cap):
        got = 0
        for _ in range(cap):
            if self.exit_is_set():
                break
            box = self.find_text(exact(CLAIM_TEXT), area=CLAIM_COL)
            if box is None:
                break
            self.click(box, after_sleep=0, name=f'领取(第{day}天)')
            got += 1
            # 点完不猜时长：1.2 秒内力判弹窗，出现用这次读到的框直接点掉
            self.dismiss_popup(self.wait_until(
                lambda: self.find_text(POPUP_PATTERN, POPUP_AREA), time_out=1.2))
        else:
            self.log_warning(f'第{day}天点到上限 {cap} 次，可能界面没刷新')
        return got

    def dismiss_popup(self, box=None):
        """关掉奖励弹窗：有现成框就不重读，关完等它真的消失（残第二层再点一次）。"""
        if box is None:
            box = self.find_text(POPUP_PATTERN, area=POPUP_AREA)
        if box is None:
            return False
        self._click_popup(box)
        if self.wait_until(lambda: self.find_text(POPUP_PATTERN, POPUP_AREA) is None, time_out=2):
            return True
        again = self.find_text(POPUP_PATTERN, area=POPUP_AREA)
        if again is not None:
            self._click_popup(again)
        return True

    def _click_popup(self, box):
        if POPUP_CONTINUE in (getattr(box, 'name', '') or ''):
            self.click(box, after_sleep=0, name='点击空白处继续')
        else:
            self.click_rel(*POPUP_TIP, after_sleep=0, name='关奖励弹窗')

    # ---------------- 拼图与进度奖励 ----------------

    def do_puzzle(self):
        """点「拼图」开托盘 → 有图块就交给「自动」→ 再领右侧带蓝点的进度奖励。"""
        if not self.tray_open() and not self.open_tray():
            return 0
        placed = self.auto_place()
        claimed = self.claim_rail_rewards()
        if not placed and not claimed:
            self.log_info('拼图这边没有可做的事：没有待放图块，也没有可领进度奖励')
        return claimed

    def tray_open(self):
        return (self.has_text(contains(TRAY_OPEN_TEXT), TRAY_AREA)
                or self.has_text(contains(TRAY_EMPTY_TEXT), TRAY_AREA))

    def open_tray(self):
        self.click_rel(*PUZZLE_BTN, after_sleep=0.4, name='打开拼图托盘')
        if not self.wait_screen((TRAY_OPEN_TEXT, TRAY_EMPTY_TEXT), time_out=8, area=TRAY_AREA):
            self.log_warning('点「拼图」后没看到托盘，这次跳过拼图')
            return False
        return True

    def auto_place(self):
        """托盘里有图块时右侧会冒出「自动」，点它让图块自己上身；没有就跳过。"""
        if not self.has_text(exact(AUTO_TEXT), AUTO_BTN_AREA):
            self.log_info('托盘里没有待放图块，跳过自动拼图')
            return False
        self.click_text(exact(AUTO_TEXT), area=AUTO_BTN_AREA, time_out=6,
                        after_sleep=0.4, name='自动拼图')
        done = self.wait_screen((TRAY_EMPTY_TEXT,), time_out=25, area=TRAY_AREA)
        self.log_info('自动拼图完成' if done else '自动拼图后没等到「暂无拼图」，继续去领进度奖励')
        return done

    def rail_claimable(self):
        """右侧 6 档里，图标右上角挂青色菱形（可领）的档位：[(序号, y 中心, 像素)]。"""
        frame = self.grab()
        if frame is None or getattr(frame, 'size', 0) == 0 or frame.ndim == 2:
            self.log_warning('取不到彩色帧，判不了进度奖励蓝点')
            return []
        height, width = frame.shape[:2]
        found = []
        for index, (y_top, y_bottom) in enumerate(RAIL_BANDS, start=1):
            patch = frame[int(y_top * height):int((y_top + RAIL_DOT_HEIGHT) * height),
                          int(RAIL_DOT_X[0] * width):int(RAIL_DOT_X[1] * width)]
            if patch.size == 0 or patch.ndim == 2:
                continue
            blue = patch[:, :, 0].astype(int)
            green = patch[:, :, 1].astype(int)
            red = patch[:, :, 2].astype(int)
            pixels = int(((blue > 170) & (green > 150) & (red < 130)).sum())
            if pixels >= RAIL_DOT_MIN_PIXELS:
                found.append((index, (y_top + y_bottom) / 2, pixels))
        return found

    def claim_rail_rewards(self):
        """整条奖励轨只现抓一帧、一次扫完 6 档：有几个带菱形的就点几下，不再逐次重扫。"""
        targets = self.rail_claimable()
        if not targets:
            self.log_info('右侧进度奖励没有带蓝点的档位')
            return 0
        self.log_info('可领档位：' + '、'.join(f'第{index}档({pixels}px)' for index, _, pixels in targets))
        total = 0
        for index, y_center, _ in targets:
            if self.exit_is_set():
                break
            self.click_rel((RAIL_ICON_X[0] + RAIL_ICON_X[1]) / 2, y_center,
                           after_sleep=0.4, name=f'领第{index}档进度奖励')
            total += 1
            self.sleep(0.3)
        self.log_info(f'进度奖励领取 {total} 次')
        return total

    # ---------------- 收尾 ----------------

    def close_panel(self):
        def title():
            return self.find_text(contains(PANEL_ANCHOR), PANEL_TITLE_AREA)

        if title() is None:
            return True
        self.click_rel(*CLOSE_BTN, after_sleep=STEP_WAIT, name='关闭拼图任务')
        if title() is not None:
            self.send_key('esc')
            self.wait_until(lambda: title() is None, time_out=2.0, settle_time=0)
        return title() is None

    def exit_to_main(self):
        for _ in range(5):
            if self.is_main():
                return True
            self.click_rel(*BACK_BTN, after_sleep=0.4, name='返回')
            self.sleep(0.4)
        if not self.is_main():
            self.log_info('点返回没回到主城，改用 ESC 兜底')
            return self.go_to_main()
        return True
