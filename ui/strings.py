"""All user-facing HUD copy in one place (Bulgarian)."""

STRINGS = {
    "exercise": {"squat": "Клек", "pushup": "Лицеви опори"},   # selector shows .upper()
    "exercise_keys": {"squat": "1", "pushup": "2"},
    "phase": {"top": "Горе", "descending": "Надолу", "bottom": "Долу", "ascending": "Нагоре"},
    "reps_caption": "ПОВТОРЕНИЯ",
    "depth_caption": "ДЪЛБОЧИНА",
    "live": "НА ЖИВО",
    "video": "ВИДЕО",
    "hints": [("1", "Клек"), ("2", "Лицеви опори"), ("Enter", "Меню"), ("R", "Нулиране"), ("Esc", "Изход")],
    "rep_label": {"correct": "Добро", "acceptable": "Приемливо", "incorrect": "Неправилно"},
    "points": "т.",
    "no_person_live": ("Застани пред камерата", "Цялото тяло трябва да се вижда в кадъра"),
    "no_person_video": ("Не се вижда човек", "Анализът продължава, когато някой се появи в кадъра"),
    "window_title": "Fitness Coach · {exercise}",
    # Progression
    "rank": {"beginner": "Начинаещ", "athlete": "Атлет", "pro": "Про", "legend": "Легенда"},
    "level_panel": "НИВО {level}",
    "xp_gain": "+{xp} XP",
    "new_record": "НОВ РЕКОРД!",
    "records": {
        "most_reps": "Най-много повторения: {value}",
        "deepest": {"squat": "Най-дълбок клек: {value}°", "pushup": "Най-ниска лицева опора: {value}°"},
        "best_avg": "Най-добър среден резултат: {value} т.",
        "perfect_run": "Най-дълга серия перфектни: {value}",
        "best_range": "Най-голям обхват: {value} %",
    },
    "menu_custom": "МОИ",
    "gauge_custom": "ДВИЖЕНИЕ",
    "camera_hint": {"side": "Камера: отстрани", "front": "Камера: отпред"},
    "switched_to": "Превключено на {name}",
    "launcher_streak": "дни поред",
    "launcher_level": "Ниво {level}",
    "launcher_xp": "{done} / {total} XP",
}


MONTHS = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"]

# "Нива и прогрес" screen and its launcher entry points
PROGRESS = {
    "button": "Нива и прогрес",
    "library_button": "Моите упражнения ({n})",
    "footer_hint": "Стрелки + Enter — избор · P — прогрес · Esc — изход",
    "teach_card": "Научи ново упражнение",
    "window_title": "Fitness Coach · Нива и прогрес",
    "title": "Нива и прогрес",
    "back": "‹ Към менюто",
    "sum.xp": "ОБЩО XP",
    "sum.valid": "ПРАВИЛНИ ПОВТОРЕНИЯ",
    "sum.best": "НАЙ-ВИСОКО НИВО",
    "sum.days": "ТРЕНИРОВЪЧНИ ДНИ",
    "sum.valid_of": "от {n}",
    "sum.days_ctx": "последните 30 дни",
    "filter.all": "Всички {n}",
    "filter.builtin": "Вградени {n}",
    "filter.custom": "Мои {n}",
    "sort": "Подреди: {by}",
    "sort.level": "Ниво",
    "sort.recent": "Последно тренирани",
    "sort.name": "Име",
    "sort.recent_short": "Последно",   # in the toolbar label, where the full text doesn't fit
    "row.xp": "{done} / {total} XP · още {left} XP",
    "never": "Още не е тренирано",
    "kind.builtin": "Вградено · от {date}",
    "kind.custom": "Мое упражнение · от {date}",
    "kind.builtin_new": "Вградено",
    "kind.custom_new": "Мое упражнение",
    "to_next": "{done} / {total} XP до ниво {next}",
    "perfect_reps": "≈ {k} перфектни повторения",
    "perfect_rep": "≈ 1 перфектно повторение",
    "train": "Тренирай",
    "ladder": "СТЪПКИ",
    "to_rank": "До {rank}: още {levels} нива · ≈ {xp} XP",
    "to_rank_one": "До {rank}: още 1 ниво · ≈ {xp} XP",
    "max_rank": "Достигна най-високия ранг",
    "rank_level": "ниво {n}",
    "stat.reps": "ПОВТОРЕНИЯ",
    "stat.valid": "ПРАВИЛНИ",
    "stat.avg": "СРЕДЕН РЕЗУЛТАТ",
    "stat.last": "ПОСЛЕДНО",
    "chart.xp": "XP ПО ТРЕНИРОВЪЧНИ ДНИ",
    "chart.single_day": "Тренирай още дни, за да видиш развитието",
    "tooltip.day": "{date} · {xp} XP · {reps} повторения · {valid} правилни",
    "tooltip.quality": "{label}: {n} ({pct} %)",
    "quality": "КАЧЕСТВО НА ПОВТОРЕНИЯТА",
    "errors": "НАЙ-ЧЕСТИ ГРЕШКИ",
    "no_errors": "Без чести грешки 👏",
    "records": "РЕКОРДИ",
    "no_record": "—",
    "best_avg_hint": "след първата серия от {n}+ повторения",
    "empty": "Още не си тренирал това упражнение",
    "empty_list": "Няма упражнения в този филтър",
}

