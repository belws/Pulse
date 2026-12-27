"""Roblox points store client pixels, repetitions and original client dimensions."""


def valid(point, relative):
    if not isinstance(point, (list, tuple)) or len(point) not in (3, 5):
        return False
    if not all(type(v) is int for v in point) or point[2] <= 0:
        return False
    if len(point) == 3:
        return True
    x, y, _, w, h = point
    return relative and 0 <= x < w and 0 <= y < h


def bind_legacy(points, box):
    """Use one reference size for all old offsets. Never guess for clipped targets."""
    legacy = [p for p in points if len(p) == 3]
    w, h = box[2:]
    if any(not (0 <= p[0] < w and 0 <= p[1] < h) for p in legacy):
        raise RuntimeError("Restore the original Roblox size to fit the saved targets.")
    for p in legacy:
        p.extend((w, h))
    return bool(legacy)


def offset(point, size):
    x, y = point[:2]
    if len(point) == 3 or size is None:
        return x, y
    def axis(value, source, target):
        if value == 0:
            return 0
        if value == source - 1:
            return target - 1
        return min(target - 1, (value * target + source // 2) // source)
    return axis(x, point[3], size[0]), axis(y, point[4], size[1])
