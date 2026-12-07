"""写配置文件别写坏：先写临时文件、再原子替换；旧的那份坏了要留住证据。

为什么需要：任务跑到一半断电 / 被强杀时直接 `json.dump(open(path,'w'))` 会留下半截文件，
下次启动 JSON 解析失败，用户看到的是「配置丢了」，而真正的原因是上一次写到一半。

做法（出处 YES-BD2 src/compat/safe_json.py）：
1. 先写到同目录的 `<name>.tmp`，flush + fsync；
2. `os.replace` 原子替换（同分区内保证要么旧要么新）；
3. 读不出来时，把坏文件改名成 `<name>.corrupt` 再返回默认值——不静默覆盖证据。
"""

import json
import os
import tempfile
from pathlib import Path


def load(path, default=None):
    """读 JSON；文件不存在返回 default，坏文件改名保留后也返回 default。"""
    path = Path(path)
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        try:
            broken = path.with_suffix(path.suffix + '.corrupt')
            os.replace(path, broken)
        except Exception:
            pass
        return default


def save(path, data, indent=2):
    """原子写 JSON；返回是否写成功。"""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        return False
    handle = None
    temp = None
    try:
        fd, temp = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
        handle = os.fdopen(fd, 'w', encoding='utf-8', newline='\n')
        json.dump(data, handle, ensure_ascii=False, indent=indent)
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        handle = None
        os.replace(temp, path)
        temp = None
        return True
    except Exception:
        return False
    finally:
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass
        if temp and os.path.exists(temp):
            try:
                os.unlink(temp)
            except Exception:
                pass
