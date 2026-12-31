"""
assistant.py - an always-available local voice assistant for Windows.

    Hold Right Ctrl (from any app), or say "Hey Jarvis" (the wake word, if turned on) -> talk -> it answers out loud.

Everything runs locally: Ollama (gemma4:e2b by default) for listening and thinking, Piper for the
voice, openWakeWord for the wake word. It goes online only to search the web or read a page for you.

The assistant's name
  It's set with --name (e.g. --name Friday) and remembered in settings.json in its folder, so
  you only pass it once; edit that file or pass --name again to change it. The name is used in
  every window title, menu and label ("Ask Gemma"), and in soul.md wherever it says {name}.

Controls
  Say the wake word ....... "Hey Jarvis", then what you want; a short pause ends it
                            (off; tick it in the tray menu)
  Hold Right Ctrl ......... talk (release when you're done; no waiting for silence)
  Tap Right Ctrl .......... stop it mid-sentence
  Double-tap Right Ctrl ... do not disturb on/off (no check-ins or welcome-backs)
  Hands-free mode (off; tick it in the tray menu): after it speaks, the mic stays open for a few
  seconds so you can just answer.
  Tray icon (bottom-right of the taskbar) shows what it's doing; right-click for options.
  A little animated face (face.py) shows its mood. It's hidden until you tick "Show face" in the
  tray menu; drag it to move it, right-click it for more.

What you both say, on screen
  A speech bubble (bubble.py) opens when it speaks up by itself, when you hold Right Ctrl or say the wake
  word, and with Ctrl+Alt+Space. It shows your words as they're understood and types out what it says in step with the voice, and it has
  the quick bar's text box, so you can answer right there. It stays until you close it. (With the quick bar
  open, that's used instead.)
  Its spoken answers to you are also copied to the clipboard (not its own greetings and
  check-ins). Both can be turned off in the tray menu; the choice is kept in settings.json.

It can see your screen when you talk (off unless you turn it on)
  Tick "Send my screen when I talk" in the tray menu, or start with --screen. Then each time you talk to it (wake word, Right Ctrl, or answering it), a screenshot of the monitor
  your mouse pointer is on goes along with what you said, so "what does this error mean?" just
  works. The face itself is left out of the picture. Nothing is sent while the quick bar is open,
  or with the assistant's own check-ins.

Written answers: the quick bar (quickbar.py)
  Click the tray icon ..... opens or closes it; so does clicking the face
  hold Right Alt (any app)  dictate into the app you're in: cleaned up and pasted at your cursor (dictation.py)
  Ctrl+Alt+Space (any app)  opens the speech bubble to type in, with your selected text. Press it again for the quick bar
  Type in its text box (Enter sends), or click its mic icon and talk: stop to edit your words
  first, or send them right away. Holding Right Ctrl while you talk sends them. Its plus icon attaches a file, part of the screen
  or the camera. Answers are written into the bar, ready to copy, and read aloud as they're written
  (the plus menu turns that off).
  Esc or a tap of Right Ctrl stops the voice.
  It opens by itself as soon as you talk. Your conversations are listed on the left: what you ask goes
  to the selected one, until you pick another or press New. The model gets that conversation's page and
  its last few exchanges (see talks.py), so follow-ups work, along with the memory notes the request
  touches and your reminders. Drag its top-left corner to make it bigger; answers can use simple formatting. Document shows what the conversation came to. Saying "open the chat" opens it too.

Sounds (so you never need to look at the screen)
  High beep ............... it's recording you (Right Ctrl held long enough, or wake word heard)
  Lower beep .............. recording done: it's working on it
  Rising two-note chime ... it's completely done and the mic is open: your turn (hands-free mode)
  Falling two-note tone ... it didn't catch anything (nothing heard, or an error)

It speaks up on its own
  - Greets you the first time you're at the computer each day.
  - Welcomes you back after you've been away.
  - Checks in now and then while you're working.
  - Reminders: "remind me in 20 minutes to stretch", "remind me at 3 pm to call the vendor",
    "cancel my reminder to stretch", "move the vendor reminder to 4 pm".
  - Routines: "every weekday at 9, go through my tasks and tell me what matters most".
  - Tells you what's on your Outlook calendar, finds free time, and briefs you before a meeting (meetings.py).
  - Suggests tasks for what your Outlook emails ask of you, and tells you who hasn't answered yours (emails.py).
  - After a meeting it asks what came out of it, and keeps the decisions, your tasks and what others owe you (debrief.py).
  - "Sort my actions": goes through what others want from you, compares it with your goals and drafts replies (triage.py).
  - At the end of the workday it goes over what got done, what's open and what comes first tomorrow (wrapup.py).
  - When a workday goes to other things than your goals, it says so once and names the next step for a goal (focus.py).
  - "Draft my timesheet", "draft my status report for last week": from what it knows, in your own format (reports.py).
  - Tasks: "add fix the login page to my tasks", "I finished the login page", "what's due today?".

It can use the internet when you ask (web.py; --no-web turns that off)
  "Search the web for ...", "who was Ada Lovelace?" (Wikipedia), "what's the weather in Pune?", "read example.com and tell me ...",
  "google ..." and "open the first one" (in your own browser).

Everything it knows lives in one folder (default: "Assistant" next to the src folder):
  Assistant/
    settings.json        the assistant's name and the tray menu's wake word / hands-free / speech bubble / clipboard choices
    soul.md              its mission, who it is and how it talks (yours to edit; {name} = its name)
    memory.md            the index: core facts + one line per topic file
    memories/*.md        one file per topic (family.md, work.md, ...), created as it learns
    forgotten.json       notes you asked it to forget, kept for 30 days so they can be restored
    activity/YYYY-MM.json  what was new in which conversation on each day
    conversations/*.md   the page of each conversation, kept up to date while you talk
    conversations/messages/  their last few messages, for the app
    conversations/deleted/   what you deleted or merged, kept for 30 days
    conversation.json    which conversation is selected
    choices.json         which features your requests were offered to, for 30 days (see choosing.py)
    reminders.json       pending reminders
    goals.md             your goals: paste them in, and it gives each one an ID once you confirm
    goals-outline.md     how it read them, to check (goals.json is the same for the app)
    evidence.json        what you did for your goals, and where the proof is
    finished.json        which documents it looked at as evidence, and what you answered
    goal-plans.md        the plans for your goals, with dates (plans.json has the hours a week)
    goal-results.md      everything you did for your goals, for your appraisal form (made when you ask)
    reports/             the formats of your timesheet and other reports, your projects and codes, and the drafts
    reports.json         hours that you told, and how the parts of those formats are read
    tasks.json           your task list
    emails.json          which emails your tasks came from, suggested tasks, and whose answers you're waiting for (not the emails themselves)
    debriefs.json        what you told after meetings: decisions, and which tasks and follow-ups came from them
    wrapup.json          the last day you wrapped up, and the three things you start the next one with
    focus.json           whether what you worked on was for a goal, and what you said about that
    triage.json          what it thinks of the actions that others want from you, and drafts of replies
    routines.json        what it does regularly on a schedule
    face.json            the face window's size, frame, keep-on-top and position

Usage
    python src/assistant.py
    python src/assistant.py --name Friday --wake hey_jarvis
    python src/assistant.py --checkin 30 --quiet 22-7
    python src/assistant.py --stt whisper --voice en_US-amy-medium.onnx
"""

import argparse
import base64
import collections
import os
import queue
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import cached_property
from pathlib import Path

import requests
import sounddevice as sd
from pynput import keyboard

import daylog
from audio import (MIC_RATE, SENTENCE_END, PushToTalk, Speaker, WhisperSTT, beep, joined,
                   listen_for_followup, missed_tone, transcribe_with_ollama)
from background import Background
from behaviour import Behaviour
from calls import Calls
from checkins import Checkins, Topic, note_day
from choosing import Choosing
from commands import ANSWER_SECONDS, NOT_SEARCHED, WRITING, Commands, Done, asks_memory
from dates import days_asked, spoken_day
from debrief import Debriefs
import pasting
from dictation import Dictation
from desktop import ask_for_folder, grab_screen_under_mouse, idle_seconds
from emails import Emails
from evidence import Evidence
import filing
from filehistory import FileHistory
from filekit import FileKit
from filing import Filing
from finished import Finished
from focus import Focus
from goals import Goals
from home import HOME_FOLDER, Home, default_home
from activity import told
from knowledge import Found, Knowledge, LookBack, Piece, collected
from longspeech import LongSpeech
from longtext import how_many, joined_texts, needs_text, part_size, take_notes
from meetings import WORK_HOURS, Meetings, related_to
from memory import Memory, fact_text, for_prompt, is_done, split_fact
from models import (DEFAULT_MODEL, Models, context_label, context_size, load, load_context_sizes, room_for, same_model,
                    set_context_size, spoken_name, starting_model, unload)
from ollama_client import (OLLAMA, CutOff, Interrupted, TooLong, all_on_graphics_card, chars_per_token, context_room, context_sizes,
                           last_answer, ollama_chat, ollama_json, ollama_tools, read_ahead, stream_chat, tokens,
                           what_went_wrong)
from onscreen import THINKING, WORKING
from paths import PROGRAM
from planning import Planner
from presence import Presence
from projectpages import ProjectPages
from questions import hold
from reminders import (Reminders, answers_call, reminder_time,
                       spoken_when)
from reports import Reports
from results import Results
from reviews import Reviews
from routines import REPORT_SCHEMA, Routines, is_reminder, report_messages, task_facts, tidy_report, watched
from single import SingleInstance
from skillbook import BOOK
from skills import Skills
from steps import Steps
from suggest import confirms, suggestions
from talks import EarlierTalks, Talks
from taskkit import TaskKit
from tasks import Tasks
from thinking import Thinking
from toolbox import Toolbox
from tracked import ShowOverview, Tracked
from triage import Sorter
from wakeword import WakeWord
from web import Web, answer_messages
from workfolder import within
from workfacts import Projects, WorkFacts
from wrapup import WrapUp
from wording import (GREETING_WORDS, PART_PHRASE, WANTS_QUESTIONS, ReadAloud, ago, clean_for_speech, is_question, is_serious, opening_line,
                     part_of_day, personalize, strip_address, strip_context_echo, without_offers)

try:
    from quickbar import grab_selection  # copies the selected text for the quick bar
except ImportError:
    grab_selection = None

try:
    from quickbar import set_clipboard_text  # puts the latest reply on the clipboard (Windows)
except ImportError:
    set_clipboard_text = None

# ================================================================ settings

CALL_AGAIN_MINUTES = (10, 15)  # no yes to "Hey Kapil?": it waits this long (at random) and tries again
REMIND_AGAIN_MINUTES = 2      # ... but a reminder is tied to its time, so it tries again sooner
ONE_YES_MINUTES = 5           # after a yes, what else was waiting may follow this long without another call
CALL_ANSWER_SECONDS = 180     # a yes by Right Ctrl or the wake word still counts this long after the call
FOLLOWUP_SECONDS = 6          # how long the mic stays open for a reply after the assistant speaks
LIVE_WORDS_EVERY = 0.4        # seconds from one live transcription to the next while you talk (the words you
                              # see), counted from its start; longer when one takes longer than this

NO_MIC = "I can't hear you, because the microphone doesn't open. Please check that it's connected and that Windows allows it."
DEFAULT_NAME = "Gemma"        # the assistant's name until you pick one with --name
OLD_DEFAULT_NAME = "Jarvis"   # what it was before 2027
SOUNDS_LIKE = {"gemma": ("Jemma",)}  # other ways that speech-to-text writes a name
IDLE_BEFORE_BACKGROUND = 20   # seconds of quiet before memory learning/summaries run
PAST_CHARS_PER_TURN = 2500    # cap on what's loaded when you ask about a past day
SUGGEST_AGAIN = 1.0           # seconds after a tap of Right Ctrl before it goes on with what you could ask next
STILL_TO_ANSWER = 12 * 3600   # the quick bar opens with what it asked you for so long, if you didn't answer
BAR_IN_USE = 300              # seconds after you last used the quick bar in which it doesn't speak up by itself
SCREEN_WAIT = 3.0             # longest a voice reply waits for its screenshot (it's usually ready long before)

VOICE_RULES = (
    "Your replies are read aloud by a text-to-speech voice, so answer in one to three "
    "short, natural sentences unless asked for more. Never use markdown, lists, emojis, "
    "code blocks or URLs. Write numbers in digits, like 180; the voice reads them well. "
    "Reply to what was just said: when they thank you or just react, acknowledge it in a few words. "
    "Never list the time, the date, reminders or what you know about them unless asked. "
    "Reminders, to-do tasks, goals, evidence for goals and routines (things you do regularly on a schedule) are set, changed "
    "and removed by the app, not by your reply. So never "
    "say that you did it, and never say that it can't be done. If they want that and it hasn't "
    "happened, ask them to say it in one sentence, like 'move the reminder to eat fruit to 10 PM', "
    "'cancel the reminder to eat fruit', 'add buy milk to my tasks' or 'every weekday at 9, go "
    "through my tasks'."
)

WEB_RULES = (
    " The app can search the web for you. So when an answer needs today's news, weather, prices, opening hours "
    "or other facts that change or that you don't know, don't guess, and don't say that you have no "
    "access to it: say only 'Let me look that up.', and the app searches."
)

# How it talks to you: as your personal assistant, who knows you.
# {user} is your name (from memory.md).
CARE_RULES = (
    "You are {user}'s own personal assistant. Talk TO {user}: "
    "always say 'you' and 'your', never '{user}' or '{user}'s' in the third person. Your notes, "
    "summary and notes call them {user}, but {user} is the person you are talking with right now. "
    "For example, a note 'Asked about {user}'s voice assistant project' becomes 'How's your voice "
    "assistant project going?'. Their work, projects and plans are theirs, not yours: never say "
    "you are working on them. You may use their name now and then, especially when greeting them. "
    "When they mention something hard (they or someone close is unwell, stress, a bad day, a "
    "worry), say something sincere first. Then, only if it would really help, offer one practical thing, "
    "such as a reminder or looking something up."
)

# The last words the model gets with each message: a small model forgets the tone in soul.md by the time it answers,
# and follows it only when it's told right here. The code decides which one goes along (see tone).
FORMAL = ("(Answer formally, politely and to the point, with numbers in digits, and in detail only if they ask for that. If they want "
          "advice, say yes or no, or pick one option, and give the main reason. If they only tell you something, react in one short, "
          "polite sentence, without repeating it. "
          "No jokes, no small talk, and no closing question or offer to help.)")
FORMAL_ALOUD = "(Say it formally and briefly. No jokes or small talk, and don't make anything up.)"
FORMAL_REMINDER = "(Say formally and briefly what they have to do; they do it, not you. Nothing else.)"
REMINDER_EVENT = "It's time for a reminder"
KIND = "(This is serious: be sincere, calm and brief. Offer help only if it's practical and fits what they said.)"

# ---- the quick bar (typed requests, answered as text)
TEXT_RULES = (
    "This conversation happens in the quick bar, a chat panel on {name}'s screen. Your answers "
    "are shown as text there, and usually read aloud too. Answer as briefly or as thoroughly as the request needs, "
    "and stop when the answer is complete: never end it with a question to {name}, unless you can't answer without knowing more. "
    "When {name} asks you to write, fix, rewrite, summarize or translate something, give exactly "
    "the finished result, ready to use: no preamble such as 'Sure, here is', and no notes "
    "afterwards unless asked. Simple formatting works here: **bold**, `code`, lists starting "
    "with '- ', short headings starting with '#', and ``` code blocks; no tables. But anything "
    "meant to be pasted and sent (an email, a message) is plain text without formatting, written "
    "in {name}'s voice, as {name}."
)

LEFT_OUT_AT_ONCE = 6          # messages, when the context window is too small for all of them

SCREENSHOT = ("\n\n(The last picture is my screen while I asked this. Use it when this is about something on the screen, "
              "such as 'what does this error mean?'. Otherwise ignore it, and don't describe or mention it.)")
PAGE_INTRO = ("# This conversation so far\nThe notes below say what this conversation with {name} came to. They're right, so use them "
              "for questions about it, and don't read them out. When two lines differ, the lower one is newer. The messages "
              "that follow are newer still: where they say something else, that counts. \"AI\" in them is you.")
# saying "open the chat" (or "show the chat") opens the quick bar, the assistant's chat panel
OPEN_CHAT = re.compile(r"\b(?:open|show|start)\b.{0,20}\b(?:chat|sidebar|quick bar)\b", re.I)


# ================================================================ the assistant

FROM_NOTES = ("\n\n(They ask what you remember. Look through the notes in the background, the ones in their own words too, "
              "and tell them all that the notes say about exactly this, in plain words. Leave out notes about other things. "
              "Only if no note mentions it, say that you have nothing noted about it.)")
FROM_WORK = ("\n\n(What was collected about their work is in the background. If they ask about that, answer from it, and put pieces from different places "
             "together. Asked why, look for the problem or the comparison that came before the decision. When no piece says that it was the reason, give it "
             "as likely: 'probably because ...'. Say in a few words where and when the main point is from, like 'in the design review of March 3'. Later "
             "pieces go before earlier ones. Add nothing that isn't there, and when it doesn't have the answer, say so. If they ask something else, ignore it.)")
