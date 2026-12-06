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

# 开关判定的亮度差（白底选中 vs 深色未选）
SWITCH_DELTA = 40.0

# 每次失败最多刷新一次；每日刷新上限 5 次，读不到就用本地计数兜底
REFRESH_LIMIT = 5

# 单场最多尝试进战斗 2 次（防死循环的内部上限，不做成配置）
FIGHT_ATTEMPTS = 2


class ArenaTask(EtheriaOneTimeTask, BaseEtheriaTask, PageLayer):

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
            self.log_info('任务被手动停止')
        except Exception as e:
            self.record_failure(e)
            self.log_error('竞技场任务异常结束', e)
        finally:
            self.pin_game_top(False)

    def do_run(self):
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
            key = self.page_key()
            self.log_info(f'第 {played + 1}/{rounds} 场：当前页「{self.page_name(key)}」')
            if key != PAGE_OPPONENT_LIST:
                self.open_opponent_list()
            refresh_left = self.read_refresh_left(refresh_left)

            win = self.play_one(index, timeout)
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
            if not self.take('返回', src=key, after_sleep=1.8):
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

    def pick_opponent(self, index):
        """点第 index 张对手卡 → 等浮层出现 → 点浮层「挑战」。

        浮层偶尔点一次不出来（合成点击在游戏里可能被吞），所以 POPUP_WAIT 秒内没看到
        「防守阵容」就再点一次同一张卡，最多重试 POPUP_RETRY 次。
        """
        for attempt in range(POPUP_RETRY + 1):
            # 每轮都重新实测卡位：合成点击偶尔被游戏当成拖动，列表会横向位移，
            # 按写死的 x 点下去就落空（实测不到才退回固定坐标）。
            x = self.opponent_card_x(index)
            label = f'对手卡 {index}' if attempt == 0 else f'对手卡 {index}(重试)'
            if CARD_FOREGROUND_CLICK:
                # 前台物理点击：激活窗口 + 真实按下/抬起。合成点击在窗口失焦时会被引擎
                # 连成「按住 + 位移」把列表拖一下（stalls.md S13），这条路径不吃那个亏。
                self.tap_real(x, OPPONENT_Y, after_sleep=0.4, name=label)
            else:
                # 回退路径：对手卡是横向可拖动列表，点这种元素不发 WM_MOUSEMOVE（move=False），
                # 避免「移动 + 按下」被引擎连起来判成一次拖拽。
                self.click_rel(x, OPPONENT_Y, after_sleep=0.4, name=label, move=CARD_CLICK_MOVE)
            # 浮层判据走全屏（只在浮层里出现的「防守阵容」）；
            # 用区域判据会把随卡片左移的浮层切在框外，正是本次卡死的原因。
            if self.wait_until(lambda: self.has_text(contains('防守阵容')), time_out=POPUP_WAIT):
                break
            self.log_warning(f'点第 {index} 张对手卡后 {POPUP_WAIT:g} 秒没出现防守阵容浮层')
        else:
            self.dump_texts('对手浮层没出来，当前屏幕文本')
            raise CannotFindException(f'点第 {index} 张对手卡后没有弹出防守阵容浮层')

        # 浮层里的「挑战」按锚点实测；找不到才退精确匹配全屏，最后才用写死坐标。
        # 这一下用普通合成点击：用户 2026-12-06 明确「只有卡片才需要前台点击」。
        area = self.popup_area_from_anchor()
        box = self.find_text(exact('挑战'), area=area) if area else None
        if box is None:
            box = self.find_text(exact('挑战'))
        if box:
            self.click(box, after_sleep=1.5, name='浮层 挑战')
        else:
            self.click_rel(*POPUP_CHALLENGE, after_sleep=1.5, name='浮层 挑战(兜底)')

    # ---------------- 战斗 ----------------

    def play_one(self, index, timeout):
        """完整打一场，返回是否胜利。每一步前后都显式断言「现在在哪一页」。"""
        if not self.page_is(PAGE_OPPONENT_LIST):
            raise CannotFindException(f'开打前不在选对手页（实际「{self.page_name()}」）')

        self.pick_opponent(index)
        if not self.wait_screen(PREP_TEXTS, time_out=25, area=(0.0, 0.6, 0.85, 0.90)):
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
        self.click_rel(SWITCH_ON_X, SWITCH_Y[0], after_sleep=1.0, name='快捷战斗 开')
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
                self.click(box, after_sleep=1.5, name=label)
            else:
                self.click_rel(*BATTLE_BTN, after_sleep=1.5, name=f'{label}(兜底)')

            deadline = time.time() + BATTLE_CONFIRM_WAIT
            while time.time() < deadline:
                names = self.screen_texts()
                if any(t in n for t in RESULT_TEXTS for n in names):
                    return  # 已经打到结算了（战斗很短）
                if not any(t in n for t in PREP_TEXTS for n in names):
                    self.log_info(f'点「{label}」后已进入战斗')
                    return
                self.sleep(0.5)
            self.log_warning(f'点「{label}」后 {BATTLE_CONFIRM_WAIT:g} 秒没进战斗，重点一次')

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
            self.sleep(1.0)
        else:
            raise CannotFindException(f'等待结算超时（{timeout:.0f}s）')

        self.sleep(0.7)
        self.dismiss_result()
        if not self.require_page(PAGE_OPPONENT_LIST, time_out=15):
            self.dump_texts('结算后没回选对手页，当前屏幕文本')
            raise CannotFindException('结算后没有回到选择挑战对手页')
        return win

    def dismiss_result(self):
        """结算页收尾：点空白 → 段位提升（可能连弹）→ 再点空白，直到离开结算页。

        实测 2026-12-06 02:26：段位提升页关掉后落回的是**结算页**（「战斗胜利/获得奖励」
        还在），不是选对手页；原先「点一次空白 + 直接 require_page」就空等 25 秒超时。
        """
        for index in range(1, RESULT_DISMISS_MAX + 1):
            if self.page_is(PAGE_OPPONENT_LIST):
                return True
            if not (self.page_is(PAGE_RESULT) or self.has_any(UPGRADE_TEXTS)):
                # 既不是结算页也不是段位提升页：界面已经切走，交给 require_page 判断
                self.log_info(f'结算页已离开（当前「{self.page_name()}」），不再点空白')
                return True
            self.click_rel(*RESULT_BLANK, after_sleep=1.0, name=f'结算点空白{index}')
            self.sleep(0.6)
            self.dismiss_upgrade()
        return self.page_is(PAGE_OPPONENT_LIST)

    def dismiss_upgrade(self):
        """段位提升页（UPGRADE / 段位提升）：没有按钮，点空白继续，可能连弹。"""
        for index in range(1, UPGRADE_MAX_DISMISS + 1):
            if not self.has_any(UPGRADE_TEXTS):
                return index - 1
            self.log_info(f'出现段位提升页（第 {index} 次），点空白继续')
            self.click_rel(*RESULT_BLANK, after_sleep=1.0, name=f'段位提升点空白{index}')
            self.sleep(1.2)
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
        if self.page_key() == PAGE_OPPONENT_LIST:
            self.take('返回', src=PAGE_OPPONENT_LIST, after_sleep=1.2)
        if not self.require_page(PAGE_ARENA_LOBBY, time_out=15):
            self.log_warning(f'不在竞技场大厅（当前「{self.page_name(self.page_key())}」），跳过领奖')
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
            self.click_rel(*REWARD_ENTRY_BTN, after_sleep=1.0,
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
            self.click_rel(*REWARD_BLANK, after_sleep=1.0, name=f'领奖遮罩点空白{index}')
            self.sleep(0.4)
        if self.has_any(REWARD_OVERLAY_TEXTS):
            self.dump_texts('领奖遮罩没关掉，当前屏幕文本')
        return 3

    def close_reward_panel(self):
        if not self.has_text(REWARD_PANEL_TEXT):
            return True
        self.click_rel(*REWARD_CLOSE_BTN, after_sleep=1.0, name='关闭奖励面板')
        if self.wait_until(lambda: not self.has_text(REWARD_PANEL_TEXT), time_out=6):
            return True
        self.log_warning('点 X 没关掉奖励面板，改用 ESC')
        self.send_key('esc')
        self.sleep(1.0)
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
            self.click(box, after_sleep=2.0, name='刷新对手')
        else:
            self.click_rel(*REFRESH_BTN, after_sleep=2.0, name='刷新对手(兜底)')
        if not self.wait_screen((LIST_HINT,), time_out=15, area=(0.25, 0.0, 0.78, 0.12)):
            self.log_warning('点了刷新但没看到对手列表，继续按原样选对手')
