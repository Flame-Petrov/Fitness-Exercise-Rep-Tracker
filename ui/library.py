"""LibraryWindow: "Моите упражнения" — train, rename, re-mark or delete custom exercises (spec §7)."""
import tkinter as tk
from datetime import datetime
from typing import Optional

from PIL import Image, ImageTk

from core.exercises import BUILTIN_NAMES
from ui import theme
from ui.strings_studio import S
from ui.studio.widgets import FONTS, Button, ScrollPanel, ask_text, label
from ui.tk_common import _apply_dark_title_bar, _rounded_rect, enable_keyboard_nav, focus_widget

CARD_W, CARD_H, THUMB_H, GAP, COLUMNS = 280, 258, 158, 16, 3


def _date_text(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
        return f"{d.day} {S['months'][d.month - 1]} {d.year}"
    except ValueError:
        return iso[:10]


class LibraryWindow:
    def __init__(self, exercise_store):
        self.store = exercise_store
        self.result = None      # ("studio", None) | ("edit", id) | ("train", key) | None
        self._photos = []
        self._confirm_id: Optional[str] = None
        self._focus_id: Optional[str] = None   # card whose button gets keyboard focus after a refresh
        self._card_buttons = {}
        self._toast_job = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(S["lib.window_title"])
        self.root.configure(bg=theme.APP_BG)
        self.root.minsize(960, 640)
        w, h = 960, 640
        x = max(0, (self.root.winfo_screenwidth() - w) // 2)
        y = max(0, (self.root.winfo_screenheight() - h) // 3)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.bind("<Escape>", lambda e: self.close())
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        enable_keyboard_nav(self.root)

        header = tk.Frame(self.root, bg=theme.APP_BG, height=64)
        header.pack(fill="x")
        header.pack_propagate(False)
        Button(header, S["lib.back"], self.close, kind="ghost", height=36, padx=12).pack(side="left", padx=(16, 0))
        label(header, S["lib.title"], "title").pack(side="left", padx=(12, 0))
        self.new_button = Button(header, S["lib.new"], lambda: self._finish(("studio", None)), kind="primary",
                                 height=38)
        self.new_button.pack(side="right", padx=24)
        self.grid_panel = ScrollPanel(self.root, theme.APP_BG)
        self.grid_panel.pack(fill="both", expand=True, padx=24, pady=(4, 16))
        self.toast = tk.Label(self.root, text="", font=FONTS["label"], bg=theme.PANEL_HOVER, fg=theme.STUDIO_TEXT,
                              padx=16, pady=8)
        self.refresh()

    def run(self):
        self.root.update_idletasks()
        _apply_dark_title_bar(self.root)
        self.root.deiconify()
        self.root.focus_force()
        self._focus_card()
        self.root.mainloop()
        return self.result

    def close(self):
        self.root.destroy()

    def _finish(self, result):
        self.result = result
        self.root.destroy()

    # ------------------------------------------------------------ grid
    def refresh(self):
        self.grid_panel.clear()
        self._photos = []
        self._card_buttons = {}
        exercises = self.store.list()
        if not exercises:
            self._empty_state()
        else:
            grid = tk.Frame(self.grid_panel.inner, bg=theme.APP_BG)
            grid.pack(anchor="nw")
            for i, exercise in enumerate(exercises):
                self._card(grid, exercise).grid(row=i // COLUMNS, column=i % COLUMNS, padx=(0, GAP), pady=(0, GAP))
        # arrows / Enter work right away: focus the card just acted on, else the first one
        self.root.after_idle(self._focus_card)

    def _focus_card(self):
        buttons = list(self._card_buttons.values())
        target = self._card_buttons.get(self._focus_id) or (buttons[0] if buttons else self.new_button)
        if target.winfo_exists():
            focus_widget(target)

    def _empty_state(self):
        card = tk.Canvas(self.grid_panel.inner, width=520, height=220, bg=theme.APP_BG, highlightthickness=0)
        card.pack(pady=80)
        _rounded_rect(card, 1, 1, 519, 219, 14, fill=theme.PANEL, outline=theme.LINE)
        card.create_text(260, 60, text=S["lib.empty_title"], font=FONTS["subtitle"], fill=theme.STUDIO_TEXT)
        card.create_text(260, 98, text=S["lib.empty_body"], font=FONTS["body"], fill=theme.STUDIO_MUTED,
                         width=440, justify="center")
        button = Button(card, S["lib.empty_action"], lambda: self._finish(("studio", None)), kind="primary",
                        bg=theme.PANEL)
        card.create_window(260, 166, window=button)
        self._card_buttons[None] = button

    def _thumb(self, exercise):
        path = exercise.folder / "thumb.jpg"
        if not path.exists():
            return None
        image = Image.open(path).convert("RGB")
        scale = max(CARD_W / image.width, THUMB_H / image.height)
        image = image.resize((int(image.width * scale) + 1, int(image.height * scale) + 1))
        x0, y0 = (image.width - CARD_W) // 2, (image.height - THUMB_H) // 2
        photo = ImageTk.PhotoImage(image.crop((x0, y0, x0 + CARD_W, y0 + THUMB_H)))
        self._photos.append(photo)
        return photo

    def _card(self, parent, exercise):
        card = tk.Canvas(parent, width=CARD_W, height=CARD_H, bg=theme.APP_BG, highlightthickness=0)
        _rounded_rect(card, 1, 1, CARD_W - 1, CARD_H - 1, 14, fill=theme.PANEL, outline=theme.LINE)
        photo = self._thumb(exercise)
        if photo is not None:
            card.create_image(1, 1, anchor="nw", image=photo)
        else:
            card.create_rectangle(1, 1, CARD_W - 1, THUMB_H, fill=theme.APP_BG, outline="")
        card.create_text(14, THUMB_H + 22, text=exercise.name, anchor="w", font=("Segoe UI Semibold", 14),
                         fill=theme.STUDIO_TEXT)
        meta = S["lib.meta"].format(reps=exercise.valid_rep_count, view=S["view_names"].get(exercise.camera_view, ""),
                                    date=_date_text(exercise.created_at))
        card.create_text(14, THUMB_H + 46, text=meta, anchor="w", font=FONTS["body_small"], fill=theme.STUDIO_MUTED)

        y = CARD_H - 24
        if self._confirm_id == exercise.id:
            card.create_text(14, y, text=S["lib.delete_confirm"].format(name=exercise.name), anchor="w",
                             font=FONTS["body_small"], fill=theme.STUDIO_TEXT, width=120)
            yes = Button(card, S["lib.delete"], lambda: self._delete(exercise), kind="destructive", height=30,
                         padx=10, bg=theme.PANEL)
            no = Button(card, S["lib.cancel"], lambda: self._set_confirm(None), kind="secondary", height=30,
                        padx=10, bg=theme.PANEL)
            card.create_window(CARD_W - 12, y, window=no, anchor="e")
            card.create_window(CARD_W - 20 - int(no["width"]), y, window=yes, anchor="e")
            self._card_buttons[exercise.id] = no   # the safe choice
        else:
            train = Button(card, S["lib.train"], lambda: self._finish(("train", exercise.key)), kind="primary",
                           height=32, padx=16, bg=theme.PANEL)
            card.create_window(14, y, window=train, anchor="w")
            self._card_buttons[exercise.id] = train
            more = Button(card, "•••", None, kind="secondary", height=32, padx=12, bg=theme.PANEL)
            more.set_command(lambda b=more: self._menu(exercise, b))
            card.create_window(CARD_W - 14, y, window=more, anchor="e")
        return card

    # ------------------------------------------------------------ actions
    def _menu(self, exercise, anchor_widget):
        menu = tk.Menu(self.root, tearoff=0, bg=theme.PANEL, fg=theme.STUDIO_TEXT,
                       activebackground=theme.PANEL_HOVER, activeforeground=theme.STUDIO_TEXT)
        menu.add_command(label=S["lib.rename"], command=lambda: self._rename(exercise))
        menu.add_command(label=S["lib.edit_marks"], command=lambda: self._finish(("edit", exercise.id)))
        menu.add_separator()
        menu.add_command(label=S["lib.delete"], command=lambda: self._set_confirm(exercise.id))
        menu.tk_popup(anchor_widget.winfo_rootx(), anchor_widget.winfo_rooty() + anchor_widget.winfo_height())

    def _rename(self, exercise):
        def validate(values):
            name = values[0].strip()
            if not (2 <= len(name) <= 32):
                return S["test.name_len"]
            if self.store.name_taken(name, ignore_id=exercise.id, builtin_names=BUILTIN_NAMES):
                return S["test.name_taken"]
            return None

        values = ask_text(self.root, S["lib.rename_title"],
                          [(S["test.name"], exercise.name), (S["test.short"], exercise.short_label)],
                          S["lib.rename_save"], S["lib.cancel"], validate)
        if values:
            name = values[0].strip()
            self.store.rename(exercise.id, name, (values[1].strip() or name.upper())[:14])
            self._focus_id = exercise.id
            self.refresh()

    def _set_confirm(self, exercise_id):
        if exercise_id is not None or self._confirm_id is not None:
            self._focus_id = exercise_id or self._confirm_id
        self._confirm_id = exercise_id
        self.refresh()

    def _delete(self, exercise):
        self.store.delete(exercise.id)
        self._confirm_id = None
        self.refresh()
        self._show_toast(S["lib.deleted"])

    def _show_toast(self, text):
        if self._toast_job:
            self.root.after_cancel(self._toast_job)
        self.toast.configure(text=text)
        self.toast.place(relx=0.5, rely=1.0, anchor="s", y=-24)
        self._toast_job = self.root.after(2500, self.toast.place_forget)


def run_library(exercise_store):
    return LibraryWindow(exercise_store).run()
