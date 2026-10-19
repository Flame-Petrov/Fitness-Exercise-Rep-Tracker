# Fitness Coach: AI exercise rep tracker

A desktop app that **counts your reps and coaches your form in real time** from a webcam or a video file.
It uses YOLO11 pose estimation to track 17 body joints, then scores every rep and tells you what to fix.
It also tracks your progress with XP, levels and records. You can **teach it any new exercise** by
recording a short clip and marking a few reps.

> The interface is in **Bulgarian**. This README gives the English meaning of each on-screen label
> (e.g. *„Клек“ = Squat*) so you can follow along without knowing the language.

<p align="center">
  <img src="docs/screenshots/02-live-squat.png" width="720" alt="Live squat tracking with rep counter, depth gauge and coaching banner">
</p>

---

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [How to use](#how-to-use)
  - [1. The launcher](#1-the-launcher)
  - [2. Live training (the HUD)](#2-live-training-the-hud)
  - [3. Levels & progress](#3-levels--progress)
  - [4. Exercise Studio: teach a new exercise](#4-exercise-studio-teach-a-new-exercise)
  - [5. My exercises (library)](#5-my-exercises-library)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [How scoring and XP work](#how-scoring-and-xp-work)
- [Where your data lives](#where-your-data-lives)
- [Project structure](#project-structure)
- [Tests](#tests)
- [Known limits](#known-limits)

---

## Features

| | |
|---|---|
| **Built-in exercises** | Squat and push-up, with exercise-specific form checks (depth, torso lean, lockout, body line). |
| **Live coaching HUD** | Rep counter with phase, depth/motion gauge, a coaching banner ("go deeper", "brace your body") and a score for each rep. |
| **Webcam or video** | Train live in front of the camera, or upload a recorded video and have it analysed. |
| **Full-body check** | Reps only count while the whole body is in frame. Short drop-outs (≤ 0.5 s) are tolerated. |
| **Progression** | XP for each rep (weighted by form), levels and ranks for each exercise, a daily streak and personal records. |
| **Progress dashboard** | Every exercise with its level, XP history, rep quality, most common form errors and records. |
| **Exercise Studio** | Teach the app a new movement (biceps curl, shoulder press, lunge…) from a 3–10 rep clip. The AI proposes the reps and you check them. |
| **Keyboard-first** | Every screen works with arrows + `Enter`/`Space`. |
| **Fast on laptops** | On Intel GPUs the pose model is exported once to OpenVINO. Everywhere else it runs on PyTorch. |

---

## Requirements

- **Windows 10 / 11** (the UI uses Windows fonts and the dark title bar). Developed and tested on Windows 11.
- **Python 3.10+** with Tkinter (included in the standard python.org installer)
- A **webcam** for live training (optional if you only analyse videos)
- An Intel GPU is optional. It enables the faster OpenVINO backend.

Python packages (`requirements.txt`): `ultralytics`, `opencv-python`, `numpy`, `pillow`, `openvino`, `scipy`.

## Installation

```bash
git clone https://github.com/Flame-Petrov/Fitness-Exercise-Rep-Tracker.git
cd Fitness-Exercise-Rep-Tracker

# optional but recommended
python -m venv .venv
.venv\Scripts\activate

pip install -r requirements.txt
python app.py
```

`app.py` installs any missing packages from `requirements.txt` on first start, so `python app.py` alone also works.

On the first run Ultralytics downloads the pose models (`yolo11n-pose.pt` for live tracking,
`yolo11s-pose.pt` for the more accurate Studio analysis). On machines with an Intel GPU each model is
then exported once to an `*_openvino_model/` folder. The first start therefore takes longer than
later ones.

---

## How to use

### 1. The launcher

<img src="docs/screenshots/01-launcher.png" width="360" align="right" alt="Launcher window">

The launcher is the first window you see. It is titled **„Избери входен източник“** (*Choose an input source*).

- **Streak chip** (top right): *„1 дни поред“* = days in a row you trained (at least 10 valid reps a day).
- **Level cards**: the two exercises you trained most recently, with level, rank and XP bar.
  Click a card to open its progress page.
- **Live Video Stream**: starts live training from your webcam.
- **Upload Video**: pick a video file (`.mp4 .avi .mov .mkv .wmv .webm`) and analyse it with the same HUD.
- **„Научи ново упражнение“** (*Teach a new exercise*): opens the [Exercise Studio](#4-exercise-studio-teach-a-new-exercise).
- **„Нива и прогрес“** (*Levels & progress*): opens the [progress dashboard](#3-levels--progress) (shortcut `P`).
- **„Моите упражнения (N)“** (*My exercises*): opens the [library](#5-my-exercises-library) of exercises you taught the app.

Use the arrow keys to move between cards, `Enter` to choose and `Esc` to quit.

<br clear="right">

### 2. Live training (the HUD)

Stand back so the camera sees your **whole body**, head to feet, then start moving. The HUD updates every frame:

<p align="center">
  <img src="docs/screenshots/02-live-squat.png" width="49%" alt="Squat in progress">
  <img src="docs/screenshots/03-form-error.png" width="49%" alt="Push-up with a form error">
</p>

| Area | What it shows |
|---|---|
| **Top left: exercise pill** | Current exercise (*„КЛЕК“ = Squat*, *„ЛИЦЕВИ ОПОРИ“ = Push-ups*). Click it or press `Enter` to switch. |
| **Level panel** | *„НИВО 6 · АТЛЕТ“* = Level 6, rank Athlete, plus XP towards the next level. |
| **Top right** | *„НА ЖИВО“* = live camera, or *„ВИДЕО“* with the playback position for uploaded files. |
| **Bottom left: rep card** | *„ПОВТОРЕНИЯ“* = reps. Below it is the phase: *Горе / Надолу / Долу / Нагоре* (top / going down / bottom / coming up). |
| **Right: depth gauge** | *„ДЪЛБОЧИНА“* = depth: the live joint angle against the target line. Custom exercises show *„ДВИЖЕНИЕ“* (motion %). |
| **Bottom centre: coaching banner** | Real-time cues such as *„Слез по-дълбоко“* (go deeper), *„Стегни тялото“* (brace your body, shown in red with the faulty body segment highlighted) or *„Добро повторение“* (good rep). |

When a rep finishes it gets a **score out of 100** (*„Добро · 100 т.“* = Good · 100 pts).
The XP you earned flies into the level bar. Beat a personal best and a **„НОВ РЕКОРД!“** (*new record*) banner appears.

<p align="center">
  <img src="docs/screenshots/04-rep-record.png" width="49%" alt="Rep completed with new record banner">
  <img src="docs/screenshots/05-xp-gain.png" width="49%" alt="XP flying into the level bar">
</p>

**Switching exercises:** press `1`–`9`, or open the menu with `Enter`/`Space`/`↓`.
Built-in exercises come first. Exercises you taught the app are listed under **„МОИ“** (*mine*), with hotkeys `3`–`9`.
Press `H` to toggle the key hints across the top.

<p align="center">
  <img src="docs/screenshots/06-exercise-menu.png" width="720" alt="Exercise menu with built-in and custom exercises">
</p>

### 3. Levels & progress

Open **„Нива и прогрес“** from the launcher or press `P`.

<p align="center">
  <img src="docs/screenshots/07-progress.png" width="820" alt="Progress dashboard">
</p>

- **Summary row**: total XP, correct reps (*„ПРАВИЛНИ ПОВТОРЕНИЯ“*), highest level and training days in the last 30 days.
- **Exercise list (left)**: every exercise, built-in and custom, with level, rank, XP to the next level and when you last trained it.
  Filter with the tabs *Всички / Вградени / Мои* (All / Built-in / Mine) and sort with *„Подреди“* (Sort).
- **Details (right)**:
  - the level ring
  - the rank roadmap: *Начинаещ → Атлет → Про → Легенда* (Beginner → Athlete → Pro → Legend at levels 1 / 5 / 10 / 20)
  - rep totals and the share of correct reps
  - average score
  - XP for each training day
  - the most common form errors
  - personal records
- **„Тренирай“** (*Train*) starts live training with the selected exercise straight away.

### 4. Exercise Studio: teach a new exercise

The Studio teaches the app any repetitive movement from **one short clip**. It has five steps, and the
stepper at the top always shows where you are. Your work is auto-saved as a draft (*„Черновата е запазена“*),
so you can close the window and continue later.

#### Step 1 · Запис: Record

<img src="docs/screenshots/08-studio-record.png" width="820" alt="Studio step 1: record">

Record **3–10 reps** with the camera (*„Започни запис“* = Start recording), or upload an existing video
(*„Качи видео…“*). The checklist on the right helps you frame the shot: whole body visible, slow full-range
reps. One or two bad reps are fine, because you can mark them as "doesn't count" later. Choose the camera angle,
**Отпред / Отстрани** (front / side). Train later from the same angle.

#### Step 2 · Изрязване: Trim

<img src="docs/screenshots/09-studio-trim.png" width="820" alt="Studio step 2: trim">

Cut off the start and end, where you walk to the camera or get ready. Move the playhead and press `I` (start here)
and `O` (end here). Shift-drag on the filmstrip and press `X` to cut a bad section out of the middle.
`Ctrl+Z` / `Ctrl+Y` undo and redo.

#### Step 3 · Анализ: Analyse

<img src="docs/screenshots/10-studio-analyze.png" width="820" alt="Studio step 3: analyse">

The more accurate `yolo11s-pose` model runs on every frame. You then get a **quality report**: person in frame %,
full body visible %, and whether a clear movement was found. If the clip is too poor to learn from, the Studio
asks you to record again. Otherwise the AI **proposes the reps**: the motion curve on the timeline with
dashed "AI" boxes. It also detects the main joint (e.g. *лакът* = elbow) and the camera angle.

#### Step 4 · Маркиране: Mark the reps

<img src="docs/screenshots/11-studio-mark.png" width="820" alt="Studio step 4: mark reps">

Check every rep. Each one has a **start**, a **peak** (top of the movement) and an **end**, and the thumbnails
under the video show those three frames.

- Drag the ◆/▲ handles on the timeline, or move the playhead and press `S` / `P` / `E` to set start / peak / end.
- `A` accepts all AI proposals and `N` adds a new rep at the playhead.
- Press `V` (or the ✗ button) to mark a half rep as **„не се брои“** (*doesn't count*). Negative examples
  teach the model how far you must go.
- The mouse wheel zooms the video. Drag a skeleton joint to correct a bad AI detection.
- `?` shows every shortcut.

#### Step 5 · Тест и запис: Test & save

<img src="docs/screenshots/12-studio-test.png" width="820" alt="Studio step 5: test and save">

Replay the clip with the **live HUD** and see whether the learned model counts every rep you marked
(*„Разпознати 4 от 4 повторения“* = 4 of 4 reps recognised). Then:

- set **„Колко строго да броя“** (*how strict counting is*), from *по-леко* (looser) to *по-строго* (stricter)
- enter the exercise name and the short label shown in the HUD
- save with `Ctrl+S`

The new exercise appears in the HUD menu under **„МОИ“** and in the library.

### 5. My exercises (library)

<img src="docs/screenshots/13-library.png" width="720" alt="My exercises library">

**„Моите упражнения“** lists every exercise you taught the app, with its thumbnail, rep count, camera angle
and date. **„Тренирай“** starts training with it. The **⋯** menu lets you rename it, re-mark it (opens the Studio
at step 4) or delete it. Deleted exercises go to a trash folder and can be restored by hand.
**„+ Ново упражнение“** opens the Studio.

---

## Keyboard shortcuts

**Live window**

| Key | Action |
|---|---|
| `1`–`9` | Switch exercise (`3`–`9` = your custom ones) |
| `Enter` / `Space` / `↓` | Open the exercise menu (`↑`/`↓` move, `Enter`/`Space` pick) |
| `R` | Reset the rep counter |
| `H` | Show / hide key hints |
| `Esc` | Close the menu, or quit training |

**Launcher, library and progress screens**: arrows move the focus, `Enter`/`Space` activate it, `Esc` goes back.
On the progress screen `↑`/`↓` pick an exercise, `←`/`→` switch the filter tabs and `Tab` reaches the sort menu.
Press `P` in the launcher to open progress.

**Exercise Studio**

| Key | Action |
|---|---|
| `Space` | Play / pause |
| `←` / `→` | Step one frame (`Shift` = one second) |
| `I` / `O` / `X` | Trim: set start / set end / cut the selection |
| `S` / `P` / `E` | Mark: set the rep's start / peak / end at the playhead |
| `N` / `A` / `V` | Mark: new rep / accept all AI proposals / toggle "doesn't count" |
| `Tab` / `Delete` | Mark: select the next rep / delete the selected rep |
| `?` | Show all Studio shortcuts |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+S` | Save the exercise |

---

## How scoring and XP work

- Each rep gets a **score of 0–100** and a label (*correct / acceptable / incorrect*) from its form checks:
  - **Squat**: depth (knee angle ≤ 105°), torso lean (≤ 45°), full lockout at the top (knee ≥ 160°, hip ≥ 150°).
  - **Push-up**: depth (elbow ≤ 95°), lockout (elbow ≥ 155°), straight body line (≤ 18° deviation).
  - **Custom exercises**: how closely the movement matches the reps you marked, at the strictness you chose.
  - Reps that are too fast (under ~0.4 s) or too slow (over 8 s) are flagged as invalid timing.
- **XP = score ÷ 10**, × 1.5 for a *correct* rep, so a perfect rep is worth **15 XP**. Invalid-timing reps give no XP.
- **Levels**: reaching level *L* needs `25 × L × (L − 1)` XP in total (L2 = 50, L5 = 500, L10 = 2 250, L20 = 9 500).
- **Ranks**: Beginner (1), Athlete (5), Pro (10), Legend (20).
- **Streak**: a day counts when you do at least 10 valid reps across all exercises.
- Thresholds live in [`config/squat_rules.py`](config/squat_rules.py), [`config/pushup_rules.py`](config/pushup_rules.py)
  and [`core/progression.py`](core/progression.py).

## Where your data lives

Everything is stored locally under `data/`. The folder is created on first run and is ignored by git.

| What | Where |
|---|---|
| Progress (XP, sessions, reps) | `data/progress.db` (SQLite) |
| Rep logs (CSV, one row per rep) | `data/logs/` |
| UI preferences (progress-screen sort order) | `data/ui_prefs.json` |
| Custom exercises | `data/exercises/<id>/`: `exercise.json`, `clip.mp4`, `keypoints.npz`, `thumb.jpg` |
| Unfinished Studio work | `data/exercises/_drafts/` (offered when the Studio opens) |
| Deleted exercises | `data/exercises/_trash/` (restore by moving the folder back) |

## Project structure

```
app.py                  Entry point: launcher, live/video training loop, window hand-over
config/                 Form thresholds for the built-in squat and push-up
core/
  pose_estimator.py     YOLO11 pose model (OpenVINO on Intel GPUs, PyTorch otherwise)
  joint_tracker.py      Per-joint visibility and confidence-aware smoothing
  smoother.py           One-Euro filter for jitter-free keypoints
  rep_counter.py        Phase state machine (top → descending → bottom → ascending)
  squat_analyzer.py     Squat form scoring
  pushup_analyzer.py    Push-up form scoring
  feedback.py           Turns analysis into live coaching cues
  progression.py        XP, levels, ranks and streak rules
  exercises.py          Registry of built-in and custom exercises
  custom/               Learned exercises: features, AI rep proposals, model fit, live counter
services/
  exercise_store.py     Custom exercises, drafts and trash on disk
  pose_batch.py         Whole-clip pose analysis for the Studio
  video_io.py           Camera access, recording and clip export
ui/
  hud.py                Live coaching HUD (drawn with OpenCV/Pillow)
  overlay.py            Skeleton drawing
  progress_view.py      Levels & progress window (Tkinter)
  library.py            My exercises window
  studio/               Exercise Studio: shell, timeline and the five steps
  strings*.py           All Bulgarian UI text
  theme.py              Design tokens (colours, sizes)
utils/
  progress_store.py     SQLite persistence for XP, records and streaks
  logger.py             CSV rep logger
tests/                  Self-checking test scripts
docs/screenshots/       Images used in this README
```

## Tests

The tests are plain scripts (no pytest needed). Run them from the project root:

```bash
python -m tests.test_custom_model     # learning algorithm on a synthetic squat clip → ALL OK
python -m tests.test_progress_store   # XP, levels, records and streak storage
python -m ui.hud_preview              # renders every HUD state to data/hud_preview/ for visual review
```

## Known limits

- Moves with **two different peaks per rep** (e.g. alternating left/right lunges) are learned as one generic
  "away from rest" movement. Marking each side as its own rep works.
- **Static holds** (plank) are not supported yet: nothing moves, so there is nothing to count.
- Train custom exercises from the **same camera angle** as the recording. The HUD shows the expected angle
  for 5 s when you select the exercise.
- Joint angles too small to be real (knee < 35°, elbow < 30°) still count as reps but can't set the
  "deepest" record.
