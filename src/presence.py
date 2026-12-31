"""How it shows what it's doing: the status line in the console (if there is one), the tray icon with its menu, and the face
window (face.py), which it opens.

Nothing in here needs assistant.py, which hands itself over when it starts this.
"""

import os
import sys
import threading
import time

import daylog
from models import CONTEXT_CHOICES, context_label, context_size, label, missing, same_model
from onscreen import THINKING
from phrases import count_label, counted
from wording import key_name, pretty_key

try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
    from trayicon import TrayIcon
except ImportError:
    pystray = None

try:
    from face import Face  # the animated face window (optional)
    from faces import FACES
except ImportError:
    Face = None


ICON_RATE = 10       # pictures a second, for a tray icon that moves
ICON_SETTLES = 1.5   # seconds it goes on moving after it's done


class Presence:
    """One animated console status line plus a colored tray icon."""

    FRAMES = "|/-\\"
    COLORS = {"idle": (128, 128, 128), "listening": (220, 50, 50), "thinking": (240, 170, 0),
              "speaking": (40, 170, 80), "dnd": (130, 80, 200)}

    def __init__(self, app, face=True, face_scale=1.0, face_settings=None):
        self.app = app
        self.lock = threading.Lock()
        self.label, self.t0 = None, 0.0
        self.state = "idle"
        self.icon = None
        self.icon_lock = threading.Lock()   # one change of the icon at a time
        self.moving = threading.Event()     # set while the icon moves
        self.changed = 0.0                  # when the state last changed
        self.waiting = 0    # suggested tasks that wait for your decision
        name = app.name
        key = pretty_key(app.args.ask_key)
        self.face = Face(face_scale, on_error=self.note, on_ask=app.on_ask, on_bar_quiet=app.stop_speaking,
                         on_bar_cancel=app.on_bar_cancel, on_bar_mic=app.on_bar_mic, on_bar_open=app.on_bar_open, on_bar_close=app.on_bar_close,
                         on_bar_reads=app.on_bar_reads, bar_reads=app.bar_reads, on_bar_room=app.on_bar_room,
                         on_bar_email=app.on_bar_email,
                         on_bar_skills=app.on_bar_skills,
                         on_bar_overview=app.on_bar_overview, on_bar_track=app.on_bar_track,
                         on_bar_talk=app.on_bar_talk,
                         camera_index=app.args.camera,
                         settings_path=face_settings, name=name,
                         ask_key_label=key, on_ask_menu=app.open_to_ask, on_visible=self._face_changed,
                         hide_from_capture=app.args.screen) if (face and Face is not None) else None
        threading.Thread(target=self._spin, daemon=True).start()
        if pystray is not None:
            line = pystray.Menu.SEPARATOR
            menu = pystray.Menu(
                # not in the menu: what a left click on the icon does, the same as clicking the face
                pystray.MenuItem("Open / close the quick bar", lambda: self.face and self.face.toggle_bar(),
                                 default=True, visible=False),
                pystray.MenuItem(f"Ask {name}" + (f" ({key})" if key else ""), lambda: app.open_to_ask(),
                                 visible=self.face is not None),
                pystray.MenuItem("Overview: tasks, reminders, jobs, goals, memory", lambda: self.face.open_overview(),
                                 visible=self.face is not None),
                line,  # what it listens to and gets to see
                pystray.MenuItem("Hands-free: listen for my reply after speaking", lambda: app.toggle_hands_free(),
                                 checked=lambda _: app.hands_free),
                pystray.MenuItem("Send my screen when I talk", lambda: app.toggle_screen(),
                                 checked=lambda _: app.screen_on),
                pystray.MenuItem("Do not disturb", lambda: app.toggle_dnd(), checked=lambda _: app.dnd),
                pystray.MenuItem(lambda _: f"Dictate into any app (hold {key_name(app.args.dictate_key)})", lambda: app.toggle_dictation(),
                                 checked=lambda _: bool(app.dictation and app.dictation.on), visible=lambda _: app.dictation is not None),
                pystray.MenuItem("Copy my last dictation", lambda: app.dictation.copy_last(),
                                 visible=lambda _: bool(app.dictation and app.dictation.last)),
                pystray.MenuItem(lambda _: f"Read selected text aloud (press {app.reader.key if app.reader else ''} twice)", lambda: app.toggle_reader(),
                                 checked=lambda _: bool(app.reader and app.reader.on), visible=lambda _: app.reader is not None),
                line,  # what you see of it
                pystray.MenuItem("Show face", lambda: self.face.toggle(),
                                 checked=lambda _: bool(self.face and self.face.visible),
                                 visible=self.face is not None),
                pystray.MenuItem(lambda _: f"Face: {FACES[self.face.picked].title}", pystray.Menu(self._face_items),
                                 visible=self.face is not None),
                pystray.MenuItem("Show what you both say (speech bubble)", lambda: app.toggle_bubble(),
                                 checked=lambda _: app.bubble_on, visible=self.face is not None),
                pystray.MenuItem("Suggest what to ask next", lambda: app.toggle_suggestions(),
                                 checked=lambda _: app.suggest_on, visible=self.face is not None),
                pystray.MenuItem("Copy replies to the clipboard", lambda: app.toggle_copy(),
                                 checked=lambda _: app.copy_on),
                line,
                pystray.MenuItem(lambda _: f"Model: {app.args.model}", pystray.Menu(self._model_items)),
                pystray.MenuItem(lambda _: f"Context window: {context_label(context_size(app.args.model))}",
                                 pystray.Menu(self._context_items), enabled=app.args.stt != "ollama"),
                pystray.MenuItem(lambda _: self._folders_label(), pystray.Menu(self._folder_items)),
                pystray.MenuItem(f"Open {name}'s folder", lambda: os.startfile(app.home.root)),
                pystray.MenuItem("Open today's log", lambda: os.startfile(daylog.log.path),
                                 visible=lambda _: bool(daylog.log and daylog.log.path)),
                line,
                pystray.MenuItem(f"Quit {name}", lambda: app.quit()),
            )
            self.icon = TrayIcon("assistant", self._image("idle"), name, menu)
            self.icon.run_detached()
            if self.face:
                threading.Thread(target=self._animate, daemon=True).start()

    def _face_changed(self):
        """The face was shown, hidden or changed for another."""
        self.refresh_menu()
        self._update_icon()

    def _shown(self):
        """The state that the icon and the face show."""
        return "dnd" if (self.app.dnd and self.state == "idle") else self.state

    def _animate(self):
        """Moves the tray icon while it's busy, if the face has a small version. It stands still otherwise."""
        while True:
            self.moving.wait()
            time.sleep(1 / ICON_RATE)
            if self._shown() in ("idle", "dnd") and time.monotonic() - self.changed > ICON_SETTLES:
                self.moving.clear()
            try:
                with self.icon_lock:
                    picture = self._small_face(self._shown())
                    if picture:
                        self.icon.icon = picture
                    else:
                        self.moving.clear()
            except Exception as e:  # (the icon is gone, for example: it isn't worth more than a line in the log)
                self.moving.clear()
                self.note(f"[tray] {type(e).__name__}: {e}")

    def _face_items(self):
        """The faces it can have. Picking one also shows it."""
        def item(name, title):
            return pystray.MenuItem(title, lambda: self.face.pick(name), radio=True, checked=lambda _: self.face.picked == name)
        return [item(name, face.title) for name, face in FACES.items()]

    def _model_items(self):
        """The tray's list of models, made again each time the menu is refreshed."""
        def item(model):
            name = model["name"]
            return pystray.MenuItem(label(model), lambda: self.app.pick_model(name), radio=True,
                                    checked=lambda _: same_model(name, self.app.args.model))
        models = self.app.models.found
        if not models:
            return [pystray.MenuItem("Ollama has no models yet" if models == [] else "Waiting for Ollama...",
                                     None, enabled=False)]
        # the ones that can do all the assistant needs come first
        return [*(item(m) for m in models if not missing(m)), pystray.Menu.SEPARATOR,
                *(item(m) for m in models if missing(m))]

    def _context_items(self):
        """How much the model in use can read at once; not more than it was made for."""
        def item(size):
            return pystray.MenuItem(context_label(size), lambda: self.app.pick_context(size), radio=True,
                                    checked=lambda _: context_size(self.app.args.model) == size)
        most = (self.app.models.get(self.app.args.model) or {}).get("most")
        return [item(size) for size in (None, *CONTEXT_CHOICES) if not size or not most or size <= most]

    def _folders_label(self):
        folders = self.app.filing.folders if self.app.filing else []
        return "Folders I can manage: " + (os.path.basename(folders[0]) if len(folders) == 1 else str(len(folders) or "none"))

    def _folder_items(self):
        """The folders it may work in, each with what you can do with it, made again when the menu is refreshed."""
        def item(path):
            return pystray.MenuItem(path, pystray.Menu(pystray.MenuItem("Open it", lambda: os.startfile(path)),
                                                       pystray.MenuItem("Stop managing it", lambda: self.app.drop_folder(path))))
        folders = self.app.filing.folders if self.app.filing else []
        return [pystray.MenuItem("Add a folder\u2026", lambda: self.app.pick_folder()), *([pystray.Menu.SEPARATOR] if folders else []), *map(item, folders)]

    def refresh_menu(self):
        """Re-read the tray menu's labels, ticks and hidden items (after something changed)."""
        if self.icon is not None:
            try:
                self.icon.update_menu()
            except Exception:
                pass

    def _small_face(self, state):
        picture = self.face.tray_picture(state, 64) if self.face else None
        return self._with_count(picture) if picture else None

    def _image(self, state):
        small = self._small_face(state)
        if small:
            return small
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(img).ellipse((6, 6, 58, 58), fill=self.COLORS[state] + (255,))
        return self._with_count(img)

    def _with_count(self, img):
        draw = ImageDraw.Draw(img)
        if self.waiting:  # a count in the corner, large enough to read at 16 pixels
            draw.ellipse((22, 22, 63, 63), fill=(255, 200, 100, 255), outline=(16, 19, 26, 255), width=3)
            try:
                draw.text((43, 43), count_label(self.waiting), fill=(16, 19, 26, 255), font=ImageFont.load_default(32 if self.waiting < 10 else 25), anchor="mm")
            except (TypeError, ValueError, OSError):
                pass  # an older Pillow can't write that large: then it's a dot
        return img

    def set_waiting(self, count):
        """How many suggested tasks wait for you: on the tray icon and on the overview's icon."""
        if count == self.waiting:
            return
        self.waiting = count
        self._update_icon()
        if self.face:
            self.face.bar_waiting(count)

    def set(self, state, label=None):
        """state: idle/listening/thinking/speaking. label: text for the spinner (None = no spinner).
        "thinking" is any kind of being busy; the label THINKING says that the model really thinks."""
        with self.lock:
            if self.label:
                self._clear()
            self.state, self.label, self.t0 = state, label, time.time()
        self._update_icon()

    def show_state(self):
        """What the tray icon says about the state has changed, not the state itself."""
        self._update_icon()

    def _update_icon(self):
        shown = self._shown()
        if self.face:
            self.face.set_state(shown)
        if self.icon:
            with self.icon_lock:
                self.icon.icon = self._image(shown)
            self.changed = time.monotonic()
            self.moving.set()
            self.icon.title = f"{self.app.name} - " + (
                "do not disturb" if shown == "dnd" else
                "working" if shown == "thinking" and self.label != THINKING else
                f"quiet while {self.app.in_call} uses the microphone" if shown == "idle" and self.app.in_call else shown) + (
                f", {counted(self.waiting, 'suggested task')}" if self.waiting else "")

    def react(self, name):
        """A short facial expression: 'happy', 'confused' or 'wake'."""
        if self.face:
            self.face.react(name)

    def mic_level(self, rms):
        if self.face:
            self.face.mic_level(rms)

    def note(self, msg, end="\n"):
        with self.lock:
            if self.label:
                self._clear()
            print(msg, end=end, flush=True)

    @staticmethod
    def _clear():
        if not sys.stdout.isatty():
            return  # no status line in the log
        sys.stdout.write("\r" + " " * 46 + "\r")
        sys.stdout.flush()

    def _spin(self):
        i = 0
        while True:
            with self.lock:
                if self.label and sys.stdout.isatty():
                    sys.stdout.write(f"\r{self.FRAMES[i % 4]} {self.label}... {time.time() - self.t0:.0f}s   ")
                    sys.stdout.flush()
                    i += 1
            time.sleep(0.15)

    def stop(self):
        if self.face:
            self.face.close()
        if self.icon:
            self.icon.stop()
