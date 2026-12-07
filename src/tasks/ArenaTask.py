"""竞技场：主城 → 竞技之域 → 竞技场 → 选对手 → 确认快捷战斗为开 → 战斗 → 胜负分支 → 打满场次回主城。

链路与坐标来自 2026-12-04 01:21 的界面采样（截图 + 点击记录 + 离线 OCR 对齐），全部按 0–1 相对值：
  主城底栏「竞技之域」→ 落地页三张卡点「竞技场」
  → 竞技场页右下「挑战」→ 选对手页（5 张对手卡）
  → 点对手卡 → 浮层「防守阵容」里的「挑战」→ 战斗准备页
  → 确认「快捷战斗」为开 → 右下「战斗」→ 结算（战斗胜利 / 战斗失败）
  → 点空白回选对手页 → 输了点右下「刷新」换对手

用户口径（2026-12-04）：
  1) 对手固定选第二个；
  2) 次数按场算（胜负都记一场，打满即停）；
  3) 失败后刷新对手，成功不需要刷新；刷新剩余 0 次时直接选现有对手；
  4) 打满后返回主页。
"""

import re
import time

import numpy as np

from ok import CannotFindException, TaskDisabledException

from src.tasks.BaseEtheriaTask import (
    BaseEtheriaTask,
    contains,
    exact,
)
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask
from src.pages import (
    PAGE_ARENA_LOBBY,
    PAGE_ARENA_PARK,
    PAGE_BATTLE_PREP,
    PAGE_MAIN,
    PAGE_OPPONENT_LIST,
    PAGE_RESULT,
    PAGES,
    PageLayer,
)

CONF_ROUNDS = '挑战场次'
CONF_OPPONENT = '对手序号'
CONF_TIMEOUT = '单场超时(秒)'

# ---------------- 坐标（0–1 相对值，来自 2026-12-04 采样帧） ----------------
# 「进入竞技之域 / 左上返回 / 竞技场卡」这几个落点已经收进 src/pages.py 的出口表
# （PAGES[PAGE_MAIN/BATTLE...].exits），这里只留本任务自己用的业务坐标。

# 竞技场页右下「挑战」
ARENA_CHALLENGE = (0.880, 0.860)

# 选对手页：5 张对手卡的中心（x），行中心 y
OPPONENT_X = (0.152, 0.336, 0.516, 0.695, 0.877)
OPPONENT_Y = 0.514

# 对手卡浮层（防守阵容 + 券 ×1 + 挑战按钮）
POPUP_AREA = (0.40, 0.26, 0.66, 0.80)
POPUP_CHALLENGE = (0.518, 0.732)

# 点卡后等浮层的窗口：这么长时间没出现，就再点一次同一张卡（最多 POPUP_RETRY 次）
POPUP_WAIT = 3.0
POPUP_RETRY = 1

# 点「可横向拖动的列表元素」时是否先发 WM_MOUSEMOVE。
# False = 只把坐标塞进 lParam 再按/抬，不给引擎「移动 + 按下 = 拖拽」的机会。
# 仅当 CARD_FOREGROUND_CLICK=False（回退成合成点击）时才生效。
CARD_CLICK_MOVE = False

# 前台物理点击开关（用户 2026-12-06 要求：「这里的点击卡片改为前台点击」，并明确
# 「不需要，只有卡片才需要前台点击」——浮层「挑战」、战斗按钮等其余点击保持合成点击）。
# True = tap_real（激活窗口 + 真实按下/抬起，后台合成点击会被引擎判成拖动的正解）；
# False = 回退成 click_rel 合成点击（保留旧路径，便于对照实验）。
CARD_FOREGROUND_CLICK = True

# 选对手页右下「刷新 x/5」
REFRESH_BTN = (0.874, 0.933)
REFRESH_AREA = (0.78, 0.88, 1.0, 1.0)
REFRESH_RE = re.compile(r'(\d+)\s*[/|]\s*(\d+)')

# 战斗准备页：右下「战斗」按钮 + 「快捷战斗」分段开关（关 | 开）
# 注意：「快捷战斗」标签本身也含「战斗」二字且落在 y≈0.70，所以点按钮必须收窄到右下角，
# 否则 OCR 精确匹配会先命中标签。
BATTLE_BTN = (0.890, 0.850)
BATTLE_AREA = (0.82, 0.78, 1.0, 1.0)
SWITCH_OFF_X = 0.672
SWITCH_ON_X = 0.737
SWITCH_Y = (0.703, 0.690)  # 分段中心与偏上一点，白底取最大亮度更稳
SWITCH_AREA = (0.62, 0.66, 0.80, 0.75)

# 对手卡「胜利积分」标签行：点卡前在这里实测卡位，列表被拖过后点位也跟着走
OPPONENT_LABEL_AREA = (0.0, 0.17, 1.0, 0.32)

# 点「战斗」后确认真的进了战斗；没进就再点（合成点击偶尔被吞），最多 BATTLE_RETRY 次
BATTLE_RETRY = 3
BATTLE_CONFIRM_WAIT = 8.0
BATTLE_HUD_TEXTS = ('X100', '自动')

# 结算页点空白返回
RESULT_BLANK = (0.55, 0.72)

# ---------------- 判据文案 ----------------

LIST_HINT = '请选择挑战对手'
PREP_TEXTS = ('快捷战斗', '可上阵人数')
WIN_TEXTS = ('战斗胜利', '获得奖励')
LOSE_TEXTS = ('战斗失败',)
RESULT_TEXTS = WIN_TEXTS + LOSE_TEXTS
# 结算点完空白后可能再弹「段位提升」全屏页（UPGRADE / 段位提升 / 段位提升至—传说 / 积分），
# 这一页没有按钮，点空白处继续。可能连着弹（升大段位时），所以最多点 UPGRADE_MAX_DISMISS 次。
UPGRADE_TEXTS = ('段位提升', 'UPGRADE')
UPGRADE_MAX_DISMISS = 3

# 结算页要连点几次空白才能回到选对手页（段位提升关掉后会先落回结算页，需要再点一次）
RESULT_DISMISS_MAX = 4

