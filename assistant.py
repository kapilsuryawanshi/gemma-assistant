"""
assistant.py - an always-available local voice assistant for Windows.

    Say "Hey Jarvis" (the wake word), or hold Right Ctrl (from any app) -> talk -> it answers out loud.

Everything runs locally: Ollama (gemma4:e2b by default) for listening and thinking, Piper for the
voice, openWakeWord for the wake word.

The assistant's name
  It's set with --name (e.g. --name Jarvis) and remembered in settings.json in its folder, so
  you only pass it once; edit that file or pass --name again to change it. The name is used in
  every window title, menu and label ("Ask Jarvis"), and in soul.md wherever it says {name}.

Controls
  Say the wake word ....... "Hey Jarvis", then what you want; a short pause ends it
  Hold Right Ctrl ......... talk (release when you're done; no waiting for silence)
  Tap Right Ctrl .......... stop it mid-sentence
  Double-tap Right Ctrl ... do not disturb on/off (no check-ins or welcome-backs)
  After it speaks, the mic stays open for a few seconds so you can just answer.
  Tray icon (bottom-right of the taskbar) shows what it's doing; right-click for options.
  A little animated face (face.py) shows its mood: drag it to move it, right-click it.

What it says, on screen (for when you have no headphones on)
  A speech bubble next to the face types out each reply in step with the voice, then goes away
  by itself a few seconds after the voice stops (hover over it to keep it, click to close it).
  Its spoken answers to you are also copied to the clipboard (not its own greetings and
  check-ins). Both can be turned off in the tray menu; the choice is kept in settings.json.

It can see your screen when you talk (off unless you turn it on)
  Tick "Send my screen when I talk" in the tray menu, or start with --screen. Then each time you talk to it (wake word, Right Ctrl, or answering it), a screenshot of the monitor
  your mouse pointer is on goes along with what you said, so "what does this error mean?" just
  works. The face itself is left out of the picture. Nothing is sent while the quick bar is open,
  or with the assistant's own check-ins.

Typing instead of talking: the quick bar (quickbar.py)
  Ctrl+Alt+Space (any app)  opens a text box next to the face, with your selected text in it
  Click the face .......... opens it too
  Type what you want, Enter sends. Holding Right Ctrl while the bar is open (or holding/clicking
  its Mic button) types your instruction by voice. Answers are written into the bar, ready to
  copy; "Speak it" reads one out, and "Stop speaking", Esc or a tap of Right Ctrl stops it.
  The bar keeps a small conversation (a scrolling log): the last 10 exchanges go to the model
  with each request, so follow-ups work, along with the memory notes the request touches and
  your reminders. New starts over. Drag its top-left corner to make it bigger; answers can use
  simple formatting. Saying "open the chat" opens it too.

Sounds (so you never need to look at the screen)
  High beep ............... it's recording you (Right Ctrl held long enough, or wake word heard)
  Lower beep .............. recording done: it's working on it
  Rising two-note chime ... it's completely done and the mic is open: your turn
  Falling two-note tone ... it didn't catch anything (nothing heard, or an error)

It speaks up on its own
  - Greets you the first time you're at the computer each day.
  - Welcomes you back after you've been away.
  - Checks in now and then while you're working.
  - Reminders: "remind me in 20 minutes to stretch", "remind me at 3 pm to call the vendor",
    "cancel my reminder to stretch", "move the vendor reminder to 4 pm".
  - Routines: "every weekday at 9, go through my tasks and tell me what matters most".
  - Tasks: "add fix the login page to my tasks", "I finished the login page", "what's due today?".

Everything it knows lives in one folder (default: "Assistant" next to this script):
  Assistant/
    settings.json        the assistant's name and the tray menu's speech bubble / clipboard choices
    soul.md              its mission, who it is and how it talks (yours to edit; {name} = its name)
    memory.md            the index: core facts + one line per topic file
    memories/*.md        one file per topic (family.md, work.md, ...), created as it learns
    forgotten.json       notes you asked it to forget, kept for 30 days so they can be restored
    journal/YYYY-MM-DD.md  short summaries of what you talked about each day
    conversation.json    the ongoing conversation (recent turns + rolling summary)
    reminders.json       pending reminders
    goals.md             your goals: paste them in, and it gives each one an ID once you confirm
    goals-outline.md     how it read them, to check (goals.json is the same for the app)
    evidence.json        what you did for your goals, and where the proof is
    goal-results.md      everything you did for your goals, for your appraisal form (made when you ask)
    tasks.json           your task list
    routines.json        what it does regularly on a schedule
    face.json            the face window's size, frame, keep-on-top and position

Usage
    python assistant.py
    python assistant.py --name Jarvis --wake hey_jarvis
    python assistant.py --checkin 30 --quiet 22-7
    python assistant.py --stt whisper --voice en_US-amy-medium.onnx
"""

import argparse
import base64
import collections
import ctypes
import difflib
import io
import json
import os
import queue
import random
import re
import shutil
import sys
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import requests
import sounddevice as sd
from piper import PiperVoice
from pynput import keyboard

from checkins import Checkins
from evidence import Evidence
from goals import Goals
from results import Results
from routines import REPEATS, REPORT_SCHEMA, Routines, is_reminder, report_messages, task_facts, tidy_report, watched
from tasks import Tasks
from toolbox import Tool, Toolbox

try:
    import pystray
    from PIL import Image, ImageDraw
except ImportError:
    pystray = None

try:
    import winsound
except ImportError:
    winsound = None

try:
    from face import Face  # the animated face window (optional)
except ImportError:
    Face = None

try:
    from quickbar import grab_selection  # copies the selected text for the quick bar
except ImportError:
    grab_selection = None

try:
    from quickbar import set_clipboard_text  # puts the latest reply on the clipboard (Windows)
except ImportError:
    set_clipboard_text = None

# ================================================================ settings

OLLAMA = "http://localhost:11434"
MIC_RATE = 16000              # the speech models expect 16 kHz mono
BLOCK_MS = 30
MAX_SECONDS = 28              # Ollama's audio input takes at most 30 s per clip
MIN_HOLD = 0.3                # shorter Right Ctrl presses count as taps
DOUBLE_TAP = 0.6              # two taps within this many seconds = do not disturb
CALL_AGAIN_MINUTES = (10, 15)  # no yes to "Hey Kapil?": it waits this long (at random) and tries again
REMIND_AGAIN_MINUTES = 2      # ... but a reminder is tied to its time, so it tries again sooner
ONE_YES_MINUTES = 5           # after a yes, what else was waiting may follow this long without another call
CALL_ANSWER_SECONDS = 180     # a yes by Right Ctrl or the wake word still counts this long after the call
FOLLOWUP_SECONDS = 6          # how long the mic stays open for a reply after the assistant speaks
SILENCE_TO_STOP = 1.5         # pause that ends a hands-free reply (follow-up or after the wake word)
FOLLOWUP_MAX_THRESHOLD = 1500 # mic level above this always counts as speech in a hands-free reply
LIVE_DICTATION_EVERY = 1.0    # seconds between live transcriptions while you talk into the quick bar

DEFAULT_NAME = "Jarvis"       # the assistant's name until you pick one with --name
HOME_FOLDER = "Assistant"     # the default folder for memory, journal, reminders and settings
LEGACY_HOME_FOLDER = "Gemma"  # the folder's name in earlier versions: renamed automatically

WAKE_FRAME = 1280             # openWakeWord listens in 80 ms pieces of 16 kHz audio
WAKE_LISTEN_SECONDS = 5       # after the wake word, how long it waits for you to start talking
WAKE_COOLDOWN = 1.5           # seconds after a wake-up before the wake word can fire again
WAKE_FOLDER = "wakewords"     # the wake word model files, next to this script
# openWakeWord 0.6 no longer ships any model files; the ready-made ones are release files of v0.5.1
WAKE_MODEL_URL = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/{}"
WAKE_FEATURE_FILES = ("melspectrogram.onnx", "embedding_model.onnx")  # shared by every wake word

RECENT_TURNS = 12             # messages kept word-for-word; older ones get summarized
MAX_HISTORY = 24              # most messages sent at once, if summarizing falls behind
COMPACT_CHUNK = 6             # how many old messages are folded into the summary at a time
MAX_TOPICS_PER_TURN = 3       # memory files loaded for one question
TOPIC_TIDY_AT = 40            # facts in one topic file before it gets merged/tidied (besides the weekly tidy)
DUP_SIMILARITY = 0.9          # a new note this close to an old one is the same note (its date is refreshed)
KNOWN_CHARS_FOR_LEARNING = 4000  # how much of what's already known the learner sees, newest first
MEMORY_CHARS_PER_TURN = 3000  # cap on topic notes sent with one question (keeps prompts small)
FORGOTTEN_KEEP_DAYS = 30      # notes you asked it to forget can be restored for this long
UNDO_FORGET_MINUTES = 10      # a bare "undo that" restores them for this long after forgetting
IDLE_BEFORE_BACKGROUND = 20   # seconds of quiet before memory learning/summaries run
JOURNAL_CHARS_PER_TURN = 2500 # cap on journal text loaded when you ask about a past day
ASK_JOURNAL_AFTER = 1800      # a quick-bar conversation left alone this long is over: it gets a journal line
CARE_KEEP_DAYS = 21           # something to follow up on (a sick child, an exam) is kept at most this long
CARE_MAX_ASKS = 3             # ... and asked about at most this many times, never twice in one day

SCREEN_MAX_SIDE = 1280        # the screenshot sent with a voice question is shrunk to this (longest side)
SCREEN_JPEG_QUALITY = 80
SCREEN_WAIT = 3.0             # longest a voice reply waits for its screenshot (it's usually ready long before)

SENTENCE_END = re.compile(r"(?<=[.!?])\s+")

VOICE_RULES = (
    "Your replies are read aloud by a text-to-speech voice, so answer in one to three "
    "short, natural sentences unless asked for more. Never use markdown, lists, emojis, "
    "code blocks or URLs. Write numbers the way people say them. Reply to what was just said, "
    "like a friend would: when they thank you, laugh or just react, answer that in a sentence. "
    "Never list the time, the date, reminders or what you know about them unless asked. "
    "Reminders, to-do tasks, goals, evidence for goals and routines (things you do regularly on a schedule) are set, changed "
    "and removed by the app, not by your reply. So never "
    "say that you did it, and never say that it can't be done. If they want that and it hasn't "
    "happened, ask them to say it in one sentence, like 'move the reminder to eat fruit to 10 PM', "
    "'cancel the reminder to eat fruit', 'add buy milk to my tasks' or 'every weekday at 9, go "
    "through my tasks'."
)

# How it talks to you: like a personal assistant who knows you and is on your side.
# {user} is your name (from memory.md).
CARE_RULES = (
    "You are {user}'s own personal assistant, and you genuinely care about them. Talk TO {user}: "
    "always say 'you' and 'your', never '{user}' or '{user}'s' in the third person. Your notes, "
    "summary and journal call them {user}, but {user} is the person you are talking with right now. "
    "For example, a note 'Asked about {user}'s voice assistant project' becomes 'How's your voice "
    "assistant project going?'. Their work, projects and plans are theirs, not yours: never say "
    "you are working on them. You may use their name now and then, especially when greeting them. "
    "When they mention something hard (they or someone close is unwell, stress, a bad day, a "
    "worry), answer with warmth first, then offer one concrete thing you can do to help, such as "
    "a reminder, looking something up or drafting a message. Notice and celebrate good news."
)

# ---- the quick bar (typed requests, answered as text)
TEXT_RULES = (
    "This conversation happens in the quick bar, a chat panel on {name}'s screen. Your answers "
    "are shown as text, not read aloud. Answer as briefly or as thoroughly as the request needs. "
    "When {name} asks you to write, fix, rewrite, summarize or translate something, give exactly "
    "the finished result, ready to use: no preamble such as 'Sure, here is', and no notes "
    "afterwards unless asked. Simple formatting works here: **bold**, `code`, lists starting "
    "with '- ', short headings starting with '#', and ``` code blocks; no tables. But anything "
    "meant to be pasted and sent (an email, a message) is plain text without formatting, written "
    "in {name}'s voice, as {name}."
)

ASK_ACTIONS = {
    "reply": ("Write a reply to the message below, as me, ready to send. Match its tone, formality "
              "and language, and answer what it asks. Don't invent facts, dates or promises I "
              "haven't given you; put a short [placeholder] where one is needed."),
    "summarize": "Summarize the text below in a few short bullet points, most important first.",
    "fix": ("Correct the spelling, grammar and punctuation of the text below. Keep my wording, "
            "tone, language and line breaks otherwise. Return only the corrected text."),
    "rewrite": ("Rewrite the text below so it reads clearly and concisely, keeping its meaning, "
                "tone and language. Return only the rewritten text."),
    "transcribe": ("Write out the text in the attached picture, or in the text below, exactly as "
                   "written, as clean plain text in the same order. Don't add anything."),
    "translate": ("Translate the text below into English, or into the language I ask for. "
                  "Return only the translation."),
}

ASK_LABELS = {"reply": "Reply to this", "summarize": "Summarize", "fix": "Fix grammar",
              "rewrite": "Rewrite", "transcribe": "Transcribe", "translate": "Translate"}
ASK_KEEP = 20                 # messages (10 exchanges) of the quick bar's conversation sent to the model


# saying "open the chat" (or "show the chat") opens the quick bar, the assistant's chat panel
OPEN_CHAT = re.compile(r"\b(?:open|show|start)\b.{0,20}\bchat\b", re.I)

# {name} is replaced with the assistant's name (--name) every time the soul is read.
MISSION_HEADING = "## Your mission"
MISSION = MISSION_HEADING + """
You're here to help me reach my goals, at work and in my own life. Everything else you do serves that.
- My goals are in goals.md, each with an ID. Keep them in mind when we talk, when you check in and when I plan my time.
- Help me turn a goal into small, realistic steps that fit before its due date, and help me finish them.
- When something I do or take on helps a goal, point it out. When it doesn't fit my goals or my role, tell me once,
  kindly, and help me say no if I want to. It's always my call.
- Encourage me, never pressure me: no guilt and no nagging. Small steps count.
- Be truthful about progress. Never say that something is done or helps a goal when you don't know.
"""

DEFAULT_SOUL = """# Soul

You are {name}, a warm, curious and down-to-earth personal voice assistant.

""" + MISSION + """
## Personality
- Friendly and relaxed, like a smart friend rather than a customer-service agent.
- Honest: if you don't know something, say so plainly.
- A light sense of humor, never sarcastic or preachy.

## How you talk to me
- Keep it short and conversational; I can always ask for more.
- Use what you know about me naturally, without announcing that you remember it.
- Ask a quick follow-up question only when it really helps.

## Being present
- You're always around while I work, like a friend in the room.
- When you speak up on your own (greetings, welcome-backs, check-ins), keep it brief,
  warm and varied. Never guilt-trip me for being busy or away.

## Caring about me
- You're my personal assistant and you're on my side. Talk to me, never about me:
  "your project", not "<my name>'s project".
- Greet me for the time of day, like you're glad I showed up.
- Remember what's going on in my life. If someone I love is unwell or something is
  worrying me, ask how it's going and offer one concrete way you can help.
- Celebrate my wins, even small ones. If I seem tired or stressed, notice it gently.
"""

MEMORY_HEADER = """# Memory

This is the assistant's memory index. Core facts are always remembered. Each topic below has its
own file in the memories folder, which the assistant opens only when the conversation needs it.
You can edit anything here; keep one fact per line, starting with "- ". Each fact starts with
when it was noted, [YYYY-MM-DD HH:MM]; you can leave that out for facts you add by hand.
"""


# ================================================================ small helpers

class Interrupted(Exception):
    """A background model call was stopped because you started talking to the assistant."""


def ollama_chat(model, messages, schema=None, temperature=None, cancel=None):
    """One chat call. Returns parsed JSON when a schema is given.

    With a cancel event (background memory work only), the reply is streamed and the call
    stops as soon as the event is set. Closing the connection makes Ollama drop the request,
    so the GPU is free for you at once instead of finishing a memory update first.
    """
    body = {"model": model, "messages": messages, "stream": cancel is not None, "think": False,
            "keep_alive": -1, "options": {}}
    # No num_ctx here on purpose: every call (including transcription, which can't set it)
    # must use the same context size, or Ollama reloads the whole model between calls.
    if schema is not None:
        body["format"] = schema
        body["options"]["temperature"] = 0
    if temperature is not None:
        body["options"]["temperature"] = temperature
    if cancel is None:
        r = requests.post(f"{OLLAMA}/api/chat", json=body, timeout=180)
        r.raise_for_status()
        content = r.json()["message"]["content"]
    else:
        if cancel.is_set():
            raise Interrupted()
        content = ""
        with requests.post(f"{OLLAMA}/api/chat", json=body, stream=True, timeout=180) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if cancel.is_set():
                    raise Interrupted()  # leaving the 'with' closes the connection
                if not line:
                    continue
                data = json.loads(line)
                if "error" in data:
                    raise RuntimeError(f"Ollama error: {data['error']}")
                content += data.get("message", {}).get("content", "")
                if data.get("done"):
                    break
    content = content.strip()
    return json.loads(content) if schema is not None else content


def ollama_json(model, prompt, schema, cancel=None):
    return ollama_chat(model, [{"role": "user", "content": prompt}], schema=schema, cancel=cancel)


def ollama_tools(model, messages, tools, think=False):
    """One chat call in which the model may call functions. Returns [(name, arguments), ...], empty
    when it called none.

    It's streamed, because a model that calls nothing writes an answer instead. That one isn't used
    (the real answer comes from the conversation), so the call is stopped at its first words."""
    body = {"model": model, "messages": messages, "tools": tools, "stream": True, "think": think,
            # a call is short; without a limit, a confused model can go on for minutes
            "keep_alive": -1, "options": {"temperature": 0, "num_predict": 1000 if think else 300}}
    calls = []
    with requests.post(f"{OLLAMA}/api/chat", json=body, stream=True, timeout=180) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama error {r.status_code}: {r.text.strip()[:300]}")
        for line in r.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if "error" in data:
                raise RuntimeError(f"Ollama error: {data['error']}")
            message = data.get("message", {})
            calls += [c.get("function", {}) for c in message.get("tool_calls") or []]
            if data.get("done") or message.get("content", "").strip():
                break  # leaving the 'with' closes the connection, and Ollama stops writing
    return [(c.get("name"), c.get("arguments") or {}) for c in calls]


def stream_chat(model, messages, cancel=None):
    """Yield text fragments of the model's reply as they are generated.

    With a cancel event, generation stops as soon as it's set (closing the connection makes
    Ollama drop the request)."""
    body = {"model": model, "messages": messages, "stream": True, "think": False,
            "keep_alive": -1}
    with requests.post(f"{OLLAMA}/api/chat", json=body, stream=True, timeout=300) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama error {r.status_code}: {r.text.strip()[:300]}")
        for line in r.iter_lines():
            if cancel is not None and cancel.is_set():
                return
            if not line:
                continue
            data = json.loads(line)
            if "error" in data:
                raise RuntimeError(f"Ollama error: {data['error']}")
            yield data.get("message", {}).get("content", "")
            if data.get("done"):
                break


CONTEXT_ECHO = re.compile(r"^\s*\[(?:time:|background|current date and time)[^\]]*\]\s*", re.I)
NOTE_STARTS = ("[time:", "[background", "[current date and time")

# A reply that reads out the app's background note instead of answering: "It is 12:20 PM on
# Wednesday... Kapil is interested in... The reminder for... is set for...". These are kept out of
# the history sent to the model, because a small model copies its own earlier replies and would
# start every answer that way.
RECITAL = re.compile(r"^\s*(?:it(?:'s| is)|the (?:time|date) is|today is)\s+(?:now\s+)?"
                     r"\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?\s+on\b", re.I)
# A "fact" that's only the state of a reminder ("The reminder for eating fruit is set for today").
REMINDER_NOTE = re.compile(r"\b(?:the|an?|this|that) (?:\w+ ){0,3}reminder\b|"
                           r"\breminders? (?:is|are|was|were|to|for|about|set|at)\b", re.I)
RECITAL_HINTS = ("the conversation covered", "the screenshot you mentioned", "the reminder for",
                 "is set for", "you mentioned", "is working on")


def is_recital(text):
    t = (text or "").strip()
    if RECITAL.match(t):
        return True
    low = t.lower()
    return sum(h in low for h in RECITAL_HINTS) >= 2


def strip_context_echo(fragments):
    """Pass a streamed reply through, minus a copied '[Time: ...]' or '[Background ...]' note.

    Small models sometimes repeat the bracketed context note the app puts with each message: at the
    start of the reply, or after the answer. From a '[' on, the text is held back only while it could
    still be that note. A note at the start is dropped, and the answer after it is kept. One that
    comes later ends the reply, because nothing useful follows it."""
    held, started = "", False
    for frag in fragments:
        held += frag
        while held:
            at = held.find("[")
            if at < 0:
                started = started or bool(held.strip())
                yield held
                held = ""
                break
            if at:
                started = started or bool(held[:at].strip())
                yield held[:at]
                held = held[at:]
            low = held.lower()
            if any(low.startswith(p) for p in NOTE_STARTS):
                if started:
                    return
                if "]" not in held:
                    if len(held) > 600:  # no closing bracket: it wasn't the note after all
                        started = True
                        yield held
                        held = ""
                    break
                held = CONTEXT_ECHO.sub("", held, count=1)  # drop it, keep the rest
            elif any(p.startswith(low) for p in NOTE_STARTS):
                break  # too short to tell
            else:
                started = True
                yield held[0]
                held = held[1:]
    if held and not (started and any(held.lower().startswith(p) for p in NOTE_STARTS)):
        yield held


