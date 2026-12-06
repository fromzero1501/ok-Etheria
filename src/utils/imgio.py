"""中文路径下的图片读写：cv2.imread/imwrite 在非 ASCII 路径上会静默失败，统一走 numpy 字节流。"""

import os

import cv2
import numpy as np


def imread(path, flags=cv2.IMREAD_COLOR):
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


def imwrite(path, image, quality=None):
    ext = os.path.splitext(path)[1] or '.png'
    params = []
    if quality and ext.lower() in ('.jpg', '.jpeg'):
        params = [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
    ok, buffer = cv2.imencode(ext, image, params)
    if not ok:
        return False
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    buffer.tofile(path)
    return True
