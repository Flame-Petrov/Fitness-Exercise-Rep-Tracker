"""
Self-test for core.custom on a synthetic side-view squat clip.
Run from the project folder:  python -m tests.test_custom_model   (or: pytest tests)
"""

import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.custom as cm  # noqa: E402

FPS = 30.0
RNG = np.random.default_rng(7)


def pose(knee_deg: float, lean_deg: float, arm_raise_deg: float = 0.0):
    """Side-view stick figure → (17,2) keypoints. Both sides almost overlap, like a real side view."""
    a = math.radians((180.0 - knee_deg) / 2.0)
    ankle = np.array([640.0, 620.0])
    knee = ankle + 130 * np.array([math.sin(a), -math.cos(a)])
    hip = knee + 140 * np.array([-math.sin(a), -math.cos(a)])
    l = math.radians(lean_deg)
    sh = hip + 160 * np.array([math.sin(l), -math.cos(l)])
    r = math.radians(arm_raise_deg)
    elbow = sh + 70 * np.array([math.sin(l + r), math.cos(l + r)])
    wrist = elbow + 60 * np.array([math.sin(l + r), math.cos(l + r)])
    nose = sh + np.array([15.0, -45.0])
    k = np.zeros((17, 2))
    k[0] = nose
    k[1:5] = nose
    for left, off in ((True, -6.0), (False, 6.0)):
        o = np.array([off, 0.0])
        i = 0 if left else 1
        k[5 + i], k[7 + i], k[9 + i] = sh + o, elbow + o, wrist + o
        k[11 + i], k[13 + i], k[15 + i] = hip + o, knee + o, ankle + o
    return k


def rep_curve(depth_deg: float, sec: float = 2.0):
    n = int(sec * FPS)
    t = np.linspace(0, 1, n)
    return 175.0 - (175.0 - depth_deg) * np.sin(np.pi * t) ** 2


def build_clip(depths, arm_raise_on=None):
    knees, arms = [np.full(int(0.8 * FPS), 175.0)], [np.zeros(int(0.8 * FPS))]
    for i, d in enumerate(depths):
        c = rep_curve(d)
        knees += [c, np.full(int(0.5 * FPS), 175.0)]
        raise_ = 70.0 if i == arm_raise_on else 0.0
        arms += [np.full(len(c), raise_), np.zeros(int(0.5 * FPS))]
    knee = np.concatenate(knees)
    arm = np.concatenate(arms)
    lean = 10 + 20 * (175 - knee) / 90.0
    K = np.stack([pose(kd, ld, ar) for kd, ld, ar in zip(knee, lean, arm)])
    K += RNG.normal(0, 1.5, K.shape)
    C = np.full((len(K), 17), 0.9)
    C[RNG.random(len(K)) < 0.03] = 0.0  # ~3 % dropped detections
    return K, C


DEPTHS = [85, 88, 140, 84, 86, 87]   # index 2 is a half rep


def test_all():
    K, C = build_clip(DEPTHS)
    F = cm.feature_sequence(K, C)
    assert F.shape == (len(K), cm.N_FEATURES)

    # 1. AI suggestion finds the 5 full reps and skips the half rep
    marks, driver = cm.suggest_reps(F, FPS)
    print("suggested:", [(m.start, m.peak, m.end) for m in marks], "driver:", driver)
    assert driver.startswith(("knee", "hip")), driver
    assert len(marks) == 5, len(marks)

    # 2. user adds the half rep as a negative example, then fit + validate
    p_half = int(np.argmin(np.abs(np.arange(len(K)) - (0.8 + 2 * 2.5 + 1.0) * FPS)))
    half = cm.RepMark(p_half - 25, p_half, p_half + 25, valid=False)
    model = cm.fit(F, marks + [half], FPS)
    print("model:", json.dumps(model.to_dict(), ensure_ascii=False)[:400], "...")
    assert any(f.startswith("knee") for f in model.features)
    v = cm.validate(F, model, marks + [half], FPS)
    print("validate:", {k: v[k] for k in v if k != "detected"})
    assert v["ok"], v

    # 3. JSON round-trip
    m2 = cm.ExerciseModel.from_dict(json.loads(json.dumps(model.to_dict())))
    assert m2 == model

    # 4. mirror invariance: flip x and swap left/right keypoints
    swap = [0, 2, 1, 4, 3, 6, 5, 8, 7, 10, 9, 12, 11, 14, 13, 16, 15]
    Km = K[:, swap].copy()
    Km[..., 0] = 1280 - Km[..., 0]
    Fm = cm.feature_sequence(Km, C[:, swap])
    t = marks[0].peak
    p1, p2 = model.progress(F[t]), model.progress(Fm[t])
    print(f"mirror progress {p1:.3f} vs {p2:.3f}")
    assert abs(p1 - p2) < 0.05

    # 5. form check: a rep with raised arms is counted but flagged
    K2, C2 = build_clip([85], arm_raise_on=0)
    F2 = cm.feature_sequence(K2, C2)
    c = cm.ProgressCounter(model)
    summary = None
    for i, f in enumerate(F2):
        r = c.update(f, i / FPS)
        if r["rep_completed"]:
            mem = r["rep_memory"]
            summary = model.score_rep(mem["max_progress"], mem["peak_features"], mem["end_time"] - mem["start_time"])
    print("raised-arms rep:", summary)
    assert summary is not None and any(e.startswith("form:") for e in summary["errors"])

    # 6. error cases
    for bad, code in (([marks[0]], "too_few_reps"),):
        try:
            cm.fit(F, bad, FPS)
            raise AssertionError("expected FitError")
        except cm.FitError as e:
            assert e.code == code
    Kst, Cst = build_clip([174, 174, 174])
    try:
        cm.fit(cm.feature_sequence(Kst, Cst), marks[:3], FPS)
        raise AssertionError("expected FitError")
    except cm.FitError as e:
        assert e.code == "no_clear_motion", e.code

    print("ALL OK")


if __name__ == "__main__":
    test_all()