NOTHING_COLLECTED = "\n\n(They ask about their work, but nothing about this was collected. Say so in one sentence.)"
# Short reactions that don't need memory notes ("thank you", "haha, that's funny"): the model call
# that picks memory topics is skipped for them, so the answer starts sooner.
SMALL_TALK = re.compile(r"\b(?:thanks?|thank you|ha(?:ha)+|ho(?:ho)+|lol|funny|hilarious|cool|nice|"
                        r"great|awesome|okay|ok|bye|good night|see you)\b", re.I)


def needs_memory(text):
    if "?" in text:
        return True
    words = re.findall(r"[\w']+", text)
    return not (len(words) <= 3 or (len(words) <= 8 and SMALL_TALK.search(text)))


LIVES_IN = re.compile(r"\b(?:[Ll]ives?|[Ll]iving|[Bb]ased|[Ll]ocated|[Rr]esid\w+|[Mm]oved) (?:in|to) ([A-Z][\w'-]+(?:,? [A-Z][\w'-]+)*)")


class NeedsWeb(Exception):
    """The model's reply shows that it should have searched the web."""


def first_sentence(frags):
    """(the first sentence of a streamed reply, the whole stream again)."""
    held = []
    for frag in frags:
        held.append(frag)
        text = "".join(held).lstrip()
        if len(text) > 300 or SENTENCE_END.search(text) or "\n" in text:
            break

    def again():
        yield from held
        yield from frags
    return "".join(held).strip(), again()


# The pending reminders go along only with messages that are about plans or reminders.
REMINDER_CUE = re.compile(r"\b(?:remind\w*|today|tonight|tomorrow|schedule|plans?|later|"
                          r"this (?:morning|afternoon|evening|week))\b", re.I)


# What's kept free in the context window when choosing how much of the conversation goes along, in tokens
REPLY_ROOM = 400
TURN_ROOM = 1000     # what you say, with the notes and other background that go with it
PICTURE_ROOM = 300
TEXT_REPLY_ROOM = 1000   # for the answer about an attached text
NOTES_ROOM = 2500        # for the notes about a text that was read in parts, at most


