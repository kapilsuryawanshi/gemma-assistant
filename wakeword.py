"""The wake word ("Hey Jarvis"): finds or downloads its model files, and listens for it all the time.

Nothing in here needs assistant.py, which hands itself over when it starts this.
"""

import os
import re
import shutil
import threading
import time
from pathlib import Path

import requests
import sounddevice as sd

from audio import MIC_RATE, capture_speech

WAKE_FRAME = 1280             # openWakeWord listens in 80 ms pieces of 16 kHz audio
WAKE_LISTEN_SECONDS = 5       # after the wake word, how long it waits for you to start talking
WAKE_COOLDOWN = 1.5           # seconds after a wake-up before the wake word can fire again
WAKE_FOLDER = "wakewords"     # the wake word model files, next to this script
# openWakeWord 0.6 no longer ships any model files; the ready-made ones are release files of v0.5.1
WAKE_MODEL_URL = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/{}"
WAKE_FEATURE_FILES = ("melspectrogram.onnx", "embedding_model.onnx")  # shared by every wake word


class WakeWord:
    """Listens for the wake word ("Hey Jarvis") with openWakeWord, on the CPU.

    It listens only while nothing else is going on: never while you hold Right Ctrl, while the
    assistant is thinking or speaking (so it can't wake itself up), or while a request is queued.
    When the wake word is heard, it records what you say next on the same mic stream (nothing
    between the wake word and your request is lost) until you pause, then hands it on exactly
    like a Right Ctrl recording.

    spec: the name of one of openWakeWord's ready-made models ('hey_jarvis', 'alexa',
    'hey_mycroft', 'hey_rhasspy'), or the path to your own trained .onnx model.

    The model files live in the 'wakewords' folder next to this script. Ready-made ones (and the
    two shared feature models every wake word needs) are downloaded there on first use, about
    2 MB in all; after that everything works offline. To install them by hand, download
    melspectrogram.onnx, embedding_model.onnx and hey_jarvis_v0.1.onnx from openWakeWord's
    v0.5.1 release on GitHub into that folder.
    """

    def __init__(self, app, spec, threshold=0.5, mic=None, folder=None, debug=False):
        from openwakeword.model import Model  # ImportError: the caller explains how to install it
        self.app, self.threshold, self.mic, self.debug = app, threshold, mic, debug
        self.enabled = True
        self.abort = threading.Event()   # set when Right Ctrl takes over during a wake recording
        self.quiet_until = 0.0
        self.folder = Path(folder or Path(__file__).resolve().parent / WAKE_FOLDER)
        path = Path(spec)
        if path.suffix.lower() == ".onnx":   # your own model
            for candidate in (path, Path(__file__).resolve().parent / path, self.folder / path.name):
                if candidate.is_file():
                    path = candidate
                    break
            else:
                raise FileNotFoundError(f"wake word model not found: {spec} (put it in {self.folder})")
        elif path.suffix:
            raise ValueError(f"use an .onnx wake word model ({spec} isn't one)")
        else:                                # a ready-made one: hey_jarvis -> hey_jarvis_v0.1.onnx
            path = self.folder / f"{spec.lower().replace(' ', '_')}_v0.1.onnx"
        self._fetch([path.name] if path.parent == self.folder and not path.is_file() else [])
        self._fetch(WAKE_FEATURE_FILES)
        melspec, embedding = (str(self.folder / f) for f in WAKE_FEATURE_FILES)
        try:
            self.model = Model(wakeword_models=[str(path)], inference_framework="onnx",
                               melspec_model_path=melspec, embedding_model_path=embedding)
        except TypeError:
            # an older openWakeWord that only looks in its own package folder: put copies there
            import openwakeword
            pkg = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
            pkg.mkdir(parents=True, exist_ok=True)
            for f in WAKE_FEATURE_FILES:
                shutil.copy(self.folder / f, pkg / f)
            self.model = Model(wakeword_models=[str(path)], inference_framework="onnx")
        self.model_path = path
        # 'hey_jarvis_v0.1' -> 'Hey Jarvis' (for messages and the tray menu)
        self.phrase = re.sub(r"_v\d[\w.]*$", "", path.stem).replace("_", " ").strip().title() or "the wake word"
        threading.Thread(target=self._loop, daemon=True).start()

    def _fetch(self, names):
        """Download the named model files into the wakewords folder, if they aren't there yet."""
        self.folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            target = self.folder / name
            if target.is_file() and target.stat().st_size > 1000:
                continue
            url = WAKE_MODEL_URL.format(name)
            self.app.presence.note(f"[wake] downloading {name} (first run only)...")
            try:
                r = requests.get(url, timeout=60)
                r.raise_for_status()
            except Exception as e:
                raise RuntimeError(f"couldn't download {url} ({e}). Download it in a browser and save "
                                   f"it in {self.folder}") from e
            if len(r.content) < 1000:
                raise RuntimeError(f"{url} didn't return a model file. Download it in a browser and "
                                   f"save it in {self.folder}")
            tmp = target.with_name(target.name + ".part")
            tmp.write_bytes(r.content)
            os.replace(tmp, target)

    def _paused(self):
        a = self.app
        ptt = getattr(a, "ptt", None)
        return (not self.enabled or not a.running or a.busy.is_set() or a.talking.is_set()
                or not a.jobs.empty() or (ptt is not None and ptt.down))

    @staticmethod
    def _close(stream):
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass

    def _loop(self):
        stream, failed_at = None, 0.0
        peak, shown_at = 0.0, 0.0          # for --wake-debug
        while self.app.running:
            if self._paused() or time.time() - failed_at < 10:
                if stream is not None:
                    self._close(stream)  # the mic is free for push-to-talk and follow-ups
                    stream = None
                time.sleep(0.1)
                continue
            if stream is None:
                try:
                    stream = sd.InputStream(samplerate=MIC_RATE, channels=1, dtype="int16",
                                            blocksize=WAKE_FRAME, device=self.mic)
                    stream.start()
                except Exception as e:
                    self.app.presence.note(f"[wake] couldn't open the microphone: {e}")
                    stream, failed_at = None, time.time()
                    continue
                self.model.reset()
                # the model needs a moment of fresh audio before its scores mean anything
                self.quiet_until = max(self.quiet_until, time.time() + 0.6)
            try:
                data, _overflow = stream.read(WAKE_FRAME)
                scores = self.model.predict(data[:, 0])
            except Exception as e:
                self.app.presence.note(f"[wake] {e}")
                self._close(stream)
                stream, failed_at = None, time.time()
                continue
            score = max(scores.values(), default=0.0)
            if self.debug:  # --wake-debug: the highest score of each second, to tune the threshold
                peak = max(peak, score)
                if time.time() - shown_at >= 1.0:
                    self.app.presence.note(f"[wake] score {peak:.2f}" +
                                           ("  <-- would wake" if peak >= self.threshold else ""))
                    shown_at, peak = time.time(), 0.0
            if score < self.threshold or time.time() < self.quiet_until:
                continue
            self.app.presence.note(f'[wake] heard "{self.phrase}" ({score:.2f})')
            try:
                self._capture(stream)
            except Exception as e:
                self.app.presence.note(f"[wake] {e}")
                self.app.drop_words()
                self.app.presence.set("idle")
            self.model.reset()
            self.quiet_until = time.time() + WAKE_COOLDOWN
        if stream is not None:
            self._close(stream)

    def _capture(self, stream):
        a = self.app
        self.abort.clear()
        a.wake_listening.set()
        frames = []  # filled while you talk, so your words can be shown meanwhile
        try:
            a.on_wake(frames)
            audio = capture_speech(stream.read, WAKE_LISTEN_SECONDS, self.abort,
                                   level_cb=a.presence.mic_level, frames=frames)
        finally:
            a.wake_listening.clear()
        if self.abort.is_set():
            return  # Right Ctrl went down: push-to-talk has it now
        a.on_wake_end(audio)