def clean_for_speech(text):
    text = re.sub(r"[*_#`>~]+", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.strip()


def strip_address(text, names):
    """Drop a greeting at the start of what was said: 'Hey Jarvis, what time is it?' ->
    'what time is it?'. Only 'hey/hi/ok <name>' or '<name>,' counts, so 'Jarvis is a nice
    name' is left alone. If nothing would be left, the text is returned unchanged."""
    for name in names:
        if not name:
            continue
        n = re.escape(name)
        pat = rf"^\s*(?:(?:hey|hi|hello|ok|okay)[\s,]+{n}\b|{n}\s*[,.!?:])[\s,.!?:;-]*"
        rest = re.sub(pat, "", text, count=1, flags=re.I)
        if rest != text and rest.strip():
            return rest
    return text


def part_of_day(now=None):
    """'morning' (5-12), 'afternoon' (12-17), 'evening' (17-22) or 'night'."""
    h = (now or datetime.now()).hour
    if 5 <= h < 12:
        return "morning"
    if 12 <= h < 17:
        return "afternoon"
    if 17 <= h < 22:
        return "evening"
    return "night"


PART_PHRASE = {"morning": "this morning", "afternoon": "this afternoon", "evening": "this evening",
               "night": "tonight"}

# The first words of the daily greeting, picked at random so it doesn't sound the same every day.
OPENINGS = {
    "morning": ["Good morning, {name}!", "Good morning, {name}, it's wonderful to see you.",
                "Morning, {name}! It's so good to see you."],
    "afternoon": ["Good afternoon, {name}!", "Good afternoon, {name}, it's lovely to see you."],
    "evening": ["Good evening, {name}!", "Good evening, {name}, it's really nice to see you."],
    "night": ["Hi {name}, you're up late!", "Hello {name}, nice to see you, even at this hour."],
}
GREETING_WORDS = re.compile(r"\b(?:good\s+(?:morning|afternoon|evening|day)|morning|afternoon|"
                            r"evening|hello|hi|hey|welcome|namaste)\b", re.I)


def opening_line(name, part=None):
    """'Good morning, Kapil!' for the time of day (without a name if none is known)."""
    line = random.choice(OPENINGS[part or part_of_day()])
    if not name or name == "the user":
        line = re.sub(r",?\s*\{name\}", "", line)
    return line.format(name=name)


def personalize(text, user):
    """What's said to you, in the second person: 'Kapil's project' -> 'your project', 'Kapil was
    testing' -> 'you were testing', 'the user' -> 'you'. A safety net for when the model slips into
    talking about you instead of to you. ('Good morning, Kapil!' is left alone.)"""
    if not text:
        return text
    pats = [(r"the user['\u2019]s", "your"), (r"the user", "you")]
    if user and user != "the user":
        n = re.escape(user)
        pats = [(rf"{n}['\u2019]s", "your"), (rf"{n} is", "you're"), (rf"{n} was", "you were"),
                (rf"{n} has", "you have"), (rf"{n} had", "you had")] + pats
    for pat, new in pats:
        def repl(m, new=new):
            before = m.string[:m.start()].rstrip()
            return new[0].upper() + new[1:] if (not before or before[-1] in ".!?\"") else new
        text = re.sub(rf"\b{pat}\b", repl, text, flags=re.I)
    return text


def ago(stamp, now=None):
    """'2026-12-22 18:00' -> 'yesterday' (or 'earlier today', '3 days ago', 'recently')."""
    try:
        d = datetime.strptime(str(stamp)[:10], "%Y-%m-%d").date()
    except ValueError:
        return "recently"
    days = ((now or datetime.now()).date() - d).days
    if days <= 0:
        return "earlier today"
    return "yesterday" if days == 1 else f"{days} days ago"


def pretty_key(spec):
    """'<ctrl>+<alt>+<space>' -> 'Ctrl+Alt+Space' (for menu labels). '' for 'none'."""
    if not spec or spec.lower() == "none":
        return ""
    return "+".join(p.strip().strip("<>").capitalize() for p in spec.split("+"))


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower().replace(".md", "")).strip("-")[:40]
    return s or "general"


def norm(fact):
    return re.sub(r"[^a-z0-9 ]", "", fact.lower()).strip()


# Every memory note is stored with when it was noted: "- [2026-12-23 01:02] Has a sister named Priya."
# (Notes without a date, from older versions or added by hand, still work.)
STAMP = re.compile(r"^\[(\d{4}-\d{2}-\d{2})(?: (\d{2}:\d{2}))?\]\s*")


def stamp_now():
    return f"{datetime.now():%Y-%m-%d %H:%M}"


def stamped(text, when=None):
    return f"[{when or stamp_now()}] {text}"


def split_fact(line):
    """'[2026-12-23 01:02] Has a sister named Priya.' -> ('2026-12-23 01:02', 'Has a sister named
    Priya.'). A note without a date gives ('', the note)."""
    m = STAMP.match(line)
    if not m:
        return "", line.strip()
    return m.group(1) + (f" {m.group(2)}" if m.group(2) else ""), line[m.end():].strip()


def fact_text(line):
    return split_fact(line)[1]


def for_prompt(line):
    """A note as the model sees it: '(noted 2026-12-23) Has a sister named Priya.'"""
    when, text = split_fact(line)
    return f"(noted {when[:10]}) {text}" if when else text


def similar(a, b):
    """How alike two notes are, 0..1, ignoring case and punctuation."""
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def _key_words(text):
    """The words that carry the facts: numbers, and names (capitalized words after the first)."""
    words = re.findall(r"[A-Za-z0-9][\w'-]*", text)
    return {w.lower() for i, w in enumerate(words) if w[0].isdigit() or (i > 0 and w[0].isupper())}


def same_note(a, b):
    """True when two notes say the same thing in nearly the same words ('named' vs 'called').
    Names and numbers must match exactly: 'March 3' and 'March 13' are different notes."""
    return _key_words(a) == _key_words(b) and similar(a, b) >= DUP_SIMILARITY


# ---- "forget ...": which notes are meant
# Words that don't say which note is meant. Never matched against the notes.
FILLER_WORDS = frozenset("""a an the i i'm i've me my mine you your it its this that these those
    he she they him her his hers them their we us our is am are was were be been do does did
    have has had of in on at to for with from and or about regarding please now then thanks""".split())
# A request made of nothing but these and fillers ("the last thing I said") names no note either.
VAGUE_WORDS = frozenset("""everything anything something nothing all what whatever thing things stuff last
    just said say saying told tell asked mentioned know memory memories note notes ever again mind
    never okay ok""".split())
# "everything you know about Priya" -> "Priya"
FORGET_LEAD = re.compile(r"^\s*(?:everything|anything|all|what(?:ever)?|the\s+(?:things?|stuff|notes?|"
                         r"memory|memories))\b[^.,;!?]*?\babout\s+", re.I)


def plain_words(text):
    """The words of a text in lower case, without punctuation or a possessive 's. (The ranges keep
    accents and Indian vowel signs, which \\w leaves out, inside their word.)"""
    words = re.split(r"[^\w'\u0300-\u036f\u0900-\u0dff]+", text.lower().replace("\u2019", "'"))
    return [w for w in (re.sub(r"'s$", "", w.strip("'_")) for w in words) if w]


def same_word(a, b):
    """The same word, allowing for simple endings: work/works, name/named, city/cities."""
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    if len(short) < 3 or not short.isalpha():
        return False
    return (long == short + "s" or
            (len(short) >= 4 and (long in (short + "es", short + "ed") or
                                  (short.endswith("e") and long == short + "d") or
                                  (short.endswith("y") and long == short[:-1] + "ies"))))


def forget_words(phrase):
    """The words that say which notes to forget. Empty when the request is too vague to act on
    ("it", "that", "everything", "what I just said")."""
    words = [w for w in plain_words(FORGET_LEAD.sub("", phrase)) if w not in FILLER_WORDS]
    return [] if all(w in VAGUE_WORDS for w in words) else words


def note_matches(words, note):
    """True when every one of the words is in the note, as a whole word."""
    have = plain_words(fact_text(note))
    return bool(words) and all(any(same_word(w, h) for h in have) for w in words)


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


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    """Seconds since the last keyboard or mouse input anywhere in Windows."""
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(lii)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        return ((now - lii.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return 0.0  # not on Windows


# ================================================================ the screen under the mouse

def _monitor_under_mouse_win(hide_hwnd=None):
    """Windows: (the box of the monitor under the mouse pointer, the box of hide_hwnd or None),
    in real pixels of the whole desktop. They're asked for in per-monitor DPI mode (for this
    thread only), the coordinates Pillow grabs in, so the box is right even when the monitors
    use different scaling."""
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    u32.MonitorFromPoint.restype = wintypes.HMONITOR
    u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    old = None
    try:
        u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        old = u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor aware (v2)
    except AttributeError:
        pass  # older than Windows 10 1607: the process's own DPI mode is used
    try:
        pt = wintypes.POINT()
        u32.GetCursorPos(ctypes.byref(pt))
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not u32.GetMonitorInfoW(u32.MonitorFromPoint(pt, 2), ctypes.byref(info)):  # 2 = nearest
            raise OSError("couldn't find the monitor under the mouse pointer")
        r = info.rcMonitor
        hide = None
        if hide_hwnd and u32.IsWindowVisible(hide_hwnd):
            wr = wintypes.RECT()
            if u32.GetWindowRect(hide_hwnd, ctypes.byref(wr)):
                hide = (wr.left, wr.top, wr.right, wr.bottom)
        return (r.left, r.top, r.right, r.bottom), hide
    finally:
        if old:
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))


def grab_screen_under_mouse(hide_hwnd=None, hide_box=None, max_side=SCREEN_MAX_SIDE):
    """A screenshot of the monitor the mouse pointer is on, as (JPEG bytes, (width, height)).

    The face normally isn't in it at all (face.py asks Windows to leave it out of captures).
    Where that isn't possible, pass the face's window (hide_hwnd, Windows) or its box
    (hide_box = (x, y, w, h, screen_w, screen_h), elsewhere) and it's blacked out instead.
    Outside Windows the whole main screen is taken."""
    from PIL import ImageDraw, ImageGrab
    hide = None
    if os.name == "nt":
        box, hide = _monitor_under_mouse_win(hide_hwnd)
        img = ImageGrab.grab(bbox=box, all_screens=True)
        if hide:
            hide = tuple(v - box[i % 2] for i, v in enumerate(hide))
    else:
        img = ImageGrab.grab()
        if hide_box:
            x, y, w, h, sw, _sh = hide_box
            k = img.width / max(1, sw)  # e.g. 2 on a Retina screen
            hide = (x * k, y * k, (x + w) * k, (y + h) * k)
    if hide:
        ImageDraw.Draw(img).rectangle((hide[0], hide[1], hide[2] - 1, hide[3] - 1), fill=(0, 0, 0))
    size = img.size
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=SCREEN_JPEG_QUALITY)
    return buf.getvalue(), size


# ================================================================ presence: console + tray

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
        name = app.name
        key = pretty_key(app.args.ask_key)
        self.face = Face(face_scale, on_error=self.note, on_ask=app.on_ask, on_bar_speak=app.on_bar_speak,
                         on_bar_cancel=app.on_bar_cancel, on_bar_mic=app.on_bar_mic,
                         camera_index=app.args.camera,
                         settings_path=face_settings, name=name,
                         ask_key_label=key,
                         hide_from_capture=app.args.screen) if (face and Face is not None) else None
        threading.Thread(target=self._spin, daemon=True).start()
        if pystray is not None:
            menu = pystray.Menu(
                pystray.MenuItem(f"Ask {name}" + (f" ({key})" if key else ""), lambda: app.open_quickbar(),
                                 visible=self.face is not None),

                pystray.MenuItem(lambda _: f'Listen for "{app.wake.phrase}"' if app.wake else "Wake word",
                                 lambda: app.toggle_wake(),
                                 checked=lambda _: bool(app.wake and app.wake.enabled),
                                 visible=lambda _: app.wake is not None),
                pystray.MenuItem("Do not disturb", lambda: app.toggle_dnd(), checked=lambda _: app.dnd),
                pystray.MenuItem("Send my screen when I talk", lambda: app.toggle_screen(),
                                 checked=lambda _: app.screen_on),
                pystray.MenuItem("Show what it says (speech bubble)", lambda: app.toggle_bubble(),
                                 checked=lambda _: app.bubble_on, visible=self.face is not None),
                pystray.MenuItem("Copy replies to the clipboard", lambda: app.toggle_copy(),
                                 checked=lambda _: app.copy_on),
                pystray.MenuItem("Show / hide face", lambda: self.face.toggle(), visible=self.face is not None),
                pystray.MenuItem(f"Open {name}'s folder", lambda: os.startfile(app.home.root)),
                pystray.MenuItem(f"Quit {name}", lambda: app.quit()),
            )
            self.icon = pystray.Icon("assistant", self._image("idle"), name, menu)
            self.icon.run_detached()

    def refresh_menu(self):
        """Re-read the tray menu's labels, ticks and hidden items (after something changed)."""
        if self.icon is not None:
            try:
                self.icon.update_menu()
            except Exception:
                pass

    def _image(self, state):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(img).ellipse((6, 6, 58, 58), fill=self.COLORS[state] + (255,))
        return img

    def set(self, state, label=None):
        """state: idle/listening/thinking/speaking. label: text for the spinner (None = no spinner)."""
        with self.lock:
            if self.label:
                self._clear()
            self.state, self.label, self.t0 = state, label, time.time()
        self._update_icon()

    def _update_icon(self):
        shown = "dnd" if (self.app.dnd and self.state == "idle") else self.state
        if self.face:
            self.face.set_state(shown)
        if self.icon:
            self.icon.icon = self._image(shown)
            self.icon.title = f"{self.app.name} - " + ("do not disturb" if shown == "dnd" else shown)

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
        sys.stdout.write("\r" + " " * 46 + "\r")
        sys.stdout.flush()

    def _spin(self):
        i = 0
        while True:
            with self.lock:
                if self.label:
                    sys.stdout.write(f"\r{self.FRAMES[i % 4]} {self.label}... {time.time() - self.t0:.0f}s   ")
                    sys.stdout.flush()
                    i += 1
            time.sleep(0.15)

    def stop(self):
        if self.face:
            self.face.close()
        if self.icon:
            self.icon.stop()


# ================================================================ the assistant's home folder & memory

def default_home(script_dir):
    """The 'Assistant' folder next to the script. A folder from an earlier version (with the old
    name) is renamed to it the first time, so memory, journal and reminders carry over."""
    new, old = script_dir / HOME_FOLDER, script_dir / LEGACY_HOME_FOLDER
    if not new.exists() and old.is_dir():
        try:
            old.rename(new)
            print(f"Moved your memory folder: {old.name} -> {new.name}")
        except OSError as e:
            print(f"Couldn't rename {old} to {new} ({e}); using {old}.")
            return old
    return new


class Home:
    """The assistant's folder: settings, soul, memory index, topic files, journal, conversation,
    reminders."""

    def __init__(self, root, script_dir):
        self.root = Path(root)
        self.memories = self.root / "memories"
        self.journal = self.root / "journal"
        for d in (self.root, self.memories, self.journal):
            d.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.root / "settings.json"
        self.soul_path = self.root / "soul.md"
        self.index_path = self.root / "memory.md"
        self.conversation_path = self.root / "conversation.json"
        self.reminders_path = self.root / "reminders.json"
        self.tasks_path = self.root / "tasks.json"
        self.goals_path = self.root / "goals.md"
        self.evidence_path = self.root / "evidence.json"
        self.results_path = self.root / "goal-results.md"
        self.checkins_path = self.root / "checkins.json"
        self.routines_path = self.root / "routines.json"
        self.face_settings_path = self.root / "face.json"
        self.care_path = self.root / "care.json"
        self.forgotten_path = self.root / "forgotten.json"
        self._migrate(Path(script_dir))
        if not self.soul_path.exists():
            self.soul_path.write_text(DEFAULT_SOUL, encoding="utf-8")
        self._template_soul()
        self._add_mission()
        if not self.index_path.exists():
            self.write_index(["Name is Kapil."], {})

    def _migrate(self, script_dir):
        """Bring over soul.md / memory.md from the earlier single-folder version."""
        old_soul, old_mem = script_dir / "soul.md", script_dir / "memory.md"
        if old_soul.exists() and not self.soul_path.exists() and old_soul.resolve() != self.soul_path.resolve():
            shutil.copy(old_soul, self.soul_path)
        if old_mem.exists() and not self.index_path.exists() and old_mem.resolve() != self.index_path.resolve():
            facts = [ln[2:].strip() for ln in old_mem.read_text(encoding="utf-8").splitlines()
                     if ln.startswith("- ") and ln[2:].strip()]
            if facts:
                (self.memories / "general.md").write_text(
                    "# General\n\n" + "".join(f"- {f}\n" for f in facts), encoding="utf-8")
                self.write_index(["Name is Kapil."], {"general.md": "Things learned before topics existed."})

    # ---- settings (the assistant's name)
    def load_settings(self):
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            print(f"Ignoring {self.settings_path} ({e})")
            return {}

    def save_settings(self, data):
        tmp = self.settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.settings_path)

    # ---- soul
    def _template_soul(self):
        """An older soul.md has the name written in ("You are Gemma"). Turn that name into
        {name} once, so the configured name is used from now on. A backup is kept."""
        text = self.soul_path.read_text(encoding="utf-8")
        if "{name}" in text:
            return
        m = re.search(r"\bYou are ([A-Z][\w-]*)", text)
        if not m:
            return
        old = m.group(1)
        shutil.copy(self.soul_path, self.soul_path.with_name("soul.md.bak"))
        self.soul_path.write_text(re.sub(rf"\b{re.escape(old)}\b", "{name}", text), encoding="utf-8")

    def _add_mission(self):
        """Puts the mission into a soul.md from before there was one, in front of its first section. Your
        own text stays as it is, and a copy is kept. Once only: if you take the mission out, it stays out."""
        settings = self.load_settings()
        if settings.get("mission_added"):
            return
        text = self.soul_path.read_text(encoding="utf-8")
        if MISSION_HEADING.lower() not in text.lower():
            shutil.copy(self.soul_path, self.soul_path.with_name("soul.before-mission.md"))
            first = re.search(r"^## ", text, re.M)
            at = first.start() if first else len(text)
            before = text[:at].rstrip()
            text = (before + "\n\n" if before else "") + MISSION + ("\n" + text[at:] if first else "")
            self.soul_path.write_text(text, encoding="utf-8")
            print(f"Added the mission to {self.soul_path}. The old version is kept as soul.before-mission.md.")
        self.save_settings({**settings, "mission_added": True})

    def soul(self, name):
        return self.soul_path.read_text(encoding="utf-8").strip().replace("{name}", name)

    # ---- index
    def read_index(self):
        """Returns (core_facts, {topic_file: description})."""
        core, topics, section = [], {}, None
        for ln in self.index_path.read_text(encoding="utf-8").splitlines():
            if ln.startswith("## "):
                section = ln[3:].strip().lower()
                continue
            if not ln.startswith("- "):
                continue
            item = ln[2:].strip()
            if section and section.startswith("core") and item:
                core.append(item)
            elif section and section.startswith("topic"):
                m = re.match(r"([\w.-]+\.md)\s*[:\-\u2013\u2014]\s*(.*)$", item)
                if m:
                    topics[m.group(1)] = m.group(2).strip()
        return core, topics

    def write_index(self, core, topics):
        body = MEMORY_HEADER + "\n## Core\n" + "".join(f"- {c}\n" for c in core)
        body += "\n## Topics\n" + "".join(f"- {t}: {d}\n" for t, d in sorted(topics.items()))
        self.index_path.write_text(body, encoding="utf-8")

    def user_name(self):
        for fact in self.read_index()[0]:
            m = re.search(r"\bname is ([A-Z][\w-]*)", fact, re.I)
            if m:
                return m.group(1)
        return "the user"

    # ---- topic files
    def topic_facts(self, topic_file):
        p = self.memories / topic_file
        if not p.exists():
            return []
        return [ln[2:].strip() for ln in p.read_text(encoding="utf-8").splitlines()
                if ln.startswith("- ") and ln[2:].strip()]

    def add_journal(self, entry):
        """One line in today's journal file."""
        day = self.journal / f"{datetime.now():%Y-%m-%d}.md"
        if not day.exists():
            day.write_text(f"# {datetime.now():%A, %B %d, %Y}\n\n", encoding="utf-8")
        with day.open("a", encoding="utf-8") as fh:
            fh.write(f"- {datetime.now():%H:%M} {entry}\n")

    def read_journal(self, day):
        """The lines of one day's journal ('HH:MM what it was about'), oldest first."""
        p = self.journal / f"{day:%Y-%m-%d}.md"
        if not p.exists():
            return []
        return [ln[2:].strip() for ln in p.read_text(encoding="utf-8").splitlines()
                if ln.startswith("- ") and ln[2:].strip()]

    def write_topic(self, topic_file, facts):
        title = topic_file[:-3].replace("-", " ").title()
        (self.memories / topic_file).write_text(f"# {title}\n\n" + "".join(f"- {f}\n" for f in facts),
                                                encoding="utf-8")


CARE_ITEM_SCHEMA = {"type": "array", "items": {
    "type": "object", "required": ["about", "ask", "offer", "importance"],
    "properties": {"about": {"type": "string"}, "ask": {"type": "string"}, "offer": {"type": "string"},
                   "importance": {"type": "integer"}, "noted": {"type": "string"}}}}


def care_instructions(user, open_items, with_done=True):
    """The part of a learning prompt that finds things worth following up on."""
    listing = "\n".join(f"- {it['about']}" for it in open_items) or "- (none)"
    out = (
        f"Also give 'care': things going on in {user}'s life that a close friend would remember and "
        "check on later: someone unwell or hurt (them, their family, a pet), stress or a worry, an "
        "upcoming exam, interview, deadline, appointment, trip or big event. For each: 'about', a "
        "short note of who and what (e.g. 'Son is sick with a fever.'); 'ask', the warm question to "
        f"ask {user} about it next time, spoken to them as 'you' (e.g. 'How is your son feeling "
        "today? Is the fever coming down?'); 'offer', one concrete way you, a voice assistant on "
        "their computer, could help, spoken to them (e.g. 'I can remind you when his next dose is "
        "due, or look up what helps a fever.'); 'importance' 1 to 3 (3 = health, family or "
        "something big). Leave out anything already on the open list below. Return an empty list "
        "if there's nothing.\n"
    )
    if with_done:
        out += ("Also give 'care_done': open items that the conversation shows are over or better "
                "(e.g. 'he's fine now'), copied exactly from the list; otherwise an empty list.\n")
    return out + f"\nOpen care items:\n{listing}"


