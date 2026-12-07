"""ok-Etheria 工程配置（框架按此 dict 装配窗口 / 采集 / 交互 / OCR / 任务）。"""

from src import GAME_EXE

config = {
    # 基础
    'debug': False,
    'version': '0.1.0',
    'gui': {"type": "qt"},
    'gui_title': 'ok-Etheria 伊瑟自动化',
    'gui_icon': 'icons/icon.png',
    'config_folder': 'configs',
    'screenshots_folder': 'screenshots',
    'window_size': {'width': 1200, 'height': 800, 'min_width': 600, 'min_height': 450},

    # 等待与结算：截图刚到时先给一次再检，避免抓在动画中间
    'wait_until_before_delay': 0,
    'wait_until_check_delay': 0,
    'wait_until_settle_time': 0,

    # OCR：CPU 推理（不装 openvino，不用 NPU），开启繁体→简体归一
    'ocr': {
        'default': {
            'lib': 'onnxocr',
            'auto_simplify': True,
            'params': {
                'use_openvino': False,
                'use_npu': False,
            },
        },
    },

    # 游戏窗口与采集/交互方式
    'windows': {
        'exe': GAME_EXE,
        'interaction': 'PostMessage',          # 后台点击，不抢鼠标
        'capture_method': ['WGC', 'BitBlt_RenderFull'],
        'check_hdr': False,
        'force_no_hdr': False,
        'require_bg': True,
    },
    'start_timeout': 120,
    'start_exe': False,

    # 只支持 16:9，最小 1920x1080（其它分辨率会让后端按比例换算）
    'supported_resolution': {
        'ratio': '16:9',
        'min_size': (1280, 720),
    },

    # 模板匹配：当前任务走 OCR，模板文件留空骨架，后续需要再加
    'template_matching': {
        'coco_feature_json': 'assets/coco_annotations.json',
        'default_horizontal_variance': 0.002,
        'default_vertical_variance': 0.002,
        'default_threshold': 0.7,
    },

    # 场景单例：跨任务共享「截图就绪 / 战斗中 / 主界面就绪」状态
    'scene': ['src.scene.EtheriaScene', 'EtheriaScene'],

    # 任务：只有这一个
    'onetime_tasks': [
        ['src.tasks.DungeonTask', 'DungeonTask'],
        ['src.tasks.GrimTask', 'GrimTask'],
        ['src.tasks.ArenaTask', 'ArenaTask'],
        ['src.tasks.AssocTask', 'AssocTask'],
        ['src.tasks.EncounterTask', 'EncounterTask'],
        ['src.tasks.ChakuTask', 'ChakuTask'],
        ['src.tasks.PassTask', 'PassTask'],
        ['src.tasks.MailTask', 'MailTask'],
        ['src.tasks.ActivityMainTask', 'ActivityMainTask'],
        ['src.tasks.JourneyTask', 'JourneyTask'],
        ['src.tasks.PigTask', 'PigTask'],
        ['src.tasks.RaceCheerTask', 'RaceCheerTask'],
        ['src.tasks.AbyssTask', 'AbyssTask'],
        ['src.tasks.SampleTask', 'SampleTask'],
        ['src.tasks.ScrollProbeTask', 'ScrollProbeTask'],
    ],
    'trigger_tasks': [],
    'custom_tabs': [],

    # 自建界面：框架建好主窗口后回调 on_show_main_window，把窗口改成 首页/今日报表/任务设定 + 设置
    'my_app': ['src.ui.app', 'EtheriaApp'],
}