class Assistant:
    meetings = None  # your Outlook calendar (see meetings.py), where that can be read
    debriefs = None  # what you tell after meetings (see debrief.py)
    emails = None    # your Outlook emails (see emails.py), likewise
    tasks = None     # your to-do list (see tasks.py)
    steps = None     # what takes more than one function (see steps.py)
    sorter = None    # what to do with what others want from you (see triage.py)
    reports = None   # drafts of your timesheet and other reports (see reports.py)
    skills = None    # ways to do a whole job, in plain text (see skills.py)
    project_pages = None           # a page for each project that keeps coming up (see projectpages.py)
    knowledge = look_back = None   # everything collected about your work, searched together (see knowledge.py)

    def __init__(self, args):
        self.args = args
        self.home = Home(args.home or default_home(PROGRAM), PROGRAM)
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
        self.bar_reads = bool(saved.get("read_quick_bar", True))  # read the quick bar's answers aloud
        self.wake_on = bool(saved.get("wake_word", False)) or args.wake_debug  # listen for the wake word
        self.hands_free = bool(saved.get("hands_free", False))    # listen for a reply after it speaks
        self.suggest_on = bool(saved.get("suggest_prompts", True))  # suggest what you could ask next
        self.bubble_now = False                # the reply being spoken goes into the bubble
        args.model = starting_model(args.model, saved.get("model"))
        # --stt ollama can't pass a size on, and then Ollama would load the model again for each thing you say
        load_context_sizes(saved.get("context") if args.stt != "ollama" else None)
        self.models = Models(on_change=lambda: self.presence.refresh_menu())  # for the tray menu's list
        self.presence = Presence(self, face=not args.no_face, face_scale=args.face_size,
                                 face_settings=self.home.face_settings_path)
        self.presence.note("Loading voice...")
        self.speaker = Speaker(args.voice, use_cuda=args.piper_cuda)
        if self.presence.face:
            self.speaker.on_audio = self.presence.face.feed_audio
            self.speaker.on_speech = self._bubble_text
        self.transcribe = LongSpeech(WhisperSTT() if args.stt == "whisper" else transcribe_with_ollama)
        self.memory = Memory(self.home, args.model, self.presence, self.name)
        self.convo = Talks(self.home, args.model, self.presence, self.name, self._page_changed)
        self.reminders = Reminders(self.home, args.model)
        self.toolbox = Toolbox(lambda messages, tools: ollama_tools(args.tool_model or args.model, messages, tools, cancel=self._stops()))
        self.goals = Goals(self.home.goals_path, lambda prompt, schema: ollama_json(args.model, prompt, schema))
        self.goals.create()
        self.tasks = Tasks(self.home.tasks_path, goals=self.goals)
        self.evidence = Evidence(self.home.evidence_path, self.goals, self.tasks)
        self.planner = Planner(self.home.plans_path, self.goals, self.tasks, self.evidence,
                               lambda prompt, schema: ollama_json(args.model, prompt, schema))
        self.reviews = Reviews(self.home.reviews_path, self.goals, self.tasks, self.evidence, self.planner)
        self.results = Results(self.home.results_path, self.goals, self.evidence, self.tasks,
                               later=lambda: self.background.put(("results",)))
        if sys.platform == "win32" and not args.no_calendar:
            self.meetings = Meetings(settings=saved.get("calendar"), save=lambda s: self._save_setting("calendar", s), hours=work_hours(args.work_hours),
                                     next_task=self._task_for_free_time, related=self._related_to_meeting, note=self.presence.note)
        self.emails = Emails(self.home.emails_path, self.tasks, self.home.user_name, settings=saved.get("email"),
                             save=lambda s: self._save_setting("email", s), note=self.presence.note,
                             on_checked=lambda text: self.jobs.put(("proactive", "mail", text)),
                             reads=sys.platform == "win32" and not args.no_email,
                             ask_model=lambda prompt, schema: ollama_json(args.model, prompt, schema, self._stops()))
        self.sorter = Sorter(self.home.triage_path, self.tasks, self.emails, self.goals, self.home.user_name, lambda prompt, schema: ollama_json(args.model, prompt, schema),
                             room=self.meetings.room_today if self.meetings else None, copy=self._copy_draft)
        BOOK.yours, BOOK.note = self.home.skills_folder, self.presence.note
        self.skills = Skills(BOOK, self.toolbox, lambda prompt, schema: ollama_json(args.model, prompt, schema, self._stops()),
                             lambda prompt: ollama_chat(args.model, [{"role": "user", "content": prompt}], cancel=self._stops(), most=800), self.home.user_name,
                             self.presence.note, self._skill_status, self._skill_plan, self._copy_draft, self._skill_room)
        self.routines = Routines(self.home.routines_path, run=lambda i: self.jobs.put(("proactive", "routine", (i, True))),
                                 calendar=bool(self.meetings), skills=self.skills)
        self.checkins = Checkins(self.home.checkins_path, self.tasks, self.reminders, self.memory.care,
                                 notes=self._notes_for_checkins,
                                 personalize=lambda text: personalize(text, self.home.user_name()),
                                 spoken_today=lambda: self.routines.spoken_today() if self.routines else [],
                                 recent=lambda: self.convo.messages()[-4:],
                                 goals=self.goals, evidence=self.evidence, reviews=self.reviews, meetings=self.meetings, emails=self.emails, sorter=self.sorter)
        self.debriefs = Debriefs(self.home.debriefs_path, self.tasks, self.emails, self.home.user_name,
                                 lambda prompt, schema: ollama_json(args.model, prompt, schema), meetings=self.meetings, evidence=self.evidence,
                                 settings=saved.get("debrief"), save=lambda s: self._save_setting("debrief", s), note=self.presence.note,
                                 on_start=self._debrief_started)
        self.behaviour = Behaviour(self.home)  # how you ask it to behave, in soul.md
        self.thinking = Thinking(bool(saved.get("thinking", False)), save=lambda on: self._save_setting("thinking", on),
                                 able=lambda: bool(self.models.able(args.model, "thinking")))
        self.web = None if args.no_web else Web(args.searxng, note=self.presence.note, on_start=self._web_started,
                                                write=lambda prompt, schema: ollama_json(args.tool_model or args.model, prompt, schema),
                                                place=self._weather_place, keep_place=lambda place: self._save_setting("weather_place", place))
        self.filing = Filing(saved.get("folders") or saved.get("folder"), (self.home.root, PROGRAM),  # ("folder": when there was only one)
                             write=lambda prompt: ollama_chat(args.model, [{"role": "user", "content": prompt}], cancel=self._stops()),
                             choose=lambda prompt, schema: ollama_json(args.model, prompt, schema, self._stops()),
                             last_answer=self._last_answer, talk=self._talk_so_far, note=self.presence.note, on_start=self._filing_started,
                             history=FileHistory(self.home.file_history_path, self.presence.note), watch=True)
        self.filing.stopped = lambda: self._stops().is_set()
        self.steps = Steps(lambda messages, again: ollama_chat(args.tool_model or args.model, messages, temperature=0.8 if again else 0, most=600, cancel=self._stops()),
                           note=self.presence.note, on_start=self._filing_started, stopped=self.filing.stopped)
        self.steps.kits = [FileKit(self.filing), TaskKit(self.tasks, self.emails.mail)]
        self.toolbox.steps = self.steps
        self.finished = Finished(self.home.finished_path, self.filing, self.goals, self.evidence,
                                 lambda prompt, schema: ollama_json(args.model, prompt, schema))
        self.reviews.finished = self.checkins.finished = self.finished
        self.wrapup = self.checkins.wrapup = WrapUp(
            self.home.wrapup_path, self.tasks, self.goals, self.evidence, self.reviews, self.meetings, self.emails, self.sorter, self.debriefs,
            self.finished, doing=self.checkins.doing_on, ends=work_hours(args.work_hours)[1],
            talked_about=lambda day: [e["name"] for e in self.convo.activity.day(day)])
        self.focus = self.checkins.focus = Focus(
            self.home.focus_path, self.tasks, self.goals, self.checkins, self.evidence, self.meetings, self.finished, self.wrapup, self.sorter,
            lambda prompt, schema: ollama_json(args.model, prompt, schema, self._stops()), self.home.user_name, work_hours(args.work_hours))
        self.reports = Reports(self.home.reports_folder, self.home.reports_path,
                               WorkFacts(Projects(self.home.reports_folder / "projects.md"), self.tasks, self.evidence, self.goals, self.meetings, self.debriefs,
                                         self.finished, self.emails, doing=self.checkins.doing_on),
                               lambda prompt, schema: ollama_json(args.model, prompt, schema), copy=self._copy_draft, note=self.presence.note, on_start=self._report_started)
        self.earlier = EarlierTalks(self.convo, self.show_page)
        self.knowledge = Knowledge(self.home.root, collected(self), self.memory.search, self.presence.note, days_asked, lambda: self.convo.talk.id)
        self.project_pages = ProjectPages(self.home.root, lambda: [p for p, _ in self.knowledge._read()], self.tasks, self.emails.follow_ups if self.emails else list,
                                          self.reports.projects, self.home.user_name, self.presence.note, lambda: self.convo.talk.id, self.knowledge.near)
        self.knowledge.page_about = self.project_pages.about
        self.look_back = LookBack()
        self.debriefs.known_elsewhere = self._known_elsewhere
        self.show_tracked = ShowOverview(self.open_overview)
        for module in (self.skills, self.earlier, self.show_tracked, self.debriefs, self.wrapup, self.focus, self.reports, self.planner, self.sorter, self.emails, self.checkins, self.reviews, self.results, self.finished, self.evidence, self.goals, self.reminders, self.tasks, self.meetings, self.routines, self.behaviour, self.thinking, self.filing, self.steps, self.look_back, self.web):  # an answer to a check-in comes first
            if module:
                self.toolbox.register(module)
        self.choosing = Choosing(self.home.choices_path, self.memory.search, self.toolbox, self.presence.note, on=not args.no_learn)
        self.toolbox.by_meaning = self.choosing.near
        self.tracked, self.tracking = Tracked(self), threading.Lock()   # for the overview in the quick bar
        self.call_watch = Calls(self._not_calls)    # is another app using the microphone?
        self.reminders_queued = set()          # due reminders on their way (when, what)
        self.reminders_called = set()          # the ones it already called your name for

        self.room_asked = 0                    # how often the bar asked for its room (only the last one is answered)
        self.ask_cancel = threading.Event()    # set = stop with the request from the quick bar that's being handled
        self.last_asked = self.ask_cancel      # the same for the newest request, which may still be waiting
        self.jobs = queue.Queue()              # main work: speech, quick-bar requests, proactive events
        self.background = queue.Queue()        # memory learning and summarizing
        self.bg_idle = threading.Event()
        self.bg_idle.set()
        self.busy = threading.Event()
        self.talking = threading.Event()       # Right Ctrl is held
        self.abort_followup = threading.Event()
        self.reading_ahead = threading.Lock()  # held while the model reads ahead (see _read_ahead)
        self.read_due = False                  # there's something new to read ahead, at the next idle moment
        self.read_bar = False                  # was the quick bar open when it last read ahead?
        self.suggesting = threading.Event()    # set while the model writes what you could ask next (see _suggest)
        self.suggest_count = 0                 # only the last request for those counts
        self.suggest_lock = threading.Lock()   # held while either of the two changes
        self.told_room = None                  # the model and window size the "older messages" note was about
        self.reading_out = False               # the model has finished an answer, which is still being read out
        self.bg_cancel = threading.Event()     # set = background memory work must stop now
        self.stt_lock = threading.Lock()       # one transcription at a time (live + final)
        self.hearing = None                    # the recording whose words are being shown live (see show_words)
        self._vision = None                    # can the model read pictures? (asked once, see model_sees_pictures)

        now = time.time()
        self.last_interaction = now
        self.last_activity = now
        self.last_proactive = now
        self.next_checkin = now + self._checkin_gap()
        self.greeted_on = None
        self.away = False

        threading.Thread(target=Background(self).loop, daemon=True).start()
        threading.Thread(target=self._proactive_loop, daemon=True).start()
        self.ptt = PushToTalk(self, args.mic)
        if self.presence.face and args.ask_key.lower() != "none":
            try:
                hotkeys = keyboard.GlobalHotKeys({args.ask_key: self.on_ask_hotkey})
                hotkeys.daemon = True
                hotkeys.start()
            except ValueError as e:
                self.presence.note(f"[quick bar] can't use --ask-key {args.ask_key!r}: {e}")
        if pasting.WORKS and args.dictate_key != "none":
            self.dictation = Dictation(self, args.dictate_key, args.mic, on=bool(saved.get("dictation", True)))
            self.presence.refresh_menu()
        self._start_wake_word()
        self.models.watch()
        threading.Thread(target=self.memory.prepare, daemon=True).start()

    def _resolve_name(self, from_args):
        """The assistant's name: --name (which is then remembered), else settings.json, else
        the default. settings.json is written on first run so the name is easy to find and edit.
        The default used to be Jarvis, and was saved like any other name: that one becomes the new
        default, once. If you pick Jarvis after that, it stays."""
        settings = self.home.load_settings()
        saved = str(settings.get("name") or "").strip()
        kept = "" if saved == OLD_DEFAULT_NAME and not settings.get("new_default_name") else saved
        name = (from_args or "").strip() or kept or DEFAULT_NAME
        if name != saved or not settings.get("new_default_name"):
            try:
                self.home.change_settings(name=name, new_default_name=True)
            except OSError as e:
                print(f"Couldn't save the name to {self.home.settings_path}: {e}")
        return name

    def _start_wake_word(self):
        spec = (self.args.wake or "none").strip()
        if spec.lower() == "none":
            return
        try:
            self.wake = WakeWord(self, spec, self.args.wake_threshold, self.args.mic,
                                 debug=self.args.wake_debug, enabled=self.wake_on)
        except ImportError as e:
            self.presence.note(f"[wake] WAKE WORD OFF: openWakeWord isn't installed ({e}). Run: "
                               "pip install openwakeword   (Right Ctrl still works.)")
            return
        except Exception as e:
            self.presence.note(f"[wake] WAKE WORD OFF: {e}   (Right Ctrl still works.)")
            return
        if self.wake.enabled:
            self.presence.note(f'[wake] ready: say "{self.wake.phrase}" (model {self.wake.model_path}, '
                               f"threshold {self.args.wake_threshold})")
        else:
            self.presence.note(f'[wake] off. To turn it on: tray menu, Listen for "{self.wake.phrase}"')
        self.presence.refresh_menu()  # shows the tray's "Listen for ..." item

    # ---------------------------------------------------------- the wake word
    def on_wake(self, frames):
        """The wake word was heard (called from the wake word thread): listen for the request.
        frames: the list it's being recorded into."""
        self.bg_cancel.set()  # free the model now, while you're still talking
        self.last_activity = time.time()
        self.presence.react("wake")
        beep(880, 60)
        self.presence.set("listening", "Listening (just talk; a pause ends it)")
        self.show_words(frames, at_once=not self._open_for_voice())
        self._read_ahead()

    def on_wake_end(self, audio):
        """What was said after the wake word (None: nothing)."""
        self.last_activity = time.time()
        if audio is None or len(audio) < MIC_RATE * 0.3:
            self.presence.note("[wake] didn't hear a request after the wake word")
            self.drop_words()
            self.presence.set("idle")
            missed_tone()
            return
        self.hearing = None
        beep(660, 60)
        self.presence.set("thinking", "Transcribing")
        self.jobs.put(("speech", audio))

    def toggle_wake(self):
        if self.wake is None:
            return
        self.wake.enabled = not self.wake.enabled
        self._save_setting("wake_word", self.wake.enabled)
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
        beep(880, 60)
        self.presence.set("listening", "Listening (release Right Ctrl when done)")
        self.show_words(self.ptt.frames, at_once=not self._open_for_voice())
        self._read_ahead()

    def _asks_in_bar(self):
        """Does what you say go to the quick bar, which opens for it?"""
        return self.bar_is_open() or self.presence.face is not None and self.presence.face.bar_ready.is_set()

    def _open_for_voice(self):
        """You've started talking: opens the speech bubble with your words, for a quick exchange. When the quick bar is
        open, or the bubble is turned off, it's the quick bar. Not without a window."""
        self.voice_shot, self.voice_opens = None, 0.0
        if not self._asks_in_bar():
            return False
        small = self.bubble_on and not self.sidebar_is_open()
        if small:
            self._choose_for_bubble()
        else:
            self._choose_talk()
        self.voice_opens = now = time.time()

        def work():
            if self.screen_on:  # first the picture, so that the bar isn't in it
                self.voice_shot = self._start_screen_grab()
                self._screen_result(self.voice_shot)
            if self.voice_opens == now:  # (not if nothing came of it)
                self.presence.face.bar_open_for_voice(small)
        if self.screen_on:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()
        return True

    def on_talk_cancel(self):
        self.talking.clear()
        self.drop_words()
        if not self.busy.is_set():
            self.presence.set("idle")

    def on_mic_failed(self, error):
        """You held Right Ctrl or the mic icon, but the microphone didn't open."""
        self.talking.clear()
        self.drop_words()
        self.presence.set("idle")
        self.jobs.put(("trouble", NO_MIC))

    def on_followup_failed(self, error):
        """The microphone didn't open for your reply. Said once, not after every answer."""
        self.presence.note(f"[mic] couldn't listen for a reply: {error}")
        if not self.told_no_mic:
            self.told_no_mic = True
            self.jobs.put(("trouble", NO_MIC))

    def stop_speaking(self):
        self.speaker.interrupt()
        self.abort_followup.set()

    def on_talk_end(self, audio):
        self.talking.clear()
        self.speaker.interrupt()
        if audio is None or len(audio) < MIC_RATE * 0.3:
            self.drop_words()
            self.presence.set("idle")
            return
        self.hearing = None
        self.told_no_mic = False  # it works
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
        off, the quick bar is open and Windows can't leave it out of the picture, or the model can't
        read pictures."""
        if not self.screen_on or self.bar_is_open() and not self.presence.face.bar_capture_hidden:
            return None
        if self.model_sees_pictures() is False:
            if not self._screen_warned:
                self._screen_warned = True
                self.presence.note(f"[screen] {self.args.model} can't read pictures, so voice questions "
                                   "go without a screenshot. Pick one that can in the tray menu.")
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

    # ---------------------------------------------------------- switching to another model
    def pick_model(self, name):
        """A model was picked in the tray menu. It's switched once the current answer is finished."""
        self.models.wanted = name
        self.jobs.put(("model", name))

    def switch_model(self, name):
        """Loads the model and uses it for everything from now on."""
        old = self.args.model
        if name != self.models.wanted or same_model(name, old):
            return  # another one was picked after it, or it's in use already
        self.presence.note(f"[model] switching from {old} to {name}...")
        self.presence.set("thinking", f"Loading {name}")
        if not (self.args.tool_model and same_model(old, self.args.tool_model)):
            unload(old)
        try:
            seconds = load(name)
        except Exception as e:
            self.presence.note(f"[model] couldn't load {name}: {e}")
            self.presence.refresh_menu()
            self._say_unless_talking(f"I couldn't load {spoken_name(name)}, so I'm staying with {spoken_name(old)}.")
            return
        self.args.model = name
        for part in (self.memory, self.convo, self.reminders):
            part.model = name
        self._vision = None  # whether it reads pictures is asked again
        self._screen_warned = False
        self._save_setting("model", name)
        self.presence.note(f"[model] {name} is ready (loaded in {seconds:.1f}s)")
        self._read_ahead(even_if_busy=True)  # (busy with this switch)
        self.presence.refresh_menu()
        cant = [what for ability, what in (("tools", "set reminders"), ("vision", "see pictures"),
                                           ("thinking", "think before it answers"))
                if self.models.able(name, ability) is False and not (ability == "tools" and self.args.tool_model)]
        lacks = ", ".join(cant[:-1]) + " or " + cant[-1] if len(cant) > 1 else "".join(cant)
        self._say_unless_talking(f"I'm on {spoken_name(name)} now." + (f" It can't {lacks}, though." if lacks else ""))

    def pick_context(self, size):
        """A context window was picked in the tray menu (None: Ollama's own setting), for the model in use."""
        self.jobs.put(("context", self.args.model, size))

    def switch_context(self, model, size):
        before = context_size(model)
        if size == before:
            return
        set_context_size(model, size)
        if same_model(model, self.args.model):  # (not if another model was picked meanwhile)
            self.presence.note(f"[context] {model}: from {context_label(before)} to {context_label(size)}...")
            self.presence.set("thinking", f"Loading {model}")
            try:
                seconds = load(model)
            except Exception as e:
                set_context_size(model, before)
                self.presence.note(f"[context] couldn't load {model} with {context_label(size)}: {e}")
                self.presence.refresh_menu()
                self._say_unless_talking(f"That didn't work, so I'm keeping the context window at {context_label(before)}.")
                return
            self.presence.note(f"[context] {model} is ready (loaded in {seconds:.1f}s)")
            self._read_ahead(even_if_busy=True)
        self._save_setting("context", dict(context_sizes))
        self.presence.refresh_menu()
        self._say_unless_talking(f"Done. The context window is {context_label(size)} now." if size else
                                 "Done. The context window is back to Ollama's default.")

    def too_long_help(self, e):
        """What to do when a request didn't fit in the context window."""
        if self.args.stt == "ollama":
            return "That's more than this model can take in at once. Raise the context length in Ollama's settings."
        size = room_for(e.needed, (self.models.get(self.args.model) or {}).get("most"))
        if not size or size <= e.room:
            return "That's more than this model can take in at once. Try a shorter question, or one without a picture."
        return ("That's more than this model can take in at once. In the tray menu, under Context window, "
                f"pick {context_label(size)}, and ask me again.")

    def cut_off_help(self):
        """What to say after a reply that stopped because the context window was full."""
        room = context_room(self.args.model) or 0
        size = room_for(room, (self.models.get(self.args.model) or {}).get("most")) if self.args.stt != "ollama" else None
        if not size:
            return "I ran out of room there, so that's not the whole answer."
        return ("I ran out of room there, so that's not the whole answer. In the tray menu, under Context window, "
                f"pick {context_label(size)}.")

    def _history(self, system, said=""):
        """The conversation that goes along with what you say now (said: it may be long). When the context window
        is too small for all of it, the oldest messages are left out, so there's room to finish the answer."""
        long = max(0, tokens(self.args.model, [{"role": "user", "content": said}]) - TURN_ROOM // 2)
        return self._that_fits(self.convo.messages(), system, TURN_ROOM + long + (PICTURE_ROOM if self.screen_on else 0))

    def _bar_history(self, system, msg=None):
        """The same for a request in the quick bar. msg: the new request, if it's there already."""
        size = 0 if msg is None else tokens(self.args.model, [msg]) + PICTURE_ROOM * len(msg.get("images") or ())
        history = self.convo.messages(pictures=True)
        pictures = PICTURE_ROOM * sum(len(m.get("images") or ()) for m in history)
        return self._that_fits(history, system, max(TURN_ROOM, size) + pictures)

    def on_bar_room(self, bar):
        """The quick bar wants to show how much of the context window is left (called from the face window's
        thread, so the answer comes later). bar: what the next request brings along, see QuickBar.check_room."""
        self.room_asked = asked = self.room_asked + 1

        def work():
            try:
                room = context_room(self.args.model)  # None: not loaded yet, or Ollama doesn't say
                left = room and room - self._bar_uses(bar)
            except Exception as e:
                self.presence.note(f"[context] {e}")
                room = left = None
            if asked == self.room_asked:  # (not if something changed meanwhile)
                self.presence.face.bar_room(left, room, bool(room) and left < REPLY_ROOM + TURN_ROOM)
        threading.Thread(target=work, daemon=True).start()

    def _bar_uses(self, bar):
        """About how many tokens go along with the next request in the quick bar, before what you say."""
        system = self.text_system_prompt()
        text = bar["text"]
        if text and (room := self._too_long(text, system)):  # then only the notes about it go along
            text = text[:self._notes_size(room, system)]
        attached = {"role": "user", "content": text, "images": [None] * bar["pictures"]}
        history = self._bar_history(system, attached)
        messages = [{"role": "system", "content": system}, *history, attached]
        return tokens(self.args.model, messages) + PICTURE_ROOM * sum(len(m.get("images") or ()) for m in messages)

    # ---------------------------------------------------------- an attached text that's too long (see longtext.py)
    def _too_long(self, text, system):
        """The size of the context window, if this text doesn't fit in it with the rest. Otherwise None, also when
        Ollama doesn't say how large it is."""
        room = context_room(self.args.model)
        free = room and room - TEXT_REPLY_ROOM - TURN_ROOM - tokens(self.args.model, [{"role": "system", "content": system}])
        return room if room and tokens(self.args.model, [{"role": "user", "content": text}]) * 1.1 > free else None

    def _notes_size(self, room, system):
        """How many characters of notes about a long text fit in this window."""
        free = room - TEXT_REPLY_ROOM - TURN_ROOM - tokens(self.args.model, [{"role": "system", "content": system}])
        return int(max(400, min(NOTES_ROOM, free)) * chars_per_token.get(self.args.model, 3.8) * 0.9)

    def _read_in_parts(self, req, room, cancel=None):
        """Reads the attached text with the question next to it. Puts the notes in the request instead of the text.
        cancel: for an answer that's spoken; otherwise it's for the quick bar."""
        face, model = None if cancel else self.presence.face, self.args.model

        def ask(prompt, most):
            return ollama_chat(model, [{"role": "user", "content": prompt}], temperature=0, cancel=cancel or self.ask_cancel, most=most)

        def progress(number, count):
            self.presence.note(f"[text] reading part {number} of {count}")
            if face:
                face.bar_status(f"Reading part {number} of {count}\u2026")
        self.presence.set("thinking", "Reading a long text")
        source = req.get("source") or "a text"
        notes = take_notes(ask, req["context"], source, (req.get("instruction") or "").strip() or "What does it say?",
                           part_size(room, chars_per_token.get(model, 3.8)), self._notes_size(room, self.text_system_prompt()), progress)
        req.update(files_in_it=how_many(req["context"]), context=notes or "(There's nothing about this in the text.)", in_parts=True)

    def _look_again(self, req):
        """A text you attached earlier isn't sent word for word any more, or never was because it's too long. When
        this request needs it, it goes along again."""
        files = req.get("files") or []
        question = (req.get("instruction") or "").strip()
        if not files or not question or req.get("context") or req.get("images"):
            return
        sent = self._bar_history(self.text_system_prompt(), {"role": "user", "content": question})
        missing = [f for f in files if not any(f[0].strip() in m["content"] for m in sent)]
        if not missing:
            return
        text, source = joined_texts(missing)
        before = self.convo.messages()
        last = [next((m["content"] for m in reversed(before) if m["role"] == role), "") for role in ("user", "assistant")]
        self.presence.set("thinking", "Working out what to do")
        try:
            again = needs_text(lambda prompt, schema: ollama_json(self.args.model, prompt, schema, self.ask_cancel),
                               source or "a text", question, last)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[text] {e}")
            again = True
        if again:
            req.update(context=text, source=source)

    # ---------------------------------------------------------- the conversation as a page (see talks.py)
    def _bar_messages(self, question, answer, attached=False, talk=None, aside=False, shown=None, sources=""):
        """Keeps an exchange in the quick bar. See Talks.add for the rest."""
        self.convo.add(self._without_note(question["content"]), answer["content"], talk=talk, aside=aside, attached=attached,
                       images=question.get("images"), shown=shown, sources=sources)
        self._show_talks()

    @staticmethod
    def _without_note(text):
        """A message without the app's note in front."""
        return text.split("\n\n", 1)[1] if text.startswith("[") and "\n\n" in text else text

    def _add(self, text, answer, aside=False, sources=""):
        """Keeps an exchange by voice, without the quick bar. aside: a command, which isn't for the page."""
        sources = sources or self._email_links(answer)
        if not (aside and self._was_about_talks()):
            self.convo.add(text, answer, aside=aside, sources=sources)
            self._show_talks(reload=True)

    def _add_own(self, kind, text):
        """Keeps what it said by itself."""
        if self.debriefs and kind not in ("debrief", "reminder"):
            self.debriefs.drop_question()  # what you say next isn't about the meeting any more
        links = self._email_links(text)
        self.convo.add_own(kind, text, links)
        if self.bubble_on and not self.sidebar_is_open():
            self.spoke_up = True
            if links and self.presence.face:
                self.presence.face.bubble_more(links)
        if "?" in text and kind != "reminder":
            self.awaiting = time.time()
        self._show_talks(reload=self.convo.talk.kind == "checkins")

    def _email_links(self, said):
        """What goes under an answer in the quick bar: drafts and reports to review, or links to the emails it's about. Or ''."""
        return self.skills and self.skills.shown(said) or self.sorter and self.sorter.shown(said) or self.reports and self.reports.shown(said) or (self.emails.links(said) if self.emails else "")

    def _copy_draft(self, text):
        """Puts a draft on the clipboard, if that's on. False when it isn't, or when you didn't ask for this now."""
        if self.by_itself:
            return False
        self.copy_reply(text)
        return self.copy_on

    def on_bar_skills(self):
        """The skills for the quick bar's plus menu: [(name, what it does)]. Read from the folders each time, so a new one is there at once."""
        return [(s.name, s.short) for s in self.skills.book.all() if s.does_something] if self.skills else []

    def open_overview(self, tab=None):
        """Opens the quick bar with the overview of what it keeps track of. False if there's no window to do that in."""
        if self.presence.face:
            self.presence.face.open_overview(tab)
        return bool(self.presence.face)

    def on_bar_overview(self, tab):
        """The quick bar shows this tab of its overview (from the face window's thread)."""
        def work():
            with self.tracking:  # one after the other, so that the newest comes last
                self.presence.face.bar_tracked(tab, self.tracked.page(tab))
        threading.Thread(target=work, daemon=True).start()

    def on_bar_track(self, run):
        """You did something in the overview."""
        self.last_activity = time.time()

        def work():
            try:
                said = run()
            except Exception as e:
                self.presence.note(f"[overview] {type(e).__name__}: {e}")
                said = "That didn't work. The details are in my window."
            self.presence.face.bar_track_said(*(said if isinstance(said, tuple) else (said or "", None)))
            self._show_waiting()  # (it may have been about one of these)
        threading.Thread(target=work, daemon=True).start()

    def on_bar_email(self, key):
        """A link to an email was clicked in the quick bar (from the face window's thread)."""
        def work():
            said = self.emails.open(key)
            if "is open" not in said:
                self._say_unless_talking(said)
        if self.emails:
            threading.Thread(target=work, daemon=True).start()

    def _was_about_talks(self):
        """Was that a command such as "new conversation"? Those aren't kept in a conversation."""
        done = self.convo.handled
        if done:
            self.convo.handled = False
        return done

    def _page_changed(self):
        """A page, a name or the conversation that's going on is different."""
        self.read_due = True
        self._show_talks()
        if self.bar_is_open():
            self.presence.face.bar_check_room()  # what goes along is a different size now

    def _show_talks(self, reload=False):
        """Shows the conversations in the quick bar, and what was said in this one if that's another one than it
        shows, or with reload."""
        face = self.presence.face
        if not face:
            return
        talk = self.convo.talk
        same = talk is self.shown_talk
        reload = reload or not same
        self.shown_talk, page = talk, self.convo.page_file()
        face.bar_conversations({
            "list": [(t.id, t.name, t.last, t.kind, t.pinned, t.folder) for t in self.convo.listing()], "current": talk.id, "name": talk.name,
            "bubble": self.in_bubble, "kind": talk.kind, "page": page, "movable": bool(self.convo.last_exchange()), "same": same,
            "attached": None if same else self.convo.attached(talk.id)}, self.convo.exchanges() if reload else None)

    def _choose_talk(self, starting=True, opening=False):
        """You're about to say something. It goes to the conversation you used last, but the answer to something it
        asked you goes with the check-ins, and after that it goes back.
        starting=False: you've said it already. opening: the quick bar opens. What it asked and you didn't answer
        (you closed the bubble, for instance) is there then, and waits for as long as you don't pick another one."""
        now, asked = time.time(), self.called[0] if self.called else 0.0
        waits = self.awaiting > self.picked and now - self.awaiting < STILL_TO_ANSWER and (
            opening or self.convo.talk.kind == "checkins")
        if waits or max(self.awaiting, asked) > self.picked and now - max(self.awaiting, asked) < ANSWER_SECONDS:
            self.convo.answer_checkins()
        elif starting:
            self.convo.leave_checkins(ANSWER_SECONDS)

    def _choose_for_bubble(self):
        """You're about to say something in the speech bubble. That's an answer to what it said there (or just now), more
        of the exchange that's in it, or the start of a new one."""
        if not self.bubble_is_open():
            self.in_bubble = self.spoke_up = False
        just_asked = self.awaiting > self.picked and time.time() - self.awaiting < ANSWER_SECONDS
        new, self.in_bubble = not self.in_bubble, True  # (first: the bar has to know that it's not for there)
        if self.spoke_up or new and just_asked:
            self.convo.answer_checkins()
        elif new:
            self.convo.start_quick()
        self.spoke_up = False

    def on_bar_close(self):
        """You closed the speech bubble (called from the face window's thread)."""
        self.in_bubble = self.spoke_up = False
        self.last_activity = time.time()
        self.convo.go_back()
        self.shown_talk = None  # the bar has to get it again
        self._show_talks(reload=True)

    def _keep_questions(self):
        """What it asked is still in the bubble: you can answer it for as long as it's there."""
        if self.spoke_up and self.bubble_is_open() and not self._in_use():
            for module in self.toolbox.modules:
                getattr(module, "hold", lambda module=module: hold(module))()
            if self.offered and time.time() - self.offered[2] < ANSWER_SECONDS:
                self.offered = (*self.offered[:2], time.time())

    def on_bar_talk(self, action, id=None, value=None):
        """You did something in the list of conversations (called from the face window's thread). For a search, it returns
        what was found."""
        convo = self.convo
        if action == "attached":  # what's attached to it is different now
            return convo.attach(id, *value)
        self.last_activity = time.time()
        if action == "search":
            return convo.search(value)
        if action not in ("pin", "folder", "rename_folder"):  # (those only change the list)
            self.picked = time.time()
            if action != "rename":
                self._no_suggestions()
        try:
            {"select": lambda: convo.select(id), "new": lambda: convo.new(folder=value or ""), "rename": lambda: convo.rename(id, value),
             "delete": lambda: convo.delete(id), "merge": lambda: convo.merge(id, value), "move": lambda: convo.move_last(id),
             "pin": lambda: convo.pin(id, value), "folder": lambda: convo.put_in(id, value),
             "rename_folder": lambda: convo.rename_folder(id, value)}[action]()
        except OSError as e:
            self.presence.note(f"[conversation] {e}")
            self.presence.face.bar_warn(f"That didn't work: {e.strerror or e}")
        self._show_talks()

    def show_page(self):
        """Opens the page next to the quick bar. False if there's no window to do that in."""
        if self.presence.face:
            self.presence.face.show_page()
        return bool(self.presence.face)

    def _that_fits(self, history, system, turn_room):
        model = self.args.model
        room = context_room(model)
        if not room:
            return history
        free = room - REPLY_ROOM - turn_room - tokens(model, [{"role": "system", "content": system}])
        kept = history
        while len(kept) > 2 and tokens(model, kept) > free:
            # several at once: then the start stays the same for a few turns, and Ollama can reuse it
            kept = kept[min(LEFT_OUT_AT_ONCE, len(kept) - 2):]
        if len(kept) < len(history) and self.told_room != (model, room):
            self.told_room = (model, room)
            self.presence.note(f"[context] the window ({room:,} tokens) is too small for the whole conversation, so the "
                               "oldest messages are left out. A larger one: tray menu, Context window")
        return kept

    def _read_ahead(self, even_if_busy=False):
        """The model reads what goes in front of whatever you ask (its instructions and the conversation, the
        quick bar's own when that's open). Otherwise that has to happen before the first words of the answer.
        It happens at idle moments (see _read_ahead_due), when the quick bar opens and when you start talking.
        Not when the model also does the speech-to-text: that would have to wait for this.

        A model that's partly on the processor slows Whisper down there, and your words would show up late.
        So then it stops while they're being shown. It goes on later from where it was."""
        if self.args.stt == "ollama" or (self.busy.is_set() and not even_if_busy):
            return

        def read():
            if not self.reading_ahead.acquire(blocking=False):
                return
            try:
                self.read_bar = bar = self._asks_in_bar()
                self.read_due = False
                system = self.text_system_prompt() if bar else self.system_prompt()
                history = self._bar_history(system) if bar else self._history(system)
                on_card = all_on_graphics_card(self.args.model)

                def stop():
                    return not on_card and self._showing_words()
                if stop() or not read_ahead(self.args.model, [{"role": "system", "content": system}] + history
                                            + [{"role": "user", "content": "Hi"}], stop):
                    self.read_due = True
            except Exception:
                pass  # then it's read when you're done talking
            finally:
                self.reading_ahead.release()
        threading.Thread(target=read, daemon=True).start()

    def _read_ahead_due(self):
        """Is this an idle moment with something new to read ahead: after an answer or background work, or
        since the quick bar opened or closed? Then nothing is left to read when you start talking."""
        return (self.running and (self.read_due or self.read_bar != self._asks_in_bar()) and self.jobs.empty()
                and not self._dictating()
                and not self.suggesting.is_set()
                and not self.busy.is_set() and not self.talking.is_set() and not self.wake_listening.is_set())

    def _say_unless_talking(self, text):
        """Loading can take a while: if you've started talking or asked something, that goes first."""
        if self.talking.is_set() or self.wake_listening.is_set():
            return
        if self.jobs.empty():
            self.say_fixed(text)
        else:
            self.presence.set("idle")

    # ---------------------------------------------------------- the speech bubble and the clipboard
    def _save_setting(self, key, value):
        try:
            self.home.change_settings(**{key: value})
        except OSError as e:
            self.presence.note(f"[settings] couldn't save {key}: {e}")

    def pick_folder(self):
        """'Add a folder' in the tray menu: asks for another folder it may manage."""
        def picked(path):
            if path:  # (not Cancel)
                self.jobs.put(("folder", path, True))
        have = self.filing.folders
        start = str(Path(have[-1]).parent if have else Path.home())
        ask_for_folder(f"Which folder may {self.name} manage?", start, picked, self.presence.face, self.presence.note)

    def drop_folder(self, path):
        self.jobs.put(("folder", path, False))

    def change_folders(self, path, add):
        """Adds one to the folders it may work in, or takes it out."""
        have, name = self.filing.folders, Path(path).name
        if not add:
            now, said = [f for f in have if f != path], f"Okay, I'll leave the files in {name} alone."
        elif wrong := self.filing.why_not(path):
            self._say_unless_talking(wrong)
            return
        elif above := next((f for f in have if within(path, f)), None):
            self._say_unless_talking(f"I can manage {name} already, because it's " + ("one of my folders." if within(above, path) else f"in {Path(above).name}."))
            return
        else:
            now = [*(f for f in have if not within(f, path)), str(path)]   # (one that's in it goes along with it)
            said = f"I can manage the files in {name} now, subfolders included. I never delete anything."
        self.filing.use(now)
        self._save_setting("folders", now)
        self._save_setting("folder", None)
        self.presence.note("[folder] I can manage " + (", ".join(now) or "none"))
        self.presence.refresh_menu()
        self._say_unless_talking(said)

    def toggle_bubble(self):
        self.bubble_on = not self.bubble_on
        if not self.bubble_on and self.presence.face:
            self.presence.face.bubble_hide()
        self._save_setting("speech_bubble", self.bubble_on)
        self.presence.note(f"[speech bubble] {'ON' if self.bubble_on else 'OFF'}")
        self.presence.refresh_menu()

    def toggle_dictation(self):
        self.dictation.on = not self.dictation.on
        self._save_setting("dictation", self.dictation.on)
        self.presence.note(f"[dictation] {'ON' if self.dictation.on else 'OFF'}")
        self.presence.refresh_menu()

    def toggle_hands_free(self):
        self.hands_free = not self.hands_free
        if not self.hands_free:
            self.abort_followup.set()  # closes the mic if it's open for a reply right now
        self._save_setting("hands_free", self.hands_free)
        self.presence.note(f"[hands-free] {'ON: just answer after it speaks' if self.hands_free else 'OFF'}")
        self.presence.refresh_menu()

    def toggle_suggestions(self):
        self.suggest_on = not self.suggest_on
        if not self.suggest_on:
            self._no_suggestions()
            if self.presence.face:
                self.presence.face.bar_suggest([])  # the ones that are there now go away
        self._save_setting("suggest_prompts", self.suggest_on)
        self.presence.note(f"[suggested prompts] {'ON' if self.suggest_on else 'OFF'}")
        self.presence.refresh_menu()

    def toggle_copy(self):
        self.copy_on = not self.copy_on
        self._save_setting("copy_reply", self.copy_on)
        self.presence.note(f"[copy replies to the clipboard] {'ON' if self.copy_on else 'OFF'}")
        self.presence.refresh_menu()

    def _bubble_begin(self, call=False):
        """It's going to say something, which shows in the speech bubble unless that's off or the quick bar is open.
        call: it only calls your name."""
        face = self.presence.face
        self.bubble_now = bool(face and self.bubble_on)
        if self.bubble_now:
            face.bubble_begin(call)

    def _bubble_text(self, words, seconds):
        """A sentence starts playing (called from the voice's playback thread)."""
        if self.bubble_now and self.presence.face:
            self.presence.face.bubble_say(words, seconds)

    def _bubble_end(self, text=""):
        """text: all of what it said, or would have said if you hadn't stopped it."""
        if self.bubble_now and self.presence.face:
            self.presence.face.bubble_done(text)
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
        threading.Thread(target=self.open_to_ask, args=(True,), daemon=True).start()

    def open_quickbar(self):
        if self.presence.face:
            self.presence.face.open_bar()

    def open_to_ask(self, grab=False):
        """Opens the speech bubble, ready to type in, or the quick bar if that's open or the bubble is turned off (see
        Bubble.open_to_ask). grab: with what you've selected in the app you're in."""
        face = self.presence.face
        if face is None:
            return
        text = source = None
        if grab and grab_selection is not None and not self.args.no_grab:
            try:
                text, source = grab_selection(own_title=self.name)
            except Exception as e:
                self.presence.note(f"[quick bar] couldn't copy the selection: {e}")
        face.open_to_ask(text, source, self.bubble_on)

    def on_second_start(self):
        """It was started again while it's running: open the chat, so you see that it's here."""
        self.presence.note("[start] already running, so the second start opened the chat")
        self.open_quickbar()

    def on_bar_open(self, small=False, grown=False):
        """The quick bar has just opened (called from the face window's thread). small: as a speech bubble. grown: it was
        one, and what's in that goes on here."""
        self.last_activity = time.time()
        if small:
            if self.in_bubble:
                self._show_talks()
            return
        self.bg_cancel.set()  # background work goes on at the next quiet moment
        spoke_up, in_bubble = self.spoke_up, self.in_bubble
        self.spoke_up = self.in_bubble = False
        if grown and in_bubble and not spoke_up:
            self.convo.keep_quick(answering=self.in_bar or not self.jobs.empty())
        else:
            self.shown_talk = None  # the bar has to get it again
            if not (grown and spoke_up and self.convo.answer_checkins()):
                if self.convo.talk.kind == "quick":
                    self.convo.go_back()
                self._choose_talk(opening=True)
        self._show_talks(reload=True)
        self._read_ahead()

    def on_ask(self, request):
        """The quick bar sent a request (called from the face window's thread)."""
        self._no_suggestions()  # what you could have asked instead isn't needed any more
        self.stop_speaking()  # a new question: stop reading out the old answer
        self.last_asked = request["stop"] = threading.Event()  # its own: an earlier request that you stopped stays stopped
        self.bg_cancel.set()  # free the model for this
        if self.bubble_is_open():
            self._choose_for_bubble()
        if self.convo.talk.kind == "checkins":
            self.awaiting = 0.0  # this is the answer
        request["talk"] = self.convo.talk
        self.jobs.put(("ask", request))

    def on_bar_cancel(self):
        self.ask_cancel.set()
        self.last_asked.set()
        self.stop_speaking()  # it's read out while it's being written

    def on_bar_reads(self, on):
        """Set in the quick bar's plus menu: read its answers aloud, or only write them."""
        self.bar_reads = on
        if not on:
            self.stop_speaking()
        self._save_setting("read_quick_bar", on)

    def on_bar_mic(self, on, drop=False):
        """The quick bar's mic icon (from the face window's thread): start or stop. drop: forget what was said."""
        ptt = getattr(self, "ptt", None)
        if ptt is None:
            return
        if on:
            ptt.ui_start()
        else:
            ptt.ui_stop(drop)

    def _read(self, sentences):
        """Say parts of the quick bar's answer, while the rest is still being written."""
        if not self.bar_reads or self.speaker.cancelled.is_set():
            return
        for sentence in sentences:
            if not self.reading:
                self.reading = True
                self.presence.set("speaking", "Reading the quick bar's answer")
                self.presence.face.bar_speaking(True)
            self.speaker.say(sentence)

    def _end_reading(self):
        """The answer is written: wait until it's been read out too."""
        if self.reading:
            self._read_out()
            self.reading = False
            self.presence.face.bar_speaking(False)

    def _read_out(self):
        """Waits until the answer has been read out. The model is free meanwhile (see _catch_up)."""
        self.reading_out = True
        try:
            self.speaker.wait()
        finally:
            self.reading_out = False

    def _no_suggestions(self):
        """The ones being written are no longer needed."""
        with self.suggest_lock:
            self.suggest_count += 1
            self.suggesting.clear()

    def _suggest(self, question, answer, earlier=""):
        """Has the model write what you could ask next, for under this answer in the quick bar. It's done while the
        answer is read out, and stops as soon as you talk or send something. Only the bar gets them: they're no
        part of the conversation. Other work after an answer waits until self.suggesting is clear.
        earlier: your question before this one."""
        self._no_suggestions()
        if not self.suggest_on or not self.running or not needs_memory(question) and SMALL_TALK.search(question) or confirms(answer):
            return  # turned off in the tray menu; or after a "thanks" or an "okay, I'll remind you" there's nothing to go on with
        with self.suggest_lock:
            count = self.suggest_count
            self.suggesting.set()

        def gone_on():
            return count != self.suggest_count or not self.running or not self.jobs.empty()

        def talks():
            return self.talking.is_set() or self.wake_listening.is_set() or self._dictating()

        def stop():
            return gone_on() or talks()

        def only_a_tap():
            """You held the key, but nothing came of it: a tap of Right Ctrl, to stop the voice."""
            while talks() and not gone_on():
                time.sleep(0.05)
            time.sleep(SUGGEST_AGAIN)  # what you said would be a job by now
            return not stop() and not self.busy.is_set()

        def work():
            try:
                while True:
                    while self.reading_ahead.locked() and not stop():  # one at a time; that one makes answers faster
                        time.sleep(0.05)
                    try:
                        found = suggestions(self.args.model, question, answer, earlier, stop,
                                            wrote=bool(WRITING.search(question)))
                        break
                    except Interrupted:
                        if gone_on() or not only_a_tap():
                            return
                if found and not gone_on():
                    self.presence.face.bar_suggest(found)
            except Exception as e:
                self.presence.note(f"[suggestions] {e}")
            finally:
                with self.suggest_lock:
                    if count == self.suggest_count:
                        self.suggesting.clear()
                self.read_due = True  # it may have pushed out what was read ahead
        threading.Thread(target=work, daemon=True).start()

    def bar_is_open(self):
        return bool(self.presence.face and self.presence.face.bar_open.is_set())

    def bubble_is_open(self):
        return self.bar_is_open() and self.presence.face.bubble_open.is_set()

    def sidebar_is_open(self):
        """The quick bar in its own shape."""
        return self.bar_is_open() and not self.presence.face.bubble_open.is_set()

    # ---------------------------------------------------------- your words, while you talk
    def _showing_words(self):
        """Are your words being shown while you talk, right now?"""
        return self.hearing is not None and (self.bar_is_open() or self._into_app())

    def _dictating(self):
        """Is something being dictated into another app, or written there?"""
        return bool(self.dictation and self.dictation.busy)

    def _into_app(self):
        """Is what's being recorded now for another app, and not for the assistant?"""
        return bool(self.dictation and self.hearing is self.dictation.frames)

    def show_words(self, frames, at_once=True):
        """You're being recorded into frames: show your words while you talk, in the text box of the quick
        bar or the speech bubble. at_once=False: only once there are words."""
        self.hearing = frames
        if at_once and self.presence.face:
            self._show_heard("")
        threading.Thread(target=self._live_words, args=(frames,), daemon=True).start()

    def _show_heard(self, text):
        face = self.presence.face
        if self._into_app():
            self.dictation.show("words", text)
        elif self.bar_is_open():
            face.bar_listening(True)
            face.bar_partial(text)

    def _live_words(self, frames):
        """Again and again, transcribe what's been said so far and show it. The final
        transcription replaces it. When you talk for long, the finished pieces are written out here for good
        (see longspeech.py), also when your words aren't shown, so there's never much left to do at the end."""
        shown = began = 0
        while self.hearing is frames and self.running:
            # at least a short break: if you're done talking, the final transcription can start then
            time.sleep(max(LIVE_WORDS_EVERY / 4, began + LIVE_WORDS_EVERY - time.monotonic()))
            transcribe = self.transcribe.live if self._showing_words() else self.transcribe.prepare
            audio = joined(frames)
            if (self.hearing is not frames or audio is None or len(audio) < MIC_RATE * 0.5
                    or len(audio) - shown < MIC_RATE * 0.3):
                continue
            shown, began = len(audio), time.monotonic()
            try:
                with self.stt_lock:
                    if self.hearing is not frames:
                        break  # you're done talking: the final transcription takes over
                    text = transcribe(audio, self.args.model)
            except Exception:
                continue
            if self.hearing is frames and text and re.search(r"\w", text):
                self._show_heard(text)

    def drop_words(self):
        """Nothing usable was said: take the live words away again."""
        self.hearing, self.voice_opens = None, 0.0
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
                "picture will be ignored. Pick one that can in the tray menu.")

    # ---------------------------------------------------------- prompt building
    def _not_closed(self, texts):
        """The texts that aren't about something you've closed (see care.py): it doesn't bring that up by itself."""
        return self.memory.care.not_closed(texts)

    def _page(self):
        """The page about this conversation, as the last part of the instructions: when it changes, Ollama
        only has to read again from there."""
        if not (page := self.convo.so_far(self._not_closed)):
            return []
        return [PAGE_INTRO.format(name=self.home.user_name()) + "\n\n" + page]

    def system_prompt(self, on_its_own=False):
        """Only things that rarely change, so Ollama can reuse the processed prompt between turns.
        on_its_own: for when it speaks up by itself, so without the notes about something you've closed."""
        name = self.home.user_name()
        core = self.memory.core_block()
        if on_its_own:
            core = "\n".join(self._not_closed(core.split("\n")))
        parts = [self.home.soul(self.name), core]
        if self.goals and (index := self.goals.index(name)):
            parts.append(index)
        parts.append(VOICE_RULES + (WEB_RULES if self.web else ""))
        parts.append(CARE_RULES.format(user=name))
        parts.append(f"A message may end with a bracketed background note from the app (the time, "
                     f"notes about {name}, reminders, what came up on a past day). It's for you only: never read "
                     "it out, recite it, summarize it or mention it, and use it only when it helps "
                     "answer what was said. Answer questions about past days from what's "
                     "given about those days; if there's nothing, say you don't have notes from then.")
        parts.append(f"A message may come with a screenshot of the screen {name} is looking at right "
                     "now (the monitor under the mouse pointer; your own face isn't in it). Use it when "
                     "what they say is about something on screen, like 'what does this error mean?', "
                     "'summarize this page' or 'which one should I pick?'. Otherwise ignore it, and "
                     "never describe the screen unless asked. The screen may show your own earlier "
                     "words (a console window or a speech bubble): never repeat them. Always answer "
                     "what was just said.")
        return "\n\n".join(parts + self._page())

    def turn_message(self, said, topic_files, screen=None, serious=False, found=None):
        """The new user message: what was said first, then this turn's background, labelled as
        not to be read out, and the screenshot (base64 JPEG) if there is one.

        The current date and time always go along, so it always knows when "now" is. They're
        here rather than in the system prompt, which must stay the same from turn to turn for
        Ollama to reuse it. Otherwise only what the message needs goes along: the reminders only
        when it's about plans, the memory notes it touches, and what came up on a past day when it's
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
        if self.meetings and not own and (day := self.meetings.block(said)):
            ctx.append(day)
        if not own:  # the assistant's own check-ins never ask about the past
            if past := self.past_block(said):
                ctx.append(past)
        if found and (found.pieces or found.page):
            ctx.append(found.block())
        if screen:
            ctx.append("A screenshot of the screen they're looking at is attached; use it only if "
                       "they ask about something on screen")
        tone = FROM_NOTES.strip() if not own and asks_memory(said) else "\n".join(filter(None, [self._from_work(found).strip(), self.tone(said, own, serious)]))
        weigh = self.goals.weigh(said) if self.goals and not own else ""
        content = said + weigh + ("\n\n[Background from the app, for you only. Don't read it out, recite it "
                          "or mention it; use it only if it helps answer the message above: "
                          + " | ".join(ctx) + "]") + (f"\n\n{tone}" if tone else "")
        msg = {"role": "user", "content": content}
        if screen:
            msg["images"] = [screen]  # this turn only: the saved conversation keeps just the words
        return msg

    def tone(self, said, own=False, serious=False):
        """How to say it: formal and brief, or KIND when this or what you said just before is serious. own: it
        speaks up by itself. Your own rules come last, because that's what a small model follows best."""
        before = [m["content"] for m in self.convo.messages()[-4:] if m["role"] == "user"]
        if serious or is_serious(said, *before):
            cue = KIND
        else:
            cue = (FORMAL_REMINDER if REMINDER_EVENT in said else FORMAL_ALOUD) if own else FORMAL
        return "\n".join(filter(None, [cue, self._own_rules()]))

    @staticmethod
    def _to_the_point(frags, asked):
        """An answer to you, without a standard offer or an unneeded question at its end. A text it writes for
        you may end with one, and a question may be what you want."""
        if WRITING.search(asked):
            return frags
        return without_offers(frags, questions=bool(WANTS_QUESTIONS.search(asked)) or is_serious(asked))

    def _own_rules(self):
        rules = " ".join(self.home.rules())
        return f"(How they asked you to behave, which goes before anything else: {rules})" if rules else ""

    # ---------------------------------------------------------- what came up on which day
    def _day_notes(self, day, keep=None, most=None):
        """What came up on a day, one line for each conversation, and what was said then that isn't written down
        yet. keep(texts) returns the ones to use, and then it's only what was new. most: only so many points of each
        conversation."""
        all_, keep = keep is None, keep or list
        lines = list(keep(self.home.read_journal(day)))  # (days from before there was an activity log)
        entries = self.convo.day(day)
        names, points = set(keep(e["name"] for e in entries)), set(keep(ln for e in entries for ln in e["lines"]))
        for e in entries:
            left = [ln for ln in e["lines"] if ln in points]
            if e["name"] in names and (left or all_ and not e["lines"]):
                lines.append(told({**e, "lines": left}, most))
        said = self.convo.not_logged(day.isoformat())
        left = set(keep(t["content"] for t in said))
        said = [t for t in said if t["content"] in left]
        if said:
            name = self.home.user_name()
            lines.append("Not written down yet: " + " / ".join(
                f"{name if t['role'] == 'user' else self.name + ' (you)'}: {t['content'][:160]}"
                for t in said[-8:]))
        return lines

    def _days_notes(self, start, end, longest):
        """[(day, its lines)] for the days with anything in them. When it's a lot, less of each conversation."""
        days = []
        for most in (None, 8, 4, 2):
            days = [(d, lines) for d in (start + timedelta(days=n) for n in range((end - start).days + 1))
                    if (lines := self._day_notes(d, most=most))]
            if sum(len(ln) for _, lines in days for ln in lines) <= longest:
                break
        return days

    def past_block(self, text):
        """When text asks about a past day ('what did we talk about yesterday?'), what came up
        on those days, to put in front of the message. '' otherwise."""
        window = days_asked(text)
        if window is None:
            return ""
        start, end = window
        label = f"{start:%A %B %d}" if start == end else f"{start:%A %B %d} to {end:%A %B %d}"
        days = self._days_notes(start, end, PAST_CHARS_PER_TURN)
        if not days:
            return f"What you talked about, {label}: nothing written down."
        out = (f"What you and {self.home.user_name()} talked about, {label} (the time, the name of the conversation, and what was new in it):\n" +
               "\n".join(f"{day:%A %B %d}:" + "".join(f"\n- {ln}" for ln in lines) for day, lines in days))
        if len(out) > PAST_CHARS_PER_TURN:
            out = "\u2026" + out[-PAST_CHARS_PER_TURN:]  # the most recent part matters most
        self.presence.note(f"[activity] using {label}")
        return out

    def _own_messages(self, event, serious=False):
        """The messages for speaking up by itself: as for an answer, but without anything about what you've
        closed. The model picks what to talk about from what it's given, so it can't pick that."""
        system = self.system_prompt(on_its_own=True)
        history = []
        said = self.convo.messages(self.convo.checkins())
        left = set(self._not_closed(m["content"] for m in said))
        for m in said:
            if m["role"] == "user" or not history or history[-1]["role"] != "user":
                history.append(m)
            elif m["content"] in left and history[-1]["content"] in left:
                history.append(m)
            else:
                history.pop()  # what you said and the answer go together
        history = [m for m in history if m["content"] in left]
        notes = {}
        for topic, picked in dict(self.memory.recent_topics or {}).items():
            if keep := self._not_closed(picked):
                notes[topic] = keep
        return self.messages_for(event, notes, history=history, system=system, serious=serious)

    def last_day_notes(self, look_back=14):
        """(day, lines) for the most recent day before today on which anything came up, apart from what
        you've closed."""
        today = datetime.now().date()
        for i in range(1, look_back + 1):
            day = today - timedelta(days=i)
            lines = self._day_notes(day, self._not_closed, most=4)
            if lines:
                return day, lines
        return None, []

    def text_system_prompt(self):
        """For the quick bar: who the assistant is and what it knows, but written answers and none
        of the rules for speaking."""
        name = self.home.user_name()
        return "\n\n".join([
            self.home.soul(self.name), self.memory.core_block(), *filter(None, [self.goals and self.goals.index(name)]),
            TEXT_RULES.format(name=name) + (WEB_RULES if self.web else ""),
            CARE_RULES.format(user=name) + f" (Drafts you write as {name}, such as an email or a "
            "message to send, are the exception: those are in their voice, in the tone they ask for.)",
            "Earlier requests and answers in this quick-bar conversation may come before the newest "
            "one; follow-ups such as 'make it friendlier' refer to your last answer.",
            "A message may start with a bracketed note from the app (the time, notes about "
            f"{name}, reminders, and what came up on a past day when that is asked about). Use it "
            "silently; never mention it. Answer questions about past days from what's given about "
            "those days; if there's nothing, say you don't have notes from then.", *self._page()])

    def ask_message(self, req, topic_files=(), found=None):
        """Turn a quick-bar request into one user message (with pictures, if any), with the time,
        the memory notes it touches and the pending reminders in front."""
        instruction = (req.get("instruction") or "").strip()
        context, images = req.get("context"), req.get("images") or []
        source = req.get("source") or "the clipboard"
        ctx = [f"Time: {datetime.now():%A %B %d, %I:%M %p}"]
        notes = self.memory.notes_block(topic_files)
        if notes:
            ctx.append(notes)
        if self.goals and (goals := self.goals.block(instruction)):
            ctx.append(goals)
        pending = self.reminders.pending()
        if pending:
            ctx.append("Reminders set: " + "; ".join(f"{r['when']} {r['what']}" for r in pending[:5]))
        if self.meetings and not context and (day := self.meetings.block(instruction)):
            ctx.append(day)
        if past := self.past_block(instruction):
            ctx.append(past)
        if found and (found.pieces or found.page):
            ctx.append(found.block())
        parts = ["[" + " | ".join(ctx) + "]"]
        if instruction:
            parts.append(instruction + (self.goals.weigh(instruction) if self.goals else ""))
        else:
            parts.append("Help me with this.")
        if context:
            context = context.strip()
            if (count := req.get("files_in_it") or how_many(context)) > 1:
                # (or gemma4:e2b answers from one of them. After the end of the text, this works badly)
                context += f"\n\n(These are {count} files. Look in each of them, and say which file something is from.)"
            if req.get("in_parts"):
                parts.append(f"{source} is too long to give you at once, so you've read it in parts. Answer from the notes you took. "
                             f"When they don't say something, say that you didn't find it in {source}. Don't mention the notes.\n"
                             f"--- Your notes from {source} ---\n{context}\n--- End of notes ---")
            else:
                parts.append(f"--- Text from {source} ---\n{context}\n--- End of text ---")
        if images:
            parts.append(f"({len(images)} picture{'s' if len(images) > 1 else ''} attached.)")
        msg = {"role": "user", "content": "\n\n".join(parts) + self._from_work(found)}
        if images:
            msg["images"] = images
        return msg

    # ---------------------------------------------------------- what was collected about your work (see knowledge.py)
    def _collected(self, text, before=""):
        """What goes along about this from everything that was collected, as knowledge.Found, or None."""
        if not self.knowledge or not text or not needs_memory(text) or asks_memory(text):
            return None
        wanted = self.look_back.wanted
        try:
            found = self.knowledge.find(text, before)
        except Exception as e:  # the question is answered without it
            self.presence.note(f"[knowledge] {type(e).__name__}: {e}")
            return None
        if not found:
            return Found(text, [], 0.0) if wanted else None
        if not (wanted or found.sure or is_question(text) or WRITING.search(text)):
            return None
        found.wanted = wanted
        self.presence.note(f"[knowledge] using {len(found.pieces)} piece{'s' if len(found.pieces) != 1 else ''} ({', '.join(dict.fromkeys(p.kind for p in found.pieces))})")
        return found

    @staticmethod
    def _from_work(found):
        """What to do with it, at the end of the message, where a small model follows it best."""
        if not found or not (found.wanted or found.sure):
            return ""
        return FROM_WORK if found.pieces or found.page else NOTHING_COLLECTED

    def _sources(self, found, topics, reply):
        """Which of it the answer used, to show under it. topics: the memory notes that went along too."""
        if not found or not (found.pieces or found.page):
            return ""
        notes = [Piece("note", "", n) for some in topics.values() for n in some]
        return Found(found.question, found.pieces + notes, found.score, page=found.page).sources(reply, lambda p: self.emails.link(p.key) if self.emails else "")

    def _may_look_up(self, text, found):
        """May it still search the web when the model turns out not to know? Not for what's about your own work."""
        return self.commands.may_be_online(text) and not (found and (found.sure or found.wanted) and not self.web.surely(text))

    def _known_elsewhere(self, question):
        """Has something other than your meetings anything about this?"""
        found = self.knowledge.find(question)
        if not found or not found.page and all(p.kind == "meeting" for p in found.pieces):
            return False
        self.look_back.look()  # so it's answered from all of it
        return True

    def handle_ask(self, req):
        """A request from the quick bar: the answer is written into the bar, and read aloud as it's
        written (unless that's off)."""
        face = self.presence.face
        if face is None:
            return
        self.speaker.reset()
        if number := req.pop("number", None):
            face.bar_answering(number)
        self.ask_cancel = req.pop("stop", None) or threading.Event()
        self.in_bar = True
        try:
            self._handle_ask(req)
        finally:
            self.in_bar = False

    def _handle_ask(self, req):
        face = self.presence.face
        talk = req.pop("talk", None)
        self.ask_talk = self.convo.talk if talk is None else talk  # it stays with this one, whatever you pick next
        called, self.called = self.called, None
        if self.bubble_is_open() and OPEN_CHAT.search(req.get("instruction") or "") and len(req["instruction"].split()) <= 8:
            face.bar_stream("Okay, it's open.")
            face.bar_done(False)
            self.convo.keep_quick()  # (this isn't part of it)
            self.in_bubble = False
            face.open_bar()
            return
        if called and (self.bubble_is_open() or time.time() - called[0] < CALL_ANSWER_SECONDS) and answers_call(req.get("instruction") or "", self.address_names()):
            self._said_yes_to_call()
            face.bar_stream("Okay.")
            face.bar_done(False)
            self.proactive(called[1], called[2])
            return
        try:
            found = self._command_in_bar(req)
            if found is None:
                self._look_again(req)
                found = self.commands.search(req["instruction"].strip(), typed=True) if self._is_plain(req) else None
        except Interrupted:
            self.streamed = ""
            face.bar_done(True)
            self.presence.set("idle")
            return
        if isinstance(found, Done):
            self._done_in_bar(req, found)
            return
        self._answer_in_bar(req, found)

    @staticmethod
    def _is_plain(req):
        """Only words? With a text or a picture, a request is about that."""
        return bool((req.get("instruction") or "").strip() and not req.get("context") and not req.get("images"))

    def _answer_in_bar(self, req, found=None):
        """Writes the answer into the quick bar. found: what the web says about it, if it was searched for."""
        face = self.presence.face
        # memory notes on the topics this request (and the conversation so far) touches
        so_far = self.convo.messages()
        before = next((m["content"][-300:] for m in reversed(so_far) if m["role"] == "user"), "")
        about = " ".join(filter(None, [req.get("instruction"), (req.get("context") or "")[:2000]]))
        words = len((req.get("context") or "").split())
        topics = {} if found else self.memory.select_topics(about, before)
        work = self._collected((req.get("instruction") or "").strip(), before) if not found and self._is_plain(req) else None
        if topics:
            self.presence.note(f"[memory] using {self.memory.describe(topics)}")
        system = self.text_system_prompt()
        if req.get("context") and not found and (room := self._too_long(req["context"], system)):
            try:
                self._read_in_parts(req, room)
            except Interrupted:
                face.bar_done(True)
                self.presence.set("idle")
                return
            except Exception as e:
                self._bar_failed(e)
                return
        msg = {"role": "user", "content": (req.get("instruction") or "").strip()} if found else self.ask_message(req, topics, work)
        shown = req.get("instruction") or "help with this"
        extra = (f", {words} words of text" if words else "") + \
                (f", {len(req['images'])} picture(s)" if req.get("images") else "")
        self.presence.note(f"You (quick bar): {shown[:120]}{extra}")
        self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()

        messages = self._bar_request(req, msg, system, found)
        self._warn_in_bar(req, messages)
        think = self._think(req.get("instruction") or "")
        self.presence.set("thinking", THINKING if think else "Writing in the quick bar")
        looked = "" if not found else "Read the page. " if found.one_page else "Searched the web. "
        face.bar_status(looked + (THINKING if think else WORKING) + "\u2026")
        reply, aloud = "", ReadAloud()
        may_search = not found and self._is_plain(req) and self._may_look_up(req["instruction"].strip(), work)
        try:
            frags = strip_context_echo(stream_chat(self.args.model, messages, cancel=self.ask_cancel, think=think))
            frags = self._to_the_point(frags, req.get("instruction") or "")
            if may_search:
                start, frags = first_sentence(frags)
                if self.web.needs_web(req["instruction"], start) and not self.ask_cancel.is_set():
                    frags.close()  # it can't know this
                    self._search_in_bar(req)
                    return
            for frag in frags:
                if not reply and not frag.strip():
                    continue
                reply += frag
                face.bar_stream(frag)
                self._read(aloud.feed(frag))
        except CutOff:
            face.bar_warn(self.cut_off_help())
        except Interrupted:  # while it searched
            face.bar_done(True)
            self.presence.set("idle")
            return
        except Exception as e:
            self._bar_failed(e, " This model may not be able to read pictures." if req.get("images") else "")
            return
        stopped = self.ask_cancel.is_set()
        sources = "" if stopped or not reply.strip() else found.source_list() if found else self._sources(work, topics, reply)
        if sources:
            face.bar_stream("\n\n" + sources)  # only to look at: not read aloud or copied
        if reply.strip() and not stopped:
            self._suggest(req.get("instruction") or shown, reply, before)
        face.bar_done(stopped)
        if not stopped:
            self._read(aloud.finish())
        if reply.strip():
            self._keep_bar_answer(req, msg, reply.strip(), shown, found, stopped, sources)
            face.bar_check_room()  # now, not only once it's been read out
        self._end_reading()
        self.presence.set("idle")
        if reply.strip():
            self.presence.note(f"{self.name} (quick bar): {len(reply.split())} words"
                               + (" (stopped)" if stopped else ""))
            if not stopped:
                self.presence.react("happy")
                self.copy_reply(reply)

    def _bar_request(self, req, msg, system, found):
        """All that goes to the model: the instructions, the conversation, and your request with what belongs to it."""
        if found:
            return self._web_messages(found, written=True)
        sent = msg
        if shot := self._screen_result(self.voice_shot if req.get("voice") else None):  # only with this question
            sent = {**msg, "content": msg["content"] + SCREENSHOT, "images": [*msg.get("images", ()), shot]}
        if asks_memory(req.get("instruction") or "") and not req.get("context") and not req.get("images"):
            sent = {**sent, "content": sent["content"] + FROM_NOTES}
        return [{"role": "system", "content": system}] + self._bar_history(system, sent) + [sent]

    def _warn_in_bar(self, req, messages):
        """Says it when the text may be too long, or when the model can't see your pictures."""
        pictures = sum(len(m.get("images") or []) for m in messages)
        approx = sum(len(m["content"]) for m in messages) // 4 + 300 * pictures
        size = context_size(self.args.model)
        if not context_room(self.args.model) and approx > (size * 85 // 100 if size else self.args.ask_tokens):
            self.presence.face.bar_warn(f"That's a lot of text (about {approx:,} tokens). If the answer ignores part of "
                                        "it, pick a larger context window in the tray menu.")
        if req.get("images") and self.model_sees_pictures() is False:
            self.presence.face.bar_warn(self.picture_warning())

    def _search_in_bar(self, req):
        """The model turned out not to know it: searches the web and answers with that."""
        self.presence.note("[web] the model doesn't know this: searching")
        done = self.commands.search_now(req["instruction"].strip(), typed=True) or Done(NOT_SEARCHED)
        if isinstance(done, Done):
            self._done_in_bar(req, done)
        else:
            self._answer_in_bar(req, done)

    def _keep_bar_answer(self, req, msg, reply, shown, found, stopped, sources=""):
        """The answer joins the conversation, and what you said may be learned from."""
        attached = bool(req.get("context") or req.get("images"))
        self._bar_messages(msg, {"role": "assistant", "content": reply}, attached, talk=self.ask_talk, shown=shown,
                           sources=sources)
        if not stopped and self.toolbox.about(reply):
            self.offered = (shown, reply, time.time())  # a "yes" next may mean: do what you offered
        if req.get("voice") and not stopped and not attached and not self.args.no_learn:
            # (what you type is only remembered when you ask for that; what a page says isn't about you)
            self.background.put(("learn", shown, "(answered from the internet)" if found else reply))

    def _bar_failed(self, e, hint=""):
        """There's no answer in the quick bar: says why."""
        self.presence.note(f"[quick bar] {e}")
        wrong = (what_went_wrong(e, self.args.model) if isinstance(e, requests.RequestException) or "not found" in str(e)
                 else f"{e}{hint}")
        self.presence.face.bar_error(self.too_long_help(e) if isinstance(e, TooLong) else wrong)
        self.speaker.interrupt()
        self._end_reading()
        self.presence.set("idle")
        self.presence.react("confused")

    def _command_in_bar(self, req):
        """What you ask here that isn't answered by writing (see commands.py): a Done, what the web says, or None. When a
        file was read, the request is answered from that, like from an attached one."""
        text = (req.get("instruction") or "").strip()
        if text and req.get("context") and not req.get("images") and self.reports and self.reports.gives_layout(text):
            text = f"{text}\n{req['context']}"  # the attached text is what a report has to look like
        elif not req.get("skill") and not self._is_plain(req):
            return None
        self.presence.set("thinking", "Working out what to do")
        typed = [m for m in (self.goals, self.planner, self.filing, self.finished, self.reviews, self.wrapup, self.focus, self.tasks, self.steps, self.skills) if m]  # their answers may have a layout here
        for m in typed:
            m.typed = True
        if self.filing:
            self.filing.attached = bool(req.get("files"))
        try:
            if req.get("skill"):
                return Done(self._skill_in_bar(req, text))
            with self._noting_choice(text):
                done = self.commands.handle(text, typed=True)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[quick bar] {e}")
            return Done("Sorry, that skill didn't work just now. " + what_went_wrong(e, self.args.model)) if req.get("skill") else None  # then it's answered like any other request
        finally:
            for m in typed:
                m.typed = False
            if self.filing:
                self.filing.attached = False
            self.presence.set("idle")
        if isinstance(done, filing.Found):
            req.update(instruction=done.question, context=done.text, source=done.source)
            return None
        return done

    @contextmanager
    def _noting_choice(self, text):
        """Which features this request was offered to, and what was called, goes into choices.json (see choosing.py)."""
        try:
            request = self.choosing.hear(text)
        except Exception as e:  # these are only notes: the request goes on without them
            self.presence.note(f"[choosing] {type(e).__name__}: {e}")
            request = None
        yield
        if request:
            self.choosing.handled(request)

    # ---------------------------------------------------------- skills (see skills.py)
    def _skill_in_bar(self, req, text):
        """The skill that was picked in the plus menu, for what's in the text box and the text that's attached."""
        self.offered = None
        skill = self.skills.book.get(req["skill"])
        if not skill:
            return "That skill isn't there any more."
        texts = req.get("files") or []
        attached, source = joined_texts(texts) if texts else (req.get("context") or "", req.get("source") or "")
        if req.get("images"):
            self.presence.face.bar_warn("A skill can't look at pictures, so it does without them.")
        self.toolbox.drop_questions()
        answer = self.skills.use(skill, text, attached=attached, source=source)
        return answer or "There's nothing to report."

    def _stops(self):
        """What's set when you stop what it's working on: with Stop in the quick bar, or a tap of Right Ctrl. A scheduled
        job stops when you start talking."""
        return self.talking if self.by_itself else self.ask_cancel if self.in_bar else self.speaker.cancelled

    def _skill_status(self, text):
        self.presence.set("thinking", text)
        if self.presence.face and self.skills.typed:
            self.presence.face.bar_status(text + "\u2026")

    def _skill_plan(self, text):
        """The plan is made: shows it, before it's carried out."""
        self.presence.note(text)
        if self.skills.typed:
            self.streamed = text
            self.presence.face.bar_stream(text)
        elif not self.by_itself:
            self.speaker.say("I made a plan, and I'm carrying it out now.")

    def _skill_room(self):
        """How many characters may go into one question of a skill, next to its instructions and the answer."""
        return max(3000, int(((context_room(self.args.model) or 4096) - 1700) * 3.5))

    def _done_in_bar(self, req, done):
        """An answer in the quick bar that the model didn't write."""
        face, text, answer = self.presence.face, req.get("shown") or (req.get("instruction") or "").strip(), done.said
        self.presence.note(f"You (quick bar): {text[:120]}")
        about_talks, read, links = self._was_about_talks(), answer, ""
        if about_talks:  # "new conversation": it shows that one now, and this isn't part of it
            face.bar_said(answer)
            self._show_talks(reload=True)
        else:
            links = self._email_links(answer)
            there, self.streamed = self.streamed if answer.startswith(self.streamed) else "", ""  # the plan, which it showed before
            face.bar_stream(answer[len(there):] + (f"\n\n{links}" if links else ""))  # only to click on: not read aloud
            read = answer[len(there):]
            if not done.private:
                self._suggest(text, answer)
            face.bar_done(False)
        aloud = ReadAloud()
        self._read(aloud.feed(read) + aloud.finish())
        self._end_reading()
        self.presence.set("idle")
        if not done.private and not about_talks:
            self._bar_messages({"role": "user", "content": text}, {"role": "assistant", "content": answer}, talk=self.ask_talk, aside=read == answer, sources=links)
        self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()

    def messages_for(self, said, topic_files, history=None, screen=None, system=None, serious=False, found=None):
        system = system or self.system_prompt()
        history = self._history(system) if history is None else history
        return [{"role": "system", "content": system}] + history + \
               [self.turn_message(said, topic_files, screen, serious, found)]

    # ---------------------------------------------------------- speaking
    def speak_reply(self, messages, copy=False, opening=None, think=False, look_up=None, asked=None):
        """Stream a reply from the model, speak it sentence by sentence. Returns the text.
        asked: what you said, if this answers that.
        look_up(sentence): does this need the web after all? Then it isn't said, and None is returned.
        copy: put the reply on the clipboard afterwards (answers to you, not check-ins).
        opening: a greeting ('Good morning, Kapil.') said first if the reply doesn't start with one.
        think: the model thinks before it answers (see thinking.py).

        Each sentence goes through personalize() before it's spoken, so a slip into the third
        person ('Kapil's project') reaches you as 'your project'."""
        self.speaker.reset()
        self._bubble_begin()
        self.did_not_fit = False
        reply, buffer, cut_off = "", "", False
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
        self.presence.set("thinking", THINKING if think else WORKING)
        try:
            frags = strip_context_echo(stream_chat(self.args.model, messages, cancel=self.speaker.cancelled, think=think))
            if asked is None:  # it speaks up by itself, and may ask you something
                frags = without_offers(frags)
            else:
                frags = self._to_the_point(frags, asked)
            for frag in frags:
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
                                           f"(first words {t1 - self.t_transcribed:.1f}s) with {self.args.model}"
                                           + (", thinking first" if think else ""))
                        self.t_heard = None
                    self.presence.set("speaking")
                    self.presence.note(f"{self.name}: ", end="")
                    frag = frag.lstrip()
                self.presence.note(frag, end="")
                reply += frag
                buffer += frag
                parts = SENTENCE_END.split(buffer)
                for sentence in parts[:-1]:
                    if look_up and look_up(sentence):
                        raise NeedsWeb()
                    say(sentence)
                buffer = parts[-1]
            if look_up and look_up(buffer) and not self.speaker.cancelled.is_set():
                raise NeedsWeb()
        except NeedsWeb:
            self.presence.note("")
            self.speaker.wait()  # for what it said before that
            self._bubble_end(" ".join(spoken))
            return None
        except CutOff:
            cut_off, buffer = True, ""  # half a sentence isn't worth saying
        except Exception as e:
            self.presence.note(f"\n[error] {e}")
            self.did_not_fit = isinstance(e, TooLong) and not reply
            if self.did_not_fit:
                self._bubble_end()
                self.say_fixed(self.too_long_help(e))
                return ""  # it isn't an answer, so it isn't copied or remembered
            if copy:  # you asked something (its own check-ins just don't come)
                self.did_not_fit = True  # (it has said what's wrong)
                stopped = self.speaker.cancelled.is_set()
                self.speaker.wait()
                self._bubble_end(" ".join(spoken))
                if not stopped:
                    self.say_trouble(what_went_wrong(e, self.args.model))
                return ""
        say(buffer)
        if reply:
            self.presence.note("")
            if self.args.timings and last_answer:
                self._note_speed()
        if cut_off and not self.speaker.cancelled.is_set():
            sorry = self.cut_off_help()
            self.presence.note(f"{self.name}: {sorry}")
            self.speaker.say(sorry)
        self.presence.set("speaking", "Speaking")
        self._read_out()
        self._bubble_end(" ".join(spoken))
        self.presence.set("idle")
        if reply and not self.speaker.cancelled.is_set():
            self.presence.react("happy")
        final = " ".join(spoken)  # what was actually said, in the second person
        if copy and final:
            self.copy_reply(final)
        return final

    def _note_speed(self):
        """What the time of the last answer went on, as Ollama measured it."""
        read, known = last_answer.get("prompt_eval_count", 0), last_answer.get("prompt_eval_cached_count")
        self.presence.note(f"[timing] read {read:,} tokens" + (f" ({known:,} of them earlier)" if known is not None else "")
                           + f" in {last_answer.get('prompt_eval_duration', 0) / 1e9:.1f}s, "
                           f"wrote {last_answer.get('eval_count', 0):,} in {last_answer.get('eval_duration', 0) / 1e9:.1f}s, "
                           f"loading {last_answer.get('load_duration', 0) / 1e9:.1f}s")

    def say_trouble(self, text):
        """Something doesn't work: say it, and show it when the quick bar is open (the bubble shows what it says anyway)."""
        if self.sidebar_is_open():
            self.presence.face.bar_warn(text)
        self.say_fixed(text)

    def say_fixed(self, text, copy=False, call=False):
        """call: it only calls your name."""
        self.speaker.reset()
        self._bubble_begin(call)
        self.presence.note(f"{self.name}: {text}")
        self.presence.set("speaking", "Speaking")
        self.speaker.say(text)
        self.speaker.wait()
        self._bubble_end(text)
        self.presence.set("idle")
        if not self.speaker.cancelled.is_set():
            self.presence.react("happy")
        if copy:
            self.copy_reply(text)

    # ---------------------------------------------------------- handling a turn
    @cached_property
    def commands(self):
        return Commands(self)

    def address_names(self):
        """Words that count as calling the assistant: its name, and the wake word's last word."""
        names = [self.name]
        if self.wake is not None:
            last = self.wake.phrase.split()[-1]
            if last.lower() != self.name.lower():
                names.append(last)
        return names + [n for name in names for n in SOUNDS_LIKE.get(name.lower(), ())]

    answers = collections.deque(maxlen=20)  # what was said in reply to you (a new list each time)
    shown_talk = None   # the conversation that the quick bar shows
    ask_talk = None     # the conversation that the quick bar's request belongs to
    voice_opens = 0.0   # when the quick bar was opened because you started talking; 0: it wasn't
    voice_shot = None   # the screenshot for what you're saying to the quick bar (a future)
    awaiting = 0.0      # when it asked you something by itself, until you answer
    bubble_on = False   # what it says by itself, and quick exchanges, are shown in the speech bubble
    in_bubble = False   # the conversation that's going on is the one in the speech bubble
    spoke_up = False    # it said something by itself in the bubble, and you didn't react to that yet
    picked = 0.0        # when you last picked a conversation yourself
    screen_on = False  # questions by voice come with a screenshot
    told_no_mic = False  # it said that the microphone didn't open for a reply
    reading = False  # the quick bar's answer is being read aloud
    called = None    # (when, kind, detail): it called your name for this and got no yes
    call_watch = None  # knows when you're in a call (calls.py)
    in_call = None   # the app you're in a call with, when it last looked
    hold_until = 0.0  # no calling your name again before this
    reminder_hold = 0.0  # the same for reminders, which try again sooner
    yes_until = 0.0  # you said yes: no need to call again before this
    checkin_waiting = False  # a check-in got no yes and is still to come
    goals = None  # your goals (goals.py)
    planner = None  # plans for them (planning.py)
    reviews = None  # the weekly review (reviews.py)
    wrapup = None  # the end of your workday (wrapup.py)
    focus = None  # a nudge back to your goals (focus.py)
    results = None  # the results file about them (results.py)
    finished = None  # documents you finished, as evidence (finished.py)
    behaviour = None  # how you asked it to behave (behaviour.py)
    dictation = None  # the key to dictate into other apps with (dictation.py)
    checkins = None  # what it asks you about on its own (checkins.py)
    routines = None  # the scheduled jobs, if there are any
    thinking = None  # whether the model thinks before it answers (thinking.py)
    web = None  # searching the web and reading pages (web.py)
    filing = None  # the files in the folder you picked (filing.py)
    not_heard = {}     # {the id of a scheduled job: what its skill did, that you still have to hear}
    by_itself = False  # a scheduled job is running: it leaves your clipboard alone
    in_bar = False     # a request from the quick bar is being handled
    streamed = ""     # what's in the quick bar already of the answer that it's working on (see _skill_plan)
    offered = None  # what you said, the reply that offered to do something, and when

    def _weather_place(self):
        """Where you live, from the notes about you, or what you said when it asked for the weather."""
        for fact in reversed(self.home.read_index()[0]):
            if m := LIVES_IN.search(fact_text(fact)):
                return m[1]
        return str(self.home.load_settings().get("weather_place") or "")

    def _filing_started(self, what):
        doing = {"read": "Reading the file", "write": "Writing the file", "sort": "Looking at the names", "search": "Looking through your files", "plan": "Working out the steps"}[what]
        self.presence.set("thinking", doing)
        if self.filing.typed:
            self.presence.face.bar_status(doing + "\u2026")
        elif what == "write":
            self.speaker.say("Let me write that.")

    def _last_answer(self):
        """The last thing it answered, to save in a file."""
        before = self.convo.messages()
        return next((m["content"].strip() for m in reversed(before) if m["role"] == "assistant"), "")

    def _talk_so_far(self):
        before = self.convo.messages()
        return "\n".join(f"{'User' if m['role'] == 'user' else 'You'}: {m['content'][:1500]}" for m in before[-6:])

    def _answer_from_files(self, found):
        """Says what a file says about what you asked."""
        messages = filing.answer_messages(found, self.name, self.home.user_name(), self._own_rules())
        if room := self._too_long(found.text, messages[0]["content"]):
            self.speaker.say("That's a long one, so give me a moment.")
            req = {"context": found.text, "source": found.source, "instruction": found.question}
            try:
                self._read_in_parts(req, room, cancel=self.speaker.cancelled)
            except Interrupted:
                self.presence.set("idle")
                return
            except Exception as e:
                self.presence.note(f"[folder] {e}")
                self.say_trouble(what_went_wrong(e, self.args.model))
                return
            found.text = req["context"]
            messages = filing.answer_messages(found, self.name, self.home.user_name(), self._own_rules(), notes=True)
        reply = self.speak_reply(messages, copy=True, think=self._think(found.question), asked=found.question)
        if not reply:
            if not self.speaker.cancelled.is_set() and not self.did_not_fit:  # (it said so already)
                self.say_fixed("I read it, but I couldn't put an answer together. Please ask me again.")
            return
        self._add(found.question, reply)  # (what a file says isn't something to remember about you)
        if self.convo.needs_compaction():
            self.background.put(("compact",))

    # ---------------------------------------------------------- answers from the internet (see web.py)
    def _web_started(self, what):
        """It's about to search or read, which takes a few seconds: say so."""
        self.presence.set("thinking", "Searching the web" if what == "search" else "Reading the page")
        if self.bar_is_open():
            self.presence.face.bar_status("Searching the web\u2026" if what == "search" else "Reading the page\u2026")
        else:
            self.speaker.say("Let me look that up." if what == "search" else "Let me read that.")

    def _web_messages(self, found, written=False):
        """The question and what was found, for the model."""
        return answer_messages(found, self.name, self.home.user_name(), self._own_rules(), written)

    def _answer_from_web(self, text, found):
        reply = self.speak_reply(self._web_messages(found), copy=True, think=self._think(text), asked=text)
        if not reply:
            if not self.speaker.cancelled.is_set() and not self.did_not_fit:  # (it said so already)
                self.say_fixed("I found something, but I couldn't put an answer together. Please ask me again.")
            return
        self.presence.note(f"[web] {found.source_list()}")
        self._add(text, reply, sources=found.source_list())
        if not self.args.no_learn:
            # what a page says isn't something to remember about you
            self.background.put(("learn", text, "(answered from the internet)"))
        if self.convo.needs_compaction():
            self.background.put(("compact",))

    def _say_done(self, text, done):
        """Says what came of a command (see commands.py): that it's done, or the answer from a file or the web."""
        if isinstance(done, filing.Found):
            self._answer_from_files(done)
        elif not isinstance(done, Done):
            self._answer_from_web(text, done)
        else:
            self.say_fixed(done.said, copy=done.copy)
            if done.keep:
                self._add(text, done.said, aside=True)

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

        if self.presence.face and OPEN_CHAT.search(text) and len(text.split()) <= 8:
            self.open_quickbar()
            self.say_fixed("Okay, it's open.")
            return True
        try:
            done = self.commands.handle(text)
        except Interrupted:
            self.presence.note("[tools] stopped")
            self.presence.set("idle")
            return True
        if done:
            self._say_done(text, done)
            return True

        # A normal conversational turn.
        self.presence.set("thinking", WORKING)
        system = self.system_prompt()
        found = self._collected(text, next((m["content"] for m in reversed(self.convo.messages()) if m["role"] == "user"), ""))
        history = self._history(system, text + (found.block() if found else ""))
        if needs_memory(text):
            before = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
            # if the chat model has to pick, it's asked right after the same system prompt and
            # conversation the answer is sent with, so Ollama reads them once for both calls
            topics = self.memory.select_topics(text, before, prefix=[{"role": "system", "content": system}] + history)
        else:
            topics = {}  # "thank you", "haha": no memory needed, and one model call saved
        self.t_topics = time.time()
        if topics:
            self.presence.note(f"[memory] using {self.memory.describe(topics)}")
        shot = self._screen_result(screen)
        reply = self.speak_reply(self.messages_for(text, topics, history=history, screen=shot,
                                                   system=system, found=found), copy=True,
                                 asked=text, think=needs_memory(text) and self._think(text),  # not for a "thank you"
                                 look_up=(lambda sentence: self.web.needs_web(text, sentence)) if self._may_look_up(text, found) else None)
        if reply is None:  # it can't know this, or said that it would look
            self.presence.note("[web] the model doesn't know this: searching")
            try:
                done = self.commands.search_now(text)
            except Interrupted:
                self.presence.set("idle")
                return True
            self._say_done(text, done or Done(NOT_SEARCHED, keep=False))
            return True
        if not reply:
            return False
        self._add(text, reply, sources=self._sources(found, topics, reply))
        if self.toolbox.about(reply):
            self.offered = (text, reply, time.time())  # a "yes" next may mean: do what you offered
        if not self.args.no_learn:
            self.background.put(("learn", text, reply))
        if self.convo.needs_compaction():
            self.background.put(("compact",))
        return not self.speaker.cancelled.is_set()

    def _think(self, text):
        """Should the model think before it answers this?"""
        return bool(self.thinking and self.thinking.wanted(text))

    def handle_speech(self, audio):
        self.presence.set("thinking", "Transcribing")
        opens = self.voice_opens
        screen = self.voice_shot if opens else self._start_screen_grab()  # the screen as it is while you ask
        self.t_heard = time.time()
        try:
            with self.stt_lock:
                text = self.transcribe(audio, self.args.model)
            self.t_transcribed = time.time()
        except Exception as e:
            self.presence.note(f"[error] {e}")
            self.drop_words()
            self.presence.react("confused")
            self.say_trouble(what_went_wrong(e, self.args.model) if self.args.stt == "ollama" else
                             "Sorry, I couldn't turn what you said into text. The details are in today's log file.")
            return False
        if not text or not re.search(r"\w", text):
            self.drop_words()
            self.presence.note("[didn't catch that]")
            self.presence.set("idle")
            self.presence.react("confused")
            missed_tone()
            return False
        text = strip_address(text, self.address_names())  # "Hey Gemma, ..." -> "..."
        if not self.in_bubble:
            self._choose_talk(starting=False)  # (it may have asked you something just before you started talking)
        while opens and not self.bar_is_open() and time.time() - opens < SCREEN_WAIT:
            time.sleep(0.02)  # it's opening
        self.voice_opens = 0.0
        if self.bar_is_open():
            # The quick bar is open: what you said is the instruction for it, answered in writing.
            self.presence.note(f"You (said to the quick bar): {text}")
            self.presence.set("idle")
            self.presence.face.bar_spoken(text)
            return False
        self.speaker.reset()  # from here on, a tap of Right Ctrl means: stop with this
        with self._noting_choice(text):
            return self.handle_text(text, screen)

    def _seed_care(self):
        """The first greeting after updating: look through what came up in the last week and the last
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
                f"{ago(care.get('noted'))}: {care['about']} Ask about it sincerely, for "
                f"example: \"{ask}\" Then, in one short sentence, offer one way you can help, for "
                f"example: \"{offer}\" ")

    def _notes_for_checkins(self):
        """Every memory note and what came up in the last days, as (when it was noted, text), oldest first. Of the
        conversations, that's only what names a day: the rest is mostly what was looked up."""
        core, topics = self.home.read_index()
        notes = [split_fact(n) for n in core + [f for t in topics for f in self.home.topic_facts(t)] if not is_done(n)]
        today = datetime.now().date()
        for i in range(1, 4):
            day = today - timedelta(days=i)
            notes += [(f"{day} {line[:5]}", line[6:]) for line in self.home.read_journal(day)]
            notes += [(f"{day} {e['from']}", f"{e['name']}: {ln}") for e in self.convo.day(day) for ln in e["lines"] if note_day(ln, day, today)]
        return sorted(notes, key=lambda n: n[0])

    def has_a_moment(self):
        """Calls your name and listens. True only for a yes: no answer, a no, or other talk in the
        room (a meeting) all mean not now. What was heard isn't kept."""
        name = self.home.user_name()
        self.abort_followup.clear()  # before the call, so that Right Ctrl during it counts
        self.say_fixed(f"Hey {name}?" if name != "the user" else "Hey, do you have a moment?", call=True)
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

    # ---------------------------------------------------------- quiet while you're in a call (see calls.py)
    def _not_calls(self):
        """Apps you've listed in settings.json, because they use the microphone all the time."""
        listed = self.home.load_settings().get("not_a_call")
        return listed if isinstance(listed, list) else [listed] if listed else []

    def on_a_call(self):
        """Is another app using the microphone? Then nothing it does by itself may make a sound."""
        try:
            app = self.call_watch.now() if self.call_watch else None
        except Exception as e:  # better a reminder during a call than none at all
            self.presence.note(f"[call] couldn't see who is using the microphone: {e}")
            app = self.call_watch = None
        if app != self.in_call:
            self.presence.note(f"[call] {app} is using the microphone: staying quiet until it's done" if app else
                               f"[call] {self.in_call} is done with the microphone")
            self.in_call = app
            self.presence.show_state()
        return bool(app)

    def _held_for_call(self, kind, detail):
        """A call started just before it would speak up: it stays due, for after the call. What you
        started by hand goes on."""
        if kind == "routine" and detail[1] or not self.on_a_call():
            return False
        if kind == "reminder":
            self.reminders_queued.discard((detail["when"], detail["what"]))
        elif kind == "morning":
            self.greeted_on = None
        return True

    def _said_yes_to_call(self):
        self.yes_until = time.time() + ONE_YES_MINUTES * 60
        self.hold_until = self.reminder_hold = 0.0

    def may_start(self, kind, detail):
        """Asks before a reminder, a routine or a check-in speaks: calls your name and waits for a yes.
        Without one, reminders wait 2 minutes and the rest 10 to 15. One yes is enough for all that's
        waiting. kind 'repeating reminder': a routine that waits like a reminder."""
        if time.time() < self.yes_until:
            return True
        if self.on_a_call():  # it started while the model was at work
            return False
        if self.has_a_moment():
            self._said_yes_to_call()
            return True
        now, wait = time.time(), random.uniform(*CALL_AGAIN_MINUTES)
        reminder = "reminder" in kind or kind == "meeting"  # tied to a time
        if reminder:
            self.reminder_hold = now + REMIND_AGAIN_MINUTES * 60
        self.called = (now, "routine" if kind == "repeating reminder" else kind, detail)
        self.last_proactive, self.hold_until = now, now + wait * 60
        self.checkin_waiting = self.checkin_waiting or kind == "checkin"
        self.next_checkin = self.hold_until if self.checkin_waiting else max(self.next_checkin, self.hold_until)
        if self.bubble_is_open():
            self.presence.face.bar_suggest(["Yes, go ahead"])  # you may see it later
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
        if kind == "meeting":
            return self._brief_meeting(detail)
        if kind == "debrief":
            return self._ask_about_meeting(detail)
        if kind == "mail":
            return self._report_emails(detail)
        if kind == "reminder":
            if not self._remind(detail):
                return False
            reminder, detail = detail, detail["what"]
        name = self.home.user_name()
        part = part_of_day()
        opening = care = topic = None
        if kind == "checkin":
            if self.wrapup and self.wrapup.over():  # you wrapped up the day meanwhile
                self.checkin_waiting = False
                return False
            if not self.may_start(kind, detail):
                return False
            self.checkin_waiting = False
            self.offered = None  # a "yes" is now about the check-in
            topic = self.checkins.pick()
            if topic and not topic.care:  # worded in checkins.py, so it only names what's real
                self.presence.note(f"[check-in] {topic.kind}")
                self.say_fixed(topic.text)
                self.checkins.raised(topic, topic.text)
                self._add_own(kind, topic.text)
                self.last_proactive = self.last_interaction = time.time()
                self.next_checkin = time.time() + self._checkin_gap()
                return not self.speaker.cancelled.is_set()
        talk = (f"Speak to {name} directly, as 'you' and 'your' (never '{name}' or '{name}'s' in the "
                "third person), formally and politely. At most two "
                "short sentences. Don't state the time or date, don't list notes or reminders, and "
                "never summarize or list what you talked about before ('yesterday we talked "
                "about...'). Their projects are theirs, not yours.")
        if kind == "reminder":
            event = (f"{REMINDER_EVENT} {name} asked you to give: '{detail}'. Tell them clearly "
                     "in one sentence.")
            if datetime.now() - reminder_time(reminder) > timedelta(minutes=5):  # you had no moment then
                event += f" It was meant for {spoken_when(reminder_time(reminder))}, so say that too."
        elif kind == "morning":
            if not self.memory.care.seeded:
                self._seed_care()
            care = self.memory.care.pick()
            day, lines = (None, []) if care else self.last_day_notes()
            opening = opening_line(name, part)
            event = (f"{name} just sat down at the computer for the first time today, "
                     f"{PART_PHRASE[part]}. Greet them. Start with exactly: \"{opening}\" ")
            if care:  # something on their mind comes first: ask, and offer to help
                event += "Right after the greeting: " + self._care_hint(care, name)
            else:
                if day is not None:  # pick up where you left off
                    when = "yesterday" if day == datetime.now().date() - timedelta(days=1) else f"on {day:%A}"
                    event += (f"What you and {name} talked about {when} ({name} is the person you're "
                              "greeting): " + lines[-1][-1200:] +
                              " After the greeting, say only ONE short question about how the most important "
                              "thing in it is going (e.g. 'How did the wake word testing go?'). Don't say "
                              "what you talked about, and don't mention the rest. ")
            event += "Mention a reminder only if one is due today. " + talk
        elif kind == "welcome":
            event = (f"{name} just came back to the computer after about {detail} minutes away, "
                     f"{PART_PHRASE[part]}. Welcome them back in one short sentence; you may "
                     "pick up something you were discussing. " + talk)
        else:
            care = topic.care if topic else None
            event = (f"You and {name} haven't talked for about {detail} minutes and they're working at "
                     "the computer. ")
            if care:
                event += "Check in gently. " + self._care_hint(care, name)
            else:
                event += ("Check in briefly: ask how it's "
                          "going, suggest a short break, or follow up on something going on in their "
                          "life. One or two sentences ending with a question. Vary it; don't "
                          "repeat earlier check-ins. ")
            event += talk
        messages = self._own_messages(f"(Not from {name}. A note from your assistant app: {event})", serious=bool(care))
        labels = {"reminder": "reminder", "morning": "greeting", "welcome": "welcome back"}
        self.presence.note(f"[{labels.get(kind, 'check-in')}]" + (f" [care] asking about: {care['about']}"
                                                                   if care else ""))
        reply = self.speak_reply(messages, opening=opening)
        if care and reply:
            self.memory.care.mark_asked(care["about"])
            if self.checkins:  # what you say next is the answer, also to the greeting
                self.checkins.raised(topic or Topic("care", f"care:{care['about']}", 0, "", about=care["about"], care=care), reply)
        if not reply and kind == "reminder":
            reply = f"Hey {name}, here's your reminder: {detail}."
            self.say_fixed(reply)
        if kind == "reminder":
            self.reminders.remove([reminder])
            self.reminders_called.discard((reminder["when"], reminder["what"]))
        if reply:
            self._add_own(kind, reply)
        self.last_proactive = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return bool(reply) and not self.speaker.cancelled.is_set()

    # ---------------------------------------------------------- your calendar (see meetings.py)
    def _task_for_free_time(self):
        """What to use free time for: the task that matters most, in a sentence. '' when nothing is due soon."""
        today = datetime.now().date()
        tasks = self.checkins._due_tasks(today) or self.checkins._coming_up(today)
        if not tasks:
            return ""
        t = tasks[0]
        goal = f" for {self.goals.name(t['goal'])}" if self.goals.ready and self.goals.get(t["goal"] or "") else ""
        due = datetime.strptime(t["due"], "%Y-%m-%d").date()
        when = f"{'which was due' if due < today else 'due'} {spoken_day(due, today)}"
        return f"What I'd do first{goal} is {t['title']}, {when}."

    def _related_to_meeting(self, title):
        name = self.home.user_name()
        notes = self._notes_for_checkins()
        open_ones = set(self._not_closed([text for _, text in notes]))
        before = self.debriefs.last_time(title) if self.debriefs else ""
        return [before] * bool(before) + related_to(title, [t for t in self.tasks.store.load() if t["title"] not in before],
                                                    [n for n in notes if n[1] in open_ones], datetime.now().date(), say=lambda text: personalize(text, name))

    def _queue_briefing(self):
        """A meeting with others starts in ten minutes: a word about it, once you've said yes. It's tied to its
        time like a reminder, so without a yes it tries once more. Never during another meeting."""
        if self.dnd or self._quiet_now() or self.args.no_proactive or time.time() < self.reminder_hold or self.on_a_call():
            return False
        if not (events := self.meetings.to_brief()):
            return False
        self.meetings.calling(events)
        self.jobs.put(("proactive", "meeting", events))
        return True

    def _brief_meeting(self, events):
        if not (events := self.meetings.still_on(events)) or not self.may_start("meeting", events):
            return False
        text = self.meetings.briefing(events)
        self.meetings.briefed(events)
        self.presence.note("[calendar] briefing before a meeting")
        self.say_fixed(text)
        self._add_own("meeting", text)
        self.last_proactive = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return not self.speaker.cancelled.is_set()

    # ---------------------------------------------------------- after a meeting (see debrief.py)
    def _queue_debrief(self):
        """A meeting is over: what came out of it, once you've said yes. Only while you're at the computer."""
        if self.dnd or self._quiet_now() or self.args.no_proactive or time.time() < max(self.hold_until, self.reminder_hold):
            return False
        if not (event := self.debriefs.to_ask()):
            return False
        self.jobs.put(("proactive", "debrief", event))
        return True

    def _ask_about_meeting(self, event):
        self.debriefs.calling(event)
        if not self.may_start("debrief", event):
            return False
        self.toolbox.drop_questions()  # what you say next is about the meeting
        text = self.debriefs.question(event)
        self.presence.note("[debrief] asking about a meeting")
        self.say_fixed(text)
        self._add_own("debrief", text)
        self.last_proactive = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return not self.speaker.cancelled.is_set()

    def _debrief_started(self):
        self.presence.set("thinking", "Noting what came out of the meeting")

    def _report_started(self):
        self.presence.set("thinking", "Working on your report")

    # ---------------------------------------------------------- your emails (see emails.py)
    def _report_emails(self, text):
        """It has looked at the emails you asked it to check. Without a call first: you're waiting for this."""
        self.say_fixed(text)
        self.emails.told()
        self._add_own("emails", text)
        self.last_proactive = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return not self.speaker.cancelled.is_set()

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
        if "calendar" in routine["uses"] and self.meetings:
            facts["calendar"] = "\n".join(f"- {line}" for line in self.meetings.lines(today, today + timedelta(days=7 if re.search(r"\bweek", routine["activity"], re.I) else 1), now)
                                          ) or "(Outlook can't be read right now: say that)"
        if "journal" in routine["uses"]:
            facts["journal"] = "\n".join(f"{d:%A, %B %d}: " + " ".join(lines) for d, lines in self._days_notes(since, today, 3000))[-3000:]
        if "memory" in routine["uses"]:
            topics = self.memory.select_topics(routine["activity"])
            facts["memory"] = "\n".join(filter(None, [
                *(for_prompt(c) for c in self.home.read_index()[0]), self.memory.notes_block(topics)]))
        return facts

    def _skill_by_itself(self, routine, now):
        """A scheduled job that uses a skill. Returns what to say, or None. What it did before you could hear about it isn't done again:
        emails that it has gone through aren't new any more, and a plan takes minutes."""
        if (before := self.not_heard.get(routine["id"])) and before[0] == (routine["skill"], routine["activity"]) and time.time() < before[1]:
            self.skills.bring_back(before[3])
            return before[2]
        skill = self.skills.book.get(routine["skill"])
        if not skill:
            raise RuntimeError(f"there's no skill {routine['skill']} any more")
        self.by_itself = True
        try:
            said = self.skills.use(skill, routine["activity"], now, only_if=routine["only_if"])
        finally:
            self.by_itself = False
        if said:
            self.not_heard = {**self.not_heard, routine["id"]: ((routine["skill"], routine["activity"]), time.time() + 12 * 3600, said, self.skills.state())}
        return said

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
            if routine.get("skill"):
                said = self._skill_by_itself(routine, now)
            elif there != []:
                facts = {"tasks": task_facts(there, now.date())} if there else self._routine_facts(routine, now)
                report = ollama_chat(self.args.model, report_messages(routine, facts, self.name, self.home.user_name(), now, self.home.rules()),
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
            return False  # it stays due, and looks at everything again next time (but see _skill_by_itself)
        self.routines.finished(routine, said, now, by_hand)
        self.not_heard = {k: v for k, v in self.not_heard.items() if k != id}
        if not said:
            self.presence.note(f"[routine] {name}: nothing to say ({found})")
            if by_hand:
                self.say_fixed(f"I did {name}. There's nothing to report.")
            self.presence.set("idle")
            return False
        self.say_fixed(said)
        prompt = f"({self.name} spoke up on its own: {name})"
        self._add_own(name, said)
        if not routine.get("skill"):  # (what a skill wants to change, it asks and remembers itself)
            self.offered = (prompt, said, time.time())  # a "yes" next may mean: do what you asked about
        self.last_proactive = self.last_interaction = time.time()
        self.next_checkin = time.time() + self._checkin_gap()
        return not self.speaker.cancelled.is_set()

    # ---------------------------------------------------------- main loop
    def run(self):
        n_core, n_topics = (len(x) for x in self.home.read_index())
        wake = (f'Say "{self.wake.phrase}" or hold Right Ctrl to talk.' if self.wake is not None and self.wake.enabled
                else "Hold Right Ctrl to talk.")
        self.read_due = True
        self.presence.note(
            f"\n{self.name} is ready ({self.args.model}). Memory folder: {self.home.root}\n"
            f"{n_core} core facts, {n_topics} topic files, {len(self.convo.turns) // 2} recent exchanges.\n"
            f"{wake} Tap Right Ctrl to stop. Double-tap for do not disturb. "
            + ("Ctrl+C here to quit.\n" if sys.stdout.isatty() else "Quit from the tray icon.\n"))
        if self.wake is not None and self.wake.enabled and self.name.lower() not in self.wake.phrase.lower():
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
                    # after a written answer, it doesn't listen for a spoken reply
                    spoke = bool(job[1].get("voice") and self.bar_reads and not self.speaker.cancelled.is_set())
                elif job[0] == "model":
                    self.switch_model(job[1])
                    spoke = False
                elif job[0] == "folder":
                    self.change_folders(job[1], job[2])
                    spoke = False
                elif job[0] == "context":
                    self.switch_context(job[1], job[2])
                    spoke = False
                elif job[0] == "trouble":
                    self.say_trouble(job[1])
                    spoke = False
                elif job[0] == "speech":
                    spoke = self.handle_speech(job[1])
                else:
                    spoke = not self._held_for_call(job[1], job[2]) and self.proactive(job[1], job[2])
                self._hands_free_replies(spoke)
            except Exception as e:
                self.presence.note(f"[error] {e}")
                self.presence.set("idle")
                try:
                    if job[0] == "ask":
                        self.presence.face.bar_error(what_went_wrong(e, self.args.model))
                    elif job[0] == "speech":
                        self.say_trouble(what_went_wrong(e, self.args.model))
                except Exception as again:  # it's the voice that doesn't work
                    self.presence.note(f"[error] {again}")
            finally:
                self.last_activity = time.time()
                self.read_due = True  # what comes next starts with this answer
                if self.bar_is_open():
                    self.presence.face.bar_check_room()  # an answer, another model, a new note, ...
                self.busy.clear()
        self.shutdown()

    def _hands_free_replies(self, spoke):
        """Hands-free mode (off unless ticked in the tray menu): after the assistant speaks, listens
        briefly for an answer, and again after each answer. spoke: did it just say something?"""
        while spoke and self.hands_free and self.running and self.jobs.empty() and not self.talking.is_set():
            self.abort_followup.clear()
            self.presence.set("listening", "Listening for your reply")
            frames = []
            self.show_words(frames, at_once=False)
            audio = listen_for_followup(FOLLOWUP_SECONDS, self.abort_followup, self.args.mic,
                                        chime=not self.args.no_ready_beep,
                                        level_cb=self.presence.mic_level, frames=frames,
                                        on_error=self.on_followup_failed)
            if self.hearing is frames:  # (not if Right Ctrl has taken over)
                self.hearing = None
            if audio is None:
                if not self.talking.is_set():
                    self.presence.set("idle")
                return
            self.bg_cancel.set()  # the page may be worked on since the answer before this was read out
            spoke = self.handle_speech(audio)
        if spoke and not self.talking.is_set():
            self.presence.set("idle")

    def shutdown(self):
        self.presence.set("idle")
        self.presence.note("Saving and closing...")
        self.running = False
        self.bg_idle.clear()
        self.background.put(("flush",))
        self.wait_for_background(timeout=60)
        self.filing.close()  # saves which files changed
        self.presence.stop()

    # ---------------------------------------------------------- background memory work
    def wait_for_background(self, timeout=20):
        self.bg_idle.wait(timeout)

    def _quiet_for_background(self):
        return not self._in_use() and time.time() - self.last_activity > IDLE_BEFORE_BACKGROUND

    def _catch_up(self):
        """If you talk on without a pause, the page of the conversation is worked on while an answer is being read
        out, or right after it. It stops as soon as the model is needed."""
        def free():
            return ((self.reading_out or not self.busy.is_set()) and not self.talking.is_set() and self.jobs.empty()
                    and not self.wake_listening.is_set() and not self.suggesting.is_set() and not self._dictating())
        try:
            while self.convo.behind() and free():
                self.convo.compact(self.bg_cancel, catch_up=True)
                self.read_due = True  # what goes along is different now
        except Interrupted:
            self.read_due = True

    # ---------------------------------------------------------- proactive scheduler
    def _checkin_gap(self):
        gap = self.args.checkin * 60 * random.uniform(0.8, 1.3)
        # the first one of the day says what matters today, so it comes soon after the greeting
        return min(gap, 11 * 60) if self.checkins and self.checkins.brief_due() else gap

    def _quiet_now(self):
        if not (hours := quiet_hours(self.args.quiet)):
            return False
        (start, end), now = hours, datetime.now()
        at = now.hour * 60 + now.minute
        return (start <= at or at < end) if start > end else (start <= at < end)

    def _proactive_loop(self):
        while self.running:
            time.sleep(5)
            try:
                self._look_around()
            except Exception as e:
                self.presence.note(f"[proactive] {e}")

    def _show_waiting(self):
        """The number of suggested tasks, on the icons."""
        if self.emails:
            self.presence.set_waiting(len(self.emails.suggested()))

    def _look_around(self):
        """Every 5 seconds: is there something to say by itself? At most one thing at a time, the most urgent first."""
        self._keep_questions()
        self._show_waiting()
        idle, now = idle_seconds(), time.time()
        gone = idle > self.args.away * 60
        call = self.on_a_call()
        if not call:
            self._queue_reminders(away=gone)
        if self.meetings:
            self.meetings.keep_fresh()
        if self.emails:
            self.emails.keep_fresh()
        if gone:
            self.away = True
            self.away_minutes = int(idle / 60)
            return
        returned = self.away and idle < 5
        if returned:
            self.away = False
        if self.meetings:
            if not self._in_use() and self._queue_briefing():
                return
            if self.meetings.in_meeting():
                return  # greetings, routines and check-ins wait until it's over
        if self._in_use() or self.bar_is_open() and now - self.last_activity < BAR_IN_USE:
            return  # (no check-ins while you're talking or using the quick bar)
        if call:
            return  # it all stays due, except a welcome back
        if self.debriefs and idle < 60 and now - self.last_activity > 30 and self._queue_debrief():
            return
        if self._queue_routine(returned) or self.dnd or self._quiet_now() or self.args.no_proactive:
            return
        today = datetime.now().date()
        if self.greeted_on != today and idle < 5 and datetime.now().hour >= 5:
            self.greeted_on = today
            self.jobs.put(("proactive", "morning", ""))
        elif returned and now - self.last_proactive > 120:
            self.jobs.put(("proactive", "welcome", self.away_minutes))
        elif self._checkin_due(idle, now):
            self.jobs.put(("proactive", "checkin", int((now - self.last_interaction) / 60)))

    def _in_use(self):
        """Are you talking to it, or is it busy with something for you?"""
        return (self.busy.is_set() or self.talking.is_set() or self.wake_listening.is_set() or not self.jobs.empty()
                or self._dictating())

    def _checkin_due(self, idle, now):
        quiet = now - self.last_activity
        if self.checkin_waiting and now < self.yes_until and quiet > 30:
            return True
        if idle >= 60 or now - self.last_proactive <= 600 or self.routines.due_soon():
            return False
        if now > self.next_checkin and not (self.wrapup and self.wrapup.over()):  # then it waits until tomorrow
            return True
        return bool(self.wrapup and self.wrapup.due() and now > self.hold_until and quiet > 60)


# ================================================================ entry point

def work_hours(text):
    """'8-17' -> (8, 17). What makes no sense gives the usual hours."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*-\s*(\d{1,2})\s*", text or "")
    hours = (int(m[1]), int(m[2])) if m else WORK_HOURS
    return hours if hours[0] < hours[1] < 24 else WORK_HOURS


def quiet_hours(text):
    """'22-7', '22:30-7:00' or '10pm-7am' -> (from, to) in minutes after midnight. None when it makes no sense, or is empty."""
    time_of_day = r"(\d{1,2})(?::(\d\d))?\s*([ap]m)?"
    m = re.fullmatch(rf"\s*{time_of_day}\s*-\s*{time_of_day}\s*", text or "", re.I)
    if not m:
        return None
    out = []
    for hour, minute, half in (m.groups()[:3], m.groups()[3:]):
        hour, minute = int(hour), int(minute or 0)
        if half:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if half.lower() == "pm" else 0)
        if hour > 24 or minute > 59 or hour == 24 and minute:
            return None
        out.append(hour * 60 + minute)
    return tuple(out)


def dictate_key(name):
    """For --dictate-key: a key that there is, and that isn't in use already."""
    name = name.strip().strip("<>").lower()
    if name != "none" and (name == "ctrl_r" or not hasattr(keyboard.Key, name)):
        raise argparse.ArgumentTypeError(f"{name!r} can't be used. Use a name such as alt_r, menu, pause, f9 or none")
    return name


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
    ap.add_argument("--model", default="", help="Ollama model (default: the one picked in the tray menu "
                    f"last time, or {DEFAULT_MODEL})")
    ap.add_argument("--tool-model", default="", help="Another Ollama model to pick functions with, such as "
                    "functiongemma (default: the same as --model)")
    ap.add_argument("--voice", default="en_US-hfc_female-medium.onnx", help="Path to a Piper .onnx voice")
    ap.add_argument("--stt", default="ollama", choices=["ollama", "whisper", "gemma"],
                    help="Speech-to-text engine: the Ollama model itself, or local Whisper "
                         "('gemma' is the old name for 'ollama')")
    ap.add_argument("--home", default=None,
                    help=f"The assistant's folder (default: '{HOME_FOLDER}' next to this script)")
    ap.add_argument("--mic", type=int, default=None, help="Microphone device number (see --list-mics)")
    ap.add_argument("--list-mics", action="store_true", help="List audio devices and exit")
    ap.add_argument("--checkin", type=float, default=45, help="Minutes between check-ins (default 45)")
    ap.add_argument("--away", type=float, default=10, help="Minutes idle before you count as away (default 10)")
    ap.add_argument("--quiet", default="", help="Quiet hours for check-ins, e.g. 22-7 or 22:30-7:00 (reminders still fire)")
    ap.add_argument("--no-proactive", action="store_true", help="Never speak up unprompted (except reminders)")
    ap.add_argument("--no-learn", action="store_true", help="Don't learn memories automatically")

    ap.add_argument("--no-calendar", action="store_true", help="Never read your Outlook calendar")
    ap.add_argument("--no-email", action="store_true", help="Never read your Outlook emails")
    ap.add_argument("--work-hours", default="{}-{}".format(*WORK_HOURS), help="Where it looks for free time in your calendar, and when it wraps up your day, e.g. 9-18 (default %(default)s)")
    ap.add_argument("--no-web", action="store_true", help="Never use the internet: no searching and no reading of web pages")
    ap.add_argument("--searxng", default="", help="Address of your own SearXNG to search with, e.g. http://localhost:8888 "
                    "(default: Tavily, which needs no account; it stays the backup)")
    ap.add_argument("--timings", action="store_true", help="Print how long each step takes")
    ap.add_argument("--piper-cuda", action="store_true", help="Run Piper on the GPU (needs onnxruntime-gpu)")
    ap.add_argument("--no-ready-beep", action="store_true",
                    help="In hands-free mode, don't chime when the assistant is finished and listening for your reply")
    ap.add_argument("--no-face", action="store_true", help="Don't show the animated face window")
    ap.add_argument("--face-size", type=float, default=1.0, help="Size of the face window (default 1.0)")
    # Not Ctrl+Space: Word and Outlook use it to clear the formatting of the selected text.
    ap.add_argument("--ask-key", default="<ctrl>+<alt>+<space>",
                    help="Hotkey that opens the speech bubble to type in, in pynput form (default <ctrl>+<alt>+<space>; 'none' = off)")
    ap.add_argument("--dictate-key", default="alt_r", type=dictate_key,
                    help="Key to hold to dictate into the app you're in, by its name in pynput, such as alt_r (default, the right Alt "
                         "key), menu, pause or f9; 'none' = off. Windows only")
    ap.add_argument("--no-grab", action="store_true",
                    help="Don't copy the selected text into the speech bubble when the hotkey opens it")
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
    if args.quiet and not quiet_hours(args.quiet):
        print(f"I don't understand --quiet {args.quiet}, so there are no quiet hours. Write it like 22-7 or 22:30-7:00.")

    if args.list_mics:
        print(sd.query_devices())
        return

    single = SingleInstance()
    code = single.start()
    if code is not None:
        sys.exit(code)

    assistant = Assistant(args)
    single.watch(assistant.on_second_start, lambda: assistant.running)
    try:
        assistant.run()
    except KeyboardInterrupt:
        assistant.shutdown()


if __name__ == "__main__":
    daylog.start()
    main()
