"""超异象狂潮：进副本 → 按规则挑 boss → 用同名预设阵容 → 打 N 次。

流程与坐标来自 2026-12-03 的界面采样（截图 + 点击记录 + 离线 OCR 对齐），不是猜的：
  主城 → 底栏「挑战」→ 页签「限时活动」→ 卡片「超异象狂潮」
  → 首页「开始」→ 协战页（左列「世界发现」是 boss 列表）
  → 点列表某行选 boss → 右下「挑战」→ 选择编队 → 同名预设「使用」→「确定」
  → 右下「战斗」→ 等结算「获得战绩」→「点击空白处返回」回到协战页

挑 boss 的规则（用户 2026-12-03 口述）：
  1) 右下角「剩余分数/总分」，剩余分数必须 ≥ 800；
  2) 「本关可用相性」图标：
     - 无图标（文案为「仅能上阵同相性异格者」）→ 单属性 → 用「纯暗」；
     - 两个属性 → 必须含「暗」→ 用「纯暗」；不含「暗」→ 换下一个；
     - 三个属性 → 必须是 {火水暗}/{火水草}/{水草暗}/{火草暗} 之一 → 用同名预设；
  3) 列表可以上下滑，符合的没有就继续看，滑到底再往回滑。
"""

import os
import time
import json
import re

import cv2
import numpy as np

from ok import CannotFindException, TaskDisabledException

from src.tasks.BaseEtheriaTask import (
    BOTTOM_NAV,
    RIGHT_BOTTOM,
    TAB_AREA,
    BaseEtheriaTask,
    contains,
    exact,
)
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask
from src.utils.attrs import cut_band, detect_attributes
from src.utils.imgio import imread

CONF_TAB = '页签'
CONF_DUNGEON = '副本名称'
CONF_BOSS_INDEX = '最大检查boss数'
CONF_COOP_TARGET = '协战次数'
CONF_TIMEOUT = '单场超时(秒)'
CONF_MIN_REMAIN = '最低剩余分数'
CONF_STAMINA_LIMIT = '体力可打上限'
CONF_AUTO_REFILL = '自动买体力'
CONF_DOUBLE = '2.5倍强攻'
CONF_SKIP_NAMES = '不打的boss名单'
CONF_ALLOWED_THREE = '允许的三属性组合'
CONF_EXCLUDES = '特殊排除'
CONF_SCORE_FLOOR = '战绩排除阈值'
CONF_CLAIM_AFTER = '结束后领战绩与通行证'

# 收工领奖：几何来自采样 20261206_171032（客户区 1414x794）
RECORD_BTN_POINT = (0.416, 0.867)        # 协战页底栏「战绩」（助战 0.333 / 战绩 0.416 / 特化 0.50 / 商店 0.582 / 战报 0.665）
RECORD_CLAIM_AREA = (0.72, 0.24, 0.90, 0.92)   # 战绩页右侧「领取」那一列
RECORD_BACK_POINT = (0.069, 0.053)       # 左上返回箭头
PASS_ENTRY_POINT = (0.907, 0.326)        # 活动页右侧「异象通行证」
PASS_TAB_TASK = (0.804, 0.268)           # 通行证页签「讨伐任务」
PASS_TAB_REWARD = (0.507, 0.266)         # 通行证页签「讨伐奖励」
PASS_CLAIM_TRIES = 3                     # 每个页签最多点几下「一键领取」

TABS = ('日常挑战', '试炼挑战', '限时活动')

# 协战页 boss 列表（左列「世界发现」）：行中心与行距，来自截图量取
LIST_ROW_X = 0.10
LIST_ROW_Y0 = 0.66
LIST_ROW_STEP = 0.09
# 选中 boss 的纵向落点：行高约 0.09，三点都落在卡片主体里，从标题下方试到卡片下沿
ROW_CLICK_OFFSETS = (0.0, 0.035, 0.06)
LIST_ROWS = 2
LIST_MAX_PAGES = 8
LIST_SCROLL_X = 0.16
LIST_SCROLL_Y = 0.72
LIST_DRAG_X = 0.15
LIST_DRAG_Y_BOTTOM = 0.80
LIST_DRAG_Y_TOP = 0.66
LIST_DRAG_DURATION = 0.6
WHEEL_ONE_ROW = 5           # 一行 boss 卡 = 5 格（实测：相邻两次点击之间正好 5 格）
WHEEL_ONE_SCREEN = 40       # 一屏约 41 格（794px 高 / 19.5px 一格）
BOSS_POINT = (0.160, 0.674)   # 世界发现第 1 行的中心（自身发现那行在 y≈0.22–0.32，不点它）
BOSS_SWEEP_CLICKS = 5       # 单程点几个 boss，然后反向
BOSS_POINT_TAPS = 3         # 同一个落点最多点几次（刚进页面/战斗回来，头一两下会被吞）
WHEEL_SETTLE = 0.12        # 滚完等画面稳定（原 0.35，和点击挤在一起显拖沓）
CLICK_ROW_SETTLE = 0.35    # 点完一行等详情刷新（原 0.6）
BOSS_REREAD_DELAY = 0.25   # 名字没读到时的重读间隔（原 0.5）
WHEEL_NOTCH_GAP = 0.02      # 连发单格滚轮之间的间隔
AVATAR_X0 = 0.035          # 行头像左边（列表行里只有头像，没有名字文字）
AVATAR_X1 = 0.085
AVATAR_HALF_H = 0.030
AVATAR_DIFF_THRESHOLD = 10.0   # 头像块平均像素差超过它才算列表动了（头像会呼吸动画）      # 滑一格 boss 约 12 个滚轮单位（实测 6 格≈半行）
LIST_AREA = (0.02, 0.55, 0.36, 0.95)
PRESET_AREA = (0.02, 0.02, 0.36, 0.98)

# 右侧详情面板
DETAIL_NAME_AREA = (0.70, 0.14, 1.0, 0.32)
SCORE_AREA = (0.70, 0.33, 1.0, 0.45)
ATTR_AREA = (0.70, 0.30, 1.0, 0.54)
SCORE_RE = re.compile(r'(\d+)\s*/\s*(\d+)')
ATTR_LABEL_RE = re.compile(r'相性')

# 挑 boss 的规则
MIN_REMAIN_DEFAULT = 800
SINGLE_PRESET = {'暗'}
TWO_ATTR_PRESET = {'暗'}
ALLOWED_THREE = [
    {'火', '水', '暗'},
    {'火', '水', '草'},
    {'水', '草', '暗'},
    {'火', '草', '暗'},
]
ATTR_CHARS = set('火水草光暗')
ATTR_ORDER = ('火', '水', '草', '光', '暗')

BLANK_CLICK = (0.82, 0.78)

# 允许的三属性组合（可在面板里改）；特殊排除是「boss名=组合」的黑名单
ALLOWED_THREE_DEFAULT = '火水暗\n火水草\n水草暗\n火草暗'
EXCLUDES_DEFAULT = '# 一行一条： boss名=三属性组合\n# 例： 西尔维娅=火水草'

# 「不打的 boss」名单：按详情页读到的 boss 名字跳过（头像比对在白发角色间会误报）
SKIP_NAMES_DEFAULT = '皮耶娜'
NAME_AREA = (0.74, 0.19, 1.0, 0.33)  # 详情右侧的大字 boss 名
NAME_AREA_WIDE = (0.66, 0.10, 1.0, 0.42)  # 名字带特效时放宽再读一次
NAME_SKIP_WORDS = ('剩余时间', '分钟', '相性', '挑战', '战斗', '商店', '排行', '战绩')
LIST_LABEL_WORDS = ('发现', '协战', '剩余', '时间', '人数', '暂无', '请前往', '追查')
NAME_SEPARATORS_RE = re.compile(r'[,，、;；\s]+')

# boss 被打掉后直接换一个，不再问用户；只留一个内部硬上限防死循环
MAX_BOSS_MISS = 8
# 点「挑战」后，游戏可能提示 boss 已经没了（列表没及时刷新）
BOSS_GONE_RE = re.compile(r'首领已失效|已被击杀|BOSS\s*不存在|异象\s*BOSS'
                         r'|异象\s*已?\s*不存在|异象[^，。\n]{0,4}不存在|首领[^，。\n]{0,4}不存在')

# 点「挑战」后等编队页：总等待与「先给 4 秒再判是否还停在协战页」的宽限
LINEUP_GRACE = 2.5  # 点完「挑战」到编队页出现通常 1~2 秒，2.5 秒还没动静就复读确认
LINEUP_MARKERS = ('可上阵人数', '助战上阵', '快捷战斗', '快速战斗', '选择编队', '波次', '今日特化')
LINEUP_BACK_POINT = (0.069, 0.052)       # 编队页左上返回箭头（别用结算页的空白落点，会点到角色卡）
PRESET_ICON_X = 0.943
PRESET_ICON_Y = 0.733
PRESET_DRAG_X = 0.19
PRESET_DRAG_Y_BOTTOM = 0.88
PRESET_DRAG_Y_TOP = 0.28
PRESET_DRAG_DURATION = 0.8
PRESET_MAX_PAGES = 6
PRESET_USE_MAX_DY = 0.30  # 旧的上限，仅留作参考；现在按「下一张卡的上沿」定边界
PRESET_SCROLL_SETTLE = 0.30  # 预设栏拖完等一下动画（原来 0.6）
PRESET_CONFIRM_WAIT = 4.0  # 点「使用」后等确认框的极限；2026-12-07 01:14 实测弹窗晚了 2.5 秒才出来，
                           # 原来 2.0 秒就收手，判成「没弹窗」→ 点「战斗」被弹窗挡住（S37）
PRESET_READY_WAIT = 6.0    # 点完预设图标等面板真的出来（实测要 1.5~2 秒，原来 0.45 秒就去找卡）
PRESET_READY_POLL = 0.15
PRESET_POPUP_AREA = (0.28, 0.44, 0.72, 0.55)   # 配装冲突弹窗的问题那一行（真帧实测）
START_BATTLE_SETTLE = 0.30    # 点「战斗」后不等固定时长，交给 wait_battle_start 轮询
DOUBLE_AREA = (0.818, 0.772, 0.862, 0.822)   # 「2.5倍强攻」菱形所在小片（相对坐标）
DOUBLE_POINT = (0.8396, 0.7972)               # 菱形中心，点一下切换
DOUBLE_RED_RATIO = 0.005                      # 菱形里红勾的像素占比：关=0.0000、开=0.0391
DOUBLE_TOGGLE_TRIES = 2                       # 点不开最多再补一下，不无限点

# 右上角体力读数（GameUI 右上角「X/100」）。实测同一区域还有「异常值」一类数字，
# 所以只在协战页读，并且每次读到的值都写日志，便于对照。
STAMINA_AREA = (0.74, 0.01, 1.0, 0.13)
STAMINA_RE = re.compile(r'(\d+)\s*/\s*(\d+)')
STAMINA_PER_BATTLE = 30

# 左上角「今日协战 N」：这是今天已经协战过的次数，也是本任务的收工判据
COOP_AREA = (0.16, 0.12, 0.32, 0.20)
COOP_RE = re.compile(r'今日协战\s*(\d+)')
# 只框数字、把右边的 ⓘ 挡在外面：整带 1x 读「23 ⊕」时偶尔会粘成 123（图标被读成 1），
# 2026-12-06 18:29 就是这么把 23 读成 123 → 123 ≥ 30 → 一次没打就收工。
COOP_NUMBER_AREA = (0.222, 0.130, 0.300, 0.196)

