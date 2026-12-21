import base64

import numpy as np
import pytest
from PIL import Image

from app.server import semantics


def test_limits_without_inference():
    for items in [None, [], [None]*257]:
        with pytest.raises(ValueError):
            semantics.classify(items)
    for w, h, rgb in [(1, 2, ""), (192, 9999, ""), (8, 8, "QQ=="), (16, 16, "!!!!!")]:
        with pytest.raises(ValueError):
            semantics.unpack(dict(w=w, h=h, rgb=rgb))


def test_rgb_and_normalization():
    rgb = base64.b64encode(bytes([255, 0, 0])*100).decode()
    img = semantics.unpack(dict(w=10, h=10, rgb=rgb))
    x = semantics.prepare(img)
    assert x.shape == (3, 224, 224)
    assert x.dtype == np.float32
    assert x[0, 0, 0] > 1 and x[1, 0, 0] < -1


@pytest.mark.parametrize("teeth, expected", [(8, True), (0, False), (4, False)])
@pytest.mark.parametrize("hole,base,depth", [(11, 30, 5), (18, 37, 10)])
def test_periodic_teeth(teeth, expected, hole, base, depth):
    y, x = np.indices((96, 96)) - 48
    radius = np.hypot(x, y)
    wave = np.cos(np.arctan2(y, x)*teeth)
    ring = (radius > hole) & (radius < base + depth*(wave > 0))
    image = Image.fromarray(np.where(ring, 208, 29).astype(np.uint8))
    assert semantics.cogwheel(image) is expected
