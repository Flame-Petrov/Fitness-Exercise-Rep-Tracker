import numpy as np


def to_xy(point):
    return np.array([float(point[0]), float(point[1])], dtype=np.float32)


def midpoint(p1, p2):
    p1 = to_xy(p1)
    p2 = to_xy(p2)
    return (p1 + p2) / 2.0


def angle_deg(a, b, c):
    """
    Angle ABC in degrees.
    """
    a = to_xy(a)
    b = to_xy(b)
    c = to_xy(c)

    ba = a - b
    bc = c - b

    norm_ba = np.linalg.norm(ba)
    norm_bc = np.linalg.norm(bc)

    if norm_ba < 1e-6 or norm_bc < 1e-6:
        return None

    cosang = np.dot(ba, bc) / (norm_ba * norm_bc)
    cosang = np.clip(cosang, -1.0, 1.0)
    return float(np.degrees(np.arccos(cosang)))


def confident_side_angle(kpts_xy, kpts_conf, visible, sides):
    """
    Angle at the middle joint of the most confident fully visible side.

    sides: e.g. ((11, 13, 15), (12, 14, 16)) for left/right knee.
    Returns (angle, (a, b, c), side_conf); (None, None, 0.0) when no side has all
    three joints visible. Using one real side beats averaging with a guessed one.
    """
    best = (None, None, 0.0)
    for a, b, c in sides:
        if not (visible[a] and visible[b] and visible[c]):
            continue
        side_conf = float(np.mean([kpts_conf[a], kpts_conf[b], kpts_conf[c]]))
        if side_conf > best[2]:
            angle = angle_deg(kpts_xy[a], kpts_xy[b], kpts_xy[c])
            if angle is not None:
                best = (angle, (a, b, c), side_conf)
    return best


def visibility_mask(kpts_conf, threshold=0.3):
    return np.asarray(kpts_conf) >= threshold


def torso_angle_from_vertical(shoulder_mid, hip_mid):
    """
    0 deg = perfectly vertical torso
    """
    shoulder_mid = to_xy(shoulder_mid)
    hip_mid = to_xy(hip_mid)

    vec = shoulder_mid - hip_mid
    norm = np.linalg.norm(vec)
    if norm < 1e-6:
        return None

    vertical = np.array([0.0, -1.0], dtype=np.float32)
    vec = vec / norm

    cosang = np.dot(vec, vertical)
    cosang = np.clip(cosang, -1.0, 1.0)
    return float(np.degrees(np.arccos(cosang)))
