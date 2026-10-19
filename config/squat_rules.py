SQUAT_RULES = {
    # Pose
    "min_pose_conf": 0.35,
    "smoothing_min_cutoff": 1.0,
    "smoothing_beta": 0.05,

    # Rep phase thresholds
    "standing_knee_angle": 155.0,
    "bottom_knee_angle": 110.0,

    # Final rep scoring
    "good_depth_knee_angle_max": 105.0,   # lower is deeper
    "max_torso_lean_deg": 45.0,
    "lockout_knee_angle_min": 160.0,
    "lockout_hip_angle_min": 150.0,

    # Time sanity checks
    "min_rep_duration_sec": 0.45,
    "max_rep_duration_sec": 8.0,
}