# ---------------- 竞技场奖励（大厅底栏「奖励」） ----------------
# 2026-12-05 21:51 采样：大厅底栏图标行 y≈0.816（排行 / 商店 / 战报 / 奖励），
# 「有可领奖励」的标志是图标右上角一颗海蓝菱形点（BGR≈(246,255,0)，中心 rel≈(0.287,0.775)）。
# 实测：领奖前 00001 帧 x=0.287 有该点，领完后 00064 帧该点消失（x=0.230 那颗属于「战报」，别混）。
REWARD_ENTRY_BTN = (0.258, 0.816)
REWARD_PANEL_TEXT = '竞技场奖励'
REWARD_DOT_AREA = (0.268, 0.752, 0.306, 0.800)
REWARD_DOT_MIN_PIXELS = 20          # 该菱形约 40–80 像素，取 20 留余量
REWARD_TAB_AREA = (0.10, 0.20, 0.92, 0.32)
REWARD_TABS = ('每周挑战奖励', '冲段奖励', '段位奖励', '排名奖励')
REWARD_CLAIM_AREA = (0.50, 0.33, 0.99, 0.82)
REWARD_CLAIM_TEXT = '领取'          # 精确匹配：「已领取」不会被点到
REWARD_CLAIM_MAX = 8                # 单页签最多领几次，防点击失效时死循环
REWARD_OVERLAY_TEXTS = ('获得物品', '点击空白')     # 领奖后的全屏遮罩，只有「点击空白处继续」
REWARD_BLANK = (0.246, 0.262)
REWARD_CLOSE_BTN = (0.841, 0.187)

# 右上角「挑战次数」：纯数字、没有文字标签。
# 实测两帧都把 0 读成「十」（score 0.55 / 0.58），所以 0 要按字形归一化。
# 只读顶部横带的**右半**（62%–100%）：大厅的次数在 rel x≈0.744，选对手页的在 0.952，
# 右半一框全收；整条横带会把右上角徽章也框进来，选对手页更是混进钻石总数 13174
# （2026-12-07 16:17 日志：读不出数字：['13174','国',…]）。区域小了 OCR 也从 0.17 s 降到 0.06 s。
FIGHT_COUNT_AREA = (0.620, 0.004, 1.000, 0.100)
FIGHT_COUNT_ZERO_TEXT = ('十', 'O', 'o')

# 选对手页左上角的返回是纯图标（无文字），take('返回') 根本找不到出口，必须按坐标点。
# 几何实测（2026-12-07 用户截图 1412×794 放大裁切）：白色圆角按钮 x≈53–135、y≈23–60，
# 中心 (94,41.5) ≈ rel (0.067,0.053)。**原来的 (0.035,0.050)=(49,39) 落在按钮左侧 4 px 的
# 空白背景上**，于是三次全点空、每次白等 8 秒（16:40 那次日志实证），领奖也因此整段被跳过。
LOBBY_BACK_BTN = (0.067, 0.053)
LOBBY_BACK_WAIT = 4.0

# 浮层「挑战」与对手卡列表都带入场滑动动画；动画中间帧的坐标不是最终落点
# （实测同一次运行里「挑战」从 x=734 移到 x=476，差 258 px，第一次点空还压在卡片上把人拖了一下）。
# 连续两次读数中心差 <= STABLE_PX 才认稳定。
STABLE_PX = 8
STABLE_TRIES = 5
STABLE_GAP = 0.3

# 开关判定的亮度差（白底选中 vs 深色未选）
SWITCH_DELTA = 40.0

# 每次失败最多刷新一次；每日刷新上限 5 次，读不到就用本地计数兜底
REFRESH_LIMIT = 5

# 单场最多尝试进战斗 2 次（防死循环的内部上限，不做成配置）
FIGHT_ATTEMPTS = 2


class OutOfAttempts(CannotFindException):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）
    """右上角挑战次数已为 0：不是错误，是正常收工信号。"""


