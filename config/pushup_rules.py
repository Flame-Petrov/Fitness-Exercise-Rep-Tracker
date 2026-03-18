PUSHUP_RULES = {
    # Pose
    "min_pose_conf": 0.35,

    # Rep phase thresholds
    "top_elbow_angle": 150.0,
    "bottom_elbow_angle": 95.0,

    # Final rep scoring
    "good_depth_elbow_angle_max": 95.0,
    "lockout_elbow_angle_min": 155.0,

    # Body line checks
    "max_body_line_deviation_deg": 18.0,

    # Time sanity checks
    "min_rep_duration_sec": 0.40,
    "max_rep_duration_sec": 8.0,
}