RELATIVE_DAYS = {
    "today": "днес", "yesterday": "вчера", "days": "преди {n} дни",
    "month": "преди 1 месец", "months": "преди {n} месеца",
}

ERROR_LABELS = {
    "insufficient_depth": "Недостатъчна дълбочина",
    "torso_lean": "Наклон на торса",
    "incomplete_lockout": "Непълно изправяне",
    "invalid_rep_timing": "Неравномерно темпо",
    "low_confidence": "Не се виждаш добре в кадъра",
    "body_line_break": "Счупена линия на тялото",
    "insufficient_range": "Непълен обхват",
}
FORM_ERROR_LABEL = "Форма: {joint}"

RECORD_CAPTIONS = {
    "most_reps": "Най-много повторения в серия",
    "perfect_run": "Най-дълга серия перфектни",
    "best_avg": "Най-добър среден резултат",
    "deepest": {"squat": "Най-дълбок клек", "pushup": "Най-ниска лицева опора"},
    "best_range": "Най-голям обхват",
}


def record_text(kind: str, value, exercise: str) -> str:
    template = STRINGS["records"][kind]
    if isinstance(template, dict):
        template = template[exercise]
    return template.format(value=value)


def record_caption(kind: str, exercise: str) -> str:
    caption = RECORD_CAPTIONS[kind]
    return caption[exercise] if isinstance(caption, dict) else caption


def error_label(code: str) -> str:
    """Rep error code → Bulgarian label; "form:<joint>" uses the custom-exercise joint names."""
    if code.startswith("form:"):
        from core.custom.features import FEATURE_LABELS_BG
        feature = code.split(":")[1]
        joint = FEATURE_LABELS_BG.get(feature) or FEATURE_LABELS_BG.get(f"{feature}_lo") or feature
        return FORM_ERROR_LABEL.format(joint=joint)
    return ERROR_LABELS.get(code, code)


def format_xp(xp: float) -> str:
    return f"{xp:.0f}" if float(xp).is_integer() else f"{xp:.1f}"


def format_int(n: float) -> str:
    """1495 → "1 495" (thin-space thousands separator); halves round up (450.5 → 451)."""
    value = int(abs(n) + 0.5) * (-1 if n < 0 else 1)
    return f"{value:,}".replace(",", " ")


def format_date(day, with_year: bool = True) -> str:
    """date / datetime → "16 окт 2026" (or "16 окт"). Not via locale: it's unreliable on Windows."""
    text = f"{day.day} {MONTHS[day.month - 1]}"
    return f"{text} {day.year}" if with_year else text


def relative_day(day, today) -> str:
    days = (today - day).days
    if days <= 0:
        return RELATIVE_DAYS["today"]
    if days == 1:
        return RELATIVE_DAYS["yesterday"]
    if days < 30:
        return RELATIVE_DAYS["days"].format(n=days)
    months = days // 30
    return RELATIVE_DAYS["month"] if months == 1 else RELATIVE_DAYS["months"].format(n=months)