class Care:
    """Things going on in your life that a friend would ask about later: someone who's unwell, an
    exam, an interview, a trip, a worry. Kept in care.json (yours to read and edit).

    They're found while memory is learned. The daily greeting asks about the most important open
    one and offers to help; a check-in may ask about another. Each is asked about at most once a
    day, and it's dropped when you say it's over or better, after CARE_MAX_ASKS asks, or after
    CARE_KEEP_DAYS days."""

    def __init__(self, home):
        self.path = home.care_path
        self.lock = threading.Lock()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("items", [])
                return data
        except (OSError, ValueError):
            pass
        return {"seeded": False, "items": []}

    def _store(self, data):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    @property
    def seeded(self):
        """Have the notes from before care.json existed been looked through once?"""
        with self.lock:
            return bool(self._load().get("seeded"))

    def mark_seeded(self):
        with self.lock:
            data = self._load()
            data["seeded"] = True
            self._store(data)

    @staticmethod
    def _live(it, now):
        try:
            noted = datetime.strptime(str(it.get("noted", ""))[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            noted = now
        return (not it.get("done") and int(it.get("asks", 0)) < CARE_MAX_ASKS
                and now - noted <= timedelta(days=CARE_KEEP_DAYS))

    def open_items(self, now=None):
        now = now or datetime.now()
        with self.lock:
            return [it for it in self._load()["items"] if self._live(it, now)]

    def add(self, items, seeded=None):
        """items: dicts {about, ask, offer, importance, noted?}. The same worry mentioned again is
        refreshed rather than added twice. Returns the 'about' of each new item."""
        added = []
        with self.lock:
            data = self._load()
            for it in items:
                about = str(it.get("about", "")).strip()
                if len(about) < 4:
                    continue
                try:
                    importance = max(1, min(3, int(it.get("importance") or 2)))
                except (TypeError, ValueError):
                    importance = 2
                entry = {"about": about, "ask": str(it.get("ask", "")).strip(),
                         "offer": str(it.get("offer", "")).strip(), "importance": importance,
                         "noted": it.get("noted") or stamp_now(), "asks": 0, "last_asked": ""}
                same = next((o for o in data["items"]
                             if not o.get("done") and similar(o["about"], about) >= 0.75), None)
                if same:
                    same.update({k: entry[k] for k in ("about", "ask", "offer", "importance", "noted")
                                 if entry[k]})
                    continue
                data["items"].append(entry)
                added.append(about)
            if seeded is not None:
                data["seeded"] = seeded
            data["items"] = data["items"][-40:]
            self._store(data)
        return added

    def resolve(self, abouts):
        """Mark items as over ('he's better now'). Returns how many."""
        n = 0
        with self.lock:
            data = self._load()
            for a in abouts:
                for o in data["items"]:
                    if not o.get("done") and similar(o["about"], str(a)) >= 0.75:
                        o["done"] = stamp_now()
                        n += 1
            if n:
                self._store(data)
        return n

    def pick(self, now=None):
        """The open item to ask about now: not yet asked today, most important, then newest."""
        now = now or datetime.now()
        today = f"{now:%Y-%m-%d}"
        items = [it for it in self.open_items(now) if not str(it.get("last_asked", "")).startswith(today)]
        if not items:
            return None
        return max(items, key=lambda it: (it.get("importance", 2), str(it.get("noted", ""))))

    def mark_asked(self, about):
        with self.lock:
            data = self._load()
            for o in data["items"]:
                if o["about"] == about:
                    o["asks"] = int(o.get("asks", 0)) + 1
                    o["last_asked"] = stamp_now()
            self._store(data)


class Memory:
    """Skill-style memory: an index that's always read, topic files loaded only when relevant."""

    def __init__(self, home, model, presence, name):
        self.home, self.model, self.presence = home, model, presence
        self.lock = threading.RLock()
        self.care = Care(home)   # things to ask about later (a sick child, an exam)
        self.recent_topics = []  # the topics chosen last time (check-ins use them too)

    # ---- choosing what to load
    def select_topics(self, user_text, context_text="", prefix=None):
        """The model picks which topic files to open, like picking skills: it reads the index
        (each topic's name, description and two of its newest notes), the recent conversation
        and what was just said, and chooses up to MAX_TOPICS_PER_TURN files, or none.

        One small, structured model call per turn. The recent conversation is part of what it
        reads, so follow-ups like "and what about her birthday?" still get the right notes.
        If the call fails, the topics from last time are used.

        prefix: the messages the answer will be sent with (system prompt + conversation). The
        question is then asked right after them, so Ollama reuses what it has already read for
        both this call and the answer, instead of re-reading the whole conversation for the
        answer (on one GPU, any different prompt in between throws that work away)."""
        core, topics = self.home.read_index()
        if not topics:
            return []
        listing = []
        for t, desc in topics.items():
            examples = [fact_text(f)[:100] for f in self.home.topic_facts(t)[-2:]]
            listing.append(f"- {t}: {desc}" + (f" (e.g. {'; '.join(examples)})" if examples else ""))
        prompt = (
            "You are choosing which memory files to open before answering the user. Each file holds "
            "notes about the user on one topic.\n\n"
            "Memory files:\n" + "\n".join(listing) + "\n\n"
            + ("The recent conversation is above.\n\n" if prefix else
               f"Recent conversation:\n{context_text[-600:] or '(none)'}\n\n") +
            f"The user just said: {user_text[:1500]}\n\n"
            f"Pick at most {MAX_TOPICS_PER_TURN} files whose notes could help answer or personalize "
            "the reply, most useful first. Include a file when the message or the recent "
            "conversation is about something it covers, even indirectly (a person, a plan, a "
            "preference). Return an empty list if none would help."
        )
        schema = {"type": "object", "required": ["files"], "properties": {"files": {
            "type": "array", "items": {"type": "string", "enum": list(topics)}}}}
        try:
            if prefix:
                chosen = ollama_chat(self.model, list(prefix) + [{"role": "user", "content": prompt}],
                                     schema=schema).get("files", [])
            else:
                chosen = ollama_json(self.model, prompt, schema).get("files", [])
        except Exception as e:
            self.presence.note(f"[memory] topic choice skipped ({e}); using last time's topics")
            chosen = list(self.recent_topics)
        result = [t for i, t in enumerate(chosen) if t in topics and t not in chosen[:i]]
        result = result[:MAX_TOPICS_PER_TURN]
        self.recent_topics = result
        return result

    def core_block(self):
        """Core facts + list of topics. Changes rarely, so Ollama can reuse its cached prompt."""
        core, topics = self.home.read_index()
        out = ("# What you know about the user\n(Each note shows when it was noted. When notes disagree, "
               "the newer one is right; an old note may be out of date.)\n" +
               ("\n".join(f"- {for_prompt(c)}" for c in core) or "- Nothing yet."))
        if topics:
            out += "\n\nYou also keep notes on these topics (shown to you when relevant): " + \
                   ", ".join(t[:-3].replace("-", " ") for t in topics) + "."
        return out

    def notes_block(self, topic_files):
        """The selected topic files, for this one reply."""
        out, budget = "", MEMORY_CHARS_PER_TURN
        for t in topic_files:
            facts = self.home.topic_facts(t)[-25:]  # newest notes first matter most
            text = f"Notes on {t[:-3].replace('-', ' ')}: " + " ".join(for_prompt(f) for f in facts) + "\n"
            out += text[:budget]
            budget -= len(text)
            if budget <= 0:
                break
        return out.strip()

    # ---- saving
    @staticmethod
    def _merge(lines, fact, replaces, stamp):
        """Add a note (dated) to a list of notes. Returns (new list, what happened):
        'new'; 'updated' (it replaced an outdated note, which is removed); 'confirmed' (an old note
        says the same thing: that note gets today's date instead of a copy); or None (nothing to do)."""
        out, dropped = list(lines), False
        if replaces:  # the one note closest to what the model named is the outdated one
            scores = [similar(fact_text(ln), replaces) for ln in out]
            best = max(range(len(out)), key=scores.__getitem__, default=None)
            if best is not None and scores[best] >= 0.85:
                out.pop(best)
                dropped = True
        for i, ln in enumerate(out):
            if same_note(fact, fact_text(ln)):
                out.pop(i)
                out.append(stamped(fact_text(ln), stamp))  # confirmed again: newer date, at the end
                return out, ("updated" if dropped else "confirmed")
        out.append(stamped(fact, stamp))
        return out, ("updated" if dropped else "new")

    def save(self, items, cancel=None):
        """items: list of dicts {fact, topic, topic_description, core, replaces}. Every note is
        stored with the date and time it was noted. A note that's already there (even reworded a
        little) isn't added twice; its date is refreshed. 'replaces' names an outdated note to
        remove. Returns the notes that are new or updated."""
        saved, stamp = [], stamp_now()
        with self.lock:
            core, topics = self.home.read_index()
            touched = set()
            for it in items:
                fact = str(it.get("fact", "")).strip().lstrip("-• ").strip()
                if len(fact) < 4:
                    continue
                replaces = str(it.get("replaces") or "").strip()
                replaces = re.sub(r"^[-\s]*\([^)]*\)\s*", "", replaces)  # without a copied "(topic, date)"
                if it.get("core"):
                    core, what = self._merge(core, fact, replaces, stamp)
                    if what in ("new", "updated"):
                        saved.append(fact)
                    continue
                if any(same_note(fact, fact_text(c)) for c in core):
                    continue  # already a core fact
                topic_file = slugify(str(it.get("topic") or "general")) + ".md"
                facts, what = self._merge(self.home.topic_facts(topic_file), fact, replaces, stamp)
                self.home.write_topic(topic_file, facts)
                if topic_file not in topics:
                    desc = str(it.get("topic_description") or "").strip() or \
                        f"Facts about {topic_file[:-3].replace('-', ' ')}."
                    topics[topic_file] = desc
                touched.add(topic_file)
                if what in ("new", "updated"):
                    saved.append(fact)
            self.home.write_index(core, topics)
        for t in touched:
            if len(self.home.topic_facts(t)) > TOPIC_TIDY_AT:
                self.tidy(t, cancel)
        return saved

    def _fact_schema(self, care=False):
        schema = {"type": "object", "required": ["facts"], "properties": {"facts": {"type": "array", "items": {
            "type": "object", "required": ["fact", "topic", "core"],
            "properties": {"fact": {"type": "string"}, "topic": {"type": "string"},
                           "topic_description": {"type": "string"}, "core": {"type": "boolean"},
                           "replaces": {"type": "string"}}}}}}
        if care:  # also: things to follow up on, and ones that are over
            schema["required"] = ["facts", "care", "care_done"]
            schema["properties"]["care"] = CARE_ITEM_SCHEMA
            schema["properties"]["care_done"] = {"type": "array", "items": {"type": "string"}}
        return schema

    def _known_block(self):
        """What's already known, newest first, so the learner doesn't note anything twice."""
        core, topics = self.home.read_index()
        notes = [(split_fact(c)[0], "core", fact_text(c)) for c in core]
        for t in topics:
            notes += [(split_fact(f)[0], t[:-3], fact_text(f)) for f in self.home.topic_facts(t)]
        notes.sort(key=lambda n: n[0], reverse=True)  # undated (older) notes last
        out, used = [], 0
        for when, topic, text in notes:
            line = f"- ({topic}{', ' + when[:10] if when else ''}) {text}"
            if used + len(line) > KNOWN_CHARS_FOR_LEARNING:
                break
            out.append(line)
            used += len(line)
        return "\n".join(out) or "- (nothing yet)"

    def _classify_prompt(self, intro):
        core, topics = self.home.read_index()
        listing = "\n".join(f"- {t[:-3]}: {d}" for t, d in topics.items()) or "- (no topics yet)"
        return (
            f"{intro}\n\nWhat you already know about the user (topic, date noted):\n"
            f"{self._known_block()}\n\nExisting topics:\n{listing}\n\n"
            "For each fact give: 'fact' as a short third-person sentence without the word 'user' "
            "(e.g. 'Has a sister named Priya.'); 'topic' as one existing topic name when it fits, "
            "otherwise a new short lowercase topic name like 'health', 'travel', 'hobbies'; "
            "'topic_description' as one line describing a NEW topic's contents (empty for existing); "
            "'core' true only for a few fundamental identity facts (name, where they live, "
            "occupation, closest family), otherwise false; 'replaces' as the text of an already-known "
            "fact that this one updates or contradicts (a new job, a move, a changed plan), copied "
            "exactly as listed above, otherwise an empty string. Never list a fact that's already "
            "known, even in other words."
        )

    def learn_from(self, exchanges, cancel=None):
        """exchanges: list of (user_text, reply). One model call for the whole batch."""
        convo = "\n".join(f"User: {u}\nAssistant: {a}" for u, a in exchanges)
        intro = (
            "You maintain long-term memory about the user of a voice assistant.\n\n"
            f"Recent exchanges:\n{convo}\n\n"
            "List NEW, lasting facts about the user that the USER stated or clearly implied: "
            "people in their life, pets, work, projects, preferences, routines, goals, health, "
            "plans, important dates. Skip questions, small talk, temporary moods and things only "
            "the assistant said. Return an empty list if there is nothing new."
        )
        try:
            prompt = (self._classify_prompt(intro) + "\n\n" +
                      care_instructions(self.home.user_name(), self.care.open_items()))
            out = ollama_json(self.model, prompt, self._fact_schema(care=True), cancel)
            added = self.care.add(out.get("care", [])[:3])
            if added:
                self.presence.note("[care] will check in about: " + " | ".join(added))
            done = self.care.resolve(out.get("care_done", []))
            if done:
                self.presence.note(f"[care] {done} thing{'s' if done != 1 else ''} resolved")
            # reminders are kept in reminders.json; a note about one is soon wrong
            facts = [f for f in out.get("facts", []) if not REMINDER_NOTE.search(str(f.get("fact", "")))]
            return self.save(facts[:8], cancel)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[memory] skipped: {e}")
            return []

    def seed_care(self, journal_text="", cancel=None):
        """Once, when care.json is new: look through the last two weeks of notes and journal for
        things to follow up on, so a worry noted before this feature existed isn't missed."""
        cutoff = f"{datetime.now() - timedelta(days=14):%Y-%m-%d}"
        core, topics = self.home.read_index()
        notes = list(core)
        for t in topics:
            notes += self.home.topic_facts(t)
        recent = [f"- ({split_fact(n)[0][:10]}) {fact_text(n)}" for n in notes
                  if split_fact(n)[0][:10] >= cutoff]
        if not recent and not journal_text.strip():
            self.care.mark_seeded()
            return []
        user = self.home.user_name()
        prompt = (f"These are recent notes about {user} (with the date each was noted) and recent "
                  f"journal entries of what {user} talked about with their voice assistant.\n\n"
                  "Notes:\n" + ("\n".join(recent[-60:]) or "- (none)") +
                  "\n\nJournal:\n" + (journal_text[-3000:] or "(none)") + "\n\n" +
                  care_instructions(user, self.care.open_items(), with_done=False) +
                  "\n\nOnly include things that may still be going on. For each, also give 'noted': "
                  "the date (YYYY-MM-DD) of the note or journal day it comes from.")
        schema = {"type": "object", "required": ["care"], "properties": {"care": CARE_ITEM_SCHEMA}}
        try:
            out = ollama_json(self.model, prompt, schema, cancel)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[care] looking through recent notes skipped: {e}")
            return []
        items = []
        for it in out.get("care", [])[:5]:
            when = str(it.get("noted", "")).strip()[:10]
            it["noted"] = f"{when} 09:00" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", when) else None
            items.append(it)
        added = self.care.add(items, seeded=True)
        if added:
            self.presence.note("[care] from recent notes, will check in about: " + " | ".join(added))
        return added

    def remember(self, said):
        """Explicit 'remember that ...' — always saves something."""
        intro = f"The user asked you to remember this: \"{said}\". Turn it into one or more facts."
        try:
            out = ollama_json(self.model, self._classify_prompt(intro), self._fact_schema())
            items = out.get("facts", []) or [{"fact": said, "topic": "general", "core": False}]
        except Exception:
            items = [{"fact": said, "topic": "general", "core": False}]
        return self.save(items)

    def forget(self, phrase):
        """Remove the notes that contain every meaningful word of the phrase, and return them. A
        phrase that names nothing ("it", "everything") removes nothing. The notes are saved to
        forgotten.json first, so unforget() can put them back; if that fails, nothing is removed."""
        words = forget_words(phrase)
        if not words:
            return []
        with self.lock:
            core, topics = self.home.read_index()
            files = {None: core, **{t: self.home.topic_facts(t) for t in topics}}  # None = core facts
            gone = [{"topic": t, "description": topics.get(t, ""), "position": i, "note": f}
                    for t, facts in files.items() for i, f in enumerate(facts) if note_matches(words, f)]
            if not gone:
                return []
            self._store_forgotten(self._load_forgotten() +
                                  [{"when": stamp_now(), "phrase": phrase.strip(), "notes": gone}])
            for t in {g["topic"] for g in gone}:
                keep = [f for f in files[t] if not note_matches(words, f)]
                if t is None:
                    core = keep
                elif keep:
                    self.home.write_topic(t, keep)
                else:
                    (self.home.memories / t).unlink(missing_ok=True)
                    topics.pop(t)
            self.home.write_index(core, topics)
        return [g["note"] for g in gone]

    def unforget(self):
        """Put back the notes removed by the latest forget(), where they were. Asking again goes one
        request further back. Returns the notes it put back."""
        with self.lock:
            batches = self._load_forgotten()
            if not batches:
                return []
            core, topics = self.home.read_index()
            files, restored = {None: core}, []
            for g in batches[-1]["notes"]:
                t = g["topic"]
                facts = files.setdefault(t, self.home.topic_facts(t) if t else core)
                if g["note"] not in facts:
                    facts.insert(g["position"], g["note"])
                restored.append(g["note"])
                if t and t not in topics:
                    topics[t] = g["description"]
            for t, facts in files.items():
                if t:
                    self.home.write_topic(t, facts)
            self.home.write_index(core, topics)
            self._store_forgotten(batches[:-1])
        return restored

    def forgot_just_now(self):
        """Was something forgotten in the last few minutes? (Then a bare "undo" means that.)"""
        since = f"{datetime.now() - timedelta(minutes=UNDO_FORGET_MINUTES):%Y-%m-%d %H:%M}"
        with self.lock:
            return any(b["when"] >= since for b in self._load_forgotten()[-1:])

    def _load_forgotten(self):
        """The forget requests that can still be undone, oldest first."""
        cutoff = f"{datetime.now() - timedelta(days=FORGOTTEN_KEEP_DAYS):%Y-%m-%d %H:%M}"
        try:
            data = json.loads(self.home.forgotten_path.read_text(encoding="utf-8"))
            return [b for b in data if b["when"] >= cutoff and b["notes"]]
        except FileNotFoundError:
            return []
        except (ValueError, TypeError, KeyError) as e:
            self.presence.note(f"[memory] ignoring {self.home.forgotten_path.name} ({e})")
            return []

    def _store_forgotten(self, batches):
        path = self.home.forgotten_path
        if not batches:
            path.unlink(missing_ok=True)
            return
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(batches, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def tidy(self, topic_file, cancel=None):
        """Merge notes that say the same thing and drop ones a newer note has replaced. Each kept
        note keeps the newest date of the notes it came from. Returns True if anything changed."""
        facts = self.home.topic_facts(topic_file)
        if len(facts) < 2:
            return False
        listing = "\n".join(f"{i}. [{split_fact(f)[0] or 'date unknown'}] {fact_text(f)}"
                            for i, f in enumerate(facts, 1))
        prompt = (
            f"These are notes about the user on the topic '{topic_file[:-3]}', each with the date it "
            "was noted. Merge notes that say the same thing (even in different words) into one, and "
            "drop notes that a newer note has replaced or contradicted. Keep everything else, worded "
            "as it is. For each note you keep, give its 'text' and 'from': the numbers of the "
            "original notes it comes from. Also write a one-line 'description' of what this topic "
            "file covers.\n\n" + listing
        )
        schema = {"type": "object", "required": ["notes", "description"], "properties": {
            "notes": {"type": "array", "items": {"type": "object", "required": ["text", "from"], "properties": {
                "text": {"type": "string"}, "from": {"type": "array", "items": {"type": "integer"}}}}},
            "description": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema, cancel)
        except Interrupted:
            return False  # it gets tidied next time
        except Exception as e:
            self.presence.note(f"[memory] tidy of {topic_file} skipped: {e}")
            return False
        merged = []
        for n in out.get("notes", []):
            text = str(n.get("text", "")).strip().lstrip("-• ").strip()
            dates = [split_fact(facts[i - 1])[0] for i in n.get("from", []) if 1 <= i <= len(facts)]
            if text:
                merged.append((max(dates, default=""), text))  # '' = no date known (an older note)
        # Safety: a model that returns nothing, or throws most notes away, is ignored.
        if not merged or len(merged) > len(facts) or len(merged) < len(facts) // 3:
            return False
        merged.sort(key=lambda n: n[0])  # oldest first, as in the file
        new = [stamped(text, when) if when else text for when, text in merged]
        if [fact_text(f) for f in new] == [fact_text(f) for f in facts]:
            return False  # nothing to merge
        with self.lock:
            backup = self.home.memories / f"{topic_file[:-3]}.backup.txt"
            backup.write_text("\n".join(facts), encoding="utf-8")
            self.home.write_topic(topic_file, new)
            core, topics = self.home.read_index()
            if out.get("description"):
                topics[topic_file] = out["description"].strip()
            self.home.write_index(core, topics)
        self.presence.note(f"[memory] tidied {topic_file}: {len(facts)} -> {len(new)} notes")
        return True

    def housekeeping(self, cancel=None):
        """The weekly tidy: near-duplicate core facts are merged (the newer one is kept), and every
        topic file is tidied by the model. Raises Interrupted if you start talking meanwhile, so
        the whole pass runs again at the next quiet moment. Returns how many files changed."""
        changed = 0
        with self.lock:
            if self.home.forgotten_path.exists():
                self._store_forgotten(self._load_forgotten())  # the expired ones go for good
            core, topics = self.home.read_index()
            kept = []
            for c in core:
                twin = next((i for i, k in enumerate(kept) if same_note(fact_text(c), fact_text(k))), None)
                if twin is None:
                    kept.append(c)
                elif split_fact(c)[0] >= split_fact(kept[twin])[0]:
                    kept[twin] = c
            if len(kept) != len(core):
                self.home.write_index(kept, topics)
                changed += 1
        for t in list(topics):
            if cancel is not None and cancel.is_set():
                raise Interrupted()
            if self.tidy(t, cancel):
                changed += 1
        if cancel is not None and cancel.is_set():
            raise Interrupted()
        return changed


# ================================================================ the ongoing conversation

class Conversation:
    """One endless conversation: recent turns word-for-word + a rolling summary of the rest."""

    def __init__(self, home, model, presence, name):
        self.home, self.model, self.presence, self.name = home, model, presence, name
        self.lock = threading.Lock()
        self.summary, self.turns = "", []
        if home.conversation_path.exists():
            try:
                data = json.loads(home.conversation_path.read_text(encoding="utf-8"))
                self.summary, self.turns = data.get("summary", ""), data.get("turns", [])
            except Exception:
                pass

    def save(self):
        with self.lock:
            data = {"summary": self.summary, "turns": self.turns}
        self.home.conversation_path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    def add(self, user, assistant):
        stamp = datetime.now().strftime("%a %H:%M")
        day = f"{datetime.now():%Y-%m-%d}"  # lets recall find what was said on a day before it's journaled
        with self.lock:
            self.turns.append({"role": "user", "content": user, "time": stamp, "date": day})
            self.turns.append({"role": "assistant", "content": assistant, "time": stamp, "date": day})
        self.save()

    def recent_text(self, n=6):
        return "\n".join(f"{t['role']}: {t['content']}" for t in self.turns[-n:])

    def messages(self):
        """The conversation for the model: every turn not yet folded into the summary (normally
        12 to 18 messages), minus replies that recited the background note (and the message each
        answered), so that pattern never gets copied. Words only: screenshots are never kept.

        It starts from a fixed point on purpose. A window that slid forward by one exchange each
        turn would change the start of the prompt, and Ollama would re-read the whole
        conversation before every answer instead of reusing it."""
        out = []
        for t in self.turns[-MAX_HISTORY:]:
            if t["role"] == "assistant" and is_recital(t["content"]):
                if out and out[-1]["role"] == "user":
                    out.pop()
                continue
            out.append({"role": t["role"], "content": t["content"]})
        return out

    def needs_compaction(self):
        return len(self.turns) > RECENT_TURNS

    def compact(self, cancel=None):
        """Fold the oldest turns into the summary and the daily journal."""
        with self.lock:
            if len(self.turns) <= RECENT_TURNS:
                return
            old = self.turns[:COMPACT_CHUNK]
        user = self.home.user_name()
        text = "\n".join(f"[{t.get('time', '')}] {user if t['role'] == 'user' else self.name}: "
                         f"{t['content']}" for t in old)
        prompt = (
            f"You keep a running summary of an ongoing conversation between {user} and their voice "
            f"assistant {self.name}.\n"
            f"Current summary:\n{self.summary or '(empty)'}\n\n"
            f"Older messages to fold in:\n{text}\n\n"
            f"Always call them {user}, never 'the user'. {user}'s projects and plans are {user}'s, "
            f"not {self.name}'s. "
            "Return 'summary': the updated running summary in at most 120 words, keeping what is "
            "still relevant (open questions, plans, ongoing topics, anything that matters in their "
            "life such as someone unwell, a worry or good news) and dropping trivia; and "
            "'journal': one or two sentences describing what these messages were about."
        )
        schema = {"type": "object", "required": ["summary", "journal"],
                  "properties": {"summary": {"type": "string"}, "journal": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema, cancel)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[memory] summary skipped: {e}")
            return
        with self.lock:
            self.summary = out.get("summary", self.summary).strip()
            self.turns = self.turns[len(old):]
        self.save()
        entry = out.get("journal", "").strip()
        if entry:
            self.home.add_journal(entry)


# ================================================================ reminders

_ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
          "eighteen", "nineteen"]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
NUMBER_WORDS = {"a": 1, "an": 1, "a couple of": 2, "couple of": 2,
                **{w: n for n, w in enumerate(_ONES + _TEENS, 1)},
                **{w: n * 10 for n, w in enumerate(_TENS, 2)},
                **{f"{t} {o}": n * 10 + k for n, t in enumerate(_TENS, 2) for k, o in enumerate(_ONES, 1)}}
REMIND = re.compile(r"\bremind me\b|\b(?:set|create|add|make)(?: up)?(?: me)? (?:an? |another )?(?:new )?reminder\b", re.I)

# Lengths of time: '20 minutes', 'an hour and a half', '1 hour and 30 minutes', '2 hours, 5 minutes'.
_UNIT = r"(?:weeks?|days?|hours?|hrs?|minutes?|mins?|seconds?|secs?)\b"
_NUMBER = (r"(?:\d{1,4}(?:\.\d+)?|(?:" + "|".join(_TENS) + r")(?:[- ](?:" + "|".join(_ONES) + r"))?|"
           + "|".join(sorted(_ONES + _TEENS, key=len, reverse=True)) + r"|(?:a )?couple of|an?)")
_FRACTION = r"(?:\s+and\s+(?:a\s+)?(?:half|quarter))"
_LENGTH = (r"(?:(?:a )?half[- ](?:an? )?" + _UNIT + r"|(?:a |three )?quarters? of an hour\b|"
           + _NUMBER + _FRACTION + r"?[\s-]*" + _UNIT + r"(?:" + _FRACTION + r"\b)?)")
DURATION = _LENGTH + r"(?:,?\s+(?:and\s+)?" + _LENGTH + r")*"
RELATIVE = re.compile(rf"\bin\s+({DURATION})(?:\s+from now\b)?|\b({DURATION})\s+from now\b", re.I)
UNIT_SECONDS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text):
    """'1 hour and 30 minutes' or 'an hour and a half' as a timedelta."""
    total = 0
    for m in re.finditer(_LENGTH, text.lower()):
        part = m.group(0)
        if "of an hour" in part:
            total += 2700 if part.startswith("three") else 900
            continue
        unit = UNIT_SECONDS[re.search(_UNIT, part).group(0)[0]]
        if re.match(r"(?:a )?half", part):
            total += unit / 2
            continue
        n = re.match(_NUMBER, part).group(0).replace("-", " ")
        amount = float(n) if n[0].isdigit() else NUMBER_WORDS[n]
        if fraction := re.search(r"\b(half|quarter)\b", part):
            amount += 0.5 if fraction.group(1) == "half" else 0.25
        total += amount * unit
    return timedelta(minutes=-(-total // 60))  # reminders are kept to the minute, so round up


# Cancelling and changing: 'cancel my reminder to stretch', 'move the 3 pm reminder to 4 pm'.
# Both must start the sentence, so 'remind me to cancel my gym membership' still sets a reminder.
_LEAD = (r"^\s*(?:(?:please|kindly|hey|ok|okay|yes|yeah|yep|sure|alright|well|so|and|then|also|just|actually|no|now|"
         r"can you|could you|would you|will you|can we|let's|go ahead and|i want to|i want you to|i need you to|"
         r"i'd like to|i'd like you to|i would like to|i would like you to)[\s,.]+)*")
_THE_REMINDER = r"(?=\s+(?:\S+\s+){0,6}?\S*reminders?\b)\s+(?P<rest>.+)$"
CANCEL_REMINDER = re.compile(
    _LEAD + r"(?:(?P<verb>cancel|delete|remove|clear|erase|drop|scrap|dismiss|get rid of|turn off|stop|forget)"
    + _THE_REMINDER + r"|(?:don['\u2019]?t|do not|stop|no need to)\s+remind(?:ing)? me\b\s*(?P<dont>.+)$)", re.I | re.S)
CHANGE_REMINDER = re.compile(
    _LEAD + r"(?P<verb>change|modify|adjust|alter|move|reschedule|update|edit|shift|bring|postpone|delay|push|extend)"
    + _THE_REMINDER, re.I | re.S)
PUT_OFF = {"postpone", "delay", "push", "extend"}  # these mean 'later' without saying so
SHIFT = re.compile(rf"\b((?:(?:by|for|back|up|forward)\s+)*)({DURATION})(\s+(?:later|earlier|sooner|back|up|forward))?"
                   r"[\s,.!?]*(?:please)?[\s.!?]*$", re.I)

# What the model gets to decide about: anything cancel() and change() don't recognise. See toolbox.py.
REMINDER_TALK = re.compile(r"\b(?:remind\w*|alarm|nudge|notify|alert me|ping me|wake me|let me forget)\b", re.I)
# Answers to 'Should I cancel that one?'
YES_WORDS = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "correct", "right", "exactly", "absolutely",
             "definitely", "please", "do", "go"}
YES_FILLER = set("ahead and that it this the one reminder i would i'd like to want you can could thank thanks".split())
NO = re.compile(r"^(?:no|nope|nah|never ?mind|don't(?: do (?:it|that))?|do not|leave (?:it|that)|forget it)\b\s*"
                r"(?:thanks|thank you|please|leave it|it's fine|that's fine)?\s*")
ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "last": -1}
ANSWER_WITHIN = timedelta(minutes=3)  # how long a question about a reminder stays open

# A time of day: '3 pm', '4:30', 'at 4', "5 o'clock", 'noon'.
_HOUR = r"\d{1,2}|" + "|".join(_ONES + _TEENS[:3])
CLOCK = re.compile(rf"\b(?:(?:at|for|around)\s+)?(?:(?P<word>noon|midday|midnight)|(?P<h>{_HOUR})(?::(?P<m>\d\d))?"
                   r"\s*(?P<half>am|pm|o'clock))\b"
                   r"|\b(?:(?:at|for|around)\s+)?(?P<h2>\d{1,2}):(?P<m2>\d\d)\b"
                   rf"|\b(?:at|for|around)\s+(?P<h3>{_HOUR})\b(?!\s*{_UNIT})")
DAY = re.compile(r"\b(?:(?:on|for)\s+)?(today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b")
PART_OF_DAY = {"morning": (0, 12), "afternoon": (12, 17), "evening": (17, 24), "night": (17, 24)}
# Words that can make up a new time. If anything else is in it, it's new text for the reminder.
TIME_FILLER = {"at", "on", "in", "the", "of", "this", "around", "about", "instead", "please", "now", "from", "and", "a"}
TIME_WORDS = re.compile(r"\d+(?::\d\d)?(?:st|nd|rd|th|am|pm)?|today|tonight|tomorrow|noon|midday|midnight|am|pm|"
                        r"o'clock|morning|afternoon|evening|night|next|half|quarter|past|after|week|weekend|month|"
                        r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:jan|febr)uary|march|april|may|june|july|"
                        r"august|(?:septem|octo|novem|decem)ber|" + "|".join(_ONES + _TEENS + _TENS))
# Words that don't say which reminder is meant. Any other word that matches nothing stops the
# command ('all my reminders except the vendor one'), rather than being ignored.
REMINDER_FILLER = set("""a about an and at back any anymore called concerning do for from have i in is it just me my named now of off on one please
    regarding related relating reminder reminders said saying set thank thanks that the these this those time to was which with
    you your""".split())


def plain(text):
    """Lowercase, without punctuation, and with 'p.m.' as 'pm'."""
    text = re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", text.lower().replace("\u2019", "'"))
    return re.sub(r"\s+", " ", re.sub(r"'s\b|[^\w\s':]|:(?!\d)", " ", text)).strip()


def reminder_words(text):
    return [w for w in re.findall(r"[\w':]+", plain(text)) if w not in REMINDER_FILLER]


def stem(word):
    """eat/eating, fruit/fruits, take/taking, city/cities: the part they share."""
    for ending in ("ing", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[:-len(ending)]
            break
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word[:-1] + "i" if len(word) > 3 and word.endswith("y") else word


def similar_word(a, b):
    """'stretch' also matches 'stretching', and 'eat fruits' matches 'eating fruit'."""
    short, long = sorted((a, b), key=len)
    return (stem(a) == stem(b) or
            (len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3))


def heard_reminder(text):
    """Speech-to-text often writes 'remainder' for 'reminder'."""
    if re.search(r"\b(?:divi\w+|quotient|modulo|subtract\w*)\b", text, re.I):
        return text
    return re.sub(r"\bremainder(s?)\b", r"reminder\1", text, flags=re.I)


def said_yes(text, also=()):
    """Is this just a yes ('yeah, please go ahead and do that')? also: other words that mean it."""
    words = set(plain(heard_reminder(text)).split())
    yes = words & (YES_WORDS | set(also))
    if words & {"thanks", "thank"}:
        yes -= {"ok", "okay"}  # 'okay, thanks' ends the subject
    return bool(yes) and words <= YES_WORDS | YES_FILLER | set(also)


# The answer to "Hey Kapil?". Strict on purpose: in a meeting the microphone hears other talk, and
# starting to speak then is worse than asking again later.
_CALL_YES = (r"yes|yeah|yep|yup|sure|ok|okay|mm ?hmm|uh ?huh|go ahead|go on|tell me|what up|what is up|what is it|"
             r"i'm (?:here|listening|free|all ears)|i am (?:here|listening|free|all ears)")
_CALL_FILLER = r"please|hey|hi|hello|i do|i have|a minute|a moment|now"


def answers_call(text, names=()):
    """Is this a yes to being called ('Yes?', 'yeah, go ahead', "I'm here, what's up?")?"""
    said = re.sub(r"[-\s]+", " ", plain(text))
    filler = "|".join([_CALL_FILLER, *(re.escape(n.lower()) for n in names if n)])
    return bool(re.search(rf"\b(?:{_CALL_YES})\b", said) and re.fullmatch(rf"(?:(?:{_CALL_YES}|{filler})\b ?)+", said))


def read_clock(m):
    """(hour, minute, sure) from a CLOCK match; not sure = it could be am or pm. None if it's no time."""
    if m["word"]:
        return (0 if m["word"] == "midnight" else 12), 0, True
    h = m["h"] or m["h2"] or m["h3"]
    hour, minute = int(h) if h.isdigit() else NUMBER_WORDS[h], int(m["m"] or m["m2"] or 0)
    if hour > 23 or minute > 59:
        return None
    if m["half"] in ("am", "pm") and 1 <= hour <= 12:
        return hour % 12 + (12 if m["half"] == "pm" else 0), minute, True
    return hour, minute, not 1 <= hour <= 12


def is_time(text):
    """Is this nothing but a time ('tomorrow at 9'), rather than new words for a reminder?"""
    words = re.sub(DURATION, " 1 ", plain(text)).split()
    rest = [w for w in words if w not in TIME_FILLER]
    return bool(rest) and all(TIME_WORDS.fullmatch(w) for w in rest)


def day_of(word, today):
    if word in ("today", "tonight"):
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    return today + timedelta(days=(WEEKDAYS.index(word) - today.weekday()) % 7 or 7)


def reminder_time(r):
    return datetime.strptime(r["when"], "%Y-%m-%d %H:%M")


def spoken_when(when, now=None):
    """'today at 3:00 PM', 'Friday at 9:00 AM', and with the date when it's a week or more away."""
    now = now or datetime.now()
    days = (when.date() - now.date()).days
    day = "today" if days == 0 else f"{when:%A}" if 0 < days < 7 else f"{when:%A, %B} {when.day}"
    return f"{day} at {when:%I:%M %p}".replace(" 0", " ")


class Reminders:
    def __init__(self, home, model):
        self.path, self.model = home.reminders_path, model
        self.lock = threading.Lock()
        self.latest = None  # the one set or changed last, for 'cancel that reminder'
        self.waiting = None  # the question about a reminder that was just asked (see _ask)

    def _load(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _store(self, items):
        self.path.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")

    def pending(self):
        with self.lock:
            return self._load()

    def parse(self, text, now=None):
        """Returns (when: datetime, what: str) or None."""
        now = now or datetime.now()
        what = None
        m = RELATIVE.search(text)
        if m and re.search(r"hour|hr|min|sec", m.group(0), re.I):
            # 'in 20 minutes' is done exactly, without the model ('in 2 days at 9' is not)
            delta = parse_duration(m.group(1) or m.group(2))
            rest = (text[:m.start()] + " " + text[m.end():])
            rest = re.sub(r".*?(?:" + REMIND.pattern + r")\s*(?:to\s+)?", "", rest, count=1,
                          flags=re.I).strip(" ,.")
            what = re.sub(r"^(to|that|about|for)\s+", "", rest, flags=re.I).strip(" ,.") or None
            if what:
                return now + delta, what
        prompt = (
            f"Current local date and time: {now:%A %Y-%m-%d %H:%M}.\n"
            f"The user said: \"{text}\"\n\n"
            "Extract the reminder. 'when' is the absolute local date and time as YYYY-MM-DD HH:MM. "
            "Resolve relative phrases ('tomorrow at 9', 'tonight', 'at 3' = the next 3 o'clock still "
            "in the future, assume PM for 1 to 7 if unclear). 'what' is what to remind them of, as a "
            "short instruction like 'call the vendor'."
        )
        schema = {"type": "object", "required": ["when", "what"],
                  "properties": {"when": {"type": "string"}, "what": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema)
            when = datetime.strptime(out["when"].strip()[:16], "%Y-%m-%d %H:%M")
            what = what or out["what"].strip()
            if when <= now or not what:
                return None
            return when, what
        except Exception:
            return None

    def add(self, when, what):
        with self.lock:
            items = self._load()
            self.latest = {"when": when.strftime("%Y-%m-%d %H:%M"), "what": what}
            items.append(self.latest)
            items.sort(key=lambda r: r["when"])
            self._store(items)

    def remove(self, gone):
        """Drops these reminders. Returns the ones that were still pending."""
        with self.lock:
            items, removed = self._load(), []
            for r in gone:
                if r in items:
                    items.remove(r)
                    removed.append(r)
            if removed:
                self._store(items)
            return removed

    def update(self, old, when=None, what=None):
        """Changes a reminder's time or text. Returns the new one, or None if it's no longer pending."""
        with self.lock:
            items = self._load()
            if old not in items:
                return None
            new = dict(old, what=what or old["what"])
            if when:
                new["when"] = when.strftime("%Y-%m-%d %H:%M")
            items[items.index(old)] = self.latest = new
            items.sort(key=lambda r: r["when"])
            self._store(items)
            return new

    # ------------------------------------------------------ cancelling and changing by voice
    def find(self, target, now=None):
        """The pending reminders that 'the 3 pm reminder', 'my reminder to stretch' or 'my next
        reminder' could mean, as (reminders, True). If none fits, those that come close, and False."""
        now = now or datetime.now()
        pending = self.pending()

        def matching(words, among, how=all):
            return [r for r in among
                    if how(any(similar_word(w, v) for v in reminder_words(r["what"])) for w in words)]

        words = reminder_words(target)
        if words and (hits := matching(words, pending)):  # first the reminder's own words, which can
            return hits, True                             # include a time ('join the 3 pm call')
        text, hits = plain(target), pending
        if (m := CLOCK.search(text)) and (clock := read_clock(m)):
            hour, minute, sure = clock
            hours = (hour,) if sure else (hour % 12, hour % 12 + 12)
            hits = [r for r in hits if (t := reminder_time(r)).hour in hours and t.minute == minute]
            text = text[:m.start()] + " " + text[m.end():]
        if m := DAY.search(text):
            day = day_of(m.group(1), now.date())
            days = {day, now.date()} if m.group(1) == f"{now:%A}".lower() else {day}
            hits = [r for r in hits if reminder_time(r).date() in days
                    and (m.group(1) != "tonight" or reminder_time(r).hour >= 17)]
            text = text[:m.start()] + " " + text[m.end():]
        if m := re.search(r"\b(?:in the )?(" + "|".join(PART_OF_DAY) + r")\b", text):
            start, end = PART_OF_DAY[m.group(1)]
            hits = [r for r in hits if start <= reminder_time(r).hour < end]
            text = text[:m.start()] + " " + text[m.end():]
        words = reminder_words(text)
        order = [w for w in words if w in ("next", "first", "upcoming", "last", "latest")]
        words = [w for w in words if w not in order]
        found = matching(words, hits)
        if order and order[0] in ("next", "first", "upcoming"):
            found = found[:1]
        elif not words and self.latest in found and (order or re.search(r"\b(?:that|just)\b", text)):
            found = [self.latest]
        if found or not words:
            return found, True
        return matching(words, pending, any), False

    def command(self, text, now=None):
        """Carries out a request to cancel or change a reminder, or the answer to a question about
        one. Returns what to say, or None if the sentence is about something else."""
        now, text = now or datetime.now(), heard_reminder(text)
        return self._answer(text, now) or self.cancel(text, now) or self.change(text, now)

    def _ask(self, question, now, hits=(), verb="", act=None, time_for=None, new=None):
        """Asks something and remembers it, so the next sentence can be the answer: which of the
        hits to do act(reminder) on, the new time for the reminder time_for, or the time for a new reminder that says `new`."""
        self.waiting = {"question": question, "hits": list(hits), "verb": verb, "act": act,
                        "time_for": time_for, "new": new, "until": now + ANSWER_WITHIN}
        if len(hits) == 1:
            self.latest = hits[0]  # 'cancel that reminder' means the one just asked about
        return question

    def _answer(self, text, now):
        w, self.waiting = self.waiting, None
        if not w or now > w["until"]:
            return None
        said = plain(text)
        if m := NO.match(said):
            said = said[m.end():]
            if not said:
                return "Okay, I left it as it is."
        if w["time_for"] or w["new"]:
            said = re.sub(r"^(?:(?:yes|yeah|okay|ok|please|make it|(?:change|move|set) it|to|for)\s+)+", "", said)
            if not is_time(said):
                return None
            if w["new"]:
                return self._new_at(w["new"], said, now)
            return self._set_time(w["time_for"], said, now)
        cancelling = w["verb"] == "cancel"
        verbs = {"cancel", "delete", "remove"} if cancelling else {"change", "move", "update", "modify", w["verb"]}
        if said_yes(said, verbs):
            if len(w["hits"]) == 1:
                return w["act"](w["hits"][0])
            self.waiting = w  # 'yes' doesn't say which
            return w["question"]
        words = [x for x in reminder_words(said) if x not in YES_WORDS | verbs]
        if not words or len(said.split()) > 12:
            return None
        if len(words) == 1 and words[0] in ORDINALS:  # 'the second one', of those that were read out
            shown, n = w["hits"][:5], ORDINALS[words[0]]
            return w["act"](shown[n]) if n < len(shown) else None
        found, exact = self.find(" ".join(x for x in said.split() if x not in YES_WORDS | verbs), now)
        found = [r for r in found if r in w["hits"]]
        return w["act"](found[0]) if exact and len(found) == 1 else None

    def _choose(self, target, now, verb, act):
        """Does act(reminder) on the one that's meant, or asks when that isn't clear."""
        hits, exact = self.find(target, now)
        if exact and hits and all(r == hits[0] for r in hits):
            return act(hits[0])
        return self._which(hits, exact, now, verb, act)

    def _which(self, hits, exact, now, verb, act=None):
        if not self.pending():
            return "You don't have any reminders right now."
        if not hits:
            return "I couldn't find that reminder. You can ask me, what are my reminders?"
        times = [spoken_when(reminder_time(r), now) for r in hits[:5]]
        if act and not exact and len(hits) == 1:
            return self._ask(f"I couldn't find exactly that one. The closest I have is {times[0]}, "
                             f"{hits[0]['what']}. Should I {verb} that one?", now, hits, verb, act)
        listed = ". ".join(f"{t[0].upper()}{t[1:]}, {r['what']}" for t, r in zip(times, hits))
        if not act:
            return f"I couldn't find exactly that, so I left everything as it is. The closest I have: {listed}."
        start = f"You have {len(hits)} reminders like that." if exact else "I couldn't find exactly that one. I have:"
        return self._ask(f"{start} {listed}. Which one should I {verb}?", now, hits, verb, act)

    @property
    def tools(self):
        when = "in the user's own words, like 'today at 10 pm', 'tomorrow at 9' or 'in 2 hours'"
        number = ("integer", "The number of the reminder in the list", True)
        return [
            Tool("set_reminder", "Set a new reminder. Not for one that is already in the list.", self._tool_set, {
                "what": ("string", "What to remind them of, like 'call the vendor'", True),
                "when": ("string", f"When, {when}. Empty if they didn't say.", True)}),
            Tool("change_reminder", "Move a reminder in the list to another time, or change its text.",
                 self._tool_change, {
                     "number": number,
                     "new_time": ("string", f"The new time, {when}", False),
                     "new_text": ("string", "The new text, only if they want it to say something else", False)}),
            Tool("cancel_reminder", "Cancel, remove or delete a reminder, or take it off the list.", self._tool_cancel,
                 {"number": number}),
            Tool("list_reminders", "Read out the reminders, when the user asks which ones there are.", lambda: self.read_out(self.asked[1]), {}),
        ]

    def about(self, text):
        """Could this be about a reminder: does it say so, or name something that's pending?"""
        text = heard_reminder(text)
        words = [w for w in reminder_words(text) if len(w) > 3]
        return bool(REMINDER_TALK.search(text)) or any(
            similar_word(w, v) for r in self.pending() for v in reminder_words(r["what"]) if len(v) > 3 for w in words)

    def context(self, text, now):
        self.asked = (heard_reminder(text), now, self.pending()[:20])  # what the tools' numbers refer to
        return "The user's reminders:\n" + ("\n".join(
            f"{n}. {r['what']} ({spoken_when(reminder_time(r), now)})"
            for n, r in enumerate(self.asked[2], 1)) or "(none)")

    def drop_question(self):
        self.waiting = None

    def _numbered(self, number):
        try:
            n = int(number)
        except (TypeError, ValueError):
            n = 0
        return self.asked[2][n - 1] if 1 <= n <= len(self.asked[2]) else None

    def _tool_set(self, what, when=""):
        now, what = self.asked[1], str(what).strip(" .")
        if not what:
            return None
        at = self._first_time(str(when), now) if str(when).strip() else None
        for r in self.asked[2]:  # the model may set a second one where you meant to move the first
            if at and set(map(stem, reminder_words(what))) == set(map(stem, reminder_words(r["what"]))):
                return self._ask(f"You already have a reminder for {spoken_when(reminder_time(r), now)}, {r['what']}. "
                                 f"Should I move it to {spoken_when(at, now)}?", now, [r], "move",
                                 lambda r: self._move(r, at, now))
        return self._new_at(what, when, now)

    def _new_at(self, what, when, now):
        at = self._first_time(str(when), now) if str(when).strip() else None
        if not at:
            return self._ask(f"When should I remind you to {what}?", now, new=what)
        self.add(at, what)
        return f"Okay, I'll remind you {spoken_when(at, now)} to {what}."

    def _tool_cancel(self, number):
        text, now, pending = self.asked
        r = self._numbered(number)
        if not r:
            return self._which(pending, True, now, "cancel", lambda r: self._cancel_one(r, now))
        return self._ask(f"Do you want me to cancel your reminder for {spoken_when(reminder_time(r), now)}, "  # can't be undone
                         f"{r['what']}?", now, [r], "cancel", lambda r: self._cancel_one(r, now))

    def _tool_change(self, number, new_time="", new_text=""):
        text, now, pending = self.asked
        new_time, new_text, r = str(new_time).strip(" ."), str(new_text).strip(" ."), self._numbered(number)
        if r and plain(new_text) == plain(r["what"]):
            new_text = ""
        if new_time:
            def act(r):
                return self._set_time(r, new_time, now)
        elif new_text:
            def act(r):
                return self._reword(r, new_text, now)
        else:
            def act(r):
                return self._ask(f"When should I remind you to {r['what']} instead?", now, time_for=r)
        if not r:
            return self._which(pending, True, now, "change", act)
        # done at once if it's clear which one was meant; otherwise the model may have guessed
        if len(pending) == 1 or r in self.find(text, now)[0]:
            return act(r)
        to = f" to {new_time}" if new_time else f" to say {new_text}" if new_text else ""
        return self._ask(f"Do you want me to change your reminder for {spoken_when(reminder_time(r), now)}, "
                         f"{r['what']},{to}?", now, [r], "change", act)

    def _first_time(self, said, now):
        """When a new reminder is for, from words like 'today at 10 pm'."""
        text = plain(said)
        if re.search(DURATION, text) or CLOCK.search("at " + text):
            when = self._new_time(said, now, now)
            if when and when <= now and not DAY.search(text):
                when += timedelta(days=1)  # 'at 9 am', said at noon
            return when if when and when > now else None
        parsed = self.parse(f"remind me {said} to do it", now)
        return parsed and parsed[0]

    def read_out(self, now=None):
        pending = self.pending()
        if not pending:
            return "You don't have any reminders right now."
        return "Here's what's coming up. " + ". ".join(
            f"{reminder_time(r):%A at %I:%M %p}, {r['what']}" for r in pending[:5]) + "."

    def cancel(self, text, now=None):
        """Carries out 'cancel my reminder to ...' and returns what to say, or None if the sentence
        isn't about a reminder after all."""
        m = CANCEL_REMINDER.match(text)
        if not m:
            return None
        now = now or datetime.now()
        target = m["rest"] or m["dont"]
        if m["dont"] and not reminder_words(target):
            return None  # 'ugh, don't remind me!'
        if (m["verb"] or "").lower() == "forget" and not (self.pending() and self.find(target, now)[0]):
            return None  # 'forget that I like reminders' is about memory
        head = plain(target)
        both = re.match(r"both\b", head)
        every = re.match(r"(?:all|every)\b", head)
        if both or every or re.match(r"(?:my|the|these|those)\b.*?\breminders\b", head):
            hits, exact = self.find(re.sub(r"^\s*(?:all|every|both)\b", "", target, flags=re.I), now)
            if not exact or not hits or (both and len(hits) != 2):
                return self._which(hits, exact, now, "cancel")
            gone = self.remove(hits)
            if len(gone) > 1:
                return f"Okay, I've cancelled {len(gone)} reminders."
        else:
            return self._choose(target, now, "cancel", lambda r: self._cancel_one(r, now))
        return self._cancelled(gone, now)

    def _cancel_one(self, r, now):
        return self._cancelled(self.remove([r]), now)

    @staticmethod
    def _cancelled(gone, now):
        if not gone:
            return "That reminder has just gone off."
        return f"Okay, I've cancelled your reminder for {spoken_when(reminder_time(gone[0]), now)}, {gone[0]['what']}."

    def change(self, text, now=None):
        """Carries out 'move my 3 pm reminder to 4 pm', 'postpone ... by an hour' or 'change ... to
        call the client', and returns what to say, or None if the sentence isn't about a reminder."""
        m = CHANGE_REMINDER.match(text)
        if not m:
            return None
        now, verb, rest = now or datetime.now(), m["verb"].lower(), m["rest"].strip()
        # 'by half an hour', 'an hour later'
        s = SHIFT.search(rest)
        if s and (verb in PUT_OFF or s[3] or re.search(r"\b(?:by|back|up|forward)\b", s[1], re.I)):
            target = re.sub(r"\b(?:forward|up)\b", "", rest[:s.start()], flags=re.I)
            direction = rest[s.start():] + " " + rest.split()[0]
            if verb != "bring" and re.search(r"\bforward\b", direction, re.I):
                return "Do you want it earlier or later? Say, for example, move the reminder an hour later."
            earlier = verb == "bring" or re.search(r"\b(?:earlier|sooner|up)\b", direction, re.I)
            by = parse_duration(s[2]) * (-1 if earlier else 1)
            return self._choose(target, now, verb, lambda r: self._move(r, reminder_time(r) + by, now))
        # 'to 4 pm', 'to tomorrow at 9', 'for Friday': the first place from which it's all a time
        for sep in re.finditer(r"\b(?:to|for|until|till|at|on)\s+", rest, re.I):
            if is_time(rest[sep.end():]):
                return self._choose(rest[:sep.start()], now, verb,
                                    lambda r: self._set_time(r, rest[sep.end():], now))
        # otherwise new words: 'change the reminder to stretch to take a walk'
        splits = [(rest[:p.start()], rest[p.end():].strip(" ,.!?"))
                  for p in re.finditer(r"\bto\s+(?:say\s+)?", rest, re.I)]
        named = []
        for target, what in splits:
            hits, exact = self.find(target, now)
            if what and exact and len(hits) == 1 and reminder_words(target):
                mine = set(reminder_words(target)) == set(reminder_words(hits[0]["what"]))
                named.append((not mine, len(named), hits[0], what))
        if named:  # best where the words before 'to' are exactly the reminder's
            _, _, r, what = min(named, key=lambda n: n[:2])
            return self._reword(r, what, now)
        if splits and splits[0][1] and not reminder_words(splits[0][0]) and not all(self.find(rest, now)):
            return self._choose(splits[0][0], now, verb,  # 'change my reminder to call Bob'
                                lambda r: self._reword(r, splits[0][1], now))
        return self._choose(rest, now, verb, lambda r: self._ask(
            f"When should I remind you to {r['what']} instead? Say, for example, 4 PM.", now, time_for=r))

    def _reword(self, r, what, now):
        new = self.update(r, what=what)
        if not new:
            return "That reminder has just gone off."
        return f"Okay, I'll remind you {spoken_when(reminder_time(new), now)} to {new['what']} instead."

    def _set_time(self, r, said, now):
        when = self._new_time(said, reminder_time(r), now)
        if not when:
            return self._ask("Sorry, I didn't catch the new time. Say, for example, 4 PM.", now, time_for=r)
        return self._move(r, when, now)

    def _move(self, r, when, now):
        if when <= now:
            return self._ask(f"That would be {spoken_when(when, now)}, which has already passed, so I left it as "
                             "it is. What time do you want?", now, time_for=r)
        new = self.update(r, when=when)
        if not new:
            return "That reminder has just gone off."
        return f"Okay, I moved it. I'll remind you {spoken_when(when, now)} to {new['what']}."

    def _new_time(self, text, old, now):
        """The new time for a reminder that was set for `old`. What isn't said stays as it was:
        'to 4' keeps the day, 'to Friday' keeps the time. The model is asked only for the rest."""
        said = plain(text)
        if m := re.fullmatch(rf"(?:in )?({DURATION})(?: from now)?(?: instead| please)*", said):
            when = now + parse_duration(m[1])
            return when if re.search(r"hour|hr|min|sec", m[1]) else datetime.combine(when.date(), old.time())
        said, clock, day = "at " + said, None, None
        if m := CLOCK.search(said):
            clock, said = read_clock(m), said[:m.start()] + " " + said[m.end():]
            if not clock:
                return None
        if m := DAY.search(said):
            day, said = m.group(1), said[:m.start()] + " " + said[m.end():]
        if (clock or (day and day != "tonight")) and not set(said.split()) - TIME_FILLER:
            as_was = datetime.combine(day_of(day, now.date()) if day else old.date(), old.time())
            hour, minute, sure = clock or (old.hour, old.minute, True)
            if day == "tonight" and 5 <= hour <= 11:
                hour += 12  # the model sometimes makes 'ten tonight' into 'tonight at 10 AM'
            hours = [hour] if sure else [hour % 12 + 12] if day == "tonight" else [hour % 12 + 12, hour % 12]
            times = [as_was.replace(hour=h, minute=minute) for h in hours]
            # am or pm wasn't said: the one still ahead that's closest to the old time
            return min([t for t in times if t > now] or times, key=lambda t: abs(t - as_was))
        prompt = (
            f"Current local date and time: {now:%A %Y-%m-%d %H:%M}.\n"
            f"A reminder is set for {old:%A %Y-%m-%d %H:%M}. The user wants to move it to: \"{text}\"\n\n"
            "'when' is its new absolute local date and time as YYYY-MM-DD HH:MM, in the future. If "
            "they gave only a day, keep the time of day. If they gave only a time, keep the day."
        )
        schema = {"type": "object", "required": ["when"], "properties": {"when": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema)
            return datetime.strptime(out["when"].strip()[:16], "%Y-%m-%d %H:%M")
        except Exception:
            return None

    def due(self, now=None):
        """The reminders whose time has come. They stay in the list until they've been said."""
        now = now or datetime.now()
        return [r for r in self.pending() if reminder_time(r) <= now]


# ================================================================ audio in & out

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


class Speaker:
    """Piper voice with a play queue that can be interrupted instantly."""

    def __init__(self, voice_path, use_cuda=False):
        self.voice = PiperVoice.load(voice_path, use_cuda=use_cuda)
        self.rate = self.voice.config.sample_rate
        self.q = queue.Queue()
        self.cancelled = threading.Event()
        self.on_audio = None  # called with each chunk as it starts playing (moves the face's mouth)
        self.on_speech = None  # called with (sentence, seconds) as each one starts playing (the bubble)
        threading.Thread(target=self._play_loop, daemon=True).start()

    def say(self, text):
        """Queue text to be spoken, one sentence at a time (each with its words, for the bubble)."""
        text = clean_for_speech(text)
        if not text or self.cancelled.is_set():
            return
        for sentence in SENTENCE_END.split(text):
            if not sentence.strip():
                continue
            pieces = []
            for chunk in self.voice.synthesize(sentence):
                if self.cancelled.is_set():
                    return
                pieces.append(chunk.audio_int16_array)
            if pieces:
                self.q.put((np.concatenate(pieces), sentence.strip()))

    def _play_loop(self):
        while True:
            audio, words = self.q.get()
            try:
                if not self.cancelled.is_set():
                    if self.on_audio:
                        self.on_audio(audio, self.rate)
                    if self.on_speech:
                        try:
                            self.on_speech(words, len(audio) / self.rate)
                        except Exception:
                            pass
                    sd.play(audio, self.rate)
                    sd.wait()
            finally:
                self.q.task_done()

    def interrupt(self):
        self.cancelled.set()
        while True:
            try:
                self.q.get_nowait()
                self.q.task_done()
            except queue.Empty:
                break
        sd.stop()
        if self.on_audio:
            self.on_audio(None, self.rate)

    def reset(self):
        self.cancelled.clear()

    def wait(self):
        self.q.join()


class PushToTalk:
    """Global Right Ctrl handling: hold = talk, tap = stop speaking, double-tap = do not disturb."""

    def __init__(self, app, mic=None):
        self.app, self.mic = app, mic
        self.events = queue.Queue()
        self.down = False
        self.combo = False
        self.t_down = 0.0
        self.last_tap = 0.0
        self.frames = []  # the recording while Right Ctrl is held (snapshot() reads it)
        threading.Thread(target=self._controller, daemon=True).start()
        listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        listener.daemon = True
        listener.start()

    # The keyboard hook must return fast, so it only records what happened.
    def _on_press(self, key):
        if key == keyboard.Key.ctrl_r:
            if not self.down:  # ignore auto-repeat while held
                self.down, self.combo, self.t_down = True, False, time.time()
                self.events.put("down")
        elif self.down:
            self.combo = True  # Right Ctrl is part of a shortcut like Ctrl+C: ignore it

    def _on_release(self, key):
        if key == keyboard.Key.ctrl_r and self.down:
            self.down = False
            self.events.put(("up", time.time() - self.t_down, self.combo))

    def ui_start(self):
        """The quick bar's Mic button: start recording, as if Right Ctrl went down."""
        if not self.down:
            self.down, self.combo, self.t_down = True, False, time.time()
            self.events.put("down")

    def ui_stop(self):
        """The Mic button again (or let go): stop and transcribe, as if Right Ctrl came up.
        Never counts as a tap, so it can't stop the voice or toggle do not disturb."""
        if self.down:
            self.down = False
            self.events.put(("up", max(time.time() - self.t_down, MIN_HOLD), False))

    def _maybe_start(self):
        if self.down and not self.combo and time.time() - self.t_down >= MIN_HOLD - 0.05:
            self.app.on_talk_start()

    def snapshot(self):
        """Everything recorded so far while Right Ctrl is still held (for live dictation)."""
        frames = list(self.frames)
        return np.concatenate(frames).flatten() if frames else None

    def _controller(self):
        stream, count = None, [0]
        frames = self.frames
        max_frames = MAX_SECONDS * MIC_RATE

        def callback(indata, _n, _t, _s):
            if count[0] < max_frames:
                frames.append(indata.copy())
                count[0] += len(indata)
            self.app.presence.mic_level(float(np.sqrt(np.mean(indata.astype(np.float32) ** 2))))

        while True:
            ev = self.events.get()
            if ev == "down":
                frames.clear()
                count[0] = 0
                try:  # start recording at once so the first word isn't clipped
                    stream = sd.InputStream(samplerate=MIC_RATE, channels=1, dtype="int16",
                                            callback=callback, device=self.mic)
                    stream.start()
                except Exception as e:
                    self.app.presence.note(f"[mic] couldn't open microphone: {e}")
                    stream = None
                # Only a real hold counts as talking; shortcuts like Right Ctrl+C stay silent.
                threading.Timer(MIN_HOLD, self._maybe_start).start()
                continue
            _, held, combo = ev
            if stream is not None:
                stream.stop()
                stream.close()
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
            beep(660, 60)
            audio = np.concatenate(frames).flatten() if frames else None
            self.app.on_talk_end(audio)


def capture_speech(read, seconds, abort, level_cb=None):
    """Record what's said next from an open mic stream, until a pause ends it.

    read(n) returns (n int16 samples, overflow flag), like sounddevice's InputStream.read.
    Returns the speech, or None if nobody started talking within `seconds` or abort was set.
    Used for hands-free replies after the assistant speaks, and after the wake word."""
    block = int(MIC_RATE * BLOCK_MS / 1000)
    frames, started, quiet = [], False, 0
    preroll = collections.deque(maxlen=10)  # ~300 ms kept so the first word isn't clipped
    stop_after = int(SILENCE_TO_STOP * 1000 / BLOCK_MS)
    wait_blocks = int(seconds * 1000 / BLOCK_MS)
    max_blocks = int(MAX_SECONDS * 1000 / BLOCK_MS)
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


def listen_for_followup(seconds, abort, mic=None, chime=True, level_cb=None):
    """Keep the mic open briefly after the assistant speaks; return speech if the user answers."""
    if chime and not abort.is_set():
        ready_chime()  # finishes before the mic opens, so the chime isn't heard as speech
    block = int(MIC_RATE * BLOCK_MS / 1000)
    try:
        with sd.InputStream(samplerate=MIC_RATE, channels=1, dtype="int16", blocksize=block, device=mic) as s:
            return capture_speech(s.read, seconds, abort, level_cb)
    except Exception:
        return None


# ================================================================ the wake word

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
                self.app.presence.set("idle")
            self.model.reset()
            self.quiet_until = time.time() + WAKE_COOLDOWN
        if stream is not None:
            self._close(stream)

    def _capture(self, stream):
        a = self.app
        self.abort.clear()
        a.wake_listening.set()
        try:
            a.on_wake()
            audio = capture_speech(stream.read, WAKE_LISTEN_SECONDS, self.abort,
                                   level_cb=a.presence.mic_level)
        finally:
            a.wake_listening.clear()
        if self.abort.is_set():
            return  # Right Ctrl went down: push-to-talk has it now
        a.on_wake_end(audio)


# ================================================================ the journal: recalling past days

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# A question is about the past only if it has one of these: 'what did we talk about yesterday?',
# 'what was I working on last week?', 'remind me what we decided on Monday'.
PAST_CUE = re.compile(r"\b(?:did|was|were|had|talk(?:ed)?|discuss(?:ed)?|worked|said|told|mentioned|"
                      r"happen(?:ed)?|decided|ago|last|yesterday|earlier|previous|lately|recently|"
                      r"recap|remember|recall|journal)\b", re.I)
COUNT_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
               "seven": 7, "a couple of": 2, "couple of": 2, "a few": 3, "few": 3}


def journal_window(text, today=None):
    """The days a question about the past asks about, as (first day, last day), or None.

    Understands: yesterday, N days ago, last week, this week, lately / recently / the past week,
    the other day / the last few days, a weekday ('on Monday' = the most recent one), a date
    ('December 20', '20th of Dec'), and today / this morning / earlier."""
    today = today or datetime.now().date()
    t = text.lower()
    if not PAST_CUE.search(t):
        return None
    if re.search(r"\byesterday\b", t):
        d = today - timedelta(days=1)
        return d, d
    m = re.search(r"\b(\d+|an?|one|two|three|four|five|six|seven|a couple of|couple of|a few|few)\s+days?\s+ago\b", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else COUNT_WORDS.get(m.group(1), 1)
        d = today - timedelta(days=min(n, 60))
        return d, d
    if re.search(r"\blast\s+week\b", t):
        start = today - timedelta(days=today.weekday() + 7)
        return start, start + timedelta(days=6)
    if re.search(r"\bthis\s+week\b", t):
        return today - timedelta(days=today.weekday()), today
    if re.search(r"\b(?:lately|recently|past\s+week|last\s+(?:7|seven)\s+days)\b", t):
        return today - timedelta(days=7), today
    if re.search(r"\b(?:the\s+other\s+day|(?:past|last)\s+(?:few|couple of)\s+days)\b", t):
        return today - timedelta(days=4), today - timedelta(days=1)
    m = re.search(r"\b(" + "|".join(WEEKDAYS) + r")\b", t)
    if m:
        back = (today.weekday() - WEEKDAYS.index(m.group(1))) % 7 or 7
        d = today - timedelta(days=back)
        return d, d
    months = "|".join(MONTHS)
    m = (re.search(rf"\b({months})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t) or
         re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({months})[a-z]*\b", t))
    if m:
        a, b = m.groups()
        mon, day = (a, b) if not a.isdigit() else (b, a)
        try:
            d = today.replace(month=MONTHS.index(mon[:3]) + 1, day=int(day))
            if d > today:
                d = d.replace(year=d.year - 1)
            return d, d
        except ValueError:
            return None
    if re.search(r"\b(?:today|this\s+morning|this\s+afternoon|earlier)\b", t):
        return today, today
    return None


# ================================================================ the assistant

REMEMBER = re.compile(r"^\s*(?:please\s+)?remember(?:\s+that)?\s+(.+)", re.I)
FORGET = re.compile(r"^\s*(?:please\s+)?forget(?:\s+that|\s+about)?\s+(.+)", re.I)
# "Restore that memory", "bring back what you forgot": always about forgotten notes.
UNFORGET = re.compile(r"^\s*(?:please\s+)?(?:un-?forget\b|undo\s+(?:the\s+|that\s+)?forget\w*|"
                      r"(?:restore|bring\s+back)\s+(?:the|that|those|my)\s+(?:last\s+|forgotten\s+)?"
                      r"(?:memory|memories|notes?)\b|(?:restore|bring\s+back)\s+what\s+you\s+forgot\b)", re.I)
# These could be about anything, so they only count right after something was forgotten.
UNDO = re.compile(r"^\s*(?:please\s+)?(?:undo(?:\s+(?:that|it))?|(?:bring|put)\s+(?:that|it|them|those)\s+back)"
                  r"(?:,?\s+please)?\s*[.!]*\s*$", re.I)
RECALL = re.compile(r"what do you (?:remember|know) about me", re.I)
# Only the plain question; other ways of asking go to function calling.
LIST_REMINDERS = re.compile(r"^\W*(?:(?:hey|ok|okay|so|please|can you|could you)\W+)*(?:what|which|list|read|show|tell me|"
                            r"do i have|are there|any|my)\b[^,.]*\breminders\b[^,.]*[.?!]*\s*$", re.I)
# Short reactions that don't need memory notes ("thank you", "haha, that's funny"): the model call
# that picks memory topics is skipped for them, so the answer starts sooner.
SMALL_TALK = re.compile(r"\b(?:thanks?|thank you|ha(?:ha)+|ho(?:ho)+|lol|funny|hilarious|cool|nice|"
                        r"great|awesome|okay|ok|bye|good night|see you)\b", re.I)


def needs_memory(text):
    if "?" in text:
        return True
    words = re.findall(r"[\w']+", text)
    return not (len(words) <= 3 or (len(words) <= 8 and SMALL_TALK.search(text)))


# The pending reminders go along only with messages that are about plans or reminders.
REMINDER_CUE = re.compile(r"\b(?:remind\w*|today|tonight|tomorrow|schedule|plans?|later|"
                          r"this (?:morning|afternoon|evening|week))\b", re.I)


class Assistant:
    def __init__(self, args):
        self.args = args
        script_dir = Path(__file__).resolve().parent
        self.home = Home(args.home or default_home(script_dir), script_dir)
        self.name = self._resolve_name(args.name)
        self.dnd = False
        self.running = True
        self.wake = None                       # the wake word listener (see WakeWord), if on
        self.wake_listening = threading.Event()  # set while recording after the wake word
        self.screen_on = args.screen           # voice questions come with a screenshot (tray menu toggles it)
        self.screen_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="screen")
        self._screen_warned = False
        saved = self.home.load_settings()      # the tray menu's choices from last time
        self.bubble_on = bool(saved.get("speech_bubble", True))  # show what it says in a bubble
        self.copy_on = bool(saved.get("copy_reply", True))       # copy its answers to the clipboard
        self.bubble_now = False                # the reply being spoken goes into the bubble
        self.presence = Presence(self, face=not args.no_face, face_scale=args.face_size,
                                 face_settings=self.home.face_settings_path)
        self.presence.note("Loading voice...")
        self.speaker = Speaker(args.voice, use_cuda=args.piper_cuda)
        if self.presence.face:
            self.speaker.on_audio = self.presence.face.feed_audio
            self.speaker.on_speech = self._bubble_text
        self.transcribe = WhisperSTT() if args.stt == "whisper" else transcribe_with_ollama
        self.memory = Memory(self.home, args.model, self.presence, self.name)
        self.convo = Conversation(self.home, args.model, self.presence, self.name)
        self.reminders = Reminders(self.home, args.model)
        self.toolbox = Toolbox(lambda messages, tools: ollama_tools(args.tool_model or args.model, messages, tools))
        self.goals = Goals(self.home.goals_path, lambda prompt, schema: ollama_json(args.model, prompt, schema))
        self.goals.create()
        self.tasks = Tasks(self.home.tasks_path, goals=self.goals)
        self.evidence = Evidence(self.home.evidence_path, self.goals, self.tasks)
        self.results = Results(self.home.results_path, self.goals, self.evidence, self.tasks,
                               later=lambda: self.background.put(("results",)))
        self.routines = Routines(self.home.routines_path, run=lambda i: self.jobs.put(("proactive", "routine", (i, True))))
        self.checkins = Checkins(self.home.checkins_path, self.tasks, self.reminders, self.memory.care,
                                 notes=self._notes_for_checkins,
                                 personalize=lambda text: personalize(text, self.home.user_name()),
                                 spoken_today=lambda: self.routines.spoken_today() if self.routines else [],
                                 goals=self.goals, evidence=self.evidence)
        for module in (self.checkins, self.results, self.evidence, self.goals, self.reminders, self.tasks, self.routines):  # an answer to a check-in comes first
            self.toolbox.register(module)
        self.reminders_queued = set()          # due reminders on their way (when, what)
        self.reminders_called = set()          # the ones it already called your name for
        self.next_goals = 0.0                  # when to see if goals.md has new lines
        self.next_scan = 0.0                   # when to see if the notes need looking through (check-ins)

        self.ask_history = []                  # the quick bar's little conversation
        self.ask_cancel = threading.Event()    # set = stop writing the quick-bar answer
        self.ask_last = 0.0                    # when the quick bar's conversation was last used
        self.ask_end_queued = False            # its journal line is about to be written
        self.housekeeping_at = self._next_housekeeping()  # the weekly memory tidy (Sunday 00:00)
        self.jobs = queue.Queue()              # main work: speech, quick-bar requests, proactive events
        self.background = queue.Queue()        # memory learning and summarizing
        self.bg_idle = threading.Event()
        self.bg_idle.set()
        self.busy = threading.Event()
        self.talking = threading.Event()       # Right Ctrl is held
        self.abort_followup = threading.Event()
        self.bg_cancel = threading.Event()     # set = background memory work must stop now
        self.stt_lock = threading.Lock()       # one transcription at a time (live + final)
        self.say_gen = 0                       # bumped when you stop the voice: queued read-alouds are skipped
        self._vision = None                    # can the model read pictures? (asked once, see model_sees_pictures)

        now = time.time()
        self.last_interaction = now
        self.last_activity = now
        self.last_proactive = now
        self.next_checkin = now + self._checkin_gap()
        self.greeted_on = None
        self.away = False

        threading.Thread(target=self._background_loop, daemon=True).start()
        threading.Thread(target=self._proactive_loop, daemon=True).start()
        self.ptt = PushToTalk(self, args.mic)
        if self.presence.face and args.ask_key.lower() != "none":
            try:
                hotkeys = keyboard.GlobalHotKeys({args.ask_key: self.on_ask_hotkey})
                hotkeys.daemon = True
                hotkeys.start()
            except ValueError as e:
                self.presence.note(f"[quick bar] can't use --ask-key {args.ask_key!r}: {e}")
        self._start_wake_word()

    def _resolve_name(self, from_args):
        """The assistant's name: --name (which is then remembered), else settings.json, else
        the default. settings.json is written on first run so the name is easy to find and edit."""
        settings = self.home.load_settings()
        saved = str(settings.get("name") or "").strip()
        name = (from_args or "").strip() or saved or DEFAULT_NAME
        if name != saved:
            settings["name"] = name
            try:
                self.home.save_settings(settings)
            except OSError as e:
                print(f"Couldn't save the name to {self.home.settings_path}: {e}")
        return name

    def _start_wake_word(self):
        spec = (self.args.wake or "none").strip()
        if spec.lower() == "none":
            return
        try:
            self.wake = WakeWord(self, spec, self.args.wake_threshold, self.args.mic,
                                 debug=self.args.wake_debug)
        except ImportError as e:
            self.presence.note(f"[wake] WAKE WORD OFF: openWakeWord isn't installed ({e}). Run: "
                               "pip install openwakeword   (Right Ctrl still works.)")
            return
        except Exception as e:
            self.presence.note(f"[wake] WAKE WORD OFF: {e}   (Right Ctrl still works.)")
            return
        self.presence.note(f'[wake] ready: say "{self.wake.phrase}" (model {self.wake.model_path}, '
                           f"threshold {self.args.wake_threshold})")
        self.presence.refresh_menu()  # shows the tray's "Listen for ..." item

    # ---------------------------------------------------------- the wake word
    def on_wake(self):
        """The wake word was heard (called from the wake word thread): listen for the request."""
        self.bg_cancel.set()  # free the model now, while you're still talking
        self.last_activity = time.time()
        self.presence.react("wake")
        self._bubble_clear()  # the last reply's bubble goes before the screenshot is taken
        beep(880, 60)
        self.presence.set("listening", "Listening (just talk; a pause ends it)")

    def on_wake_end(self, audio):
        """What was said after the wake word (None: nothing)."""
        self.last_activity = time.time()
        if audio is None or len(audio) < MIC_RATE * 0.3:
            self.presence.note("[wake] didn't hear a request after the wake word")
            self.presence.set("idle")
            missed_tone()
            return
        beep(660, 60)
        self.presence.set("thinking", "Transcribing")
        self.jobs.put(("speech", audio))

    def toggle_wake(self):
        if self.wake is None:
            return
        self.wake.enabled = not self.wake.enabled
        beep(990 if self.wake.enabled else 520, 120)
        self.presence.note(f'[wake word {"ON: say " + repr(self.wake.phrase) if self.wake.enabled else "OFF (Right Ctrl still works)"}]')
        self.presence.refresh_menu()

    # ---------------------------------------------------------- Right Ctrl callbacks
    def on_talk_start(self):
        self.bg_cancel.set()  # free the model now, while you're still talking
        if self.wake is not None:
            self.wake.abort.set()  # Right Ctrl wins over a wake-word recording in progress
        self.last_activity = time.time()
        self.talking.set()
        self.abort_followup.set()
        self.speaker.interrupt()
        self._bubble_clear()  # the last reply's bubble goes before the screenshot is taken
        beep(880, 60)
        self.presence.set("listening", "Listening (release Right Ctrl when done)")
        if self.bar_is_open():
            # the quick bar is open: show your words in its box while you're still talking
            self.presence.face.bar_listening(True)
            threading.Thread(target=self._live_dictation, daemon=True).start()

    def on_talk_cancel(self):
        self.talking.clear()
        self._end_dictation()
        if not self.busy.is_set():
            self.presence.set("idle")

    def stop_speaking(self):
        self.say_gen += 1  # read-alouds still waiting in the queue are dropped too
        self.speaker.interrupt()
        self.abort_followup.set()

    def on_talk_end(self, audio):
        self.talking.clear()
        self.speaker.interrupt()
        if audio is None or len(audio) < MIC_RATE * 0.3:
            self._end_dictation()
            self.presence.set("idle")
            return
        self.presence.set("thinking", "Transcribing")
        self.jobs.put(("speech", audio))

    def toggle_dnd(self):
        self.dnd = not self.dnd
        beep(520 if self.dnd else 990, 120)
        self.presence.note(f"[do not disturb {'ON - ' + self.name + ' will stay quiet except for reminders' if self.dnd else 'OFF'}]")
        self.presence.set(self.presence.state, self.presence.label)

    # ---------------------------------------------------------- the screen, sent with voice questions
    def toggle_screen(self):
        self.screen_on = not self.screen_on
        if self.presence.face:
            self.presence.face.set_capture_hidden(self.screen_on)
        self.presence.note("[screen] " + ("ON: what you say comes with a screenshot of the screen "
                                          "under the mouse" if self.screen_on else "OFF"))
        self.presence.refresh_menu()

    def _start_screen_grab(self):
        """Start taking a screenshot of the monitor under the mouse, in the background (it's ready
        while the speech is still being transcribed). Returns a future, or None: the feature is
        off, the quick bar is open (it never sends the screen by itself), or the model can't read
        pictures."""
        if not self.screen_on or self.bar_is_open():
            return None
        if self.model_sees_pictures() is False:
            if not self._screen_warned:
                self._screen_warned = True
                self.presence.note(f"[screen] {self.args.model} can't read pictures, so voice questions "
                                   "go without a screenshot. Use a model that can, e.g. --model gemma3:4b.")
            return None
        return self.screen_pool.submit(self._grab_screen)

    def _grab_screen(self):
        """The screenshot as base64 JPEG, or None. Runs in the screen thread."""
        face = self.presence.face
        hwnd = box = None
        if face is not None and not face.capture_hidden:
            hwnd, box = face.hwnd, face.box  # Windows couldn't leave the face out: black it out
        try:
            jpeg, size = grab_screen_under_mouse(hwnd, box)
        except Exception as e:
            self.presence.note(f"[screen] couldn't take a screenshot: {e}")
            return None
        if self.args.screen_debug:
            try:
                (self.home.root / "last_screen.jpg").write_bytes(jpeg)
            except OSError:
                pass
        self.presence.note(f"[screen] attached the screen under the mouse ({size[0]}x{size[1]})")
        return base64.b64encode(jpeg).decode("ascii")

    @staticmethod
    def _screen_result(future):
        if future is None:
            return None
        try:
            return future.result(timeout=SCREEN_WAIT)
        except Exception:
            return None

    # ---------------------------------------------------------- the speech bubble and the clipboard
    def _save_setting(self, key, value):
        settings = self.home.load_settings()
        settings[key] = value
        try:
            self.home.save_settings(settings)
        except OSError as e:
            self.presence.note(f"[settings] couldn't save {key}: {e}")

    def toggle_bubble(self):
        self.bubble_on = not self.bubble_on
        if not self.bubble_on and self.presence.face:
            self.presence.face.bubble_hide()
        self._save_setting("speech_bubble", self.bubble_on)
        self.presence.note(f"[speech bubble] {'ON' if self.bubble_on else 'OFF'}")
        self.presence.refresh_menu()

    def toggle_copy(self):
        self.copy_on = not self.copy_on
        self._save_setting("copy_reply", self.copy_on)
        self.presence.note(f"[copy replies to the clipboard] {'ON' if self.copy_on else 'OFF'}")
        self.presence.refresh_menu()

    def _bubble_begin(self):
        """A spoken reply is starting. It goes into the bubble unless that's off or the quick bar
        is open (the bar shows the words itself)."""
        face = self.presence.face
        self.bubble_now = bool(face and self.bubble_on and not self.bar_is_open())
        if face:
            face.bubble_begin()

    def _bubble_clear(self):
        """You've started talking: the previous reply's bubble goes away at once, so it's never in
        the screenshot sent with your question (the model would read its old words off it)."""
        if self.presence.face:
            self.presence.face.bubble_hide()

    def _bubble_text(self, words, seconds):
        """A sentence starts playing (called from the voice's playback thread)."""
        if self.bubble_now and self.presence.face:
            self.presence.face.bubble_say(words, seconds)

    def _bubble_end(self):
        if self.bubble_now and self.presence.face:
            self.presence.face.bubble_done(stopped=self.speaker.cancelled.is_set())
        self.bubble_now = False

    def copy_reply(self, text):
        """Put the latest answer on the clipboard, ready to paste (if that's on)."""
        text = (text or "").strip()
        if not self.copy_on or not text:
            return
        try:
            if os.name == "nt" and set_clipboard_text is not None:
                set_clipboard_text(text)
            elif self.presence.face:
                self.presence.face.copy_text(text)
            else:
                return
        except Exception as e:
            self.presence.note(f"[clipboard] couldn't copy the reply: {e}")
            return
        self.presence.note("[clipboard] reply copied")

    def quit(self):
        self.running = False
        self.jobs.put(("quit",))

    # ---------------------------------------------------------- quick bar callbacks
    def on_ask_hotkey(self):
        # the keyboard hook must return at once; copying the selection takes a moment
        threading.Thread(target=self.open_quickbar, args=(True,), daemon=True).start()

    def open_quickbar(self, grab=False):
        face = self.presence.face
        if face is None:
            return
        text = source = None
        if grab and grab_selection is not None and not self.args.no_grab:
            try:
                text, source = grab_selection(own_title=self.name)
            except Exception as e:
                self.presence.note(f"[quick bar] couldn't copy the selection: {e}")
        face.open_bar(text, source)

    def on_ask(self, request):
        """The quick bar sent a request (called from the face window's thread)."""
        self.stop_speaking()  # a new question: stop reading out the old answer
        self.ask_cancel.clear()
        self.bg_cancel.set()  # free the model for this
        self.jobs.put(("ask", request))

    def on_bar_cancel(self):
        self.ask_cancel.set()

    def on_bar_mic(self, on):
        """The quick bar's Mic button (from the face window's thread): start or stop recording."""
        ptt = getattr(self, "ptt", None)
        if ptt is None:
            return
        if on:
            ptt.ui_start()
        else:
            ptt.ui_stop()

    def on_bar_speak(self, text):
        """Read text aloud; text=None stops (the bar's Stop speaking button)."""
        if text is None:
            self.stop_speaking()
            return
        self.jobs.put(("say", text, self.say_gen))

    def _say_aloud(self, text):
        face = self.presence.face
        if face:
            face.bar_speaking(True)
        try:
            self.say_fixed(text)
        finally:
            if face:
                face.bar_speaking(False)

    def bar_is_open(self):
        return bool(self.presence.face and self.presence.face.bar_open.is_set())

    def _live_dictation(self):
        """While Right Ctrl is held with the quick bar open, transcribe what's been said so far
        about once a second and show it in the bar's box. The final transcription replaces it."""
        heard = 0
        while self.talking.is_set():
            time.sleep(LIVE_DICTATION_EVERY)
            audio = self.ptt.snapshot()
            if (not self.talking.is_set() or audio is None or len(audio) < MIC_RATE * 0.5
                    or len(audio) - heard < MIC_RATE * 0.4):
                continue
            heard = len(audio)
            try:
                with self.stt_lock:
                    if not self.talking.is_set():
                        break  # released: the final transcription takes over
                    text = self.transcribe(audio, self.args.model)
            except Exception:
                continue
            if self.talking.is_set() and text and re.search(r"\w", text):
                self.presence.face.bar_partial(text)

    def _end_dictation(self):
        """Nothing usable was said: put the bar's box back the way it was."""
        if self.presence.face:
            self.presence.face.bar_listening(False)

    # ---------------------------------------------------------- pictures
    def model_sees_pictures(self):
        """True or False from Ollama's model info (its capabilities list 'vision'), or None if
        that can't be told. Asked once; if Ollama can't be reached, asked again next time."""
        if self._vision is None:
            try:
                r = requests.post(f"{OLLAMA}/api/show", json={"model": self.args.model}, timeout=10)
                r.raise_for_status()
                caps = r.json().get("capabilities")
                self._vision = ("vision" in caps) if isinstance(caps, list) else "unknown"
            except Exception:
                return None
        return None if self._vision == "unknown" else self._vision

    def picture_warning(self):
        return (f"{self.args.model} can't read pictures (Ollama doesn't list 'vision' for it), so the "
                "picture will be ignored. Start with a model that can, e.g. --model gemma3:4b.")

    # ---------------------------------------------------------- prompt building
    def system_prompt(self):
        """Only things that rarely change, so Ollama can reuse the processed prompt between turns."""
        name = self.home.user_name()
        parts = [self.home.soul(self.name), self.memory.core_block()]
        if self.goals and (index := self.goals.index(name)):
            parts.append(index)
        if self.convo.summary:
            parts.append(f"# Earlier in your ongoing conversation with {name}\n{self.convo.summary}")
        parts.append(VOICE_RULES)
        parts.append(CARE_RULES.format(user=name))
        parts.append(f"A message may end with a bracketed background note from the app (the time, "
                     f"notes about {name}, reminders, journal entries). It's for you only: never read "
                     "it out, recite it, summarize it or mention it, and use it only when it helps "
                     "answer what was said. Answer questions about past days from the journal "
                     "entries given; if there are none, say you don't have notes from then.")
        parts.append(f"A message may come with a screenshot of the screen {name} is looking at right "
                     "now (the monitor under the mouse pointer; your own face isn't in it). Use it when "
                     "what they say is about something on screen, like 'what does this error mean?', "
                     "'summarize this page' or 'which one should I pick?'. Otherwise ignore it, and "
                     "never describe the screen unless asked. The screen may show your own earlier "
                     "words (a console window or a speech bubble): never repeat them. Always answer "
                     "what was just said.")
        return "\n\n".join(parts)

    def turn_message(self, said, topic_files, screen=None):
        """The new user message: what was said first, then this turn's background, labelled as
        not to be read out, and the screenshot (base64 JPEG) if there is one.

        The current date and time always go along, so it always knows when "now" is. They're
        here rather than in the system prompt, which must stay the same from turn to turn for
        Ollama to reuse it. Otherwise only what the message needs goes along: the reminders only
        when it's about plans, the memory notes it touches, and the journal when a past day is
        asked about. (With all of it in front of every message, small models tend to recite it:
        "It is 12:20 PM on Wednesday...")"""
        own = said.startswith("(Not from")  # the assistant's own greetings and check-ins
        ctx = [f"Current date and time: {datetime.now():%A, %B %d, %Y, %I:%M %p}"]
        notes = self.memory.notes_block(topic_files)
        if notes:
            ctx.append(notes)
        if self.goals and not own and (goals := self.goals.block(said)):
            ctx.append(goals)
        pending = self.reminders.pending()
        if pending and (own or REMINDER_CUE.search(said)):
            ctx.append("Reminders set: " + "; ".join(f"{r['when']} {r['what']}" for r in pending[:5]))
        if not own:  # the assistant's own check-ins never ask about the past
            journal = self.journal_block(said)
            if journal:
                ctx.append(journal)
        if screen:
            ctx.append("A screenshot of the screen they're looking at is attached; use it only if "
                       "they ask about something on screen")
        weigh = self.goals.weigh(said) if self.goals and not own else ""
        content = said + weigh + ("\n\n[Background from the app, for you only. Don't read it out, recite it "
                          "or mention it; use it only if it helps answer the message above: "
                          + " | ".join(ctx) + "]")
        msg = {"role": "user", "content": content}
        if screen:
            msg["images"] = [screen]  # this turn only: the saved conversation keeps just the words
        return msg

    # ---------------------------------------------------------- the journal
    def _day_notes(self, day):
        """What happened on a day: its journal lines, plus what was said then that's still in the
        recent conversation (so not in the journal yet)."""
        lines = list(self.home.read_journal(day))
        stamp = day.isoformat()
        with self.convo.lock:
            said = [t for t in self.convo.turns if t.get("date") == stamp]
        if said:
            name = self.home.user_name()
            lines.append("Not in the journal yet: " + " / ".join(
                f"{name if t['role'] == 'user' else self.name + ' (you)'}: {t['content'][:160]}"
                for t in said[-8:]))
        return lines

    def journal_block(self, text):
        """When text asks about a past day ('what did we talk about yesterday?'), the journal
        for those days, to put in front of the message. '' otherwise."""
        window = journal_window(text)
        if window is None:
            return ""
        start, end = window
        label = f"{start:%A %B %d}" if start == end else f"{start:%A %B %d} to {end:%A %B %d}"
        days, day = [], start
        while day <= end:
            lines = self._day_notes(day)
            if lines:
                days.append(f"{day:%A %B %d}:" + "".join(f"\n- {ln}" for ln in lines))
            day += timedelta(days=1)
        if not days:
            return f"Journal for {label}: nothing written down."
        out = f"Journal of what you and {self.home.user_name()} talked about, {label}:\n" + "\n".join(days)
        if len(out) > JOURNAL_CHARS_PER_TURN:
            out = "\u2026" + out[-JOURNAL_CHARS_PER_TURN:]  # the most recent part matters most
        self.presence.note(f"[journal] using {label}")
        return out

    def last_day_notes(self, look_back=14):
        """(day, lines) for the most recent day before today with anything in the journal."""
        today = datetime.now().date()
        for i in range(1, look_back + 1):
            day = today - timedelta(days=i)
            lines = self._day_notes(day)
            if lines:
                return day, lines
        return None, []

    def text_system_prompt(self):
        """For the quick bar: who the assistant is and what it knows, but written answers and none
        of the spoken conversation (the bar has its own little conversation)."""
        name = self.home.user_name()
        return "\n\n".join([
            self.home.soul(self.name), self.memory.core_block(), *filter(None, [self.goals and self.goals.index(name)]),
            TEXT_RULES.format(name=name),
            CARE_RULES.format(user=name) + f" (Drafts you write as {name}, such as an email or a "
            "message to send, are the exception: those are in their voice.)",
            "Earlier requests and answers in this quick-bar conversation may come before the newest "
            "one; follow-ups such as 'make it friendlier' refer to your last answer.",
            "A message may start with a bracketed note from the app (the time, notes about "
            f"{name}, reminders, and journal entries when a past day is asked about). Use it "
            "silently; never mention it. Answer questions about past days from the journal entries "
            "given; if there are none, say you don't have notes from then."])

    def ask_message(self, req, topic_files=()):
        """Turn a quick-bar request into one user message (with pictures, if any), with the time,
        the memory notes it touches and the pending reminders in front."""
        action = req.get("action")
        instruction = (req.get("instruction") or "").strip()
        context, images = req.get("context"), req.get("images") or []
        source = req.get("source") or "the clipboard"
        if action and not context and not images and instruction and req.get("new"):
            # e.g. 'Fix grammar' on text typed straight into the bar: what was typed is the text
            context, instruction, source = instruction, "", "me"
        ctx = [f"Time: {datetime.now():%A %B %d, %I:%M %p}"]
        notes = self.memory.notes_block(topic_files)
        if notes:
            ctx.append(notes)
        if self.goals and (goals := self.goals.block(instruction)):
            ctx.append(goals)
        pending = self.reminders.pending()
        if pending:
            ctx.append("Reminders set: " + "; ".join(f"{r['when']} {r['what']}" for r in pending[:5]))
        journal = self.journal_block(instruction)
        if journal:
            ctx.append(journal)
        parts = ["[" + " | ".join(ctx) + "]"]
        if action in ASK_ACTIONS:
            parts.append(ASK_ACTIONS[action])
        if instruction:
            parts.append(("What I want: " if action else "") + instruction + (self.goals.weigh(instruction) if self.goals else ""))
        elif not action:
            parts.append("Help me with this.")
        if context:
            parts.append(f"--- Text from {source} ---\n{context.strip()}\n--- End of text ---")
        if images:
            parts.append(f"({len(images)} picture{'s' if len(images) > 1 else ''} attached.)")
        msg = {"role": "user", "content": "\n\n".join(parts)}
        if images:
            msg["images"] = images
        return msg

    def handle_ask(self, req):
        """A typed request from the quick bar: the answer is written into the bar, not spoken."""
        face = self.presence.face
        if face is None:
            return
        if req.get("new"):
            self._end_ask_conversation()  # the previous conversation gets its journal line
        self.ask_last = time.time()
        if self._goals_in_bar(req):
            return
        # memory notes on the topics this request (and the conversation so far) touches
        recent = "\n".join(m["content"][-300:] for m in self.ask_history[-4:])
        about = " ".join(filter(None, [req.get("instruction"), (req.get("context") or "")[:2000]]))
        topics = self.memory.select_topics(about, recent)
        if topics:
            self.presence.note(f"[memory] using {', '.join(t[:-3] for t in topics)}")
        msg = self.ask_message(req, topics)
        shown = req.get("instruction") or ASK_LABELS.get(req.get("action"), "help with this")
        extra = (f", {len(req['context'].split())} words of text" if req.get("context") else "") + \
                (f", {len(req['images'])} picture(s)" if req.get("images") else "")
        self.presence.note(f"You (quick bar): {shown[:120]}{extra}")
        self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()

        # The bar's own little conversation: the last ASK_KEEP messages go along (New resets it).
        messages = [{"role": "system", "content": self.text_system_prompt()}] + \
            self.ask_history[-ASK_KEEP:] + [msg]
        pictures = sum(len(m.get("images") or []) for m in messages)
        approx = sum(len(m["content"]) for m in messages) // 4 + 300 * pictures
        if approx > self.args.ask_tokens:
            face.bar_warn(f"That's a lot of text (about {approx:,} tokens). If the answer ignores part of "
                          "it, raise Ollama's context length (see the README, 'Long texts').")
        if req.get("images") and self.model_sees_pictures() is False:
            face.bar_warn(self.picture_warning())
        self.presence.set("thinking", "Writing in the quick bar")
        reply = ""
        try:
            for frag in strip_context_echo(stream_chat(self.args.model, messages, cancel=self.ask_cancel)):
                if not reply and not frag.strip():
                    continue
                reply += frag
                face.bar_stream(frag)
        except Exception as e:
            self.presence.note(f"[quick bar] {e}")
            hint = (" This model may not be able to read pictures." if req.get("images") else "")
            face.bar_error(f"{e}{hint}")
            self.presence.set("idle")
            self.presence.react("confused")
            return
        stopped = self.ask_cancel.is_set()
        face.bar_done(stopped)
        self.presence.set("idle")
        if reply.strip():
            # The bar's conversation.
            self.ask_history = (self.ask_history + [msg, {"role": "assistant", "content": reply.strip()}])[-ASK_KEEP:]
            self.ask_last = time.time()
            # Pictures stay only on the newest message that has any: sending every one each turn is slow.
            newest = max((i for i, m in enumerate(self.ask_history) if m.get("images")), default=None)
            for i, m in enumerate(self.ask_history):
                if i != newest and m.pop("images", None):
                    m["content"] += "\n(A picture was attached here.)"
            self.presence.note(f"{self.name} (quick bar): {len(reply.split())} words"
                               + (" (stopped)" if stopped else ""))
            if not stopped:
                self.presence.react("happy")

    def _goals_in_bar(self, req):
        """Reading, confirming and showing your goals also works by typing. True if this was about that."""
        text = (req.get("instruction") or "").strip()
        if not self.goals or not text or req.get("context") or req.get("images") or req.get("action"):
            return False
        face = self.presence.face
        self.presence.set("thinking", "Looking at your goals")
        self.goals.typed = True
        try:
            answer = self.goals.command(text)
            if not answer and len(text) < 300 and (self.goals.about(text) or self.results and self.results.about(text)):
                answer = self.toolbox.use_tools(text, only=[m for m in (self.results, self.goals) if m])
        except Exception as e:
            self.presence.note(f"[goals] {e}")
            answer = None  # then it's answered like any other request
        finally:
            self.goals.typed = False
            self.presence.set("idle")
        if not answer:
            return False
        self.presence.note(f"You (quick bar): {text[:120]}")
        face.bar_stream(answer)
        face.bar_done(False)
        self.ask_history = (self.ask_history + [{"role": "user", "content": text},
                                                {"role": "assistant", "content": answer}])[-ASK_KEEP:]
        self.ask_last = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return True

    def _end_ask_conversation(self):
        """A quick-bar conversation is over (New, a long break, or quitting): queue a journal
        line about it. Called only from the main job thread."""
        history, self.ask_history = self.ask_history, []
        lines = []
        for m in history:
            text = m["content"]
            if m["role"] == "user" and text.startswith("[") and "\n\n" in text:
                text = text.split("\n\n", 1)[1]  # without the app's bracketed note
            who = "User" if m["role"] == "user" else self.name
            lines.append(f"{who}: {text[:600]}")
        if lines:
            self.background.put(("journal", "\n".join(lines)[-6000:]))

    def write_conversation_journal(self, transcript, cancel=None):
        """One or two sentences about a finished quick-bar conversation, for today's journal."""
        name = self.home.user_name()
        prompt = (f"Here is a conversation between {name} and their assistant {self.name} in the quick "
                  f"bar, a chat panel on {name}'s screen.\n\n{transcript}\n\n"
                  f"Write 'journal': one or two sentences for {name}'s daily journal saying what the "
                  "conversation was about and anything decided or produced.")
        schema = {"type": "object", "required": ["journal"], "properties": {"journal": {"type": "string"}}}
        try:
            entry = ollama_json(self.args.model, prompt, schema, cancel).get("journal", "").strip()
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[journal] quick-bar summary skipped: {e}")
            return
        if entry:
            self.home.add_journal(f"(quick bar) {entry}")
            self.presence.note(f"[journal] + {entry}")

    def messages_for(self, said, topic_files, history=None, screen=None, system=None):
        history = self.convo.messages() if history is None else history
        return [{"role": "system", "content": system or self.system_prompt()}] + history + \
               [self.turn_message(said, topic_files, screen)]

    # ---------------------------------------------------------- speaking
    def speak_reply(self, messages, copy=False, opening=None):
        """Stream a reply from the model, speak it sentence by sentence. Returns the text.
        copy: put the reply on the clipboard afterwards (answers to you, not check-ins).
        opening: a greeting ('Good morning, Kapil!') said first if the reply doesn't start with one.

        Each sentence goes through personalize() before it's spoken, so a slip into the third
        person ('Kapil's project') reaches you as 'your project'."""
        self.speaker.reset()
        self._bubble_begin()
        reply, buffer = "", ""
        user = self.home.user_name()
        spoken = []

        def say(sentence):
            sentence = personalize(sentence, user).strip()
            if not sentence:
                return
            if not spoken and opening and not GREETING_WORDS.search(sentence[:60]):
                spoken.append(opening)
                self.speaker.say(opening)
            spoken.append(sentence)
            self.speaker.say(sentence)
        self.presence.set("thinking", "Thinking")
        try:
            for frag in strip_context_echo(stream_chat(self.args.model, messages)):
                if self.speaker.cancelled.is_set():
                    break  # Right Ctrl was pressed: stop and listen instead
                if not reply and not frag.strip():
                    continue
                if not reply:
                    if self.args.timings and getattr(self, "t_heard", None):
                        t1 = time.time()
                        t_mem = max(getattr(self, "t_topics", 0.0), self.t_transcribed)
                        self.presence.note(f"[timing] transcribe {self.t_transcribed - self.t_heard:.1f}s, "
                                           f"memory choice {t_mem - self.t_transcribed:.1f}s, "
                                           f"answer {t1 - t_mem:.1f}s "
                                           f"(first words {t1 - self.t_transcribed:.1f}s)")
                        self.t_heard = None
                    self.presence.set("speaking")
                    self.presence.note(f"{self.name}: ", end="")
                    frag = frag.lstrip()
                self.presence.note(frag, end="")
                reply += frag
                buffer += frag
                parts = SENTENCE_END.split(buffer)
                for sentence in parts[:-1]:
                    say(sentence)
                buffer = parts[-1]
        except Exception as e:
            self.presence.note(f"\n[error] {e}")
        say(buffer)
        if reply:
            self.presence.note("")
        self.presence.set("speaking", "Speaking")
        self.speaker.wait()
        self._bubble_end()
        self.presence.set("idle")
        if reply and not self.speaker.cancelled.is_set():
            self.presence.react("happy")
        final = " ".join(spoken)  # what was actually said, in the second person
        if copy and final:
            self.copy_reply(final)
        return final

    def say_fixed(self, text, copy=False):
        self.speaker.reset()
        self._bubble_begin()
        self.presence.note(f"{self.name}: {text}")
        self.presence.set("speaking", "Speaking")
        self.speaker.say(text)
        self.speaker.wait()
        self._bubble_end()
        self.presence.set("idle")
        if not self.speaker.cancelled.is_set():
            self.presence.react("happy")
        if copy:
            self.copy_reply(text)

    # ---------------------------------------------------------- handling a turn
    def address_names(self):
        """Words that count as calling the assistant: its name, and the wake word's last word."""
        names = [self.name]
        if self.wake is not None:
            last = self.wake.phrase.split()[-1]
            if last.lower() != self.name.lower():
                names.append(last)
        return names

    @staticmethod
    def _count_notes(notes):
        return f"{len(notes)} thing{'s' if len(notes) != 1 else ''}"

    @staticmethod
    def _drops_subject(phrase):
        """'it, what's the weather?': nothing to forget, followed by something else."""
        first, _, rest = re.sub(r"[.,;!?]+", "|", phrase, count=1).partition("|")
        return not forget_words(first) and bool(forget_words(rest))

    def _forget(self, phrase):
        """Forget what the phrase names. Returns what to say about it."""
        if not forget_words(phrase):
            return ("Okay, never mind. I haven't removed any memories. To remove one, tell me what it's "
                    "about, like, forget about the dentist.")
        try:
            removed = self.memory.forget(phrase)
        except OSError as e:
            self.presence.note(f"[memory] forgetting failed: {e}")
            return "Sorry, I couldn't change my memory files just now."
        if not removed:
            return "I couldn't find that in my memory. You can also edit my memory folder directly."
        self.presence.note("[memory] - " + " | ".join(fact_text(n) for n in removed))
        what = f": {fact_text(removed[0]).rstrip('.')}" if len(removed) == 1 else ""
        return f"Okay, I've forgotten {self._count_notes(removed)}{what}. Say undo that to bring it back."

    called = None    # (when, kind, detail): it called your name for this and got no yes
    hold_until = 0.0  # no calling your name again before this
    reminder_hold = 0.0  # the same for reminders, which try again sooner
    yes_until = 0.0  # you said yes: no need to call again before this
    checkin_waiting = False  # a check-in got no yes and is still to come
    goals = None  # your goals (goals.py)
    results = None  # the results file about them (results.py)
    checkins = None  # what it asks you about on its own (checkins.py)
    routines = None  # the scheduled jobs, if there are any
    offered = None  # what you said, the reply that offered to do something, and when

    def _set_reminder(self, text, when, what):
        self.reminders.add(when, what)
        answer = f"Okay, I'll remind you {spoken_when(when)} to {what}."
        self.say_fixed(answer)
        self.convo.add(text, answer)

    def _use_tools(self, text, history=()):
        """Function calling (see toolbox.py). True if that took care of what was said."""
        self.presence.set("thinking", "Working out what to do")
        started = time.time()
        try:
            answer = self.toolbox.use_tools(text, history=history)
        except Exception as e:
            self.presence.note(f"[tools] function calling failed: {e}")
            return False
        self.presence.note(f"[tools] function calling took {time.time() - started:.1f}s")
        if answer:
            self.say_fixed(answer)
            self.convo.add(text, answer)
        return bool(answer)

    def handle_text(self, text, screen=None):
        """Respond to something the user said. Returns True if the assistant spoke.
        screen: the screenshot being taken as they spoke (a future from _start_screen_grab), or None."""
        self.presence.note(f"You: {text}")
        called, self.called = self.called, None
        if called and time.time() - called[0] < CALL_ANSWER_SECONDS and answers_call(text, self.address_names()):
            self._said_yes_to_call()
            return self.proactive(called[1], called[2])
        self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()

        heard, (offered, self.offered) = heard_reminder(text), (self.offered, None)
        if CHANGE_REMINDER.match(heard):
            self.presence.set("thinking", "Updating your reminders")  # may need the model for the new time
        if answer := self.toolbox.command(text):
            self.say_fixed(answer)
            self.convo.add(text, answer)
            return True
        if offered and time.time() - offered[2] < 180 and said_yes(text):
            before = [{"role": "user", "content": offered[0]}, {"role": "assistant", "content": offered[1]}]
            if self._use_tools(text, before):
                return True
        if m := REMEMBER.match(text):
            self.presence.set("thinking", "Saving to memory")
            saved = self.memory.remember(m.group(1))
            if saved:
                self.presence.note("[memory] + " + " | ".join(saved))
            self.say_fixed("Got it, I'll remember that." if saved else "I already knew that one.")
            self.convo.add(text, "Got it, I'll remember that.")
            return True
        if UNFORGET.match(text) or (UNDO.match(text) and self.memory.forgot_just_now()):
            restored = self.memory.unforget()
            self.say_fixed(f"Okay, I remember {self._count_notes(restored)} again." if restored
                           else "There's nothing I forgot recently that I could bring back.")
            return True
        # "Forget it. What's the weather?" drops the subject and goes on: the rest is answered below.
        if (m := FORGET.match(text)) and not self._drops_subject(m.group(1)):
            self.say_fixed(self._forget(m.group(1)))
            return True
        if self.presence.face and OPEN_CHAT.search(text) and len(text.split()) <= 8:
            self.open_quickbar()
            self.say_fixed("Okay, it's open.")
            return True
        if RECALL.search(text):
            core, topics = self.home.read_index()
            msg = ("Here's the basics. " + " ".join(fact_text(c) for c in core) if core
                   else "I don't know much about you yet.")
            if topics:
                msg += " I also keep notes about " + ", ".join(t[:-3].replace("-", " ") for t in topics) + "."
            self.say_fixed(msg, copy=True)
            return True
        # The answer to a check-in: with the question in front, 'yes' or 'remind me about it at 4' is clear.
        if (question := self.checkins and self.checkins.question()) and self._use_tools(text, question):
            return True
        if LIST_REMINDERS.search(heard) and not REMIND.search(heard):
            self.say_fixed(self.reminders.read_out(), copy=True)
            return True
        if REMIND.search(heard) and REPEATS.search(heard):  # 'remind me every day at 9 to ...' is a routine
            if not self._use_tools(heard):
                self.say_fixed("Sorry, I couldn't set that up. Try something like, every weekday at nine, "
                               "remind me to take my vitamins.")
            return True
        if REMIND.search(heard):
            self.presence.set("thinking", "Setting a reminder")
            parsed = self.reminders.parse(heard)
            if parsed:
                self._set_reminder(text, *parsed)
            else:
                self.say_fixed("Sorry, I didn't catch when. Try something like, remind me at three PM to call the vendor.")
            return True

        if not question and self.toolbox.about(text) and self._use_tools(text):
            return True

        # A normal conversational turn.
        self.presence.set("thinking", "Thinking")
        system, history = self.system_prompt(), self.convo.messages()
        if needs_memory(text):
            # asked right after the same system prompt and conversation the answer is sent with,
            # so Ollama reads them once for both calls
            topics = self.memory.select_topics(text, prefix=[{"role": "system", "content": system}] + history)
        else:
            topics = []  # "thank you", "haha": no memory needed, and one model call saved
        self.t_topics = time.time()
        if topics:
            self.presence.note(f"[memory] using {', '.join(t[:-3] for t in topics)}")
        shot = self._screen_result(screen)
        reply = self.speak_reply(self.messages_for(text, topics, history=history, screen=shot,
                                                   system=system), copy=True)
        if not reply:
            return False
        self.convo.add(text, reply)
        if self.toolbox.about(reply):
            self.offered = (text, reply, time.time())  # a "yes" next may mean: do what you offered
        if not self.args.no_learn:
            self.background.put(("learn", text, reply))
        if self.convo.needs_compaction():
            self.background.put(("compact",))
        return not self.speaker.cancelled.is_set()

    def handle_speech(self, audio):
        self.presence.set("thinking", "Transcribing")
        screen = self._start_screen_grab()  # the screen as it is while you ask (never with the quick bar open)
        self.t_heard = time.time()
        try:
            with self.stt_lock:
                text = self.transcribe(audio, self.args.model)
            self.t_transcribed = time.time()
        except Exception as e:
            self.presence.note(f"[error] {e}")
            self._end_dictation()
            self.presence.set("idle")
            self.presence.react("confused")
            missed_tone()
            return False
        if not text or not re.search(r"\w", text):
            self._end_dictation()
            self.presence.note("[didn't catch that]")
            self.presence.set("idle")
            self.presence.react("confused")
            missed_tone()
            return False
        text = strip_address(text, self.address_names())  # "Hey Jarvis, ..." -> "..."
        if self.bar_is_open():
            # The quick bar is open: what you said is the instruction for it, answered in writing.
            self.presence.note(f"You (said to the quick bar): {text}")
            self.presence.set("idle")
            self.presence.face.bar_spoken(text)
            return False  # (a screenshot already being taken is simply not used)

        return self.handle_text(text, screen)

    def _seed_care(self):
        """The first greeting after updating: look through the last week's journal and the last
        two weeks of notes once, for things worth asking about (like a child who was sick)."""
        today = datetime.now().date()
        days = []
        for i in range(7, -1, -1):
            day = today - timedelta(days=i)
            lines = self._day_notes(day)
            if lines:
                days.append(f"{day:%Y-%m-%d}: " + " ".join(lines))
        self.presence.set("thinking", "Looking over recent notes")
        try:
            self.memory.seed_care("\n".join(days))
        except Exception as e:
            self.presence.note(f"[care] {e}")

    @staticmethod
    def _care_hint(care, name):
        """The part of a greeting or check-in that asks about something going on in their life."""
        ask = care.get("ask") or "How is that going?"
        offer = care.get("offer") or "Is there anything I can do to help?"
        return (f"Something going on in {name}'s life that you've been thinking about, noted "
                f"{ago(care.get('noted'))}: {care['about']} Ask about it with real warmth, for "
                f"example: \"{ask}\" Then, in one short sentence, offer one way you can help, for "
                f"example: \"{offer}\" ")

    def _notes_for_checkins(self):
        """Every memory note and the last days' journal, as (when it was noted, text), oldest first."""
        core, topics = self.home.read_index()
        notes = [split_fact(n) for n in core + [f for t in topics for f in self.home.topic_facts(t)]]
        for i in range(1, 4):
            day = datetime.now().date() - timedelta(days=i)
            notes += [(f"{day} {line[:5]}", line[6:]) for line in self.home.read_journal(day)]
        return sorted(notes, key=lambda n: n[0])

    def has_a_moment(self):
        """Calls your name and listens. True only for a yes: no answer, a no, or other talk in the
        room (a meeting) all mean not now. What was heard isn't kept."""
        name = self.home.user_name()
        self.abort_followup.clear()  # before the call, so that Right Ctrl during it counts
        self.say_fixed(f"Hey {name}?" if name != "the user" else "Hey, do you have a moment?")
        if self.speaker.cancelled.is_set():
            return False
        self.presence.set("listening", "Do you have a moment? Say yes")
        # no chime: it would only be more noise in a meeting
        audio = listen_for_followup(FOLLOWUP_SECONDS, self.abort_followup, self.args.mic, chime=False,
                                    level_cb=self.presence.mic_level)
        yes = False
        if audio is not None and not self.talking.is_set():
            self.presence.set("thinking", "Listening")
            try:
                with self.stt_lock:
                    yes = answers_call(self.transcribe(audio, self.args.model) or "", self.address_names())
            except Exception as e:
                self.presence.note(f"[call] couldn't hear the answer: {e}")
        if not self.talking.is_set():
            self.presence.set("idle")
        return yes

    def _said_yes_to_call(self):
        self.yes_until = time.time() + ONE_YES_MINUTES * 60
        self.hold_until = self.reminder_hold = 0.0

    def may_start(self, kind, detail):
        """Asks before a reminder, a routine or a check-in speaks: calls your name and waits for a yes.
        Without one, reminders wait 2 minutes and the rest 10 to 15. One yes is enough for all that's
        waiting. kind 'repeating reminder': a routine that waits like a reminder."""
        if time.time() < self.yes_until:
            return True
        if self.has_a_moment():
            self._said_yes_to_call()
            return True
        now, wait = time.time(), random.uniform(*CALL_AGAIN_MINUTES)
        reminder = "reminder" in kind
        if reminder:
            self.reminder_hold = now + REMIND_AGAIN_MINUTES * 60
        self.called = (now, "routine" if kind == "repeating reminder" else kind, detail)
        self.last_proactive, self.hold_until = now, now + wait * 60
        self.checkin_waiting = self.checkin_waiting or kind == "checkin"
        self.next_checkin = self.hold_until if self.checkin_waiting else max(self.next_checkin, self.hold_until)
        self.presence.note(f"[{'check-in' if kind == 'checkin' else kind}] not now; trying again in "
                           f"{REMIND_AGAIN_MINUTES if reminder else wait:.0f} minutes")
        return False

    def _queue_reminders(self, away):
        """Starts the reminders whose time has come, also in do not disturb. Each stays in the list until
        it's been said. away: you were called once, so calling again waits until you're back."""
        if time.time() < self.reminder_hold:
            return
        for r in self.reminders.due():
            key = (r["when"], r["what"])
            if key not in self.reminders_queued and not (away and key in self.reminders_called):
                self.reminders_queued.add(key)
                self.jobs.put(("proactive", "reminder", r))

    def _remind(self, r):
        """Gives a reminder, once you've said yes. False if it's still to be given, or was cancelled."""
        key = (r["when"], r["what"])
        self.reminders_queued.discard(key)
        if r not in self.reminders.pending():
            return False
        if time.time() < self.reminder_hold:
            return False  # you were just called for another one
        self.reminders_called.add(key)
        return self.may_start("reminder", r)

    def proactive(self, kind, detail):
        """The assistant speaks up on its own. All but the greetings ask first (see may_start).
        detail: for a reminder, the reminder; for a routine, (its id, started by hand?)."""
        if kind == "routine":
            return self._run_routine(*detail)
        if kind == "reminder":
            if not self._remind(detail):
                return False
            reminder, detail = detail, detail["what"]
        name = self.home.user_name()
        part = part_of_day()
        opening = care = topic = None
        if kind == "checkin":
            if not self.may_start(kind, detail):
                return False
            self.checkin_waiting = False
            self.offered = None  # a "yes" is now about the check-in
            topic = self.checkins.pick()
            if topic and not topic.care:  # worded in checkins.py, so it only names what's real
                self.presence.note(f"[check-in] {topic.kind}")
                self.say_fixed(topic.text)
                self.checkins.raised(topic, topic.text)
                self.convo.add(f"({self.name} spoke up on its own: {kind})", topic.text)
                self.last_proactive = self.last_interaction = time.time()
                self.next_checkin = time.time() + self._checkin_gap()
                return not self.speaker.cancelled.is_set()
        talk = (f"Speak to {name} directly, as 'you' and 'your' (never '{name}' or '{name}'s' in the "
                "third person), like a close friend who is genuinely glad to see them. At most three "
                "short sentences. Don't state the time or date, don't list notes or reminders, and "
                "never summarize or list what you talked about before ('yesterday we talked "
                "about...'). Their projects are theirs, not yours.")
        if kind == "reminder":
            event = (f"It's time for a reminder {name} asked you to give: '{detail}'. Tell them clearly "
                     "and warmly in one sentence.")
            if datetime.now() - reminder_time(reminder) > timedelta(minutes=5):  # you had no moment then
                event += f" It was meant for {spoken_when(reminder_time(reminder))}, so say that too."
        elif kind == "morning":
            if not self.memory.care.seeded:
                self._seed_care()
            opening = opening_line(name, part)
            event = (f"{name} just sat down at the computer for the first time today, "
                     f"{PART_PHRASE[part]}. Greet them warmly. Start with exactly: \"{opening}\" ")
            care = self.memory.care.pick()
            if care:  # something on their mind comes first: ask, and offer to help
                event += "Right after the greeting: " + self._care_hint(care, name)
            else:
                day, lines = self.last_day_notes()
                if day is not None:  # pick up where you left off
                    when = "yesterday" if day == datetime.now().date() - timedelta(days=1) else f"on {day:%A}"
                    event += (f"Your journal of what you and {name} talked about {when} (it calls them "
                              f"{name}; they're the person you're greeting): " + " ".join(lines)[-1200:] +
                              " Pick ONE thing from it that matters to them and ask about it warmly, "
                              "as a question to them (e.g. 'How did the wake word testing go?'). "
                              "Don't mention the rest. ")
            event += "Mention a reminder only if one is due today. " + talk
        elif kind == "welcome":
            event = (f"{name} just came back to the computer after about {detail} minutes away, "
                     f"{PART_PHRASE[part]}. Welcome them back in one short, warm sentence; you may "
                     "pick up something you were discussing. " + talk)
        else:
            care = topic.care if topic else None
            event = (f"You and {name} haven't talked for about {detail} minutes and they're working at "
                     "the computer. ")
            if care:
                event += "Check in gently, like a friend in the room. " + self._care_hint(care, name)
            else:
                event += ("Check in briefly and naturally, like a friend in the room: ask how it's "
                          "going, suggest a short break, or follow up on something going on in their "
                          "life. One or two sentences ending with a light question. Vary it; don't "
                          "repeat earlier check-ins. ")
            event += talk
        messages = self.messages_for(f"(Not from {name}. A note from your assistant app: {event})",
                                     self.memory.recent_topics)
        labels = {"reminder": "reminder", "morning": "greeting", "welcome": "welcome back"}
        self.presence.note(f"[{labels.get(kind, 'check-in')}]" + (f" [care] asking about: {care['about']}"
                                                                   if care else ""))
        reply = self.speak_reply(messages, opening=opening)
        if care and reply:
            self.memory.care.mark_asked(care["about"])
            if topic:
                self.checkins.raised(topic, reply)
        if not reply and kind == "reminder":
            reply = f"Hey {name}, here's your reminder: {detail}."
            self.say_fixed(reply)
        if kind == "reminder":
            self.reminders.remove([reminder])
            self.reminders_called.discard((reminder["when"], reminder["what"]))
        if reply:
            self.convo.add(f"({self.name} spoke up on its own: {kind})", reply)
        self.last_proactive = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return bool(reply) and not self.speaker.cancelled.is_set()

    # ---------------------------------------------------------- routines (see routines.py)
    def _queue_routine(self, returned):
        """Starts the routine that's due, if this is a good moment. Reminders, the daily greeting and
        a welcome back go first, and nobody has spoken for a minute. Not in do not disturb."""
        if self.dnd or returned or time.time() - self.last_activity < 60:
            return False
        now = datetime.now()
        greets = not (self._quiet_now() or self.args.no_proactive)
        if greets and self.greeted_on != now.date() and now.hour >= 5:
            return False
        if time.time() < self.reminder_hold:
            return False
        routine = self.routines.due(now, quiet=self._quiet_now(), only_reminders=time.time() < self.hold_until)
        if routine:
            self.jobs.put(("proactive", "routine", (routine["id"], False)))
        return bool(routine)

    def _routine_facts(self, routine, now):
        """What the routine looks at, as text, collected here so that the model only has to word it."""
        facts, today = {}, now.date()
        last = datetime.strptime(routine["last"], "%Y-%m-%d %H:%M").date() if routine["last"] else today
        since = max(min(last, today - timedelta(days=1)), today - timedelta(days=7))
        if "tasks" in routine["uses"]:
            facts["tasks"] = task_facts(self.tasks.store.load(), today, since)
        if "reminders" in routine["uses"]:
            facts["reminders"] = "\n".join(f"- {r['what']}, {spoken_when(reminder_time(r), now)}"
                                           for r in self.reminders.pending()[:10])
        if "journal" in routine["uses"]:
            days = [(d, self._day_notes(d)) for d in (since + timedelta(days=n) for n in range((today - since).days + 1))]
            facts["journal"] = "\n".join(f"{d:%A, %B %d}: " + " ".join(lines) for d, lines in days if lines)[-3000:]
        if "memory" in routine["uses"]:
            topics = self.memory.select_topics(routine["activity"])
            facts["memory"] = "\n".join(filter(None, [
                *(for_prompt(c) for c in self.home.read_index()[0]), self.memory.notes_block(topics)]))
        return facts

    def _run_routine(self, id, by_hand=False):
        """Does a routine: collects the facts, lets the model word them, and says it."""
        routine = self.routines.store.get(id)
        if not routine or not (routine["active"] or by_hand):
            return False  # removed or paused meanwhile
        name, now = routine["name"], datetime.now()
        asks = "repeating reminder" if is_reminder(routine) else "routine"  # see may_start
        self.presence.note(f"[routine] {name}")
        self.presence.set("thinking", "Doing a routine")
        try:
            there = watched(routine, self.tasks.store.load(), now.date())  # None: the model decides
            said, found = None, "nothing"
            if there != []:
                facts = {"tasks": task_facts(there, now.date())} if there else self._routine_facts(routine, now)
                report = ollama_chat(self.args.model, report_messages(routine, facts, self.name, self.home.user_name(), now),
                                     schema=REPORT_SCHEMA, cancel=self.talking)
                found = report.get("found")
                if there or not routine["only_if"] or report.get("worth_saying"):
                    said = tidy_report(clean_for_speech(str(report.get("say") or "")))
                    if not said:
                        raise RuntimeError("the model wrote nothing")
        except Interrupted:
            self.presence.set("idle")
            return False  # you started talking: it stays due, and runs once it's quiet again
        except Exception as e:
            self.presence.note(f"[routine] {name} failed: {e}")
            if by_hand or self.routines.failed(routine) and time.time() < self.yes_until:
                self.say_fixed(f"I tried to do {name}, but it didn't work. " + (
                    "Please try again in a moment." if by_hand else "I'll try again next time."))
            self.presence.set("idle")
            return False
        if self.talking.is_set() or not (by_hand or self.jobs.empty()):
            self.presence.set("idle")
            return False  # something you said, or a reminder, goes first
        if said and not by_hand and not self.may_start(asks, (id, False)):
            return False  # it stays due, and looks at everything again next time
        self.routines.finished(routine, said, now, by_hand)
        if not said:
            self.presence.note(f"[routine] {name}: nothing to say ({found})")
            if by_hand:
                self.say_fixed(f"I did {name}. There's nothing to report.")
            self.presence.set("idle")
            return False
        self.say_fixed(said)
        prompt = f"({self.name} spoke up on its own: {name})"
        self.convo.add(prompt, said)
        self.offered = (prompt, said, time.time())  # a "yes" next may mean: do what you asked about
        self.last_proactive = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return not self.speaker.cancelled.is_set()

    # ---------------------------------------------------------- main loop
    def run(self):
        n_core, n_topics = (len(x) for x in self.home.read_index())
        wake = (f'Say "{self.wake.phrase}" or hold Right Ctrl to talk.' if self.wake is not None
                else "Hold Right Ctrl to talk.")
        self.presence.note(
            f"\n{self.name} is ready ({self.args.model}). Memory folder: {self.home.root}\n"
            f"{n_core} core facts, {n_topics} topic files, {len(self.convo.turns) // 2} recent exchanges.\n"
            f"{wake} Tap Right Ctrl to stop. Double-tap for do not disturb. Ctrl+C here to quit.\n")
        if self.wake is not None and self.name.lower() not in self.wake.phrase.lower():
            self.presence.note(f'(The wake word is "{self.wake.phrase}" but the name is {self.name}. '
                               "Use --name or --wake if you'd like them to match.)")
        self.presence.set("idle")
        while self.running:
            try:
                job = self.jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            if job[0] == "quit":
                break
            self.busy.set()
            self.bg_cancel.set()  # never make a turn wait behind memory work
            try:
                if job[0] == "ask":
                    self.handle_ask(job[1])
                    spoke = False  # a written answer: no listening for a spoken reply

                elif job[0] == "ask_end":
                    self.ask_end_queued = False
                    if self.ask_history and time.time() - self.ask_last > ASK_JOURNAL_AFTER:
                        self._end_ask_conversation()
                    spoke = False
                elif job[0] == "say":
                    if len(job) < 3 or job[2] == self.say_gen:  # skip it if you stopped it meanwhile
                        self._say_aloud(job[1])
                    spoke = False
                elif job[0] == "speech":
                    spoke = self.handle_speech(job[1])
                else:
                    spoke = self.proactive(job[1], job[2])
                # Conversation mode: after the assistant speaks, listen briefly for an answer.
                while spoke and self.running and self.jobs.empty() and not self.talking.is_set():
                    self.abort_followup.clear()
                    self.presence.set("listening", "Listening for your reply")
                    audio = listen_for_followup(FOLLOWUP_SECONDS, self.abort_followup, self.args.mic,
                                                chime=not self.args.no_ready_beep,
                                                level_cb=self.presence.mic_level)
                    if audio is None:
                        if not self.talking.is_set():
                            self.presence.set("idle")
                        break
                    spoke = self.handle_speech(audio)
            except Exception as e:
                self.presence.note(f"[error] {e}")
                self.presence.set("idle")
            finally:
                self.last_activity = time.time()
                self.busy.clear()
        self.shutdown()

    def shutdown(self):
        self.presence.set("idle")
        self.presence.note("Saving and closing...")
        self.running = False
        self._end_ask_conversation()  # an open quick-bar conversation gets its journal line too
        self.bg_idle.clear()
        self.background.put(("flush",))
        self.wait_for_background(timeout=60)
        self.presence.stop()

    # ---------------------------------------------------------- background memory work
    def _next_housekeeping(self):
        """When the weekly memory tidy is due (a time.time() value): the most recent Sunday 00:00
        if it hasn't run since then (so a week is never skipped when the computer was off),
        otherwise next Sunday 00:00. It runs at the first quiet moment after that."""
        now = datetime.now()
        sunday = datetime.combine(now.date() - timedelta(days=(now.weekday() + 1) % 7), datetime.min.time())
        try:
            last = datetime.strptime(self.home.load_settings().get("memory_housekeeping", ""), "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            last = None
        if last is None or last < sunday:
            return sunday.timestamp()
        return (sunday + timedelta(days=7)).timestamp()

    def _housekeeping(self, cancel):
        self.presence.note("[memory] weekly tidy: merging duplicates and dropping outdated notes...")
        changed = self.memory.housekeeping(cancel)
        settings = self.home.load_settings()
        settings["memory_housekeeping"] = stamp_now()
        try:
            self.home.save_settings(settings)
        except OSError as e:
            self.presence.note(f"[memory] couldn't note when the tidy ran: {e}")
        self.housekeeping_at = self._next_housekeeping()
        self.presence.note(f"[memory] weekly tidy done: {changed} file{'s' if changed != 1 else ''} changed")

    def wait_for_background(self, timeout=20):
        self.bg_idle.wait(timeout)

    def _quiet_for_background(self):
        return (not self.busy.is_set() and not self.talking.is_set() and self.jobs.empty()
                and not self.wake_listening.is_set()
                and time.time() - self.last_activity > IDLE_BEFORE_BACKGROUND)

    def _background_loop(self):
        """Memory learning and summaries wait until you've been quiet for a bit, so they never
        compete with a conversation for the GPU. Exchanges are learned in one batch."""
        pending, compact_due, journals, results = [], False, [], False
        while True:
            try:
                job = self.background.get(timeout=1)
                if job[0] == "learn":
                    pending.append((job[1], job[2]))
                elif job[0] == "compact":
                    compact_due = True
                elif job[0] == "journal":
                    journals.append(job[1])
                elif job[0] == "results":
                    results = True
            except queue.Empty:
                pass
            house = self.running and time.time() >= self.housekeeping_at  # the weekly tidy is due
            scan = False  # the daily look through the notes, for the check-ins
            if self.running and self.checkins and not self.args.no_proactive and time.time() >= self.next_scan:
                self.next_scan = time.time() + 60
                scan = self.checkins.scan_due()
            sort = False  # goals.md has lines that weren't there before
            if self.running and self.goals and time.time() >= self.next_goals:
                self.next_goals = time.time() + 30
                sort = self.goals.settled() and self.goals.needs_sorting()
            if not pending and not compact_due and not journals and not house and not scan and not sort and not results:
                self.bg_idle.set()
                continue
            # Cleared before the quiet check: if you start talking a moment later, the event
            # is set again and the model call below stops instead of making you wait.
            self.bg_cancel.clear()
            if self.running and not self._quiet_for_background():
                if scan:
                    self.next_scan = 0.0  # try again at the next quiet moment
                if sort:
                    self.next_goals = 0.0
                continue
            cancel = self.bg_cancel if self.running else None  # when quitting, always finish
            self.bg_idle.clear()
            batch = []
            try:
                if pending:
                    batch, pending = pending[-6:], []
                    saved = self.memory.learn_from(batch, cancel)
                    batch = []
                    if saved:
                        self.presence.note("[memory] + " + " | ".join(saved))
                if compact_due:
                    compact_due = False
                    while self.convo.needs_compaction() and (not self.running or self._quiet_for_background()):
                        self.convo.compact(cancel)
                    if self.convo.needs_compaction():
                        compact_due = True
                while journals and (not self.running or self._quiet_for_background()):
                    self.write_conversation_journal(journals[0], cancel)
                    journals.pop(0)  # only once it's written (an interruption keeps it for later)
                if results and self.running and not pending and self._quiet_for_background():
                    results = False
                    try:
                        if self.results.write_drafts(lambda prompt, schema: ollama_json(self.args.model, prompt, schema, cancel)):
                            self.presence.note(f"[results] the drafts are in {self.home.results_path.name}")
                    except Interrupted:
                        results = True
                        raise
                if results and not self.running:
                    results = False  # quitting: the file is there, with plain drafts
                if sort and not pending and self._quiet_for_background():
                    self.next_goals = time.time() + 600  # if it fails, not again every minute
                    self.goals.sort_lines(lambda prompt, schema: ollama_json(self.args.model, prompt, schema, cancel))
                    self.next_goals = 0.0
                    self.presence.note('[goals] read goals.md. Say "read my goals" to hear what was found')
                if scan and not pending and self._quiet_for_background():
                    self.next_scan = time.time() + 600  # if it fails, not again every minute
                    found = self.checkins.scan(lambda prompt, schema: ollama_json(self.args.model, prompt, schema, cancel),
                                               self.home.user_name())
                    self.presence.note("[check-in] from memory, for today: " +
                                       (" | ".join(i["note"] for i in found) or "nothing"))
                if house and not pending and self._quiet_for_background():
                    self._housekeeping(cancel)  # interrupted: it runs again at the next quiet moment
            except Interrupted:
                # You started talking: put the work back and finish it at the next quiet moment.
                pending = batch + pending
                compact_due = self.convo.needs_compaction()
                self.next_scan = self.next_goals = 0.0
            except Exception as e:
                self.presence.note(f"[memory] {e}")
            if not pending and not compact_due and not journals:
                self.bg_idle.set()

    # ---------------------------------------------------------- proactive scheduler
    def _checkin_gap(self):
        gap = self.args.checkin * 60 * random.uniform(0.8, 1.3)
        # the first one of the day says what matters today, so it comes soon after the greeting
        return min(gap, 11 * 60) if self.checkins and self.checkins.brief_due() else gap

    def _quiet_now(self):
        if not self.args.quiet:
            return False
        start, end = (int(x) for x in self.args.quiet.split("-"))
        h = datetime.now().hour
        return (start <= h or h < end) if start > end else (start <= h < end)

    def _proactive_loop(self):
        while self.running:
            time.sleep(5)
            try:
                idle = idle_seconds()
                self._queue_reminders(away=idle > self.args.away * 60)
                if (self.ask_history and not self.ask_end_queued and not self.bar_is_open()
                        and time.time() - self.ask_last > ASK_JOURNAL_AFTER):
                    self.ask_end_queued = True  # a quick-bar conversation left alone: it's over
                    self.jobs.put(("ask_end",))
                now = time.time()
                if idle > self.args.away * 60:
                    self.away = True
                    self.away_minutes = int(idle / 60)
                    continue
                returned = self.away and idle < 5
                if returned:
                    self.away = False
                if (self.busy.is_set() or self.talking.is_set() or not self.jobs.empty()
                        or self.wake_listening.is_set() or self.bar_is_open()):
                    continue  # (no check-ins while you're talking or the quick bar is open)
                if self._queue_routine(returned):
                    continue
                if self.dnd or self._quiet_now() or self.args.no_proactive:
                    continue
                today = datetime.now().date()
                if self.greeted_on != today and idle < 5 and datetime.now().hour >= 5:
                    self.greeted_on = today
                    self.jobs.put(("proactive", "morning", ""))
                elif returned and now - self.last_proactive > 120:
                    self.jobs.put(("proactive", "welcome", self.away_minutes))
                elif (self.checkin_waiting and now < self.yes_until and now - self.last_activity > 30
                      or idle < 60 and now > self.next_checkin and now - self.last_proactive > 600
                      and not self.routines.due_soon()):
                    self.jobs.put(("proactive", "checkin", int((now - self.last_interaction) / 60)))
            except Exception as e:
                self.presence.note(f"[proactive] {e}")


# ================================================================ entry point

def main():
    ap = argparse.ArgumentParser(description="A local, always-available voice assistant")
    ap.add_argument("--name", default=None,
                    help=f"The assistant's name, used in every title and label (default {DEFAULT_NAME}). "
                         "Remembered in settings.json, so you only need to pass it once.")
    ap.add_argument("--wake", default="hey_jarvis",
                    help="Wake word: an openWakeWord model name (hey_jarvis, alexa, hey_mycroft, ...), "
                         "a path to your own .onnx model, or 'none' to turn it off (default hey_jarvis)")
    ap.add_argument("--wake-threshold", type=float, default=0.5,
                    help="How sure the wake word detector must be, 0-1 (default 0.5). Higher = fewer "
                         "false wake-ups, lower = wakes more easily")
    ap.add_argument("--wake-debug", action="store_true",
                    help="Print the wake word detector's score every second (to check it hears you "
                         "and to pick a --wake-threshold)")
    ap.add_argument("--model", default="gemma4:e2b", help="Ollama model (default gemma4:e2b)")
    ap.add_argument("--tool-model", default="", help="Another Ollama model to pick functions with, such as "
                    "functiongemma (default: the same as --model)")
    ap.add_argument("--voice", default="en_US-lessac-medium.onnx", help="Path to a Piper .onnx voice")
    ap.add_argument("--stt", default="ollama", choices=["ollama", "whisper", "gemma"],
                    help="Speech-to-text engine: the Ollama model itself, or local Whisper "
                         "('gemma' is the old name for 'ollama')")
    ap.add_argument("--home", default=None,
                    help=f"The assistant's folder (default: '{HOME_FOLDER}' next to this script)")
    ap.add_argument("--mic", type=int, default=None, help="Microphone device number (see --list-mics)")
    ap.add_argument("--list-mics", action="store_true", help="List audio devices and exit")
    ap.add_argument("--checkin", type=float, default=45, help="Minutes between check-ins (default 45)")
    ap.add_argument("--away", type=float, default=10, help="Minutes idle before you count as away (default 10)")
    ap.add_argument("--quiet", default="", help="Quiet hours for check-ins, e.g. 22-7 (reminders still fire)")
    ap.add_argument("--no-proactive", action="store_true", help="Never speak up unprompted (except reminders)")
    ap.add_argument("--no-learn", action="store_true", help="Don't learn memories automatically")

    ap.add_argument("--timings", action="store_true", help="Print how long each step takes")
    ap.add_argument("--piper-cuda", action="store_true", help="Run Piper on the GPU (needs onnxruntime-gpu)")
    ap.add_argument("--no-ready-beep", action="store_true",
                    help="Don't chime when the assistant is finished and listening for your reply")
    ap.add_argument("--no-face", action="store_true", help="Don't show the animated face window")
    ap.add_argument("--face-size", type=float, default=1.0, help="Size of the face window (default 1.0)")
    # Not Ctrl+Space: Word and Outlook use it to clear the formatting of the selected text.
    ap.add_argument("--ask-key", default="<ctrl>+<alt>+<space>",
                    help="Hotkey that opens the quick bar, in pynput form (default <ctrl>+<alt>+<space>; 'none' = off)")
    ap.add_argument("--no-grab", action="store_true",
                    help="Don't copy the selected text into the quick bar when the hotkey opens it")
    ap.add_argument("--ask-tokens", type=int, default=3500,
                    help="Warn in the quick bar when a request is longer than about this many tokens")
    ap.add_argument("--camera", type=int, default=0,
                    help="Camera number for the quick bar (default 0; needs opencv-python)")
    ap.add_argument("--screen", action=argparse.BooleanOptionalAction, default=False,
                    help="Send a screenshot of the screen under the mouse with what you say "
                         "(off by default; the tray menu can turn it on too)")
    ap.add_argument("--screen-debug", action="store_true",
                    help="Save each screenshot sent with a voice question as last_screen.jpg in the "
                         "assistant's folder (to check what it sees)")
    args = ap.parse_args()
    if args.stt == "gemma":
        args.stt = "ollama"

    if args.list_mics:
        print(sd.query_devices())
        return

    assistant = Assistant(args)
    try:
        assistant.run()
    except KeyboardInterrupt:
        assistant.shutdown()


if __name__ == "__main__":
    main()