class ArenaTask(EtheriaOneTimeTask, BaseEtheriaTask, PageLayer):

    # 业务接入框架（YES-BD2 外壳类属性）：同上：从主城进竞技之域
    start_from_home = True
    frozen_retry = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '竞技场'
        self.description = ('选第二个对手打竞技场，输了刷新换人，打满场次回主页。'
                            '前台任务：开跑会把游戏窗口提到最前并置顶，期间别把游戏切到后台')
        self.default_config.update({
            CONF_ROUNDS: 5,
            CONF_OPPONENT: 2,
            CONF_TIMEOUT: 600,
        })
        self.config_type.update({
            CONF_ROUNDS: {'min': 1, 'max': 99},
            CONF_OPPONENT: {'min': 1, 'max': 5},
            CONF_TIMEOUT: {'min': 120, 'max': 3600},
        })
        self.config_description.update({
            CONF_ROUNDS: '打满这么多场就停（胜负都算一场）',
            CONF_OPPONENT: '固定选第几张对手卡（1–5，默认 2）',
            CONF_TIMEOUT: '单场从进战斗到出结算最多等多久，超时算失败并停止',
        })

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        # 前台任务（用户 2026-12-06 要求）：卡片点选走真实物理点击，
        # 必须让游戏窗口在前台。开跑先置顶 + 激活一次，之后每次物理点击只补激活
        # （`BaseEtheriaTask.tap_real`），结束再取消置顶。
        if not self.bring_game_front():
            self.log_warning('没能把游戏窗口切到前台；卡片点击可能被当成拖动，建议先手动点一下游戏窗口')
        try:
            self.do_run()
        except TaskDisabledException:
            raise
            self.log_info('任务被手动停止')
        except Exception as e:
            self.record_failure(e)
            self.log_error('竞技场任务异常结束', e)
        finally:
            self.pin_game_top(False)

    def do_run(self):
        self.stage(type(self).__name__ + ' · 开始')
        rounds = int(self.config.get(CONF_ROUNDS, 5) or 5)
        index = int(self.config.get(CONF_OPPONENT, 2) or 2)
        timeout = float(self.config.get(CONF_TIMEOUT, 600) or 600)
        index = min(max(index, 1), len(OPPONENT_X))

        self.log_info(f'开始：打 {rounds} 场，固定选第 {index} 个对手，单场超时 {timeout:.0f}s')
        if not self.leave_to_main():
            raise CannotFindException('开始时没有回到主城')

        self.enter_arena()

        refresh_left = REFRESH_LIMIT
        played = 0
        while played < rounds and not self.exit_is_set():
            left = self.read_fight_count(refresh=True)   # 每场开头真读一次，其余调用共用
            if left == 0:
                self.log_info('右上角战斗次数已经为 0，停止挑战（接下来只领奖励）')
                break
            if left is not None:
                self.log_info(f'右上角剩余战斗次数：{left}')
            key = self.page_key()
            self.log_info(f'第 {played + 1}/{rounds} 场：当前页「{self.page_name(key)}」')
            if key != PAGE_OPPONENT_LIST:
                self.open_opponent_list()
            refresh_left = self.read_refresh_left(refresh_left)

            try:
                win = self.play_one(index, timeout)
            except OutOfAttempts as err:
                self.log_info(f'{err}，结束挑战（接下来只领奖励）')
                break
            played += 1
            self.log_info(f'第 {played}/{rounds} 场结束：{"胜利" if win else "失败"}')

            if played >= rounds or self.exit_is_set():
                break

            if not win:
                if refresh_left > 0:
                    self.refresh_opponent()
                    refresh_left -= 1
                else:
                    self.log_info('刷新次数已用尽，直接选现有对手')

        self.log_info(f'已完成 {played} 场，开始领奖励')
        try:
            self.claim_rewards()
        except Exception as e:      # 领奖是附加环节，失败不拖累主流程回主城
            self.log_warning(f'领奖环节出错，忽略继续：{e}')
        self.log_info(f'已完成 {played} 场，返回主页')
        if not self.leave_to_main():
            self.log_warning('没能自动返回主城，请手动退出竞技场')

    def leave_to_main(self, time_out=45):
        """逐级退回主城：先认页，认得出是竞技场那两页就按它们的「返回」出口，其余交给 go_to_main。"""
        for _ in range(3):
            key = self.page_key()
            if key == PAGE_MAIN or self.is_main():
                return True
            page = PAGES.get(key)
            if page is None or '返回' not in page.exits:
                break
            if not self.take('返回', src=key, after_sleep=0.4):
                self.log_warning(f'点「{page.name}」的返回没回上一页，改用 go_to_main 兜底')
                break
        return self.go_to_main(time_out=time_out)

    # ---------------- 进入竞技场 ----------------

    def enter_arena(self):
        """主城 → 竞技之域 → 竞技场（每步按目标页判据确认到达，出口表写在 src/pages.py）。"""
        key = self.page_key()
        self.log_info(f'进入竞技场前所在页：{self.page_name(key)}')
        if key not in (PAGE_MAIN, PAGE_ARENA_PARK, PAGE_ARENA_LOBBY):
            # 认不出来就先回主城：在未知页上盲点等于把问题往后推
            if not self.leave_to_main():
                raise CannotFindException('进竞技场前无法回到主城')
        ok = self.goto(PAGE_ARENA_LOBBY, via=(('进入竞技之域', PAGE_MAIN),
                                              ('进入竞技场', PAGE_ARENA_PARK)))
        if not ok:
            self.dump_texts('进竞技场失败，当前屏幕文本')
            raise CannotFindException('没有进入竞技场大厅')

    # ---------------- 选对手 ----------------

    def on_list_page(self):
        return self.page_is(PAGE_OPPONENT_LIST)

    def open_opponent_list(self):
        """竞技场大厅右下「挑战」→ 选对手页；到达以目标页判据「请选择挑战对手」确认。"""
        if self.page_is(PAGE_OPPONENT_LIST):
            return
        if self.take('进入选对手', src=PAGE_ARENA_LOBBY):
            return
        self.dump_texts('进选对手页失败，当前屏幕文本')
        raise CannotFindException('没有进入选择挑战对手页')

    def _stable_box(self, finder, what, samples=None, min_hits=None, seed=None,
                    trailing_hits=None):
        """等动画停稳再取框：走基类 `consensus_box`（YES-BD2 的多点共识）。

        比旧版「连续两次读数差 ≤8 px」严格：6 帧里至少 5 帧落在同一簇、且最后 3 帧
        都在簇内。旧判据会被「恰好两次读数相同」骗过去——浮层从 x=734 滑到 476 的
        过程中间，常常正好有一对相邻读数差在 8 px 内（S46 就是这么点偏的）。
        一直动就按最后一次读数走，与旧行为一致。
        """
        seen = []

        def look():
            box = finder()
            if box is not None:
                seen.append(box)
            return box

        extra = {}
        if samples:
            extra['samples'] = int(samples)
        if min_hits:
            extra['min_hits'] = int(min_hits)
        if trailing_hits:
            extra['trailing_hits'] = int(trailing_hits)
        if seed is not None:
            extra['seed'] = seed
        result = self.consensus_box(look, label=what, **extra)
        if result and seen:
            return seen[-1]
        if seen:
            self.log_warning(f'{what}一直没停稳，按最后一次读数点')
            return seen[-1]
        return None

    def challenge_area(self, box):
        """以已知的「挑战」框为中心，取整屏 1/8 面积的一块区域（比例同屏幕，贴边则内收）。

        为什么要限制在这块：六帧共识每帧一次 OCR，整屏 0.58 s；只读 1/8 面积是 0.14 s，
        六帧从 4.77 s 降到 2.16 s（2026-12-07 实测 1412x794）。
        """
        width_px = float(self.width) * self.CHALLENGE_AREA_SCALE
        height_px = float(self.height) * self.CHALLENGE_AREA_SCALE
        center_x = float(box.x) + float(box.width) / 2.0
        center_y = float(box.y) + float(box.height) / 2.0
        left = min(max(0.0, center_x - width_px / 2.0), float(self.width) - width_px)
        top = min(max(0.0, center_y - height_px / 2.0), float(self.height) - height_px)
        return (left / self.width, top / self.height,
                (left + width_px) / self.width, (top + height_px) / self.height)

    def stable_challenge_box(self, hint=None, seed=None):
        """浮层「挑战」的稳定框；一次都没读到返回 None。

        hint 已知时只在这块 1/8 区域里做六帧共识（判据不变，只换读数范围）。
        区域读空时先用**单帧整屏**确认一次：整屏也读不到才算浮层已关（返回 None）；
        整屏读得到说明区域没框住（列表被拖动等），退回整屏六帧慢路径，不丢可靠度。
        """
        quick = dict(samples=self.CHALLENGE_SAMPLES, min_hits=self.CHALLENGE_MIN_HITS,
                     trailing_hits=self.CHALLENGE_TRAILING_HITS, seed=seed)
        if hint is None:
            return self._stable_box(lambda: self.find_text(exact('挑战')), '浮层「挑战」', **quick)
        area = self.challenge_area(hint)
        box = self._stable_box(lambda: self.find_text(exact('挑战'), area=area, reread=False),
                               '浮层「挑战」', **quick)
        if box is not None:
            return box
        whole = self.find_text(exact('挑战'))
        if whole is None:
            return None
        self.log_warning(f'浮层「挑战」超出 1/8 区域（整屏实测({whole.x:.0f},{whole.y:.0f})），退回整屏共识')
        return self._stable_box(lambda: self.find_text(exact('挑战')), '浮层「挑战」',
                                samples=self.CHALLENGE_SAMPLES, min_hits=self.CHALLENGE_MIN_HITS,
                                trailing_hits=self.CHALLENGE_TRAILING_HITS, seed=seed)

    def stable_opponent_x(self, index):
        """等对手卡列表停稳再取第 index 张卡的实测 x；读不全就重读，最后才退回固定坐标。"""
        prev = None
        seen = 0
        for attempt in range(1, STABLE_TRIES + 1):
            boxes = self.ocr(box=self.box_of_screen(*OPPONENT_LABEL_AREA),
                             match=contains('胜利积分')) or []
            boxes = sorted(boxes, key=lambda b: b.x)
            seen = len(boxes)
            if seen < index:
                self.log_warning(f'第 {attempt} 次只测到 {seen} 个对手卡标签（要第 {index} 张），重读')
                self.invalidate_ocr()
                self.sleep(STABLE_GAP)
                continue
            box = boxes[index - 1]
            x = (box.x + box.width / 2.0) / self.width
            if prev is not None and abs(x - prev) * self.width <= STABLE_PX:
                self.log_info(f'第 {index} 张对手卡实测中心 x={x:.3f}（共测到 {seen} 张，位置已稳定）')
                return x
            if prev is not None:
                self.log_info(f'对手卡列表还在滑（{prev:.3f} → {x:.3f}），等它停稳')
            prev = x
            self.invalidate_ocr()
            self.sleep(STABLE_GAP)
        if prev is not None:
            self.log_warning(f'对手卡位置一直不稳，按最后一次实测 x={prev:.3f} 点')
            return prev
        self.log_warning(f'始终测不到第 {index} 张对手卡标签，退回固定坐标')
        return OPPONENT_X[index - 1]

    def read_fight_count(self, refresh=False):
        """右上角剩余挑战次数；读不到返回 None（不阻断流程）。

        顶部横带上还有钻石总数（21075 这类 5 位数）与键位提示（Tab），
        「0」又常被 OCR 读成「十」，所以按 x 从右往左取第一个 1–2 位数字，再退「十」。

        2026-12-07 两处收敛：
        1) 读区收成横带右半（见 FIGHT_COUNT_AREA 注释）：0.17 s → 0.06 s，且不再混进徽章与钻石数。
        2) 本场读数共享：次数只减不增，一场里 do_run / pick_opponent / click_popup_challenge
           各读一次是白读；refresh=True 只在每场开头用。读不出时**沿用本场已知值**，
           不再返回 None —— 返回 None 等于把「次数为 0 就别点了」的保护整段关掉（S49）。
        """
        if not refresh and getattr(self, '_fight_count', None) is not None:
            return self._fight_count
        boxes = list(self.ocr(box=self.box_of_screen(*FIGHT_COUNT_AREA)) or [])
        boxes.sort(key=lambda b: -(b.x + b.width / 2.0))
        value = None
        for box in boxes:
            token = (box.name or '').strip()
            # OCR 会把数字和紧挨着的键位小图标连成一个 token（实测 '0--'、'0 --'、'0-'），
            # 也会把钻石总数读成 '21785'，所以只取 token 里的数字串，且限 1–2 位。
            lead = re.match(r'^[^0-9]*(\d+)', token)
            if lead and len(lead.group(1)) <= 2:
                value = int(lead.group(1))
                break
        if value is None:
            for box in boxes:
                if (box.name or '').strip() in FIGHT_COUNT_ZERO_TEXT:
                    value = 0
                    break
        if value is None:
            texts = [(b.name or '').strip() for b in boxes]
            known = getattr(self, '_fight_count', None)
            if known is not None:
                self.log_info(f'右上角次数读不出（{texts}），沿用本场已知值 {known}')
                return known
            self.log_info(f'右上角战斗次数读不出数字：{texts}')
            return None
        self._fight_count = value
        return value

    def back_to_lobby(self):
        """从选对手页回竞技场大厅；左上返回是纯图标，take('返回') 拿不到出口。

        第一下走前台物理点击（采样里真人点 (0.0686,0.0550) 能过，合成点击在这个按钮上实测不生效），
        后面几下交替合成点击；都按不动就补一次 Esc 兜底。每次只等 LOBBY_BACK_WAIT 秒——
        原来每次等 8 秒，点空三次就是白等 24 秒（用户反馈「在 0 次这里卡好久」）。
        """
        if self.page_key() == PAGE_ARENA_LOBBY:
            return True
        for attempt in range(1, 4):
            if attempt == 1:
                self.tap_real(*LOBBY_BACK_BTN, after_sleep=0.3, name=f'选对手页返回大厅{attempt}')
            else:
                self.click_rel(*LOBBY_BACK_BTN, after_sleep=0.3, name=f'选对手页返回大厅{attempt}')
            if self.wait_until(lambda: self.page_key() == PAGE_ARENA_LOBBY,
                               time_out=self.LOBBY_BACK_WAIT):
                return True
            self.log_warning(f'第 {attempt} 次点左上返回后仍不在竞技场大厅（当前「{self.page_name()}」）')
        self.send_key('esc')
        if self.wait_until(lambda: self.page_key() == PAGE_ARENA_LOBBY, time_out=self.LOBBY_BACK_WAIT):
            self.log_info('Esc 兜底回到了竞技场大厅')
            return True
        return False

    def opponent_card_x(self, index):
        """按当前屏实测的「胜利积分」标签算第 index 张卡中心 x。

        对手卡列表是横向可拖的：合成的「移动+按下」偶尔被游戏当成拖动，整行卡片会位移，
        写死的 OPPONENT_X 就点空了。标签行随卡片一起走，所以每轮按标签实测。
        """
        boxes = self.ocr(box=self.box_of_screen(*OPPONENT_LABEL_AREA),
                         match=contains('胜利积分')) or []
        boxes = sorted(boxes, key=lambda b: b.x)
        if len(boxes) < index:
            self.log_warning(f'只测到 {len(boxes)} 个对手卡标签，第 {index} 张退回固定坐标')
            return OPPONENT_X[index - 1]
        box = boxes[index - 1]
        x = (box.x + box.width / 2.0) / self.width
        self.log_info(f'第 {index} 张对手卡实测中心 x={x:.3f}（共测到 {len(boxes)} 张）')
        return x

    def popup_area_from_anchor(self):
        """以「防守阵容」标签为锚点算浮层按钮区。

        浮层贴在被点那张卡的右侧弹出；卡片列表被拖动后整行左移，浮层也跟着左移。
        写死的 POPUP_AREA=(0.40,…) 一开始就把它裁在框外：实测标签框从 x≈0.386 起，
        裁剪切掉左半截后 OCR 读不出「防守阵容」，于是 wait_screen 永远判「没出现」——
        2026-12-05 21:21 就是这样卡住的。所以先用全屏找到标签，再按它框出按钮区。
        """
        box = self.find_text(contains('防守阵容'))
        if box is None:
            return None
        left = max(0, box.x - 80)
        top = max(0, box.y - 30)
        right = min(self.width, box.x + box.width + 320)
        bottom = min(self.height, box.y + box.height + 420)
        return (left / self.width, top / self.height, right / self.width, bottom / self.height)

    def wait_popup_challenge(self, time_out=None):
        """等「防守阵容」浮层出现，并把**同一帧**里读到的「挑战」框一起带回来。

        返回 (挑战框或 None, 浮层是否已出现)。浮层已出现但没读到「挑战」（还在滑入）时
        第一项为 None，调用方退回整屏兜底，不会因此多点一次卡片。

        出处：等浮层与读按钮原来是两次独立读屏（各 0.15–0.58 s），一次读屏同时答这两问。
        读区排除了顶栏（键位提示）与底部聊天栏（玩家喊话里也有「巅峰竞技场」，S55）。
        """
        time_out = POPUP_WAIT if time_out is None else float(time_out)
        deadline = time.monotonic() + time_out
        while True:
            self.invalidate_ocr()
            boxes = self.ocr(box=self.box_of_screen(*self.POPUP_WAIT_AREA)) or []
            title = None
            challenge = None
            for box in boxes:
                name = (getattr(box, 'name', '') or '').strip()
                if '防守阵容' in name:
                    title = box
                elif name == '挑战':
                    challenge = box
            if title is not None:
                return challenge, True
            if self.stop_requested():
                return None, False
            if time.monotonic() >= deadline:
                return None, False
            self.sleep(0.2)

    def pick_opponent(self, index):
        """点第 index 张对手卡 → 等浮层出现 → 点浮层「挑战」。

        浮层偶尔点一次不出来（合成点击在游戏里可能被吞），所以 POPUP_WAIT 秒内没看到
        「防守阵容」就再点一次同一张卡，最多重试 POPUP_RETRY 次。
        """
        if self.read_fight_count() == 0:
            raise OutOfAttempts('右上角挑战次数已为 0，不再选对手')
        for attempt in range(POPUP_RETRY + 1):
            # 每轮都重新实测卡位：合成点击偶尔被游戏当成拖动，列表会横向位移，
            # 按写死的 x 点下去就落空（实测不到才退回固定坐标）。
            x = self.stable_opponent_x(index)
            label = f'对手卡 {index}' if attempt == 0 else f'对手卡 {index}(重试)'
            if CARD_FOREGROUND_CLICK:
                # 前台物理点击：激活窗口 + 真实按下/抬起。合成点击在窗口失焦时会被引擎
                # 连成「按住 + 位移」把列表拖一下（stalls.md S13），这条路径不吃那个亏。
                self.tap_real(x, OPPONENT_Y, after_sleep=0.15, name=label)
            else:
                # 回退路径：对手卡是横向可拖动列表，点这种元素不发 WM_MOUSEMOVE（move=False），
                # 避免「移动 + 按下」被引擎连起来判成一次拖拽。
                self.click_rel(x, OPPONENT_Y, after_sleep=0.15, name=label, move=CARD_CLICK_MOVE)
            # 一次读屏答两问：既确认浮层开了（「防守阵容」），又拿到同一帧的「挑战」框，
            # 后面三帧共识把它当第一份采样，不再重复读一次（省 0.15–0.58 s）。
            hint, seen = self.wait_popup_challenge()
            if seen:
                break
            self.log_warning(f'点第 {index} 张对手卡后 {POPUP_WAIT:g} 秒没出现防守阵容浮层')
        else:
            self.dump_texts('对手浮层没出来，当前屏幕文本')
            raise CannotFindException(f'点第 {index} 张对手卡后没有弹出防守阵容浮层')

        self.click_popup_challenge(hint)

    # 浮层「挑战」的定位与点击。
    # 用户 2026-12-06：「可能是因为这个挑战偏左，把这个挑战的判定区域搞大一点」。
    # 实测（m02240 帧 1412x794）：浮层跟着被点卡片左右移，「挑战」曾出现在 x=473（列表被拖左后）与 x≈734（未拖时）两个位置，
    # 所以区域限定没意义，直接全屏精确匹配（选对手页上只有浮层里有这两个字）。
    # 点完必须确认真的进了战斗准备页；合成点击被吞就重点，第二轮起改前台物理点击。
    # 用户 2026-12-06：「这个挑战点完过一秒要判断挑战有没有消失，消失了才是点到了，否则就再继续点，一直循环，直到挑战消失」。
    # 判据换成「浮层有没有消失」，而不是「有没有进准备页」：准备页要过加载（已放宽到 30 秒），
    # 浮层却是点完就关；1 秒判浮层消失能立刻知道这一点到底点到没有，不用在盲等加载期间叠加下一次点击。
    POPUP_GONE_WAIT = 1.0
    POPUP_GONE_POLL = 0.25
    # 「一直循环」的防呆上限（正常 1–2 次就消失），不是业务上限；到顶会 dump 全屏文本再报错。
    POPUP_CHALLENGE_TRIES = 3
    # 用户 2026-12-06：「在「进入战斗」和「结算退出」这两个需要加载的地方，把判时改成 30 秒」。
    LOAD_WAIT = 30.0
    PREP_AREA = (0.0, 0.60, 0.85, 0.90)
    # 浮层「挑战」的共识只读它周围一块：面积取整屏的 1/8（用户口径 2026-12-07：
    # 「区域不能太小，差不多 1/8 个屏幕大」），保持屏幕宽高比 → 1412x794 上 499x280。
    # 实测单帧 OCR：整屏 0.58 s、1/8 区域 0.14 s；六帧共识 4.77 s → 2.16 s。
    CHALLENGE_AREA_SCALE = 0.3536          # sqrt(0.125)：面积 1/8，长宽各 0.354
    # 三帧共识：观察窗 0.52 s（帧间 0.26 s 必须跨过 OCR 缓存），足够覆盖滑入动画；
    # 末 2 帧全中即算停稳。六帧 2.16 s 属于过度确认（2026-12-07 实测占总耗时 53%）。
    CHALLENGE_SAMPLES = 3
    CHALLENGE_MIN_HITS = 2
    CHALLENGE_TRAILING_HITS = 2
    # 等浮层时只读这块：排除顶栏（键位提示）与底部聊天栏（玩家喊话里也有「巅峰竞技场」）。
    POPUP_WAIT_AREA = (0.10, 0.12, 0.98, 0.92)

    def _popup_challenge_gone(self):
        """轮询「挑战」是否消失：消失=点进去了，到上限仍未消失=按钮是灰的/没反应。"""
        return bool(self.wait_until(
            lambda: self.find_text(exact('挑战')) is None,
            time_out=self.POPUP_GONE_WAIT, settle_time=0))

    def click_popup_challenge(self, hint=None):
        """点浮层底部「挑战」；点完 1 秒判浮层是否消失，没消失就再点，一直循环到消失。

        hint 由 `wait_popup_challenge()` 在同一次读屏里带回：既用来圈 1/8 区域，
        也当三帧共识的第一份采样（省一次 OCR，观察窗不变）。
        """
        if hint is None:
            hint = self.find_text(exact('挑战'))
        for attempt in range(1, self.POPUP_CHALLENGE_TRIES + 1):
            if self.stop_requested():
                raise TaskDisabledException('用户停止')
            if self.read_fight_count() == 0:
                # 次数用完时「挑战」是灰的，点多少下都不会有反应——直接收工，别继续点。
                raise OutOfAttempts('右上角挑战次数已为 0')
            # 第 1 次把 hint 当 seed（同一帧刚读过）；重试时它可能已经过期，不再当采样。
            box = self.stable_challenge_box(hint, seed=hint if attempt == 1 else None)
            if box is None:
                self.log_info('浮层「挑战」已不在屏幕上（上一次点击已经点出去）')
                break
            x = box.x + box.width / 2.0
            y = box.y + box.height / 2.0
            name = '浮层 挑战' if attempt == 1 else f'浮层 挑战(重试{attempt - 1})'
            self.log_info(f'第 {attempt} 次点浮层挑战：全屏实测({x:.0f},{y:.0f})')
            # 用户 2026-12-06 21:52：「这一下点『挑战』改为前台点击」。
            # 实测合成点击连 3 次都没生效（21:51 日志：第 1 次 click、第 2/3 次 tap 全部「浮层还在」），
            # 而前台物理点击在同一条链路上能点出去，所以首击就改物理点击。
            self.tap_real(x / self.width, y / self.height, after_sleep=0.15, name=name)
            self.invalidate_ocr()
            if self._popup_challenge_gone():
                self.log_info(f'浮层已消失（第 {attempt} 次点击生效）')
                break
            self.log_warning(f'点了第 {attempt} 次浮层挑战，{self.POPUP_GONE_WAIT:g} 秒内浮层还在，继续点')
        else:
            # 连续几次点不动，最常见的原因是次数用完、按钮变灰（2026-12-06 22:26 实测：
            # 三次物理点击全部无效，右上角次数为 0）。按正常收工处理，别继续点。
            self.dump_texts('浮层挑战连点仍未消失，当前屏幕文本')
            self.log_warning(f'浮层「挑战」点了 {self.POPUP_CHALLENGE_TRIES} 次都没反应，按次数已用完收工')
            raise OutOfAttempts(f'浮层「挑战」连点 {self.POPUP_CHALLENGE_TRIES} 次都没反应，按次数已用完处理')
        # 浮层关掉之后才是一个加载点，按用户口径给足 30 秒。
        if not self.wait_screen(PREP_TEXTS, time_out=self.LOAD_WAIT, area=self.PREP_AREA):
            self.dump_texts('浮层已关但没进战斗准备页，当前屏幕文本')
            raise CannotFindException('浮层「挑战」点了但没进战斗准备页')

    # ---------------- 战斗 ----------------

    def play_one(self, index, timeout):
        """完整打一场，返回是否胜利。每一步前后都显式断言「现在在哪一页」。"""
        if not self.page_is(PAGE_OPPONENT_LIST):
            raise CannotFindException(f'开打前不在选对手页（实际「{self.page_name()}」）')

        self.pick_opponent(index)
        if not self.wait_screen(PREP_TEXTS, time_out=self.LOAD_WAIT, area=self.PREP_AREA):
            self.dump_texts('没进战斗准备页，当前屏幕文本')
            raise CannotFindException('没有进入战斗准备页')
        # 组合判据（快捷战斗 + 可上阵人数/波次）只记录不阻断：页面变体会让判定失败，
        # 而在这里阻断的代价是白跑一整趟，比继续往下走更贵。
        self.log_info(f'进入准备页，页面层识别为「{self.page_name()}」')

        self.ensure_quick_battle()
        self.start_battle()
        return self.wait_result(timeout)

    def ensure_quick_battle(self):
        """确认「快捷战斗」为开：靠分段控件的白底/深底亮度差判断，OCR 分不出选中态。"""
        state = self.read_switch_state()
        if state is None:
            self.log_warning('快捷战斗开关状态读不出来，保持原样继续')
            return
        if state == 'on':
            self.log_info('快捷战斗已是开')
            return

        self.log_info('快捷战斗是关，点开')
        self.click_rel(SWITCH_ON_X, SWITCH_Y[0], after_sleep=0.4, name='快捷战斗 开')
        state = self.read_switch_state()
        if state == 'on':
            self.log_info('快捷战斗已打开')
        else:
            self.log_warning(f'点了「开」之后开关读数为 {state}，继续执行')

    def read_switch_state(self):
        frame = self.executor.next_frame()
        if frame is None:
            frame = self.executor.nullable_frame()
        on = max((v for v in (self._luma_at(SWITCH_ON_X, y, frame) for y in SWITCH_Y) if v is not None),
                 default=None)
        off = max((v for v in (self._luma_at(SWITCH_OFF_X, y, frame) for y in SWITCH_Y) if v is not None),
                  default=None)
        if on is not None and off is not None:
            self.log_info(f'快捷战斗读数：关段亮度={off:.1f} 开段亮度={on:.1f}（白底为选中）')
        if on is None or off is None:
            return None
        if on - off >= SWITCH_DELTA:
            return 'on'
        if off - on >= SWITCH_DELTA:
            return 'off'
        return None

    def _luma_at(self, rel_x, rel_y, frame=None, radius=6):
        if frame is None:
            # 必须现抓一帧：executor.frame 只在 _frame 为空时才刷新，直接读会拿到进准备页之前的旧帧
            frame = self.executor.next_frame()
        if frame is None:
            frame = self.executor.nullable_frame()
        if frame is None:
            return None
        arr = frame if isinstance(frame, np.ndarray) else np.array(frame)
        if arr.ndim < 2:
            return None
        height, width = arr.shape[:2]
        px = int(round(rel_x * width))
        py = int(round(rel_y * height))
        patch = arr[max(0, py - radius):py + radius + 1, max(0, px - radius):px + radius + 1]
        if patch.size == 0:
            return None
        return float(patch.mean())

    def in_battle(self):
        """战斗中 HUD 判据：准备页的「波次」在准备页本身就存在，不能拿来判进战斗。"""
        names = self.screen_texts()          # 一次读屏判两件事
        if any(t in n for t in BATTLE_HUD_TEXTS for n in names):
            return True
        return not any(t in n for t in PREP_TEXTS for n in names)

    def start_battle(self):
        """点「战斗」并确认真的进了战斗；没进就再点一次（合成点击偶尔被吞）。"""
        self.log_info(f'点「战斗」前，页面层识别为「{self.page_name()}」')
        for attempt in range(1, BATTLE_RETRY + 1):
            label = '战斗' if attempt == 1 else f'战斗(重试{attempt - 1})'
            box = self.find_text(exact('战斗'), area=BATTLE_AREA)
            if box:
                self.click(box, after_sleep=0.4, name=label)
            else:
                self.click_rel(*BATTLE_BTN, after_sleep=0.4, name=f'{label}(兜底)')

            deadline = time.time() + BATTLE_CONFIRM_WAIT
            def settled():
                names = self.screen_texts()
                if any(t in n for t in RESULT_TEXTS for n in names):
                    return 'result'
                if not any(t in n for t in PREP_TEXTS for n in names):
                    return 'battle'
                return None

            outcome = self.wait_value(settled, time_out=BATTLE_CONFIRM_WAIT, poll=0.5,
                                      label=f'点「{label}」后进战斗')
            if outcome == 'result':
                return      # 已经打到结算了，战斗很短
            if outcome == 'battle':
                self.log_info(f'点「{label}」后已进入战斗')
                return

        self.dump_texts('进战斗失败，当前屏幕文本')
        raise CannotFindException('点「战斗」后没有进入战斗')

    def wait_result(self, timeout):
        """等结算并点空白回选对手页，返回是否胜利。"""
        deadline = time.time() + timeout
        while time.time() < deadline and not self.exit_is_set():
            names = self.screen_texts()      # 一次读屏判「输 / 赢」
            if any('战斗失败' in n for n in names):
                win = False
                break
            if any(t in n for t in ('战斗胜利', '获得奖励') for n in names):
                win = True
                break
            self.sleep(0.4)   # 结算页轮询：读屏 0.58 s + 0.4 s ≈ 1 s 一轮，反应比原来快一倍
        else:
            raise CannotFindException(f'等待结算超时（{timeout:.0f}s）')

        self.sleep(0.7)
        self.dismiss_result()
        if not self.require_page(PAGE_OPPONENT_LIST, time_out=self.LOAD_WAIT):
            self.dump_texts('结算后没回选对手页，当前屏幕文本')
            raise CannotFindException('结算后没有回到选择挑战对手页')
        return win

    def dismiss_result(self):
        """结算页收尾：点空白 → 段位提升（可能连弹）→ 再点空白，直到离开结算页。

        实测 2026-12-06 02:26：段位提升页关掉后落回的是**结算页**（「战斗胜利/获得奖励」
        还在），不是选对手页；原先「点一次空白 + 直接 require_page」就空等 25 秒超时。

        2026-12-07 提速：一轮只读一次屏。`page_key()` 已经能分出「结算页 / 选对手页 / 其他」，
        段位提升用**同一帧**的文本判（`screen_texts()` 走同一份读屏缓存），
        原来三条独立判据各读一张全屏图（0.58 s × 3），实测收尾因此 4.2 s。
        """
        for index in range(1, RESULT_DISMISS_MAX + 1):
            key = self.page_key()
            if key == PAGE_OPPONENT_LIST:
                return True
            names = self.screen_texts()          # 同一帧，不再读屏
            if not (key == PAGE_RESULT or any(t in n for t in UPGRADE_TEXTS for n in names)):
                # 既不是结算页也不是段位提升页：界面已经切走，交给 require_page 判断
                self.log_info(f'结算页已离开（当前「{self.page_name(key)}」），不再点空白')
                return True
            if key != PAGE_RESULT:
                self.log_info(f'出现段位提升页（第 {index} 次），点空白继续')
            self.click_rel(*RESULT_BLANK, after_sleep=0.3, name=f'结算点空白{index}')
            self.sleep(0.35)
            self.dismiss_upgrade()
        return self.page_key() == PAGE_OPPONENT_LIST

    def dismiss_upgrade(self):
        """段位提升页（UPGRADE / 段位提升）：没有按钮，点空白继续，可能连弹。"""
        for index in range(1, UPGRADE_MAX_DISMISS + 1):
            if not self.has_any(UPGRADE_TEXTS):
                return index - 1
            self.log_info(f'出现段位提升页（第 {index} 次），点空白继续')
            self.click_rel(*RESULT_BLANK, after_sleep=0.4, name=f'段位提升点空白{index}')
            self.sleep(0.5)  # 下一轮 has_any(UPGRADE_TEXTS) 就是判据，0.5 够转场
        if self.has_any(UPGRADE_TEXTS):
            self.dump_texts('段位提升页没关掉，当前屏幕文本')
        return UPGRADE_MAX_DISMISS

    # ---------------- 领奖励（大厅底栏「奖励」） ----------------

    def has_reward_dot(self):
        """底栏「奖励」图标右上角有没有海蓝点（有=有可领奖励）。"""
        frame = self.grab()
        if frame is None or getattr(frame, 'size', 0) == 0:
            self.log_warning('取不到帧，蓝点判定按「没有」处理')
            return False
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = REWARD_DOT_AREA
        patch = frame[int(y1 * height):int(y2 * height), int(x1 * width):int(x2 * width)]
        if patch.size == 0:
            return False
        if patch.ndim == 2:
            self.log_warning('帧是灰度图，无法判蓝点，按「没有」处理')
            return False
        blue = patch[:, :, 0].astype(int)
        green = patch[:, :, 1].astype(int)
        red = patch[:, :, 2].astype(int)
        pixels = int(((blue > 170) & (green > 150) & (red < 110)).sum())
        self.log_info(f'奖励蓝点像素 {pixels}（阈值 {REWARD_DOT_MIN_PIXELS}）')
        return pixels >= REWARD_DOT_MIN_PIXELS

    def claim_rewards(self):
        """打满场次后在大厅领奖励；只有蓝点存在时才进面板。"""
        if not self.back_to_lobby():
            self.log_warning(f'没能回到竞技场大厅（当前「{self.page_name()}」），跳过领奖')
            return 0
        if not self.has_reward_dot():
            self.log_info('奖励图标没有蓝点，跳过领奖')
            return 0
        if not self.open_reward_panel():
            self.log_warning('没打开「竞技场奖励」面板，跳过领奖')
            return 0
        total = 0
        for tab in REWARD_TABS:
            if not self.switch_reward_tab(tab):
                continue
            total += self.claim_current_tab(tab)
        self.close_reward_panel()
        self.log_info(f'竞技场奖励领取完成：共点 {total} 次领取')
        return total

    def open_reward_panel(self):
        for attempt in range(1, 3):
            self.click_rel(*REWARD_ENTRY_BTN, after_sleep=0.4,
                           name=f'大厅奖励入口{attempt}')
            if self.wait_until(lambda: self.has_text(REWARD_PANEL_TEXT), time_out=8):
                return True
            self.log_warning(f'点「奖励」后第 {attempt} 次没出现奖励面板')
        self.dump_texts('奖励面板没打开，当前屏幕文本')
        return False

    def switch_reward_tab(self, tab):
        box = self.find_text(exact(tab), area=REWARD_TAB_AREA)
        if not box:
            self.log_warning(f'找不到「{tab}」页签，跳过该页')
            return False
        self.log_info(f'切到「{tab}」页签（框中心 {box.x + box.width / 2:.0f},{box.y + box.height / 2:.0f}）')
        self.click_box(box, after_sleep=0.8)
        self.sleep(0.4)
        if not self.has_text(REWARD_PANEL_TEXT):
            self.log_warning(f'切「{tab}」后奖励面板不见了')
            return False
        return True

    def claim_current_tab(self, tab):
        count = 0
        for index in range(1, REWARD_CLAIM_MAX + 1):
            box = self.find_text(exact(REWARD_CLAIM_TEXT), area=REWARD_CLAIM_AREA)
            if not box:
                break
            self.log_info(f'{tab}：第 {index} 次点「领取」（框中心 '
                          f'{box.x + box.width / 2:.0f},{box.y + box.height / 2:.0f}）')
            self.click_box(box, after_sleep=0.8)
            count += 1
            self.dismiss_reward_overlay()
        if count == 0:
            self.log_info(f'{tab}：没有可领的奖励')
        return count

    def dismiss_reward_overlay(self):
        for index in range(1, 4):
            if not self.has_any(REWARD_OVERLAY_TEXTS):
                return index - 1
            self.click_rel(*REWARD_BLANK, after_sleep=0.4, name=f'领奖遮罩点空白{index}')
            self.sleep(0.4)
        if self.has_any(REWARD_OVERLAY_TEXTS):
            self.dump_texts('领奖遮罩没关掉，当前屏幕文本')
        return 3

    def close_reward_panel(self):
        if not self.has_text(REWARD_PANEL_TEXT):
            return True
        self.click_rel(*REWARD_CLOSE_BTN, after_sleep=0.4, name='关闭奖励面板')
        if self.wait_until(lambda: not self.has_text(REWARD_PANEL_TEXT), time_out=6):
            return True
        self.log_warning('点 X 没关掉奖励面板，改用 ESC')
        self.send_key('esc')
        self.wait_until(lambda: not self.has_text(REWARD_PANEL_TEXT), time_out=2.0, settle_time=0)
        return not self.has_text(REWARD_PANEL_TEXT)

    # ---------------- 刷新 ----------------

    def read_refresh_left(self, fallback):
        box = self.find_text(contains('刷新'), area=REFRESH_AREA)
        if not box:
            return fallback
        for hit in self.ocr(box=self.box_of_screen(*REFRESH_AREA)) or []:
            match = REFRESH_RE.search(hit.name or '')
            if match:
                return int(match.group(1))
        return fallback

    def refresh_opponent(self):
        box = self.find_text(contains('刷新'), area=REFRESH_AREA)
        if box:
            self.click(box, after_sleep=0.5, name='刷新对手')
        else:
            self.click_rel(*REFRESH_BTN, after_sleep=0.5, name='刷新对手(兜底)')
        if not self.wait_screen((LIST_HINT,), time_out=15, area=(0.25, 0.0, 0.78, 0.12)):
            self.log_warning('点了刷新但没看到对手列表，继续按原样选对手')