# 买体力（清空异常值）：点右上角「−」→ 弹「异常值清理 / 请选择使用道具」→ 点「确定」
# 2026-12-06 03:05 实测：窗口从 1487x836 缩到 1414x794 后，白色减号按钮的 bbox 是
# x 1306..1350 / y 24..55，中心 (0.939, 0.050)；旧值 (0.965, 0.051) 落在按钮右侧空白上，
# 日志照打「点击减号」但画面毫无反应（用户原话「根本就没有点减号」）。所以默认先找按钮，
# 这个常量只当兜底。
STAMINA_MINUS = (0.939, 0.050)
# 找减号用的窗口：右上角一条窄带；亮度阈值与尺寸范围按上面那一帧实测定
MINUS_AREA = (0.86, 0.005, 1.0, 0.10)
MINUS_BRIGHT = 190
MINUS_WIDTH_RANGE = (0.020, 0.055)
MINUS_HEIGHT_RANGE = (0.020, 0.070)
REFILL_PANEL_TEXTS = ('异常值清理', '请选择使用道具')
REFILL_CONFIRM_AREA = (0.38, 0.66, 0.62, 0.80)
# 买体力面板：左边「抑制剂」的数量文本 + 右边「海德拉晶钻」的图标位置（1414x794 实测）
REFILL_ITEM_COUNT_AREA = (0.42, 0.49, 0.50, 0.55)
REFILL_DIAMOND_POINT = (0.548, 0.450)

# 战后战绩：结算页左上「获得战绩」下面那个数；低于阈值就把 (boss, 阵容) 写进特殊排除
RESULT_SCORE_AREA = (0.03, 0.27, 0.34, 0.42)
# 结算页的判据词：用户 2026-12-06 16:56 截图里这一页有「获得战绩 / 异常排除 / 剩余血量 / 异格者提升」，
# 底部一句「点击空白处返回」。只有「获得战绩」一个词时，动画一闪就判不到，会干等。
RESULT_MARKERS = ('获得战绩', '异常排除', '点击空白处返回', '剩余血量', '异格者提升')
# 点空白的候选落点：底部中间最先（那一行就是「点击空白处返回」所在），其次左下、最后旧点
RESULT_BLANK_POINTS = ((0.50, 0.93), (0.20, 0.93), (0.82, 0.78))
RESULT_LABEL_RE = re.compile(r'获得战绩\s*(\d{3,6})')
SCORE_ONLY_RE = re.compile(r'^\s*(\d{3,6})\s*$')
SCORE_FLOOR_DEFAULT = 16000
HISTORY_FILE = 'battle_history.jsonl'


class BossInterrupted(CannotFindException):
    """选预设途中被打断：boss 被杀掉或配对超时，已经回到 boss 选择页。"""


