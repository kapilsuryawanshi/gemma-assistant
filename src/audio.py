"""Sound in and out: the beeps, speech-to-text, the Piper voice, holding Right Ctrl to talk, and
listening for a reply without holding anything. The wake word has its own file, wakeword.py.

Nothing in here needs assistant.py.
"""

import collections
import io
import json
import queue
import re
import threading
import time
import wave

import numpy as np
import requests
import sounddevice as sd
from piper import PiperVoice
from pynput import keyboard

from ollama_client import OLLAMA
from streams import close_stream, open_stream
from wording import clean_for_speech

try:
    import winsound
except ImportError:
    winsound = None

MIC_RATE = 16000              # the speech models expect 16 kHz mono
BLOCK_MS = 30
# Speech can be as long as you like (longspeech.py splits it for the engine). These only stop a recording that
# nobody ends: a key that seems to stay down, or a room too noisy to hear that you're done.
MAX_HOLD_SECONDS = 60 * 60    # holding Right Ctrl or the mic icon
MAX_REPLY_SECONDS = 5 * 60    # hands-free, which a pause normally ends
PLAY_PIECE = 0.05             # seconds of voice handed over at a time: how fast it can stop
MIN_HOLD = 0.3                # shorter Right Ctrl presses count as taps
DOUBLE_TAP = 0.6              # two taps within this many seconds = do not disturb
SILENCE_TO_STOP = 1.5         # pause that ends a hands-free reply (follow-up or after the wake word)
FOLLOWUP_MAX_THRESHOLD = 1500 # mic level above this always counts as speech in a hands-free reply

SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def beep(freq, ms):
    if winsound:
        threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()


def beep_sync(*tones):
    """Play (freq, ms) tones one after another and return when they're done."""
    if winsound:
        for freq, ms in tones:
            try:
                winsound.Beep(freq, ms)
            except RuntimeError:
                pass


def ready_chime():
    """Rising two notes: the assistant is finished and listening for you."""
    beep_sync((660, 70), (990, 90))


def missed_tone():
    """Falling two notes: whatever was said didn't get through."""
    threading.Thread(target=beep_sync, args=((440, 110), (300, 160)), daemon=True).start()


def to_wav_bytes(samples):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(MIC_RATE)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def transcribe_with_ollama(samples, model):
    """Speech-to-text by the Ollama model itself (--stt ollama; needs a model that hears audio)."""
    files = {"file": ("speech.wav", to_wav_bytes(samples), "audio/wav")}
    data = {"model": model, "response_format": "text"}
    r = requests.post(f"{OLLAMA}/v1/audio/transcriptions", files=files, data=data, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"Ollama transcription failed ({r.status_code}): {r.text.strip()} "
                           "- update Ollama, or run with --stt whisper.")
    text = r.text.strip()
    try:
        text = json.loads(text).get("text", text)
    except (ValueError, AttributeError):
        pass
    return text.strip()


