"""All English copy for the Exercise Studio, the library and the launcher cards (spec §10)."""

S = {
    "studio.title": "New exercise",
    "studio.window_title": "Fitness Coach · New exercise",
    "studio.edit_title": "Fitness Coach · Editing",
    "step": {1: "Record", 2: "Trim", 3: "Analyze", 4: "Mark", 5: "Test & save"},
    "nav.back": "Back",
    "nav.next": "Next: {next_step}",
    "nav.to_menu": "‹ Back to menu",
    "draft.saved": "Draft saved",
    "draft.resume": "You have an unfinished exercise from {time}.",
    "draft.continue": "Continue",
    "draft.delete": "Delete",
    "close.title": "Close",
    "close.body": "You have an unfinished exercise.",
    "close.keep": "Keep the draft",
    "close.discard": "Delete",
    "close.cancel": "Cancel",
    "trim.reset_marks": "Changing the trim will delete your rep marks. Continue?",
    "confirm.yes": "Continue",
    "confirm.no": "Cancel",

    # Step 1 — record
    "rec.title": "Record the exercise",
    "rec.start": "● Start recording",
    "rec.stop": "■ Stop",
    "rec.redo": "Record again",
    "rec.upload": "Upload video…",
    "rec.guide": "Stand so your whole body is inside the frame",
    "rec.guide_ok": "Ready: I can see all of you",
    "rec.too_short": "The recording is too short. Do at least 3 reps.",
    "rec.badge": "REC {time}",
    "rec.preview": "Recording {time} · {fps} fps",
    "rec.check": [
        "Whole body is visible",
        "Do 3–10 reps",
        "Move slowly, through the full range",
        "1–2 bad reps are fine: you'll mark them as bad later",
    ],
    "rec.view": "Camera angle",
    "rec.view_front": "Front",
    "rec.view_side": "Side",
    "rec.no_camera": "No camera found. Check that it is connected and not in use by another app.",
    "rec.retry": "Try again",
    "rec.starting": "Starting the camera…",
    "rec.idle": "Press \"Start recording\" to turn on the camera,\nor upload a video",
    "rec.importing": "Loading the video… {pct} %",
    "rec.import_failed": "The video could not be opened.",
    "rec.hint_record": "Record a clip or upload a video",

    # Step 2 — trim
    "trim.title": "Trim the clip",
    "trim.help": "Cut off the start and end, where you walk to the camera or get ready.",
    "trim.in": "Set start here",
    "trim.out": "Set end here",
    "trim.cut": "Cut selection",
    "trim.reset": "Reset all",
    "trim.summary": "Start {start} · End {end} · {cuts} · Length {length}",
    "trim.cuts": {0: "no cuts", 1: "1 cut"},
    "trim.cuts_many": "{n} cuts",
    "trim.select_hint": "Shift + drag on the strip selects a part to cut",
    "trim.too_short": "The clip must be at least 3 seconds long",
    "trim.exporting": "Preparing the clip… {pct} %",

    # Step 3 — analyze
    "an.title": "AI is analyzing the movement",
    "an.done_title": "Analysis complete",
    "an.progress": "Frame {i} of {n} · ~{eta} s",
    "an.loading_model": "Loading the AI model…",
    "an.cancel": "Stop analysis",
    "an.found": "Found {n} reps",
    "an.driver": "Main movement: {joint}",
    "an.no_motion": "No clearly repeating movement found.",
    "an.q_person": "Person in frame: {pct} % of frames",
    "an.q_full": "Whole body visible: {pct} % of frames",
    "an.q_motion_ok": "Clear movement detected",
    "an.q_motion_bad": "No clear movement detected",
    "an.q_full_warn": "The body is not fully visible in {pct} % of frames, so counting may be inaccurate.",
    "an.blocked": "The recording is not clear enough to learn from.",
    "an.camera_view": "Camera: {view}",

    # Step 4 — mark
    "mark.title": "Mark the reps",
    "mark.help": "For each rep, set the start, the peak of the movement and the end. Mark half reps as "
                 "\"doesn't count\" so the AI learns how far you need to go.",
    "mark.legend": "◆ Start/End · ▲ Peak · ⬚ AI proposal · ▨ Doesn't count",
    "mark.accept_all": "Accept all AI proposals",
    "mark.counts": "Counts",
    "mark.not_counts": "Doesn't count",
    "mark.rep": "Rep {i}",
    "mark.more": "↓ {n} more",
    "mark.joints": "Which joints matter",
    "mark.ready": "Ready to test: {valid} good, {invalid} bad reps",
    "mark.need_more": "At least 3 good reps are needed (you have {n})",
    "mark.deleted": "Rep deleted",
    "mark.undo": "Undo",
    "mark.keys": "Keys",
    "mark.empty": "No reps marked. Press N at a rep or double-click the strip.",
    "mark.thumb": ["Start", "Peak", "End"],
    "mark.add": "＋ New rep (N)",
    "mark.keymap": [
        ("Space", "play / pause"),
        ("← / →", "1 frame · Shift = 1 s"),
        ("Tab", "next rep"),
        ("S / P / E", "start / peak / end here"),
        ("N", "new rep"),
        ("V", "counts / doesn't count"),
        ("Del", "delete the rep"),
        ("Ctrl+Z / Ctrl+Y", "undo / redo"),
        ("A", "accept the AI proposals"),
        ("Wheel", "zoom the picture in / out"),
        ("Drag a point", "fix the skeleton · right-click: reset"),
        ("Esc", "picture back to 100 %"),
    ],
    "mark.zoom_off": "Wheel: zoom · drag a skeleton point to fix it",
    "mark.zoom_on": "{pct} % · drag empty space: pan · double-click / Esc: 100 %",
    "mark.pt_reset": "Reset the AI position in this frame",
    "mark.pt_clear": "Clear all fixes of this point",
    "mark.pt_clear_all": "Clear all skeleton fixes ({n})",
    # joint card in the viewport: left/right are the person's own (COCO keypoint order)
    "joint.pick": "Pick a point\non the skeleton",
    "joint.names": {
        0: "Head (nose)",
        5: "Left shoulder", 6: "Right shoulder", 7: "Left elbow", 8: "Right elbow", 9: "Left wrist", 10: "Right wrist",
        11: "Left hip", 12: "Right hip", 13: "Left knee", 14: "Right knee",
        15: "Left ankle", 16: "Right ankle",
    },
    "joint.parts": {
        0: "head and neck",
        5: "shoulders · torso · left upper arm", 6: "shoulders · torso · right upper arm",
        7: "left upper arm and forearm", 8: "right upper arm and forearm",
        9: "left forearm", 10: "right forearm",
        11: "pelvis · torso · left thigh", 12: "pelvis · torso · right thigh",
        13: "left thigh and shin", 14: "right thigh and shin",
        15: "left shin", 16: "right shin",
    },
    "joint.state_edited": "fixed in this frame",
    "joint.state_hidden": "AI can't see it: place it",
    "joint.state_ai": "AI position",
    "joint.side": ("R", "L"),      # the figure faces you: the person's right is on your left
    "joint_chips": {
        "elbow": "Elbows", "shoulder": "Shoulders", "hip": "Hips",
        "knee": "Knees", "torso": "Torso", "body_line": "Body line",
    },
    "fit_error": {
        "too_few_reps": "Mark at least 3 good reps.",
        "bad_mark_order": "The start must come before the peak, and the peak before the end.",
        "no_clear_motion": "No clear difference between the start and the peak. Check the marks, or record "
                           "again so the joints are visible.",
    },

    # Step 5 — test & save
    "test.title": "Test & save",
    "test.run": "▶ Run the test",
    "test.stop": "■ Stop the test",
    "test.ok": "Recognized {m} of {n} reps",
    "test.ok_sub": "Bad reps were not counted",
    "test.problems": "Counting doesn't fully match",
    "test.missed": "Rep {i} was not recognized",
    "test.counted_invalid": "Rep {i} is marked as bad but was counted",
    "test.extra": "A rep you didn't mark was counted ({time})",
    "test.show": "Show",
    "test.back_to_mark": "Back to marking",
    "test.strictness": "Counting strictness",
    "test.lighter": "Looser",
    "test.stricter": "Stricter",
    "test.name": "Exercise name",
    "test.short": "Short name for the screen",
    "test.view": "Camera angle",
    "test.name_taken": "This name already exists",
    "test.name_len": "The name must be 2 to 32 characters",
    "test.cues": "Tips on mistakes",
    "test.cue_finish": "Unfinished movement",
    "test.save": "Save exercise",
    "test.save_anyway": "Save anyway",
    "test.save_warning": "The test found differences, so counting may be inaccurate.",
    "test.saving": "Saving…",
    "test.saved": "\"{name}\" saved",
    "test.train_now": "Train now",
    "test.to_library": "Go to my exercises",

    # Library
    "lib.title": "My exercises",
    "lib.window_title": "Fitness Coach · My exercises",
    "lib.new": "＋ New exercise",
    "lib.empty_title": "You don't have any exercises yet",
    "lib.empty_body": "Record yourself doing an exercise and the app will learn to count it.",
    "lib.empty_action": "Teach a new exercise",
    "lib.train": "Train",
    "lib.rename": "Rename",
    "lib.edit_marks": "Edit the rep marks",
    "lib.delete": "Delete",
    "lib.delete_confirm": "Delete \"{name}\"?",
    "lib.cancel": "Cancel",
    "lib.deleted": "Deleted",
    "lib.meta": "{reps} reps · {view} · {date}",
    "lib.rename_title": "Rename the exercise",
    "lib.rename_save": "Save",
    "lib.back": "‹ Back to menu",
    "view_names": {"front": "front", "side": "side"},
    "months": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],

    # Launcher
    "launcher.teach": "Teach a new exercise",
    "launcher.teach_sub": "Record a clip and mark the reps",
    "launcher.library": "My exercises ({n}) ›",
}

FEATURE_JOINT_NAMES = {
    "elbow": "elbow", "shoulder": "shoulder", "hip": "hip", "knee": "knee",
    "torso_lean": "torso", "body_line": "body line",
}


def driver_joint_name(feature: str) -> str:
    """"knee_hi" → "knee" for "Main movement: knee"."""
    base = feature[:-3] if feature.endswith(("_lo", "_hi")) else feature
    return FEATURE_JOINT_NAMES.get(base, base)


def cut_count_text(n: int) -> str:
    return S["trim.cuts"].get(n) or S["trim.cuts_many"].format(n=n)


def format_timecode(seconds: float, with_hundredths: bool = True) -> str:
    seconds = max(0.0, seconds)
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    return f"{minutes:02d}:{rest:05.2f}" if with_hundredths else f"{minutes:02d}:{int(rest):02d}"