class DungeonTask(EtheriaOneTimeTask, BaseEtheriaTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '超异象狂潮'
        self.description = '按相性与剩余分数挑 boss，用同名预设阵容打满设定次数'
        self.current_boss = ''
        self.current_boss_attrs = frozenset()
        self.current_preset = ''
        self.default_config.update({
            CONF_TAB: '限时活动',
            CONF_DUNGEON: '超异象狂潮',
            CONF_MIN_REMAIN: MIN_REMAIN_DEFAULT,
            CONF_BOSS_INDEX: 10,
            CONF_COOP_TARGET: 40,
            CONF_TIMEOUT: 1200,
            CONF_STAMINA_LIMIT: 70,
            CONF_AUTO_REFILL: True,
            CONF_DOUBLE: True,
            CONF_SKIP_NAMES: SKIP_NAMES_DEFAULT,
            CONF_ALLOWED_THREE: ALLOWED_THREE_DEFAULT,
            CONF_EXCLUDES: EXCLUDES_DEFAULT,
            CONF_SCORE_FLOOR: SCORE_FLOOR_DEFAULT,
            CONF_CLAIM_AFTER: True,
        })
        self.config_type.update({
            CONF_TAB: {'type': 'drop_down', 'options': list(TABS)},
            CONF_MIN_REMAIN: {'min': 0, 'max': 2000},
            CONF_BOSS_INDEX: {'min': 1, 'max': 40},
            CONF_COOP_TARGET: {'min': 1, 'max': 200},
            CONF_TIMEOUT: {'min': 120, 'max': 3600},
            CONF_STAMINA_LIMIT: {'min': 0, 'max': 100},
            CONF_SCORE_FLOOR: {'min': 0, 'max': 100000},
        })
        self.config_description.update({
            CONF_TAB: '副本所在的挑战页签',
            CONF_DUNGEON: '要刷的副本名称（按 OCR 匹配）',
            CONF_MIN_REMAIN: 'boss 剩余分数低于这个值就跳过（默认 800）',
            CONF_BOSS_INDEX: '单次任务最多检查多少个 boss，防止无限找',
            CONF_COOP_TARGET: '左上角「今日协战」打到这个累计值就停；读不到读数时退化为「打这么多场」',
            CONF_TIMEOUT: '单场最长等多久，超时算失败',
            CONF_STAMINA_LIMIT: '右上角体力读数超过这个值就结束本任务（打一场 -30，上限 100，所以 70 是最后一次机会）',
            CONF_AUTO_REFILL: '体力超过可打上限时，点右上角减号用 1 个抑制剂清空异常值',
            CONF_DOUBLE: '选中 boss 后检查「2.5倍强攻」是否已勾上，没勾就点一下菱形（全局开关，一局只查一次）',
            CONF_SKIP_NAMES: '不打的 boss 名字，多个用逗号或空格隔开（读右侧大字名字比对，命中整个 boss 跳过）',
            CONF_ALLOWED_THREE: '三属性 boss 里允许打的组合，一行一个，顺序随意（如 火水暗）',
            CONF_EXCLUDES: '特殊排除：一行一条「boss名=三属性组合」，表示这个 boss 在这种属性要求下不打；# 开头为注释',
            CONF_SCORE_FLOOR: '打完一场后读「获得战绩」，低于这个值就把这组「boss+阵容」自动写进特殊排除，下次不打',
        })

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        try:
            self.do_run()
        except TaskDisabledException:
            self.log_info('任务被手动停止')
        except Exception as e:
            self.record_failure(e)
            self.log_error('超异象狂潮任务异常结束', e)

    # ---------------- 收工领奖：异象战绩 / 异象通行证 ----------------

    def on_battle_record_page(self):
        return self.has_any(('异象战绩', '好友战绩'))

    def claim_battle_records(self):
        """领「异象战绩」里每条战报的奖励。

        用户 2026-12-06 17:19 口径：领战绩**不用滚动**——领掉一条，下面那条自己会上去，
        所以只要一直点「领取」就行（采样 20261206_171032 里就是同一落点连点 9 次）。
        """
        if not self.on_battle_record_page():
            self.click_rel(RECORD_BTN_POINT[0], RECORD_BTN_POINT[1], after_sleep=0.8, name='底栏「战绩」')
            if not self.wait_until(self.on_battle_record_page, time_out=8.0):
                raise CannotFindException('点了底栏「战绩」没进异象战绩页')
        # 用户 2026-12-06 17:34 口径：不要剩余条数、也不要安全阀——**就一直在那儿点**，
        # 直到读不到「领取」（四行全灰）或用户停止为止。
        claimed = 0
        while not self.stop_requested():
            box = self.find_text(exact('领取'), RECORD_CLAIM_AREA)
            if box is None:
                break
            self.click(box, after_sleep=0.6, name=f'领取战绩({claimed + 1})')
            claimed += 1
            self.close_record_popup()
            if claimed % 10 == 0:
                self.log_info(f'异象战绩：已领 {claimed} 次，继续点')
        for _ in range(3):
            if self.on_coop_page():
                break
            self.click_rel(RECORD_BACK_POINT[0], RECORD_BACK_POINT[1], after_sleep=0.7, name='战绩页返回')
        self.log_info(f'异象战绩：点了 {claimed} 次「领取」')
        return claimed

    def close_record_popup(self):
        """领奖后可能弹「获得物品 / 点击空白处继续」，出现就点掉。"""
        if not self.has_text(contains('点击空白处继续')):
            return False
        box = self.find_text(contains('点击空白处继续'))
        if box is not None:
            self.click(box, after_sleep=0.4, name='关奖励弹窗')
        else:
            self.click_rel(0.50, 0.90, after_sleep=0.4, name='关奖励弹窗(点空白)')
        return True

    def claim_abyss_pass(self):
        """退回「超异象狂潮」页 →「异象通行证」→ 两个页签各点「一键领取」。"""
        for _ in range(4):
            if self.has_text(contains('异象通行证')):
                break
            self.click_rel(RECORD_BACK_POINT[0], RECORD_BACK_POINT[1], after_sleep=0.8, name='退回活动页')
        if not self.has_text(contains('异象通行证')):
            raise CannotFindException('没退到「超异象狂潮」页，读不到「异象通行证」入口')
        self.click_rel(PASS_ENTRY_POINT[0], PASS_ENTRY_POINT[1], after_sleep=1.0, name='异象通行证')
        if not self.wait_screen(('一键领取', '讨伐奖励', '讨伐任务'), time_out=8):
            raise CannotFindException('点了「异象通行证」没进通行证页')
        total = 0
        for tab, point in (('讨伐任务', PASS_TAB_TASK), ('讨伐奖励', PASS_TAB_REWARD)):
            self.click_rel(point[0], point[1], after_sleep=0.6, name=f'通行证页签 {tab}')
            hits = 0
            for index in range(PASS_CLAIM_TRIES):
                if self.stop_requested():
                    raise TaskDisabledException()
                box = self.find_text(contains('一键领取'))
                if box is None:
                    break
                self.click(box, after_sleep=0.7, name=f'{tab} 一键领取({index + 1})')
                hits += 1
                total += 1
                self.close_record_popup()
            self.log_info(f'{tab}：点了 {hits} 次「一键领取」')
        for _ in range(3):
            if self.has_text(contains('异象通行证')) and not self.has_text(contains('一键领取')):
                break
            self.click_rel(RECORD_BACK_POINT[0], RECORD_BACK_POINT[1], after_sleep=0.8, name='通行证页返回')
        return total

    def claim_after_battle(self, dungeon, tab):
        """协战达标后领奖：先战绩、再异象通行证。任一步走不通只告警，不影响已经打完的次数。"""
        if not self.on_coop_page():
            try:
                self.enter_dungeon(dungeon, tab)
            except CannotFindException as error:
                self.log_warning(f'领奖前没回到协战页：{error}（这次不领了）')
                return 0
        claimed = 0
        try:
            claimed += self.claim_battle_records()
        except CannotFindException as error:
            self.log_warning(f'领异象战绩没走完：{error}（接着试通行证）')
        try:
            claimed += self.claim_abyss_pass()
        except CannotFindException as error:
            self.log_warning(f'领异象通行证没走完：{error}')
        self.log_info(f'收工领奖：合计点了 {claimed} 次领取')
        return claimed

    def do_run(self):
        dungeon = str(self.config.get(CONF_DUNGEON, '超异象狂潮')).strip()
        tab = str(self.config.get(CONF_TAB, '限时活动')).strip()
        target = int(self.config.get(CONF_COOP_TARGET, 40) or 40)
        timeout = float(self.config.get(CONF_TIMEOUT, 1200) or 1200)
        stamina_limit = int(self.config.get(CONF_STAMINA_LIMIT, 70) or 0)

        # 阵容记录只在本次执行内有效：每次开跑都从 0 开始记（用户口径 2026-12-06 03:36）
        self._preset_team = None
        self._double_checked = False
        self.log_info(f'开始：副本「{dungeon}」，页签「{tab}」，协战次数目标 {target}，体力可打上限 {stamina_limit}')
        # 带前台点击的脚本先亮窗口：第一发物理点击若还要自己抢前台，抢的那一瞬光标一跳，
        # 游戏会当成「按住 + 位移」把卡片拖一下（2026-12-06 用户实测：在游戏前台执行就不拖）。
        self.bring_game_front()
        self.go_to_main()
        # 先站到协战页再读次数：主城/挑战页没有「今日协战」，早读必然返回 None
        self.enter_dungeon(dungeon, tab)

        start_coop = self.read_coop_count()
        if start_coop is None:
            rounds = target
            self.log_info(f'读不到左上角「今日协战」，按场次执行：打 {rounds} 场')
        else:
            rounds = max(0, target - start_coop)
            self.log_info(f'今日协战已 {start_coop} 次，目标 {target} 次 → 本次打 {rounds} 场')
        if rounds <= 0:
            self.log_info(f'今日协战已达目标（{start_coop} ≥ {target}），无需再打')
            return

        finished = 0
        failure_streak = 0
        while finished < rounds and not self.stop_requested():
            if not self.check_stamina(stamina_limit):
                break  # 没体力就收工（用户口径：结束没问题）

            coop_now = self.read_coop_count()
            if coop_now is not None and coop_now >= target:
                self.log_info(f'今日协战已达 {coop_now}/{target}，收工')
                break

            preset_chars = None
            miss = 0
            while not self.stop_requested():
                if not self.on_coop_page():
                    self.enter_dungeon(dungeon, tab)
                preset_chars = self.pick_boss()
                self.log_info(f'本场预设属性：{"/".join(sorted(preset_chars))}')
                try:
                    self.open_lineup()
                    break
                except CannotFindException as error:
                    # boss 被别人打掉时游戏会弹「首领已失效或被击杀」，这里不是异常，
                    # 是正常流转：关掉提示、回协战页、继续往下扫，绝不能因此终止任务。
                    miss += 1
                    self.log_info(f'换下一个 boss（第 {miss} 次）：{error}')
                    self.close_popup()
                    self.back_to_coop_page()
                    preset_chars = None
                    continue

            if preset_chars is None:
                self.log_error('没能确定预设属性，任务结束')
                break

            try:
                self.apply_preset(preset_chars)
                self.start_battle()
                self.wait_result(timeout)
                score = self.read_result_score()
                self.record_battle(score)
                self.maybe_auto_exclude(score, preset_chars)
                self.back_to_coop_page()
                finished += 1
                failure_streak = 0
                self.log_info(f'完成 {finished}/{rounds} 场')
                # 每打完一个 boss 立刻读一次协战次数，达标就收工
                coop_after = self.read_coop_count()
                if coop_after is not None:
                    self.log_info(f'打完第 {finished} 场，今日协战 {coop_after}/{target}')
                    if coop_after >= target:
                        self.log_info(f'今日协战已达 {coop_after}/{target}，收工')
                        break
            except BossInterrupted as e:
                self.log_info(f'第 {finished + 1} 场被外部打断：{e}（回协战页重新选 boss）')
                self.close_popup()
                self.back_to_coop_page()
                continue
            except CannotFindException as e:
                # 单场失败不结束任务（用户口径 2026-12-06：只有手动停止或协战达标才结束）。
                # 回协战页重来；连续 3 场都起不来才判定这轮打不动。
                self.dump_texts(f'第 {finished + 1} 场失败，当前屏幕文本')
                self.log_error(f'第 {finished + 1} 场中断：{e}')
                failure_streak += 1
                if failure_streak >= 3:
                    self.log_error(f'连续 {failure_streak} 场都没打起来，这轮先停下')
                    break
                self.log_info(f'换下一个 boss 继续（连续失败 {failure_streak}/3）')
                self.back_to_coop_page()
                self.sleep(3.0)
                continue

        self.log_info(f'任务结束：完成 {finished}/{rounds} 场')
        if self.config.get(CONF_CLAIM_AFTER, True):
            self.claim_after_battle(dungeon, tab)
        self.go_to_main()

    # ---------------- 战后战绩 ----------------

    def read_result_score(self):
        """读结算页左上「获得战绩」的数字；读不到返回 0。"""
        boxes = self.ocr(box=self.box_of_screen(*RESULT_SCORE_AREA)) or []
        best = 0
        for box in boxes:
            text = (box.name or '').strip()
            found = RESULT_LABEL_RE.search(text)
            if found:
                return int(found.group(1))
            found = SCORE_ONLY_RE.match(text)
            if found:
                best = max(best, int(found.group(1)))
        return best

    def record_battle(self, score):
        """把本场的 boss、阵容、获得战绩追加到 logs/battle_history.jsonl。"""
        record = {
            'time': time.strftime('%Y-%m-%d %H:%M:%S'),
            'boss': self.current_boss,
            'boss_attrs': ''.join(ch for ch in ATTR_ORDER if ch in self.current_boss_attrs),
            'preset': self.current_preset,
            'score': score,
        }
        path = os.path.join(os.getcwd(), 'logs', HISTORY_FILE)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'a', encoding='utf-8') as fp:
                fp.write(json.dumps(record, ensure_ascii=False) + '\n')
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'战绩记录写入失败（{error}）')
        self.log_info(
            f'本场战绩：boss「{self.current_boss}」 阵容「{self.current_preset}」 获得战绩 {score}')

    def maybe_auto_exclude(self, score, chars):
        """战绩低于阈值时，把这组 boss+阵容写进「特殊排除」，下次直接跳过。"""
        floor = int(self.config.get(CONF_SCORE_FLOOR, SCORE_FLOOR_DEFAULT) or 0)
        if not score or not chars or floor <= 0:
            return
        if score >= floor:
            return
        name = (self.current_boss or '').strip()
        if not name:
            self.log_info(f'战绩 {score} < {floor}，但没读到 boss 名字，本次不写特殊排除')
            return
        combo = ''.join(ch for ch in ATTR_ORDER if ch in chars)
        if self.is_excluded(name, chars):
            self.log_info(f'战绩 {score} < {floor}，{name}={combo} 已经在特殊排除里')
            return
        old = str(self.config.get(CONF_EXCLUDES, EXCLUDES_DEFAULT) or '')
        line = f'{name}={combo}'
        new = (old.rstrip('\n') + '\n' + line) if old.strip() else line
        self.config[CONF_EXCLUDES] = new
        self.save_task_config(CONF_EXCLUDES, new)
        self.log_info(f'战绩 {score} < {floor}，已加入特殊排除：{line}（下次不打这组）')

    def save_task_config(self, key, value):
        """把单个配置项写回 configs/DungeonTask.json（框架重启后会读回来）。"""
        path = os.path.join(os.getcwd(), 'configs', 'DungeonTask.json')
        data = {}
        try:
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8-sig') as fp:
                    data = json.load(fp) or {}
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'读配置失败（{error}），这次只改内存')
        data[key] = value
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as fp:
                json.dump(data, fp, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'写配置失败（{error}），这次只改内存（重启后会丢）')

    # ---------------- 体力 ----------------

    def read_coop_count(self):
        """读左上角「今日协战 N」；读不到返回 None。

        两次读数：整带（带标签）一次、右边纯数字带一次；两次不一致就取小的 ——
        宁可继续打，也不能把 23 误读成 123 而「达标收工」。
        """
        boxes = self.ocr(box=self.box_of_screen(*COOP_AREA)) or []
        wide = self.parse_coop(boxes)
        narrow = self.parse_coop_digits()
        if narrow is not None and narrow != wide:
            if wide is not None:
                self.log_info(f'协战次数两次读数不一致：整带 {wide}，纯数字带 {narrow}，取小的 {min(wide, narrow)}')
            return narrow if wide is None else min(wide, narrow)
        return wide if wide is not None else narrow

    def parse_coop_digits(self):
        """只读右边那段纯数字（把 ⓘ 图标挡在框外）。"""
        boxes = self.ocr(box=self.box_of_screen(*COOP_NUMBER_AREA)) or []
        for box in boxes:
            found = re.search(r'\d+', (box.name or '').strip())
            if found:
                return int(found.group(0))
        return None

    def parse_coop(self, boxes):
        """从左下角这批 OCR 框里取协战次数。

        实测（1386x780）「今日协战」和数字是两个独立的框，数字框还粘着信息图标（`31④`），
        所以先用正则从整段文本里抢，抢不到再退化为「标签右边最近的那个数字框」。
        """
        label = None
        numbers = []
        for box in boxes:
            text = (box.name or '').strip()
            found = COOP_RE.search(text)
            if found:
                return int(found.group(1))
            if '今日协战' in text:
                label = box
            digits = re.search(r'\d+', text)
            if digits:
                numbers.append((box, int(digits.group(0))))
        if label is not None and numbers:
            near = [item for item in numbers
                    if item[0].x > label.x and abs(item[0].y - label.y) <= max(24, label.height * 1.5)]
            if near:
                near.sort(key=lambda item: item[0].x)
                return near[0][1]
        if label is None and len(numbers) == 1:
            return numbers[0][1]
        return None

    def check_stamina(self, stamina_limit):
        """体力不够打下一场时**结束本任务**。

        用户口径（2026-12-06 更正）：「没有体力就结束，这个没有问题。是我说错了。」
        所以先试一次自动买体力（若开启）；买不到/买完仍不够就收工，不再干等。
        """
        stamina = self.read_stamina()
        if not stamina or len(stamina) < 2 or stamina[0] is None:
            return True  # 读不到体力就不拦，让后面的流程自己去撞
        used, cap = stamina
        if used <= stamina_limit:
            return True
        self.log_info(f'体力 {used}/{cap}：不够打下一场（可打上限 {stamina_limit}）')
        if bool(self.config.get(CONF_AUTO_REFILL, True)) and self.refill_stamina((used, cap)):
            self.sleep(1.0)
            stamina = self.read_stamina()
            if not stamina or len(stamina) < 2 or stamina[0] is None:
                return True
            used, cap = stamina
            if used <= stamina_limit:
                self.log_info(f'买体力后 {used}/{cap}，继续打')
                return True
        self.log_info(f'体力 {used}/{cap} 仍不够（可打上限 {stamina_limit}），这一轮到此为止')
        return False

    def read_stamina(self):
        """读右上角「已用/上限」的体力数字；读不到返回 None。"""
        boxes = self.ocr(box=self.box_of_screen(*STAMINA_AREA), match=STAMINA_RE) or []
        for box in boxes:
            found = STAMINA_RE.search(box.name or '')
            if found:
                return int(found.group(1)), int(found.group(2))
        return None

    def minus_point(self):
        """在右上角找白色「−」按钮的中心（相对坐标）；找不到返回 None。

        判据是「一条从右往左的连续亮列、宽度落在按钮尺寸范围内、高度也像按钮」，
        不认绝对坐标——窗口缩放后写死的点会落到按钮外（2026-12-06 03:05 真机）。
        """
        frame = self.grab()
        if frame is None:
            return None
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = MINUS_AREA
        left_px, top_px = int(x1 * width), int(y1 * height)
        crop = frame[top_px:int(y2 * height), left_px:int(x2 * width)]
        if crop.size == 0:
            return None
        gray = crop if crop.ndim == 2 else crop[:, :, :3].mean(axis=2)
        bright = gray >= MINUS_BRIGHT
        columns = bright.sum(axis=0)

        spans = []
        start = None
        for index, count in enumerate(columns):
            if count > 0 and start is None:
                start = index
            elif count == 0 and start is not None:
                spans.append((start, index - 1))
                start = None
        if start is not None:
            spans.append((start, len(columns) - 1))

        for left, right in reversed(spans):          # 按钮是这一条带里最靠右的亮块
            span_w = right - left + 1
            if not (MINUS_WIDTH_RANGE[0] * width <= span_w <= MINUS_WIDTH_RANGE[1] * width):
                continue
            rows = bright[:, left:right + 1].sum(axis=1)
            solid = [index for index, value in enumerate(rows) if value >= span_w * 0.6]
            if not solid:
                continue
            span_h = solid[-1] - solid[0] + 1
            if not (MINUS_HEIGHT_RANGE[0] * height <= span_h <= MINUS_HEIGHT_RANGE[1] * height):
                continue
            center_x = left_px + (left + right) / 2
            center_y = top_px + (solid[0] + solid[-1]) / 2
            return (center_x / width, center_y / height)
        return None

    def pick_refill_item(self):
        """左边「抑制剂」数量为 0 时改点右边的「海德拉晶钻」。

        用户 2026-12-06 17:08 口径：「如果左边的道具数量为0，就点右边的道具。」
        数量文本形如「1/0」：取 / 后面那个数（用户 2026-12-06 17:19 明确「是取 / 后面的数字」）；读不到或为 0 都按「没有抑制剂」处理，
        改点右边图标并用提问行是否出现「晶钻」做回执——回执照不上只告警，不打断。
        """
        owned = None
        for box in self.ocr(box=self.box_of_screen(*REFILL_ITEM_COUNT_AREA)) or []:
            found = re.search(r'/\s*(\d+)', getattr(box, 'name', '') or '')
            if found:
                owned = int(found.group(1))
                break
        if owned:
            self.log_info(f'买体力：左边抑制剂还有 {owned} 个，直接用它清空')
            return True
        self.log_info(f'买体力：左边抑制剂数量为 {owned if owned is not None else "读不到"}，改点右边的海德拉晶钻')
        self.click_rel(REFILL_DIAMOND_POINT[0], REFILL_DIAMOND_POINT[1],
                       after_sleep=0.6, name='选择海德拉晶钻')
        if self.has_text(contains('晶钻')):
            self.log_info('买体力：已切到海德拉晶钻')
            return True
        self.log_warning('买体力：点了右边道具，但提问行里没看到「晶钻」，照常点确定（要花钱也照点）')
        return False

    def refill_stamina(self, before=None):
        """点右上角「−」→「异常值清理」面板 →「确定」，用 1 个抑制剂把体力清零。

        实测（2026-12-04 00:25:53 采样）：面板标题「异常值清理」，减号位置改用 minus_point() 现找，
        正文「请选择使用道具」+「是否花费1抑制剂清空全部异常值?」，红色「确定」在 (0.50, 0.726)。
        """
        if before is None:
            before = self.read_stamina()
        point = self.minus_point()
        source = '画面里找到的按钮中心'
        if point is None:
            point = STAMINA_MINUS
            source = '没找到按钮，用兜底点'
        self.log_info(f'买体力：点击右上角减号（当前 {before}）｜落点 ({point[0]:.3f}, {point[1]:.3f})，{source}')
        self.click_rel(point[0], point[1], after_sleep=1.5, name='体力减号')
        if point != STAMINA_MINUS and not self.wait_screen(REFILL_PANEL_TEXTS, time_out=8):
            self.log_warning(f'点 {point} 没弹出面板，换兜底点 {STAMINA_MINUS} 再点一次')
            self.click_rel(*STAMINA_MINUS, after_sleep=1.5, name='体力减号(兜底点)')
        if not self.wait_screen(REFILL_PANEL_TEXTS, time_out=8):
            self.dump_texts('点减号后没看到异常值清理面板')
            return False

        self.pick_refill_item()

        confirm = None
        for box in self.ocr(box=self.box_of_screen(*REFILL_CONFIRM_AREA), match=exact('确定')) or []:
            confirm = box
            break
        if confirm:
            self.click(confirm, after_sleep=1.5, name='确定清空异常值')
        else:
            self.click_rel(0.50, 0.726, after_sleep=1.5, name='确定(坐标兜底)')

        for _ in range(10):
            self.sleep(0.5)
            if not self.wait_screen(REFILL_PANEL_TEXTS, time_out=0.1):
                break
        after = self.read_stamina()
        if after and before and after[0] < before[0]:
            self.log_info(f'买体力成功：{before[0]} → {after[0]}')
            return True
        self.log_info(f'买体力后读数没下降（{before} → {after}），可能抑制剂不够')
        self.close_popup()
        return False

    # ---------------- 「不打的 boss」名单 ----------------

    def skip_names(self):
        raw = self.config.get(CONF_SKIP_NAMES, SKIP_NAMES_DEFAULT) or ''
        return [n.strip() for n in NAME_SEPARATORS_RE.split(str(raw)) if n.strip()]

    def parse_combo(self, text):
        """把「火水暗」这类写法解析成属性集合；空文本返回 None。"""
        return frozenset(c for c in str(text or '') if c in ATTR_CHARS) or None

    def allowed_three(self):
        """面板里配置的允许三属性组合；配置为空或全非法时回落到默认四种。"""
        raw = str(self.config.get(CONF_ALLOWED_THREE, ALLOWED_THREE_DEFAULT) or '')
        combos = []
        for line in NAME_SEPARATORS_RE.split(raw.replace('\n', ' ')):
            combo = self.parse_combo(line)
            if combo and len(combo) == 3 and combo not in combos:
                combos.append(combo)
        return combos or [frozenset('火水暗'), frozenset('火水草'), frozenset('水草暗'), frozenset('火草暗')]

    def special_excludes(self):
        """特殊排除表：{boss名: 属性集合}。"""
        raw = str(self.config.get(CONF_EXCLUDES, EXCLUDES_DEFAULT) or '')
        table = {}
        for line in raw.replace('；', '\n').replace(';', '\n').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            for sep in ('=', '＝', ':', '：'):
                if sep in line:
                    name, combo_text = line.split(sep, 1)
                    combo = self.parse_combo(combo_text)
                    if name.strip() and combo:
                        table[name.strip()] = combo
                    break
        return table

    def excluded_combo(self, name, preset):
        """名字 + 这个组合同时命中特殊排除表才算排除（preset 是本场要用的属性集合）。"""
        if not name or not preset:
            return False
        combo = frozenset(preset)
        for skip_name, skip_combo in self.special_excludes().items():
            if not skip_name:
                continue
            if (name == skip_name or skip_name in name or name in skip_name) and skip_combo == combo:
                return True
        return False

    def is_excluded(self, name, attrs):
        """兼容旧调用：按读到的属性集合判断。"""
        return self.excluded_combo(name, attrs)

    def is_skipped_name(self, name):
        if not name:
            return False
        for skip in self.skip_names():
            if skip and (skip == name or skip in name or name in skip):
                return True
        return False

    # ---------------- 挑 boss ----------------

    def double_attack_on(self):
        """「2.5倍强攻」是否已勾上：菱形里出现红色对勾就是开着。

        实测（1414x794 真帧）：关着时该片红像素占比 0.0000，开着时 0.0391，
        所以用「红勾占比」判，不用 OCR（那片只有菱形，不会误读别的字）。
        """
        frame = self.grab()
        if frame is None:
            return None
        height, width = frame.shape[:2]
        x0, y0 = int(DOUBLE_AREA[0] * width), int(DOUBLE_AREA[1] * height)
        x1, y1 = int(DOUBLE_AREA[2] * width), int(DOUBLE_AREA[3] * height)
        patch = frame[y0:y1, x0:x1]
        if getattr(patch, 'size', 0) == 0:
            return None
        blue = patch[:, :, 0].astype(int)
        green = patch[:, :, 1].astype(int)
        red = patch[:, :, 2].astype(int)
        hits = int(((red > 120) & (red - np.maximum(green, blue) > 60)).sum())
        return hits / float(patch.shape[0] * patch.shape[1]) >= DOUBLE_RED_RATIO

    def ensure_double_attack(self):
        """「2.5倍强攻」是全局开关：选中 boss、挑战按钮出来后确认一次，没开就点菱形。

        用户口径（2026-12-06 16:18）：「不是每个 boss 都要点，开启之后所有 boss 都是开启的」，
        所以本次执行只查一次（`_double_checked`），失败也不打断战斗，只告警。
        """
        if getattr(self, '_double_checked', False):
            return True
        self._double_checked = True
        if not self.config.get(CONF_DOUBLE, True):
            self.log_info('「2.5倍强攻」配置里是关的，跳过检查')
            return False
        state = self.double_attack_on()
        if state is None:
            self.log_warning('读不到屏幕，跳过「2.5倍强攻」检查')
            return False
        if state:
            self.log_info('「2.5倍强攻」已经是开启状态')
            return True
        for index in range(1, DOUBLE_TOGGLE_TRIES + 1):
            self.click_rel(DOUBLE_POINT[0], DOUBLE_POINT[1], after_sleep=0.6, name='2.5倍强攻')
            state = self.double_attack_on()
            if state:
                self.log_info(f'「2.5倍强攻」已点开（第 {index} 下，菱形里出现红色对勾）')
                return True
            self.log_info(f'点了第 {index} 下「2.5倍强攻」，菱形里还没看到对勾')
        self.log_warning('「2.5倍强攻」点不开（菱形里一直没对勾），这次照常打，只是没有加成')
        return False

    def pick_boss(self):
        """往返扫 boss 列表：固定落点点一次 → 读右侧详情 → 判要不要跳过 → 滚一行。

        用户口径（2026-12-06）：只用一个落点，不认行位置；往下点 5 个、
        再往上点 5 个，无限往返。实测一行 = 5 格滚轮（一格 19.5px，一行约 97px）。
        """
        min_remain = int(self.config.get(CONF_MIN_REMAIN, MIN_REMAIN_DEFAULT) or 0)
        self.wait_list_ready()
        if self.has_text(contains('集结'), (0.06, 0.20, 0.30, 0.34)):
            self.log_info('左侧有「自身发现」（集结），跳过它，只点世界发现的 boss')
        # 用户口径（2026-12-06 14:09）：进页面先点一次再滚，不要先进来就滚回顶部 ——
        # 回顶部那段既白滚十几下，又让人看着「一个 boss 都没点」。
        direction = 1
        leg = 0
        while not self.stop_requested():
            leg += 1
            side = '下' if direction > 0 else '上'
            self.log_info(f'第 {leg} 程：从当前位置往{side}扫 {BOSS_SWEEP_CLICKS} 个 boss')
            moved = False
            checked = 0
            for _ in range(BOSS_SWEEP_CLICKS):
                if self.stop_requested():
                    raise TaskDisabledException('用户已停止')
                chars = self.check_point(min_remain)
                checked += 1
                if chars:
                    return chars
                if not self.scroll_list(direction=direction, one_row=True):
                    self.log_info(f'往{side}滚不动了，这一头到头，换方向')
                    break
                moved = True
            direction = -direction
            if not moved:
                # 两边都滚不动：列表本身不足一屏，别空转
                self.log_info('两个方向都滚不动，列表没得翻，停 1 秒再从头点')
                self.sleep(1.0)
            self.log_info(f'第 {leg} 程往{side}点了 {checked} 个位置，反向往{"上" if direction < 0 else "下"}继续')
        raise TaskDisabledException('用户已停止')

    def wait_list_ready(self, time_out=8.0):
        """等 boss 列表真的出来再点。

        刚进协战页、或战斗结束回到这里时，左侧列表是逐个刷出来的：这时候点下去
        只会激活列表、右侧没有详情，用户看到的就是「第一次点选不中」。
        """
        if self.wait_until(lambda: self.has_any(('世界发现', '友发现', '协战人数')), time_out=time_out):
            return True
        self.log_warning(f'等了 {time_out:.0f} 秒还没看到 boss 列表，照样往下点（点不中会补点）')
        return False

    def check_point(self, min_remain):
        """点固定落点选中一个 boss，再按右侧详情判要不要打。

        选中回执是右侧详情出现名字；没出现就同一个点再点一下（第一下常常只是激活列表）。
        上下往返会重复经过同一只 boss，与上一次读数相同就跳过、不重复判。
        """
        before = getattr(self, '_last_reading', None)
        info = {'name': '', 'remain': None, 'total': None, 'attrs': []}
        taps = 0
        for index in range(1, BOSS_POINT_TAPS + 1):
            name = '列表固定落点' if index == 1 else f'列表固定落点(同点第 {index} 下)'
            self.click_row(BOSS_POINT[0], BOSS_POINT[1], name=name)
            taps = index
            info = self.read_boss_settled()
            if (info.get('name') or '').strip():
                break
        boss = (info.get('name') or '').strip()
        if not boss:
            self.log_warning(f'固定落点连点 {taps} 下都没打开 boss 详情'
                             f'（({BOSS_POINT[0]:.3f}, {BOSS_POINT[1]:.3f})），这一格跳过')
            return None
        if taps > 1:
            self.log_info(f'这一格点了 {taps} 下才选中「{boss}」'
                          '（刚进页面或战斗回来，头一两下会被吞）')
        self._last_reading = (boss, info.get('remain'))
        if self.same_boss(info, before):
            self.log_info(f'这一格还是「{boss}」，往返重复经过，跳过不重复判')
            return None
        ok, chars, reason = self.judge(info, min_remain)
        self.log_info(f'检查 boss：{info} → {"可用" if ok else reason}')
        if ok:
            self.current_boss = boss
            self.current_boss_attrs = frozenset(info.get('attrs') or [])
            # 选中 boss、右下「挑战」出现之后才能真正点到「2.5倍强攻」（用户口径 2026-12-06 16:19）
            self.ensure_double_attack()
            return chars
        return None

    def scan_rows(self, checked, limit, min_remain):
        """扫当前这一屏的每一行；返回 (命中的属性集合 or None, 已检查数)。"""
        for row in self.list_rows():
            if checked >= limit or self.stop_requested():
                return None, checked
            chars, checked = self.check_row(row, checked, min_remain)
            if chars:
                return chars, checked
        return None, checked

    def click_row(self, rel_x, rel_y, name='列表某一行'):
        """选中一行：走前台物理点击。

        行列表和挑战页的卡片是同一类可滚容器，后台消息点上去会被吞，
        表现就是「点了没换 boss」。前台抢不到才退回后台点击。
        """
        try:
            self.tap_real(rel_x, rel_y, after_sleep=CLICK_ROW_SETTLE, name=name)
        except CannotFindException as error:
            self.log_info(f'{name}：前台点击没成（{error}），退回后台点击')
            self.click_rel(rel_x, rel_y, after_sleep=CLICK_ROW_SETTLE, name=name)

    def read_boss_settled(self):
        """读右侧 boss 详情；名字没读到就再等一下读一次。"""
        info = self.read_boss()
        if not (info.get('name') or '').strip():
            self.sleep(BOSS_REREAD_DELAY)
            info = self.read_boss()
        return info

    def same_boss(self, info, other):
        """和上一次是不是同一只。

        名字相同算同一只；OCR 把「纳伽兰」读成「纳伽」时靠前缀包含也认成同一只；
        剩余分数不同则不可能是同一只。
        """
        if not other:
            return False
        name = (info.get('name') or '').strip()
        last_name, last_remain = other
        if info.get('remain') != last_remain:
            return False
        if not name or not last_name:
            return False
        return name == last_name or name.startswith(last_name) or last_name.startswith(name)

    def check_row(self, row, checked, min_remain):
        """选中一行并判读；返回 (命中的属性集合 or None, 已检查数)。

        「点了一下」不等于「选中了」：右侧详情读不到名字就是没点到 boss 身上，
        这一行按几个纵向落点补枪，三枪都空就跳过，不拿空数据去判。
        """
        rel_x, rel_y = row
        before = getattr(self, '_last_reading', None)
        checked += 1
        info = {'name': '', 'remain': None, 'total': None, 'attrs': []}
        for index, dy in enumerate(ROW_CLICK_OFFSETS):
            if self.stop_requested():
                raise TaskDisabledException('用户已停止')
            point_y = min(0.93, rel_y + dy)
            name = '列表某一行' if index == 0 else f'列表某一行(第{index + 1}枪)'
            self.click_row(rel_x, point_y, name=name)
            info = self.read_boss_settled()
            if not (info.get('name') or '').strip():
                # 第一下往往只是把列表激活（没有选中框），同一个点再点一下
                self.click_row(rel_x, point_y, name=f'列表某一行(同点第 2 下)')
                info = self.read_boss_settled()
            if not (info.get('name') or '').strip():
                self.log_info(f'第 {checked} 行第 {index + 1} 枪没打开详情（({rel_x:.3f}, {point_y:.3f})），换下一个落点')
                continue
            if self.same_boss(info, before):
                continue
            break

        if not (info.get('name') or '').strip():
            self.log_warning(f'第 {checked} 行点了没打开 boss 详情（没选中），这一行跳过')
            return None, checked

        self._last_reading = ((info.get('name') or '').strip(), info.get('remain'))
        if self.same_boss(info, before):
            self.log_warning(f'第 {checked} 行点了没换 boss（还是「{self._last_reading[0]}」），这一行跳过')
            return None, checked
        ok, chars, reason = self.judge(info, min_remain)
        self.log_info(f'检查第 {checked} 个 boss：{info} → {"可用" if ok else reason}')
        if ok:
            self.current_boss = (info.get('name') or '').strip()
            self.current_boss_attrs = frozenset(info.get('attrs') or [])
            return chars, checked
        return None, checked

    def same_reading(self, info):
        """和上一次读到的完全一样（名字 + 剩余分数），说明这一下没选中新行。"""
        last = getattr(self, '_last_reading', None)
        if not last:
            return False
        return last == ((info.get('name') or '').strip(), info.get('remain'))

    def list_rows(self):
        """用 OCR 定位列表里每一行的真实位置，返回 [(相对x, 相对y)]。

        固定 0.66/0.75 只在列表停在顶部时成立；一旦滚过，行会整体上移，
        点固定坐标就会落到上一行或空白处（实测第 2 行点了没换 boss）。
        """
        rows = []
        for box in self.ocr(box=self.box_of_screen(*LIST_AREA)) or []:
            text = (box.name or '').strip()
            if '协战人数' not in text and '剩余时间' not in text:
                continue
            rel_y = max(0.56, min(0.94, box.y / float(self.height)))
            if all(abs(rel_y - y) > 0.04 for _, y in rows):
                rows.append((LIST_ROW_X, rel_y))
        rows.sort(key=lambda item: item[1])
        if not rows:
            rows = [(LIST_ROW_X, LIST_ROW_Y0), (LIST_ROW_X, LIST_ROW_Y0 + LIST_ROW_STEP)]
        return rows

    def row_patch(self, rel_y):
        """行头像的 8x8 灰度块（float）。行里没有名字文字，只能靠图像判断。"""
        frame = self.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        center = int(rel_y * height)
        half = int(AVATAR_HALF_H * height)
        x0 = int(AVATAR_X0 * width)
        x1 = int(AVATAR_X1 * width)
        patch = frame[max(0, center - half):min(height, center + half), x0:x1]
        if patch.size == 0:
            return None
        small = cv2.resize(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY), (8, 8),
                           interpolation=cv2.INTER_AREA)
        return small.astype('float32')

    def list_signature(self):
        """列表签名 = 每一行头像的灰度块（不取文字，行内没有 boss 名，倒计时又每秒变）。"""
        return [self.row_patch(rel_y) for _, rel_y in self.list_rows()]

    def signature_diff(self, before, after):
        """两份签名之间的最大平均像素差；行数变了直接判为大差异。"""
        before = [item for item in (before or []) if item is not None]
        after = [item for item in (after or []) if item is not None]
        if len(before) != len(after):
            return 999.0
        if not before:
            return 0.0
        return max(float(np.abs(x - y).mean()) for x, y in zip(before, after))

    def click_list_row(self, row):
        y = LIST_ROW_Y0 + LIST_ROW_STEP * row
        self.click_rel(LIST_ROW_X, y, after_sleep=0.8, name=f'列表第 {row + 1} 行')

    def game_hwnd(self):
        """游戏窗口句柄；滚轮只会发给前台窗口，激活与坐标换算都要用。"""
        window = getattr(self.executor.device_manager, 'hwnd_window', None)
        return getattr(window, 'hwnd', None) if window is not None else None

    def activate_game(self):
        """把游戏窗口切到前台；已经在前台就直接返回。"""
        try:
            import win32api
            import win32con
            import win32gui
            import win32process
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'激活窗口不可用（{error!r}）')
            return False
        hwnd = self.game_hwnd()
        if not hwnd:
            return False
        try:
            if win32gui.GetForegroundWindow() == hwnd:
                return True
            target = win32process.GetWindowThreadProcessId(hwnd)[0]
            current = win32api.GetCurrentThreadId()
            attached = False
            try:
                attached = bool(win32process.AttachThreadInput(current, target, True))
            except TaskDisabledException:
                raise
            except Exception:
                attached = False
            try:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    win32process.AttachThreadInput(current, target, False)
            self.sleep(0.35)
            foreground = win32gui.GetForegroundWindow() == hwnd
            self.log_info(f'激活游戏窗口 {"成功" if foreground else "未拿到前台"}')
            return foreground
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'激活游戏窗口异常（{error!r}）')
            return False

    def list_point(self):
        """列表中心点的屏幕坐标。"""
        hwnd = self.game_hwnd()
        x = int(self.width * LIST_SCROLL_X)
        y = int(self.height * LIST_SCROLL_Y)
        if hwnd:
            import win32gui
            return win32gui.ClientToScreen(hwnd, (x, y))
        return x, y

    def screen_point(self, rel_x, rel_y):
        """相对坐标 → 屏幕坐标（真实鼠标事件要屏幕坐标）。"""
        hwnd = self.game_hwnd()
        x = int(self.width * rel_x)
        y = int(self.height * rel_y)
        if hwnd:
            import win32gui
            return win32gui.ClientToScreen(hwnd, (x, y))
        return x, y

    def drag_real(self, direction=1):
        """物理拖拽：真实按下 → 分步移动 → 抬起（pynput），不是合成消息。"""
        try:
            from pynput.mouse import Button, Controller
        except TaskDisabledException:
            raise
        except Exception as error:
            raise RuntimeError(f'pynput 不可用：{error!r}')
        if direction > 0:
            y_from, y_to = LIST_DRAG_Y_BOTTOM, LIST_DRAG_Y_TOP
        else:
            y_from, y_to = LIST_DRAG_Y_TOP, LIST_DRAG_Y_BOTTOM
        start = self.screen_point(LIST_DRAG_X, y_from)
        end = self.screen_point(LIST_DRAG_X, y_to)
        mouse = Controller()
        original = mouse.position
        try:
            mouse.position = start
            self.sleep(0.12)
            mouse.press(Button.left)
            steps = 14
            for index in range(1, steps + 1):
                ratio = index / float(steps)
                mouse.position = (int(start[0] + (end[0] - start[0]) * ratio),
                                  int(start[1] + (end[1] - start[1]) * ratio))
                self.sleep(0.02)
            self.sleep(0.05)
            mouse.release(Button.left)
        finally:
            self.sleep(0.05)
            mouse.position = original
        self.sleep(0.3)
        self.log_info(f'真实拖拽 {"上滑(往后翻)" if direction > 0 else "下滑(往前翻)"}')

    def wheel_env(self):
        """滚轮没生效时的现场：谁在前台、光标在哪、光标底下是谁。

        2026-12-06 真机：一次运行里滚轮连滚 40/80/120 格列表纹丝不动，
        日志只有「列表都没动」，判不出是前台掉了、光标没落在列表上，还是窗口认错。
        """
        try:
            import win32gui
        except Exception:
            return '（win32gui 不可用）'
        parts = []
        try:
            import ctypes
            foreground = ctypes.windll.user32.GetForegroundWindow()
            parts.append(f'前台=0x{foreground:X}({win32gui.GetClassName(foreground)})')
            point = ctypes.wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
            parts.append(f'光标=({point.x},{point.y})')
            under = ctypes.windll.user32.WindowFromPoint(point)
            parts.append(f'光标下=0x{under:X}({win32gui.GetClassName(under)})')
            hwnd = self._game_hwnd()
            parts.append(f'游戏窗口=0x{hwnd:X}' if hwnd else '游戏窗口=未知（没找到 UnrealWindow）')
        except Exception as error:
            parts.append(f'取现场失败（{error!r}）')
        return ' '.join(parts)

    def wheel_real(self, clicks):
        """物理滚轮：先激活窗口，再把光标移到列表中心滚，最后把光标放回。"""
        try:
            from pynput.mouse import Controller
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'物理滚轮不可用（{error!r}）')
            return False
        screen_x, screen_y = self.list_point()
        mouse = Controller()
        old = mouse.position
        try:
            self.clear_pressed()  # 光标要跳了，先确保没有残留的按下态（否则这一跳就是拖拽）
            mouse.position = (screen_x, screen_y)
            self.sleep(0.08)
            # 一次滚 N 格 = 连发 N 个单格事件（游戏只认单刻度；一次塞一个大 delta 会被吞）
            step = 1 if clicks > 0 else -1
            for _ in range(abs(int(clicks))):
                if self.stop_requested():
                    break
                mouse.scroll(0, step)
                self.sleep(WHEEL_NOTCH_GAP)
            self.sleep(WHEEL_SETTLE)
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'物理滚轮失败（{error!r}）')
            return False
        self.log_info(f'物理滚轮 {"向下" if clicks < 0 else "向上"} {abs(clicks)} 格')
        return True

    def wheel_post(self, clicks):
        """PostMessage 滚轮：不抢焦点，但多数 UE 游戏不认。"""
        try:
            import win32con
            import win32gui
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'消息滚轮不可用（{error!r}）')
            return False
        hwnd = self.game_hwnd()
        if not hwnd:
            return False
        screen_x, screen_y = self.list_point()
        lparam = ((screen_y & 0xFFFF) << 16) | (screen_x & 0xFFFF)
        delta = -360 if clicks < 0 else 360
        wparam = ((delta & 0xFFFF) << 16) & 0xFFFFFFFF
        for _ in range(max(1, abs(clicks) // 3)):
            win32gui.PostMessage(hwnd, win32con.WM_MOUSEWHEEL, wparam, lparam)
            self.sleep(0.12)
        self.log_info(f'消息滚轮 {"向下" if clicks < 0 else "向上"} {abs(clicks)} 格')
        return True

    def drag_list(self, direction=1):
        """在左侧 boss 栏里拖动列表：direction=1 往后翻（手指上滑），-1 往前翻。"""
        if direction > 0:
            y_from, y_to = LIST_DRAG_Y_BOTTOM, LIST_DRAG_Y_TOP
        else:
            y_from, y_to = LIST_DRAG_Y_TOP, LIST_DRAG_Y_BOTTOM
        self.swipe_relative(LIST_DRAG_X, y_from, LIST_DRAG_X, y_to,
                            duration=LIST_DRAG_DURATION, settle_time=0.3)
        self.log_info(f'列表{"上滑(往后翻)" if direction > 0 else "下滑(往前翻)"}')

    def ensure_foreground(self):
        """滚轮只发给前台窗口：先确认真拿到前台，没拿到再试一次，并如实说清楚。"""
        if self.activate_game():
            return True
        self.sleep(0.3)
        if self.activate_game():
            return True
        self.log_warning('游戏没拿到前台，这几次滚轮可能滚到别的窗口上'
                         '（任务开始时已经提到前台，只有中途被抢走才会这样）')
        return False

    def scroll_list(self, direction=1, to_top=False, one_row=False):
        """翻 boss 列表：只用前台物理滚轮（2026-12-06 按用户要求去掉拖拽兜底）。

        一次没动不等于滚轮没用：可能是滚得少，也可能列表已经到头。所以按
        1 屏 → 2 屏 → 3 屏 递增量再试，三次都没动才按「已到列表头/尾」处理。
        """
        before = self.list_signature()
        step = -1 if to_top else direction
        unit = WHEEL_ONE_ROW if one_row else WHEEL_ONE_SCREEN
        # 走一行就只滚一行（5 格）：不递增成 10/15，滚不动直接判到头
        amounts = (unit,) if one_row else (unit, unit * 2, unit * 3)
        # 只滚一轮：一轮里 1/2/3 倍都没让列表动，就是到边界了。以前回顶部固定滚 4 轮，
        # 列表本来就在顶部时白滚 12 次（2026-12-06 真机：一次运行卡在这里 30 秒、一个 boss 都没点）
        rounds = 1
        self.ensure_foreground()
        for _ in range(rounds):
            for amount in amounts:
                if self.stop_requested():
                    return False
                # pynput 正数=向上滚；往列表后面翻要传负数
                clicks = -amount * step
                try:
                    self.wheel_real(clicks)
                except TaskDisabledException:
                    raise
                except Exception as error:
                    self.log_info(f'前台滚轮 异常（{error!r}）')
                    continue
                self.sleep(0.35)
                difference = self.signature_diff(before, self.list_signature())
                if difference >= AVATAR_DIFF_THRESHOLD:
                    if getattr(self, '_scroll_method', None) != '前台滚轮':
                        self._scroll_method = '前台滚轮'
                        self.log_info(f'翻页用前台滚轮（头像差 {difference:.1f}）')
                    return True
            if not to_top:
                break
        side = '头' if step < 0 else '尾'
        self.log_info(f'滚轮滚了 {len(amounts)} 次（最多 {amounts[-1]} 格），列表都没动，按已到列表{side}处理'
                      f'｜现场：{self.wheel_env()}')
        return False

    def read_boss_name(self):
        """读详情页右侧的 boss 名字。

        实测（1487x836 详情页）rec 会把英文视觉字与中文名连成一个框：
        `Sommin莎朗` / `Somiln莎朗`，整串不是纯中文，旧过滤直接丢 → 名字读成空。
        这里改成「先把框里的汉字抠出来」，再按字高挑最大的那个，并挡掉
        「剩余时间：25分钟56秒」这类同样落在区域里的 UI 文案。
        """
        for area in (NAME_AREA, NAME_AREA_WIDE):
            boxes = self.ocr(box=self.box_of_screen(*area)) or []
            candidates = []
            for box in boxes:
                text = (box.name or '').strip()
                cjk = ''.join(ch for ch in text
                              if '\u4e00' <= ch <= '\u9fff' or ch in '·-—')
                if len(cjk) < 2 or len(cjk) > 8:
                    continue
                if any(word in cjk for word in NAME_SKIP_WORDS):
                    continue
                candidates.append((box.height, len(cjk), cjk))
            if candidates:
                candidates.sort(reverse=True)
                return candidates[0][2]
        return ''

    def read_boss(self):
        """读右侧详情：boss 名字、剩余分数、总分、相性属性。"""
        remain, total = 0, 0
        boxes = self.ocr(box=self.box_of_screen(*SCORE_AREA), match=SCORE_RE) or []
        for box in boxes:
            found = SCORE_RE.search(box.name or '')
            if found:
                remain, total = int(found.group(1)), int(found.group(2))
                break

        attrs = []
        labels = self.ocr(box=self.box_of_screen(*ATTR_AREA), match=ATTR_LABEL_RE) or []
        if labels:
            label = labels[0]
            frame = self.frame
            if frame is not None:
                band = cut_band(frame, (label.x, label.y, label.x + label.width, label.y + label.height))
                attrs, details = detect_attributes(band)
                if details:
                    self.log_info(f'相性图标：{details}')
        return {'name': self.read_boss_name(), 'remain': remain, 'total': total, 'attrs': attrs}

    def judge(self, info, min_remain):
        """返回 (是否可用, 预设属性集合, 不可用原因)。

        特殊排除按「本场实际要用的预设」判断，不按读到的相性图标判：
        图标经常读不到（2026-12-06 实测：席琳丝 attrs 为空、按「暗」上阵拿了 2820 分，
        写进排除表后下一场仍被选中），attrs 为空时旧逻辑 `is_excluded` 直接放行。
        """
        remain = info['remain']
        attrs = info['attrs']
        name = (info.get('name') or '').strip()
        if not name:
            # 读不到名字只影响黑名单判断；为了不把整轮卡死，这里放行（代价只是可能多打一次）
            self.log_info(f'读不到 boss 名字（剩余 {remain}），按相性规则继续判断')
        elif self.is_skipped_name(name):
            return False, None, f'名字「{info.get("name")}」在「不打的boss」名单里'
        if remain < min_remain:
            return False, None, f'剩余分数 {remain} < {min_remain}'
        if not attrs or len(attrs) == 1:
            preset = SINGLE_PRESET
        elif len(attrs) == 2:
            if '暗' not in attrs:
                return False, None, f'两个属性 {attrs} 不含暗'
            preset = TWO_ATTR_PRESET
        else:
            key = frozenset(attrs[:3])
            if key not in self.allowed_three():
                return False, None, f'三属性 {sorted(key)} 不在允许组合内'
            preset = set(key)
        if self.excluded_combo(name, preset):
            return False, None, (f'「{name}」+ {"/".join(sorted(preset))} 命中特殊排除'
                                 f'（相性图标读到：{attrs or "无"}）')
        return True, preset, ''

    # ---------------- 各步骤 ----------------

    def on_coop_page(self):
        """已经在协战页就算到了：列表「世界发现」、按钮「追查异象」、顶部「今日协战」任一命中。

        只认一个词会误判——协战页刚打开时右下角按钮还没渲染，OCR 只读到列表和次数（2026-12-06 实测）。
        """
        return self.has_any(('世界发现', '追查异象', '今日协战', '协战人数'))

    def find_card(self, dungeon, time_out):
        """在当前页签里按名字找副本卡片；找不到返回 None，交给调用方决定要不要切页签。"""
        deadline = time.time() + max(1.0, time_out)
        while time.time() < deadline:
            card = self.find_text(contains(dungeon))
            if card is not None:
                return card
            self.sleep(0.5)
        return None

    def enter_dungeon(self, dungeon, tab):
        if self.on_coop_page():
            return
        self.open_challenge()
        # 页签懒切：当前页签里已经有这张卡就别点页签——切页签会让列表重建、卡片滑一下
        card = self.find_card(dungeon, 6)
        if card is None:
            self.select_tab(tab)
            card = self.find_card(dungeon, 10)
        if card is None:
            self.dump_texts(f'没看到副本「{dungeon}」，当前屏幕文本')
            raise CannotFindException(f'页面上没有副本「{dungeon}」')
        # 卡片是「可拖动」控件：后台合成点击会被 Slate 当成拖动（列表横向滑一下再弹回），
        # 2026-12-06 实测 8 种后台写法全被拖走，只有前台真实鼠标能进，所以这里走 tap_real。
        art_x = card.x / self.width
        art_y = max(0.2, (card.y - 110) / self.height)      # 卡片画面中部，避开标题文字
        self.tap_real(art_x, art_y, after_sleep=1.0, name=f'进入副本 {dungeon}（画面区）')
        if not self.wait_dungeon_home(time_out=10):
            # 兜底：再点一次，这次点标题框中心；两次都是前台物理点击
            self.tap_box_real(card, after_sleep=1.2, name=f'再点一次副本 {dungeon}（标题）')
            self.wait_dungeon_home(time_out=10)
        start_box = self.find_text(exact('开始'))
        if start_box:
            self.click(start_box, after_sleep=2.0, name='开始')
        if not self.wait_screen(('追查异象', '世界发现'), time_out=25):
            self.dump_texts('进副本失败，当前屏幕文本')
            raise CannotFindException('没有进入协战页（未看到「追查异象」）')

    def wait_dungeon_home(self, time_out=10):
        """等副本首页出现（「开始」大按钮或商店/战绩入口），或已经进到协战页。"""
        deadline = time.time() + max(2.0, time_out)
        while time.time() < deadline:
            names = self.screen_texts()      # 一次读屏判三种首页特征
            if any(name.strip() == '开始' or '商店' in name or '追查异象' in name for name in names):
                return True
            self.sleep(0.4)
        return False

    def open_challenge(self):
        if self.on_coop_page():
            return
        if self.has_any(TABS, TAB_AREA):
            return
        self.click_text(exact('挑战'), area=BOTTOM_NAV, time_out=10, after_sleep=1.5, name='底栏挑战')
        if not self.wait_screen(TABS, time_out=15, area=TAB_AREA):
            raise CannotFindException('点击「挑战」后没看到挑战页签')

    def select_tab(self, tab):
        if not tab:
            return
        box = self.find_text(exact(tab), TAB_AREA)
        if box:
            self.click(box, after_sleep=1.2, name=f'页签 {tab}')

    def open_lineup(self):
        """点「挑战」进编队，一直等到真的看见编队页（不看总时长，也不乱点）。

        两次实测踩到的坑：
        1) 点完「挑战」到编队页出现有一段加载，慢的时候要 9–10 秒（18:16 那次等了 9 秒还没出来，
           刚好撞上旧的 9 秒上限，于是把「正在加载」误判成「没进去」）；
        2) 页面尺寸/版本不同，标题「选择编队」常常读不到，判据要靠「可上阵人数 / 助战上阵 / 波次」这些页内文字。
        所以这里：出现即走；读不到任何页面特征（加载中、黑屏）就静静等，每 5 秒打一条日志；
        只有「明确还在协战页」才补点或判 boss 已消失；退出只有两件事——进了编队，或用户停止。
        """
        if self.has_text(BOSS_GONE_RE):
            raise CannotFindException('boss 已经不在了（点挑战前就看到「异象BOSS不存在」）')
        start = time.time()
        retried = 0
        stale = 0
        waited = 0.0
        self.click_text(exact('挑战'), area=RIGHT_BOTTOM, time_out=10, after_sleep=0.8, name='挑战')
        while True:
            if self.stop_requested():
                raise TaskDisabledException()
            names = self.screen_texts()      # 一次读屏判「进了编队 / boss 没了 / 还在协战页」
            if any(t in name for t in LINEUP_MARKERS for name in names):
                elapsed = time.time() - start
                if elapsed > 2.5:
                    self.log_info(f'编队页等了 {elapsed:.1f} 秒才出来（加载慢），接着配预设')
                return
            if any(BOSS_GONE_RE.search(name) for name in names):
                raise CannotFindException('boss 已经不在了（屏幕提示「首领已失效」或「异象BOSS不存在」）')
            elapsed = time.time() - start
            on_coop = any(t in name for t in ('追查异象', '世界发现') for name in names)
            if on_coop and elapsed > LINEUP_GRACE and retried < 2:
                retried += 1
                self.click_text(exact('挑战'), area=RIGHT_BOTTOM, time_out=5,
                                after_sleep=1.0, name=f'补点挑战({retried})')
                continue
            if on_coop and elapsed > LINEUP_GRACE and retried >= 2:
                # 复读确认：真的还在协战页就别干等（boss 被击杀退回列表时，用户看到的就是「卡很久」）。
                if self.back_on_coop_page():
                    stale += 1
                    if stale >= 2:
                        raise CannotFindException('两次复读都还停在协战页，boss 已消失')
                else:
                    stale = 0
            if elapsed - waited >= 5.0:
                waited = elapsed
                self.log_info(f'编队页还没出来（已 {elapsed:.0f} 秒），画面判不出在哪，继续等（不乱点）')
            self.sleep(0.35)

    def open_preset_panel(self):
        """编队页右侧那个只有图标的「预设」按钮，点开才出现预设列表。"""
        self.click_rel(PRESET_ICON_X, PRESET_ICON_Y, after_sleep=0.45, name='预设图标')

    def wait_preset_ready(self, time_out=PRESET_READY_WAIT):
        """等左侧预设面板真的画出来，返回这一帧读到的预设卡（空表 = 没出来）。

        用户 2026-12-06 16:56：「点完预设，左侧预设框还没出来就点使用了，导致没点到，
        又滚动了一下，又点了一次使用」。实测面板要 1.5~2 秒才出，旧代码 0.45 秒就去找卡。
        现在顺手把这一帧的卡直接交给 find_preset，省一次面板 OCR。
        """
        deadline = time.time() + time_out
        while time.time() < deadline:
            # 先用窄带判面板在不在（约 0.12 秒），别拿整屏 OCR 去试探——
            # 面板滑入的那 1.5~2 秒里整屏读一次 0.6 秒，白烧两三遍。
            if not self.preset_panel_open():
                self.sleep(PRESET_READY_POLL)
                continue
            boxes = self.preset_boxes()
            if boxes:
                return boxes
            self.sleep(PRESET_READY_POLL)
        return []

    def preset_popup_open(self):
        """中央那句「该预设中的配装已被其他角色装备，是否继续使用」在不在。

        只读中间一小条（真帧：问题行 x 0.312–0.680 / y 0.471–0.501），整屏 OCR 约 0.6 秒，这一条约 0.12 秒。

        必须先 next_frame()：框架 TaskExecutor.frame 只在 `_frame is None` 时才重拍，
        点完一下之后同一个循环里反复读的都是**点完那一瞬**的旧帧。2026-12-07 01:14 就栽在这里——
        弹窗 0.25 秒后才出现，我们拿着旧帧读了 2 秒得出「没弹窗」，点「战斗」被弹窗挡住（S37）。
        """
        self.next_frame()
        return bool(self.ocr(box=self.box_of_screen(*PRESET_POPUP_AREA),
                             match=contains('是否继续使用')))

    def preset_panel_open(self):
        """左侧预设栏还在不在（读它自己的「使用」按钮，同样只读左栏，同样先重拍一帧）。"""
        self.next_frame()
        return bool(self.ocr(box=self.box_of_screen(*PRESET_AREA), match=exact('使用')))

    def preset_boxes(self):
        boxes = self.ocr(box=self.box_of_screen(*PRESET_AREA)) or []
        return [b for b in boxes if {c for c in (b.name or '') if c in ATTR_CHARS}]

    def drag_presets(self, direction=1, why='翻页'):
        """在左侧预设栏里拖动：direction=1 往后翻（手指上滑），-1 往前翻。

        日志必须在动手之前打：拖到一半抛异常也要留下「这次拖了」的证据。
        """
        if direction > 0:
            y_from, y_to = PRESET_DRAG_Y_BOTTOM, PRESET_DRAG_Y_TOP
        else:
            y_from, y_to = PRESET_DRAG_Y_TOP, PRESET_DRAG_Y_BOTTOM
        self.log_info(f'拖动预设栏（{why}）：({PRESET_DRAG_X:.2f},{y_from:.2f})→'
                      f'({PRESET_DRAG_X:.2f},{y_to:.2f})，{PRESET_DRAG_DURATION} 秒')
        self.clear_pressed()  # 自己这一拖之前，先把上一枪可能残留的按下态清掉
        self.swipe_relative(PRESET_DRAG_X, y_from, PRESET_DRAG_X, y_to,
                            duration=PRESET_DRAG_DURATION, settle_time=0.3)

    def scroll_presets(self, direction=1, boxes=None, why='翻页'):
        """拖动预设栏；返回预设列表内容是否变化。boxes 传进来就不再多读一次屏。

        why 只进日志：用户 2026-12-07 报「点完预设后编队被往下扯了一下」，
        日志里必须先留下「谁、什么时候、从哪拖到哪」，才能跟画面帧对上。
        """
        before_boxes = self.preset_boxes() if boxes is None else boxes
        before = '|'.join(b.name or '' for b in before_boxes)
        try:
            self.drag_presets(direction, why)
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'拖动预设栏失败（{error}）')
            return False
        self.sleep(PRESET_SCROLL_SETTLE)
        after = '|'.join(b.name or '' for b in self.preset_boxes())
        return after != before

    def _use_button_for(self, name_box, boxes=None):
        """给一个预设名字框配它**自己那张卡**的「使用」。

        用户反馈（2026-12-06 16:41「选预设配队还是有问题」）+ 真帧复核：卡片竖向排列，
        名字 y=0.118/0.353/0.587/0.822 屏高，按钮在名字下方 0.163 屏高处；
        最后一张卡（水草暗）的「使用」被下沿切掉时，旧的「取上方最近的」会借到**上一张卡**
        的按钮，于是点下去套的是别人的阵容。现在改用卡片边界：
        只认「名字下方、下一张卡名字之前」的那个「使用」，配不到就返回 None 由调用方下滚再看。
        """
        boxes = self.preset_boxes() if boxes is None else boxes
        # 「使用」只可能在左侧预设栏里，裁一小块 OCR 快得多（整屏约 0.6 秒，这块约 0.3 秒）
        buttons = sorted((self.ocr(box=self.box_of_screen(*PRESET_AREA), match=exact('使用')) or []),
                         key=lambda b: b.y)
        top = name_box.y
        below_names = [b.y for b in boxes if b.y > top + 1]
        bottom = min(below_names) if below_names else self.height * 1.2
        inside = [b for b in buttons if top < b.y < bottom]
        return min(inside, key=lambda b: b.y - top) if inside else None

    @staticmethod
    def _match_box(boxes, chars):
        for box in boxes or []:
            if {c for c in (box.name or '') if c in ATTR_CHARS} == chars:
                return box
        return None

    def find_preset(self, chars, boxes=None):
        """在可滚动的预设列表里找属性字集合等于 chars 的预设，返回 (名字框, 使用框)。

        速度（2026-12-06 16:44 用户「点预设，找预设配对，再使用这一套流程要快」）：
        面板刚打开时列表本来就在顶部，不再先「归位到顶部」白拖一次（省 1.5 秒左右）。
        配对（同日真帧）：只认同一张卡里的「使用」；最后一张卡的按钮被下沿切掉时下滚一格再看，
        绝不借上一张卡的按钮——借到了就会套错阵容。
        """
        boxes = self.preset_boxes() if boxes is None else boxes
        for page in range(PRESET_MAX_PAGES):
            if not boxes:
                self.ensure_preset_alive(f'第 {page + 1} 屏没读到预设')
                boxes = self.preset_boxes()
            target = self._match_box(boxes, chars)
            if target is not None:
                button = self._use_button_for(target, boxes)
                if button is None and not [b for b in boxes if b.y > target.y + 1]:
                    self.log_info(f'预设「{target.name}」是最后一张卡，它的「使用」被下沿挡住了，往下滚一点再看')
                    if self.scroll_presets(1, boxes, why='目标卡是最后一张，往下滚一格看「使用」'):
                        boxes = self.preset_boxes()
                        again = self._match_box(boxes, chars)
                        if again is not None:
                            target = again
                            button = self._use_button_for(target, boxes)
                if button is None:
                    self.log_info(f'第 {page + 1} 屏看到预设「{target.name}」（y={int(target.y)}），'
                                  f'没配到同一张卡的「使用」，先点一下这个名字把它选中')
                    self.click(target, after_sleep=0.35, name=f'选中预设 {target.name}')
                    boxes = self.preset_boxes()
                    again = self._match_box(boxes, chars)
                    if again is not None:
                        target = again
                        button = self._use_button_for(target, boxes)
                if button is not None:
                    again_boxes = self.preset_boxes()
                    again = self._match_box(again_boxes, chars)
                    if again is not None and abs(again.y - target.y) > 12:
                        self.log_info(f'预设「{target.name}」y={int(target.y)}→{int(again.y)} 还在动'
                                      f'（面板刚弹出），等 0.25 秒重新配')
                        self.sleep(0.25)
                        target = again
                        button = self._use_button_for(target, again_boxes)
                        if button is None:
                            continue
                    self.log_info(f'第 {page + 1} 屏：预设「{target.name}」y={int(target.y)}，'
                                  f'配到「使用」y={int(button.y)}')
                    return target, button
                self.log_warning(f'第 {page + 1} 屏预设「{target.name}」选中了也没出现「使用」按钮，'
                                 f'这一屏先跳过（{page + 1}/{PRESET_MAX_PAGES}）')
            if not self.scroll_presets(1, boxes, why=f'第 {page + 1} 屏没找到目标预设'):
                break
            boxes = self.preset_boxes()
        return None, None

    # ---------------- 阵容记忆（只在本次执行内有效） ----------------

    def load_preset_team(self):
        """本次执行里记下的阵容；没有就是 None。

        用户口径（2026-12-06 03:36）：当前阵容不跨次继承，每次执行从 0 开始记。
        所以这里只读内存，不读 configs/preset_team.json，换一次执行就是空的。
        """
        return getattr(self, '_preset_team', None)

    @staticmethod
    def chars_text(chars):
        """按「火水草光暗」的游戏习惯顺序拼阵容名（sorted 会按码点排出 暗/水/火，看着别扭）。"""
        order = {c: n for n, c in enumerate('火水草光暗')}
        return '/'.join(sorted(chars, key=lambda c: order.get(c, 99)))

    def save_preset_team(self, chars, preset):
        """只在「点下了确定 / 本来就不用确定」之后调用；只记内存，不落盘，重启或下次执行都不继承。"""
        record = {
            'chars': [c for c in self.chars_text(chars) if c in ATTR_CHARS],
            'preset': preset or '',
            'at': time.strftime('%Y-%m-%d %H:%M:%S'),
        }
        self._preset_team = record
        self.log_info(f'本次阵容记为：{self.chars_text(record["chars"])}'
                      f'（预设「{record["preset"]}」，{record["at"]}）')

    def preset_team_matched(self, chars):
        """同一次执行里、同一副阵容（属性集合相同）才跳过套用。"""
        record = self.load_preset_team()
        if not record:
            return None
        if set(record.get('chars') or []) != set(chars):
            return None
        return record

    def back_on_coop_page(self):
        """丢掉 OCR 缓存重读一帧，确认是不是已经回到 boss 选择页。

        选预设的全程都可能被打断（boss 被别人打掉、配对超时），这时所有「等屏幕出现某个词」
        的循环都会白等到超时，真机上表现就是「卡很久」。所以每次读不到东西，都先重读一次再判。
        """
        self.invalidate_ocr()
        return self.on_coop_page()

    def ensure_preset_alive(self, where):
        """选预设途中随时确认：还在配对页就返回，已经回到 boss 选择页就抛 BossInterrupted。"""
        if self.back_on_coop_page():
            self.log_warning(f'{where}：已经回到 boss 选择页（boss 被杀掉或配对超时），放弃这次套用')
            raise BossInterrupted(f'选预设时被打断了：{where} 时已回到 boss 选择页')


    def confirm_preset_popup_fast(self, time_out=PRESET_CONFIRM_WAIT):
        """点完「使用」之后：弹「是否继续使用」就点确定，面板自己关掉就放行。

        真帧（采样 20261206_234912，点「使用」在 23:50:16.067）：问题框在 0.25 秒内就出来，
        所以判据只读中间那一条，出来就点；面板关掉且没弹窗则不点任何东西。
        旧实现有两个毛病：①点完 0.5 秒又用整屏 OCR 判「使用」还在，于是同点补一枪
        （补的那一枪可能落在别的卡上）；②每轮整屏 OCR 约 0.6 秒，实际要 2~3 轮。
        """
        start = time.time()
        while True:
            if self.preset_popup_open():
                self.click_popup_confirm('配装冲突确认')
                self.log_info('点了配装冲突弹窗的「确定」')
                return True
            elapsed = time.time() - start
            if not self.preset_panel_open():
                # 面板自己关了、也没有弹窗：就是没弹。顺便确认一下没被打断
                if self.back_on_coop_page():
                    raise BossInterrupted('点完「使用」已经回到 boss 选择页（boss 被杀掉或配对超时）')
                return False
            if elapsed >= time_out:
                self.log_info(f'等了 {time_out:.1f} 秒：既没弹窗，预设栏也没关，按没弹窗继续')
                return False
            self.sleep(0.12)

    def wait_preset_popup_gone(self, time_out=3.0):
        """「是否继续使用？」弹窗消失才算套用生效——不信点击返回值，信屏幕（只读中间那一条）。"""
        deadline = time.time() + time_out
        retried = False
        while time.time() < deadline:
            if not self.preset_popup_open():
                if self.back_on_coop_page():
                    raise BossInterrupted('关弹窗时已经回到 boss 选择页')
                return True
            if not retried:
                retried = True
                self.click_popup_confirm('配装冲突确认(补点)')
            self.sleep(0.12)
        return False

    def apply_preset(self, chars):
        """套用属性匹配的预设；本次执行里同一副阵容已经确认套好，就直接跳过这一步。

        速度（2026-12-07）：点「使用」不再先等 0.5 秒、也不再「同点补一枪」；
        点完立刻用「中间那条 + 左栏」两小块轮询，弹窗出来就点确定（真帧 0.25 秒就弹）。
        """
        record = self.preset_team_matched(chars)
        if record:
            self.current_preset = record.get('preset') or ''
            self.log_info(f'本次执行已经套过这副阵容：{self.chars_text(chars)}'
                          f'（{record.get("at", "?")} 套用成功），跳过套用，直接战斗')
            return
        boxes = self.preset_boxes()
        if not boxes:
            self.open_preset_panel()
            boxes = self.wait_preset_ready()
            if not boxes:
                for attempt in range(2):
                    self.log_info(f'预设面板没出来，再点一次图标（{attempt + 1}/2）')
                    self.open_preset_panel()
                    boxes = self.wait_preset_ready(2.5)
                    if boxes:
                        break
            if not boxes:
                self.ensure_preset_alive('打开预设面板后没看到预设列表')
        self.ensure_preset_alive('准备找预设')
        target, button = self.find_preset(chars, boxes)
        if target is None or button is None:
            self.ensure_preset_alive('没找到匹配的预设')
            self.dump_texts('没找到匹配的预设，当前屏幕文本')
            raise CannotFindException(f'预设列表里没有属性为 {sorted(chars)} 的预设')
        use_x = int(button.x + button.width / 2)
        use_y = int(button.y + button.height / 2)
        self.current_preset = (target.name or '').strip()
        self.click(use_x, use_y, after_sleep=0.0, name=f'使用预设 {self.current_preset}')
        # 弹窗/面板关闭都是即时反馈，不垫固定 sleep；「确定」由轮询里出现才点
        self.confirm_preset_popup_fast()
        if not self.wait_preset_popup_gone():
            self.log_warning(f'配装冲突弹窗没关掉，预设「{self.current_preset}」没套上，这次不记录')
            raise CannotFindException('点了「使用」但配装冲突弹窗没关掉，阵容没套上')
        self.save_preset_team(chars, self.current_preset)
    def start_battle(self):
        # 动手前先处理掉可能还压着的配装冲突弹窗，否则这一下点在弹窗上（2026-12-07 01:14）。
        if self.preset_popup_open():
            self.log_info('点「战斗」之前发现配装冲突弹窗还开着，先点掉它')
            self.click_popup_confirm('配装冲突确认(点战斗前)')
            self.wait_preset_popup_gone()
        self.click_rel(0.866, 0.872, after_sleep=START_BATTLE_SETTLE, name='战斗')
        if not self.wait_battle_start(('波次', '获得战绩'), time_out=15):
            raise CannotFindException('点「战斗」后既没进战斗也没进结算')

    def wait_result(self, timeout):
        if not self.wait_until(lambda: self.on_result_page(), time_out=timeout):
            raise CannotFindException('等待战斗结算超时')
        self.sleep(0.3)

    def on_result_page(self, names=None):
        """是不是还停在结算页（获得战绩 / 异常排除 / 点击空白处返回 任一在）。"""
        names = self.screen_texts() if names is None else names
        return any(t in name for t in RESULT_MARKERS for name in names)

    def back_to_coop_page(self):
        """回到协战页。结算页连点点到回去；**在编队页就只点左上返回**，绝不在画面上乱点。

        用户 2026-12-06 17:07 定口径：结算页点一次等 1 秒，一直点到返回协战页，不设总超时。
        2026-12-06 18:19 补：之前不看页面就按结算页的空白落点连点，
        结果人还在编队页时把 (0.82,0.78)、(0.50,0.93) 这些点全打在底部角色卡上（用户看到「一直来回点下面的人物」）。
        所以现在先判页面：
        - 编队页（可上阵人数 / 助战上阵 / 波次…）→ 只点左上返回箭头；
        - 结算页（点击空白处返回 / 获得战绩 / 异常排除…）→ 点那行字或三个空白落点；
        - 什么都判不出来 → 等一下再看，一下都不点。
        """
        tries = 0
        quiet = 0
        while True:
            if self.stop_requested():
                raise TaskDisabledException()
            self.invalidate_ocr()
            names = self.screen_texts()
            if any(('追查异象' in n) or ('世界发现' in n) for n in names):
                if tries:
                    self.log_info(f'结算页点了 {tries} 下，回到协战页')
                return
            if any(t in n for t in LINEUP_MARKERS for n in names):
                self.click_rel(LINEUP_BACK_POINT[0], LINEUP_BACK_POINT[1], after_sleep=0.8,
                               name=f'离开编队页({tries + 1}，点左上返回)')
                tries += 1
                self.sleep(1.0)
                continue
            box = self.find_text(contains('点击空白处返回'))
            on_result = any(m in n for m in RESULT_MARKERS for n in names)
            if box is not None:
                tries += 1
                self.click(box, after_sleep=0.0, name=f'点「点击空白处返回」({tries})')
            elif on_result:
                tries += 1
                point = RESULT_BLANK_POINTS[(tries - 1) % len(RESULT_BLANK_POINTS)]
                self.click_rel(point[0], point[1], after_sleep=0.0,
                               name=f'点空白返回({tries}，{point[0]:.2f},{point[1]:.2f})')
            else:
                quiet += 1
                if quiet % 5 == 1:
                    self.log_info('判不出当前页面（既不是编队也不是结算），先等一下，一下都不点')
                self.sleep(0.8)
                continue
            self.sleep(1.0)

