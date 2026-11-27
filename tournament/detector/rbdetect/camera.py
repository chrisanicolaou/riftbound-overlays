"""Frames from the overhead camera.

GetSourceScreenshot returns the source's whole picture, without the crop it has in the scene, so the crop is read
from the scene item (GetSceneItemTransform) and applied here. Crop values are in the source's own pixels.
"""
import base64

import cv2
import numpy as np

from .obs import ObsError


class ObsCamera:
    def __init__(self, client, scene, source):
        self.client = client
        self.scene = scene
        self.source = source
        self.source_size = (0, 0)
        self.crop = (0, 0, 0, 0)  # left, top, right, bottom

    def refresh_geometry(self):
        """Reads the source's resolution and its crop in the scene. Call again if either may have changed."""
        try:
            item = self.client.request('GetSceneItemId', {'sceneName': self.scene, 'sourceName': self.source})
        except ObsError as e:
            raise ObsError(f'"{self.source}" not found in scene "{self.scene}" ({e}). Set "scene" and "source" in '
                           'detector/settings.json if yours are named differently.') from e
        t = self.client.request('GetSceneItemTransform', {'sceneName': self.scene, 'sceneItemId': item['sceneItemId']})
        t = t['sceneItemTransform']
        self.source_size = (int(t['sourceWidth']), int(t['sourceHeight']))
        self.crop = (int(t['cropLeft']), int(t['cropTop']), int(t['cropRight']), int(t['cropBottom']))
        if not all(self.source_size):
            raise ObsError(f'"{self.source}" has no picture right now (0x0). Is the camera connected?')
        return self.source_size, self.crop

    def screenshot_jpeg(self, width=None, quality=90):
        """The source's full, uncropped picture as JPEG bytes; scaled to `width` (aspect kept) if given."""
        data = {'sourceName': self.source, 'imageFormat': 'jpg', 'imageCompressionQuality': int(quality)}
        if width:
            sw, sh = self.source_size
            data['imageWidth'] = int(width)
            data['imageHeight'] = max(8, round(sh * width / sw))
        r = self.client.request('GetSourceScreenshot', data, timeout=10)
        return base64.b64decode(r['imageData'].split(',', 1)[1])


def decode_jpeg(data):
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def apply_crop(img, crop, source_size):
    """Crops a (possibly scaled) screenshot by the scene's crop, given in the source's pixels."""
    h, w = img.shape[:2]
    s = w / source_size[0]
    left, top, right, bottom = (round(c * s) for c in crop)
    return img[top:h - bottom, left:w - right]