class WhisperSTT:
    def __init__(self, size="base.en"):
        from faster_whisper import WhisperModel
        # Runs on the CPU on purpose: it's fast for short clips, needs no extra CUDA libraries,
        # and leaves all of the 4 GB GPU to the language model.
        self.model = WhisperModel(size, device="cpu", compute_type="int8")

    def __call__(self, samples, _model=None):
        segments, _ = self.model.transcribe(samples.astype(np.float32) / 32768.0, language="en")
        return " ".join(s.text for s in segments).strip()

    def live(self, samples, _model=None):
        """A quick pass, for the words you see while you're still talking: only the likeliest words, and no
        second try when it isn't sure (one unclear moment can cost several). Most mistakes are gone in the
        next pass, and what's answered is always the full transcription."""
        segments, _ = self.model.transcribe(
            samples.astype(np.float32) / 32768.0, language="en", beam_size=1, temperature=0.0,
            without_timestamps=True, condition_on_previous_text=False,
            max_new_tokens=20 + 10 * (len(samples) // MIC_RATE))  # it can't get stuck repeating itself
        return " ".join(s.text for s in segments).strip()


class Speaker:
    """Piper voice with a play queue that can be interrupted instantly, from any thread: only the
    playing thread touches the sound stream (see streams.py), interrupt() just tells it to stop."""

    def __init__(self, voice_path, use_cuda=False):
        self.voice = PiperVoice.load(voice_path, use_cuda=use_cuda)
        self.rate = self.voice.config.sample_rate
        self.q = queue.Queue()
        self.cancelled = threading.Event()
        self.round = 0        # goes up with every interrupt: what was queued before it is dropped
        self.on_audio = None  # called with each chunk as it starts playing (moves the face's mouth)
        self.on_speech = None  # called with (sentence, seconds) as each one starts playing (the bubble)
        threading.Thread(target=self._play_loop, daemon=True).start()

    def say(self, text):
        """Queue text to be spoken, one sentence at a time (each with its words, for the bubble)."""
        text = clean_for_speech(text)
        this_round = self.round
        if not text or self.cancelled.is_set():
            return
        for sentence in SENTENCE_END.split(text):
            if not sentence.strip():
                continue
            pieces = []
            for chunk in self.voice.synthesize(sentence):
                if self.round != this_round:
                    return
                pieces.append(chunk.audio_int16_array)
            if pieces:
                self.q.put((this_round, np.concatenate(pieces), sentence.strip()))

    def _play_loop(self):
        while True:
            this_round, audio, words = self.q.get()
            try:
                if this_round == self.round:
                    if self.on_audio:
                        self.on_audio(audio, self.rate)
                    if self.on_speech:
                        try:
                            self.on_speech(words, len(audio) / self.rate)
                        except Exception:
                            pass
                    self._play(audio, this_round)
                    if self.on_audio and this_round != self.round:
                        self.on_audio(None, self.rate)
            except Exception as e:  # e.g. the headphones were unplugged: the next sentence tries again
                print(f"[voice] couldn't play the sound: {e}")
            finally:
                self.q.task_done()

    def _play(self, audio, this_round):
        """Play in small pieces, checking in between whether it was interrupted."""
        stream = open_stream(sd.OutputStream, samplerate=self.rate, channels=1, dtype="int16")
        piece = max(1, int(self.rate * PLAY_PIECE))
        try:
            for i in range(0, len(audio), piece):
                if this_round != self.round:
                    break
                stream.write(audio[i:i + piece].reshape(-1, 1))
        finally:
            close_stream(stream, now=this_round != self.round)

    def interrupt(self):
        self.round += 1
        self.cancelled.set()
        while True:
            try:
                self.q.get_nowait()
                self.q.task_done()
            except queue.Empty:
                break
        if self.on_audio:
            self.on_audio(None, self.rate)

    def reset(self):
        self.cancelled.clear()

    def wait(self):
        self.q.join()


NOT_A_KEY = 0xE8              # what pasting.no_menu() presses, so that Alt doesn't open a menu


class PushToTalk:
    """Global handling of a key to talk with, Right Ctrl: hold = talk, tap = stop speaking, double-tap = do not disturb.
    The key to dictate with works the same way, with a Dictation as its app.

    keys: the names that pynput may give this key. on(): is it in use now?"""

    def __init__(self, app, mic=None, keys=("ctrl_r",), on=lambda: True):
        self.app, self.mic, self.on = app, mic, on
        self.keys = [getattr(keyboard.Key, k) for k in keys if hasattr(keyboard.Key, k)]
        # AltGr comes from Windows as left Ctrl with right Alt
        self.with_it = [keyboard.Key.ctrl_l] if "alt_gr" in keys else []
        self.events = queue.Queue()
        self.down = False
        self.combo = False
        self.t_down = 0.0
        self.last_tap = 0.0
        self.frames = []  # the recording while Right Ctrl is held (also read for the live words)
        threading.Thread(target=self._controller, daemon=True).start()
        listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        listener.daemon = True
        listener.start()

    # The keyboard hook must return fast, so it only records what happened.
    def _on_press(self, key):
        if key in self.keys:
            if not self.down and self.on():  # ignore auto-repeat while held
                self.down, self.combo, self.t_down = True, False, time.time()
                self.events.put("down")
        elif self.down and key not in self.with_it and getattr(key, "vk", None) != NOT_A_KEY:
            self.combo = True  # Right Ctrl is part of a shortcut like Ctrl+C: ignore it

    def _on_release(self, key):
        if key in self.keys and self.down:
            self.down = False
            self.events.put(("up", time.time() - self.t_down, self.combo))

    def ui_start(self):
        """The quick bar's mic icon: start recording, as if Right Ctrl went down."""
        if not self.down:
            self.down, self.combo, self.t_down = True, False, time.time()
            self.events.put("down")

    def ui_stop(self, drop=False):
        """Done talking with the mic icon: stop and transcribe (drop: don't), as if Right Ctrl came up.
        Never counts as a tap, so it can't stop the voice or toggle do not disturb."""
        if self.down:
            self.down = False
            self.events.put(("up", max(time.time() - self.t_down, MIN_HOLD), drop))

    def _maybe_start(self):
        if self.down and not self.combo and time.time() - self.t_down >= MIN_HOLD - 0.05:
            self.app.on_talk_start()

    def _controller(self):
        stream, count, failed = None, [0], None
        frames = self.frames
        max_frames = MAX_HOLD_SECONDS * MIC_RATE

        def callback(indata, _n, _t, _s):
            if count[0] < max_frames:
                frames.append(indata.copy())
                count[0] += len(indata)
            self.app.presence.mic_level(float(np.sqrt(np.mean(indata.astype(np.float32) ** 2))))

        while True:
            ev = self.events.get()
            if ev == "down":
                frames.clear()
                count[0], failed = 0, None
                try:  # start recording at once so the first word isn't clipped
                    stream = open_stream(sd.InputStream, samplerate=MIC_RATE, channels=1, dtype="int16",
                                         callback=callback, device=self.mic)
                except Exception as e:
                    stream, failed = None, e
                # Only a real hold counts as talking; shortcuts like Right Ctrl+C stay silent.
                threading.Timer(MIN_HOLD, self._maybe_start).start()
                continue
            _, held, combo = ev
            if stream is not None:
                close_stream(stream)
                stream = None
            if combo:
                self.app.on_talk_cancel()
                continue
            if held < MIN_HOLD:
                now = time.time()
                if now - self.last_tap < DOUBLE_TAP:
                    self.last_tap = 0.0
                    self.app.toggle_dnd()
                else:
                    self.last_tap = now
                    self.app.stop_speaking()  # a single tap just stops the voice
                continue
            if failed:  # only now: a tap or a shortcut doesn't need the microphone
                self.app.on_mic_failed(failed)
                continue
            beep(660, 60)
            audio = np.concatenate(frames).flatten() if frames else None
            self.app.on_talk_end(audio)


def joined(frames):
    """A recording so far as one array, or None if it's still empty. Safe while it's growing."""
    frames = list(frames)
    return np.concatenate(frames).flatten() if frames else None


def capture_speech(read, seconds, abort, level_cb=None, frames=None):
    """Record what's said next from an open mic stream, until a pause ends it.

    read(n) returns (n int16 samples, overflow flag), like sounddevice's InputStream.read.
    Returns the speech, or None if nobody started talking within `seconds` or abort was set.
    frames: an empty list to record into, so the caller can read along (for the live words).
    Used for hands-free replies after the assistant speaks, and after the wake word."""
    block = int(MIC_RATE * BLOCK_MS / 1000)
    frames = [] if frames is None else frames
    started, quiet = False, 0
    preroll = collections.deque(maxlen=10)  # ~300 ms kept so the first word isn't clipped
    stop_after = int(SILENCE_TO_STOP * 1000 / BLOCK_MS)
    wait_blocks = int(seconds * 1000 / BLOCK_MS)
    max_blocks = int(MAX_REPLY_SECONDS * 1000 / BLOCK_MS)
    calib = [read(block)[0].copy() for _ in range(8)]
    noise = [float(np.sqrt(np.mean(b.astype(np.float32) ** 2))) for b in calib]
    # If you start talking right away, these first blocks are your voice, not room
    # noise. Take the quietest one and cap the result, so talking immediately can't
    # push the threshold above your own voice.
    threshold = min(max(500.0, min(noise) * 3.5), FOLLOWUP_MAX_THRESHOLD)
    preroll.extend(calib)
    loud_run = 0
    for i in range(max_blocks):
        if abort.is_set():
            return None
        data, _overflow = read(block)
        level = np.sqrt(np.mean(data.astype(np.float32) ** 2))
        if level_cb:
            level_cb(float(level))
        if level > threshold:
            loud_run += 1
            quiet = 0
            if loud_run >= 3 and not started:  # ~90 ms of sound: real speech, not a click
                started = True
                frames.extend(preroll)
        else:
            loud_run = 0
            if started:
                quiet += 1
        if started:
            frames.append(data.copy())
        else:
            preroll.append(data.copy())
        if started and quiet >= stop_after:
            break
        if not started and i >= wait_blocks:
            return None
    return np.concatenate(frames).flatten() if started and frames else None


def listen_for_followup(seconds, abort, mic=None, chime=True, level_cb=None, frames=None, on_error=None):
    """Keep the mic open briefly after the assistant speaks; return speech if the user answers.
    on_error(e): called when the microphone doesn't work."""
    if chime and not abort.is_set():
        ready_chime()  # finishes before the mic opens, so the chime isn't heard as speech
    block = int(MIC_RATE * BLOCK_MS / 1000)
    try:
        s = open_stream(sd.InputStream, samplerate=MIC_RATE, channels=1, dtype="int16", blocksize=block, device=mic)
        try:
            return capture_speech(s.read, seconds, abort, level_cb, frames)
        finally:
            close_stream(s, now=True)
    except Exception as e:
        if on_error:
            on_error(e)
        return None
