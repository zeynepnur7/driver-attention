import math


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def ear(p):
    """p = [p1..p6] piksel koordinatları. Eye Aspect Ratio."""
    vertical = dist(p[1], p[5]) + dist(p[2], p[4])
    horizontal = 2.0 * dist(p[0], p[3])
    return vertical / horizontal if horizontal > 0 else 0.0


def rotation_to_euler(R):
    """3x3 dönme matrisinden (pitch, yaw, roll), derece."""
    sy = math.sqrt(R[0, 0] ** 2 + R[1, 0] ** 2)
    if sy > 1e-6:
        pitch = math.atan2(R[2, 1], R[2, 2])
        yaw = math.atan2(-R[2, 0], sy)
        roll = math.atan2(R[1, 0], R[0, 0])
    else:
        pitch = math.atan2(-R[1, 2], R[1, 1])
        yaw = math.atan2(-R[2, 0], sy)
        roll = 0.0
    return tuple(math.degrees(a) for a in (pitch, yaw, roll))


def wrap180(a):
    return (a + 180.0) % 360.0 - 180.0