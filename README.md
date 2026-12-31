# A local voice assistant

A voice assistant that runs on your own computer. Hold **Right Ctrl** in any app, speak, and it answers out loud. For text work and longer back-and-forth (reply to an email, summarize, fix grammar, work through a problem) there's also a **quick bar**: a chat panel next to the face, with pictures and the camera. The model and your voice stay on your computer; it only goes online to [search the web or read a page](#the-internet), when you ask for that or when your question needs it:

- **Ollama** runs the `gemma4:e2b` model, which does the thinking and can also transcribe your speech.
- **Whisper** (via `faster-whisper`) can transcribe your speech instead.
- **Piper** gives it a natural-sounding voice.

The assistant's **name is a setting** (default **Gemma**). It's used in every window title, menu and label ("Ask Gemma", "Quit Gemma"), and in its personality file. See [Choosing a name](#choosing-a-name).

**New here?** The [user manual](docs/README.md) has a tutorial to start with, and shows how to use each part. This file is about installing it, and the full reference.

What's in the folder:

| | |
|---|---|
| `src/` | The program itself, in Python (see below) |
| `Start Assistant.bat` | Windows launcher (starts the assistant without a window) |
| `start_assistant.sh` | Linux/macOS launcher |
| `docs/` | The [user manual](docs/README.md): tutorials, and how to use each part |
| `skills/` | The built-in skills, a folder for each |
| `fonts/` | Source Serif 4, the font of the answers, with its license (SIL Open Font License). On Linux and macOS, install the two `.ttf` files to get it; otherwise answers use the same font as the rest |
| `requirements.txt` | Python dependencies |
| `requirements-dev.txt`, `pytest.ini`, `ruff.toml`, `tests/`, `.github/` | The automated tests and checks (only needed if you change the code) |
| `en_US-hfc_female-medium.onnx` (+ `.onnx.json`) | Piper voice, downloaded during setup |
| `Assistant/` | The assistant's memory and settings folder, created on first run |

The files in `src`:

| File | What it is |
|---|---|
| `assistant.py` | The assistant itself: starts everything, and decides what to say and when |
| `background.py` | What it does at quiet moments: learning from what was said, the page of the conversation, emails, and a look now and then at your goals, notes and documents |
| `reminders.py` | Reminders |
| `home.py` | The `Assistant` folder: settings, `soul.md`, the memory files and the old journal |
| `phrases.py` | What short answers mean (a yes, a no, an undo) and which words are the same, for all features |
| `dates.py` | Which day is meant by 'tomorrow', 'last Friday' or 'December 28', and how a day is said, for all features |
| `questions.py` | A question that it asked you, which stays open for a few minutes |
| `commands.py` | What isn't answered in conversation: which reminder, task, file, search or note you ask for, by voice and typed |
| `choosing.py` | Which features a request could be for, by its meaning |
| `store.py` | Saves what it keeps in files, so that a damaged or locked file is never overwritten |
| `memory.py` | What it remembers about you: learning, finding, tidying and forgetting notes |
| `knowledge.py` | One search across everything it has collected about your work: meetings, conversations, tasks, emails, evidence and files |
| `projectpages.py` | A page for each project that keeps coming up: where it stands, what was decided and why |
| `care.py` | What's going on in your life that it asks about, and keeping closed things closed |
| `recall.py` | Finds the notes a question needs, and which notes are about the same thing, by meaning, with a small embedding model |
| `talks.py` | Your conversations, each kept as one page |
| `talklist.py` | The list of conversations in the quick bar |
| `overview.py` | The overview in the quick bar: tabs with everything it keeps and does for you |
| `tracked.py` | What's in those tabs, and what you can do there |
| `document.py` | Keeps such a page right: what the model may change and add |
| `page.py` | The window that shows the page while you talk |
| `formatted.py` | Bold, lists and headings, for the quick bar and that window |
| `activity.py` | What was new in which conversation on each day |
| `audio.py` | Beeps, speech-to-text, the voice, and holding Right Ctrl to talk |
| `longspeech.py` | Splitting long recordings for speech-to-text |
| `desktop.py` | How long you've been away from the keyboard, and screenshots |
| `presence.py` | The status line in a terminal, and the tray icon |
| `ollama_client.py` | Calls to the language model |
| `models.py` | The tray menu's list of models, and switching between them |
| `wording.py` | Greetings, and cleaning up text before it's spoken |
| `looks.py` | Rounded window corners, and the font of the answers |
| `onscreen.py` | Your words appearing one by one, and what it says while you wait |
| `suggest.py` | The three things you could ask next, under an answer in the quick bar |
| `filetext.py` | Takes the text out of Word, PowerPoint and PDF files |
| `longtext.py` | Reads a text that's too long for the context window in parts |
| `streams.py` | Opens and closes the microphone and the speakers safely |
| `face.py` | The animated face window |
| `faces.py` | The faces you can choose from, and how to add one |
| `glass.py` | Shows a face without a background (Windows) |
| `trayicon.py` | Lets the tray icon move |
| `quickbar.py` | The quick bar, the chat panel for written answers |
| `bubble.py` | The speech bubble: the quick bar in a small shape, for a quick exchange |
| `dictation.py` | Dictating into any app: the key, and cleaning up what you said |
| `readaloud.py` | Reading selected text aloud: the key, and what is said |
| `pasting.py` | Gets the text you selected, puts a text where your cursor is, and the clipboard back as it was |
| `pill.py` | The small window that shows your words while you dictate, and that a text is being read |
| `tasks.py` | The task list |
| `goals.py` | Your goals: reads `goals.md`, gives each goal an ID, and knows which one is meant |
| `finished.py` | Documents you finished, suggested as evidence, and what you worked on in a week |
| `evidence.py` | Evidence for your goals: what you did, the result and where the proof is |
| `planning.py` | Plans for your goals: steps with dates, checked against your hours |
| `reviews.py` | The weekly review of your goals |
| `reports.py` | Drafts of your timesheet, your status report and any other report that you give a format for |
| `workfacts.py` | What you did in a period, and how many hours went where, for those reports |
| `results.py` | The goal results file, for your appraisal form |
| `calls.py` | Notices when you're in a call, so it stays quiet |
| `checkins.py` | What it raises on its own during the day, and what you answer |
| `meetings.py` | Your Outlook calendar: what's on it, when you're free, and briefings before meetings |
| `outlook.py` | Reads the calendar of classic Outlook, and nothing else |
| `debrief.py` | What came out of a meeting: decisions, your tasks and what others owe you |
| `emails.py` | Your Outlook emails: suggests tasks for what they ask of you, and follows up on yours |
| `focus.py` | The nudge back to your goals, on a day that goes to other things |
| `triage.py` | What to do with what others want from you: compares it with your goals, and drafts replies and reminders |
| `outlook_mail.py` | Reads the emails in classic Outlook, and opens one there |
| `toolbox.py` | Function calling: how reminders and other features offer the model things it can do |
| `steps.py` | Requests that no single function does: the model writes a small program for them, which can only use what a feature offers |
| `filekit.py`, `taskkit.py` | What such a program can use for files and for tasks |
| `filing.py` | The files in the folders you let it manage: which one you mean, and what's to be done with it |
| `workfolder.py` | What it can do in those folders, and nothing else: no deleting, no overwriting, nothing outside them |
| `fileindex.py` | The list of all files in those folders, kept up to date while files change |
| `filehistory.py` | On which days each file was changed |
| `filedates.py` | Which days you mean in a question about files |
| `web.py` | The internet: searching, reading pages, and opening them in your browser |
| `start.py` | Starts it without a window, and shows a message when that fails |
| `daylog.py` | Writes what it reports to a file for each day |
| `single.py` | Makes sure only one assistant runs at a time |
| `behaviour.py` | How you've asked it to behave: the rules it adds to `soul.md` |
| `thinking.py` | Whether the model thinks before it answers |
| `routines.py` | Scheduled jobs: what it does regularly on its own |
| `skills.py`, `skillbook.py` | [Skills](#skills): choosing one, doing its job, and reading their files |
| `paths.py` | Where the program is, for what it finds next to `src` |

> **Coming from the earlier version** (`gemma_assistant.py`, `Start Gemma.bat`)? Delete the old `gemma_*.py` files and the old launchers. On first start, the old `Gemma` memory folder is renamed to `Assistant` automatically, so memories, journal and reminders carry over. Your `soul.md` is updated so its name follows the setting (a backup is kept as `soul.md.bak`). To keep the old name, start once with `--name Gemma`.

---

## 1. Deployment

### Step 1 – Install Ollama

Ollama runs the language model locally and serves it on `http://localhost:11434`.

- **Windows / macOS:** download and run the installer from <https://ollama.com/download>. Ollama then runs in the background (look for the llama icon in the tray / menu bar).
- **Linux:**
  ```bash
  curl -fsSL https://ollama.com/install.sh | sh
  ```
  The installer sets Ollama up as a service. If it isn't running, start it with `ollama serve` (the `start_assistant.sh` script does this for you).

Check it works:
```bash
ollama --version
```

> Use a recent version of Ollama. Speech-to-text by the model itself (`--stt ollama`) uses Ollama's `/v1/audio/transcriptions` endpoint. On an older Ollama that call fails, and you should either update Ollama or use `--stt whisper`.

### Step 2 – Download the model

```bash
ollama pull gemma4:e2b
```

This is the default model. You can try another one from the tray menu (see [Switching models](#switching-models)) or with `--model <name>`. Test it on its own:
```bash
ollama run gemma4:e2b "Say hello in one sentence."
```

Also download the small model that finds the memory notes a question needs (about 620 MB). It's optional, but without it every answer starts seconds later:
```bash
ollama pull embeddinggemma
```

### Step 3 – Install Python

Install **Python 3.10, 3.11 or 3.12**.

- **Windows:** download from <https://www.python.org/downloads/>. In the installer, tick **"Add python.exe to PATH"**.
- **macOS:** `brew install python@3.12`, or use the python.org installer.
- **Linux (Debian/Ubuntu):**
  ```bash
  sudo apt install python3 python3-venv python3-pip
  ```

Check:
```bash
python --version      # Windows
python3 --version     # Linux / macOS
```

#### Extra system packages on Linux

`sounddevice` needs PortAudio. The tray icon and the global hotkey need a desktop session:
```bash
sudo apt install libportaudio2 libportaudio-dev
# optional, for the tray icon:
sudo apt install gir1.2-ayatanaappindicator3-0.1 python3-gi
```

### Step 4 – Install the Python dependencies

Open a terminal in the project folder. Using a virtual environment is recommended, because it keeps these packages separate from the rest of your system.

**Windows (Command Prompt):**
```bat
cd path\to\project
python -m venv .venv
.venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
```

**Linux / macOS:**
```bash
cd path/to/project
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

What `requirements.txt` installs:

| Package | Used for |
|---|---|
| `numpy` | Audio buffers |
| `requests` | Talking to the Ollama server (chat and transcription) |
| `sounddevice` | Recording from the mic and playing the voice |
| `piper-tts` | Piper text-to-speech (version 1.5 or newer) |
| `pynput` | The global Right Ctrl push-to-talk key |
| `faster-whisper` | Whisper speech-to-text (`--stt whisper`) |
| `pystray`, `Pillow` | Tray icon (optional; but without it, you can only quit in Task Manager, unless you start it in a terminal) |
| `opencv-python` | The camera in the quick bar (optional) |
| `pypdfium2` | Reading PDF files in the quick bar (optional) |
| `tkinterdnd2` | Dragging files onto the quick bar (optional) |
| `onnxruntime-gpu` *(commented out)* | Only if you want Piper on an NVIDIA GPU (`--piper-cuda`) |

`winsound` (for the beeps) is part of Python on Windows and isn't installed with pip.

> **If you use a virtual environment on Windows:** `Start Assistant.bat` calls plain `python`. Either install the requirements without a venv, or add `call .venv\Scripts\activate` to the `.bat` before the `start` line.

### Step 5 – Download a Piper voice

The assistant needs a Piper voice model: an `.onnx` file plus its matching `.onnx.json` config file, both in the project folder. The launchers use **`en_US-hfc_female-medium`**, a natural-sounding American female voice.

With your virtual environment active, run this in the project folder:
```bash
python -m piper.download_voices en_US-hfc_female-medium
```

You can also download the two files by hand from the Piper voices collection on Hugging Face (<https://huggingface.co/rhasspy/piper-voices>, under `en/en_US/hfc_female/medium/`). Save `en_US-hfc_female-medium.onnx` and `en_US-hfc_female-medium.onnx.json` next to `Start Assistant.bat`.

This voice needs Piper 1.5 or newer, according to its model card. If you installed the requirements earlier, update them with `python -m pip install -r requirements.txt`. The recordings it was trained on are licensed for non-commercial use only (CC BY-NC-SA 4.0).

To use a different voice (for example the British male `en_GB-alan-medium`, the earlier default), download it the same way and start with `--voice en_GB-alan-medium.onnx`.

### Step 6 – Whisper model (automatic)

With `--stt whisper`, which both launchers use, `faster-whisper` downloads the `base.en` model (about 150 MB) from Hugging Face the first time it runs. It runs on the CPU, which leaves the GPU free for the language model.

### Step 7 – Start the assistant

**Windows:** double-click **`Start Assistant.bat`**. A black window flashes by, and then a tray icon shows what the assistant is doing. No window stays open. To quit, right-click the tray icon and choose **Quit Gemma** (or whatever you named it).

**Linux / macOS:**
```bash
chmod +x start_assistant.sh     # first time only
./start_assistant.sh
```
The script:
- activates `.venv` if there is one
- starts `ollama serve` if Ollama isn't running
- pulls `gemma4:e2b` if it's missing
- checks that the Piper voice is present
- launches the assistant

Press **Ctrl+C** in the terminal to quit.

**Only one runs at a time.** If you start it again while it's running, the second start opens the quick bar of the running one and stops. (With `--no-face` there is no quick bar, so it only stops.) If the running one is still saving after you quit it, the new one waits for that and then starts. A crash doesn't get in the way of the next start.

**Directly, from any OS:**
```bash
python src/assistant.py --stt whisper --voice en_US-hfc_female-medium.onnx
```

When you see `Gemma is ready`, hold **Right Ctrl** and talk.

### Choosing a name

The name is used in every title and label: the face window, "Ask Gemma" in the quick bar and menus, the tray ("Open Gemma's folder", "Quit Gemma"), the log, and the personality.

- **Set it once** with `--name`, for example `Start Assistant.bat --name Friday`. It's saved in `Assistant/settings.json`, so later starts use it without the option.
- **Or edit** `Assistant/settings.json` directly: `{"name": "Friday"}`, then restart. If there's a typing mistake in it, nothing is lost: it goes on with the settings that it read or saved last (`settings.backup.json`), and keeps your version as `settings.unreadable-….json`.
- **Coming from an earlier version?** The default used to be Jarvis. If yours still had that name, it becomes Gemma the first time you start this version. To keep the old one, start it once with `--name Jarvis`.
- In `soul.md`, the personality file, `{name}` stands for the name, so you never need to change it there.

### Startup options

Both launchers start the assistant with these defaults:
```
--timings --stt whisper --voice en_US-hfc_female-medium.onnx
```
Any options you add after the launcher name are passed through to the assistant. If you repeat an option, the last one wins, so the defaults can be overridden:

```bat
Start Assistant.bat --name Friday
Start Assistant.bat --checkin 30 --quiet 22-7
Start Assistant.bat --stt ollama
```
```bash
./start_assistant.sh --no-proactive --mic 2
```

The only exception is `--timings`. It is a plain on/off switch, so to turn it off you need to remove it from the launcher.

| Option | Default | What it does |
|---|---|---|
| `--name NAME` | `Gemma` | The assistant's name, used in every title and label. Remembered in `settings.json`. |
| `--model NAME` | the one picked in the tray menu last time, else `gemma4:e2b` | Which Ollama model to start with |
| `--tool-model NAME` | same as `--model` | Another Ollama model for picking which function to call (see [Adding functions](#adding-functions)) |
| `--voice PATH` | `en_US-hfc_female-medium.onnx` | Path to the Piper `.onnx` voice |
| `--stt {ollama,whisper}` | `ollama` (launchers use `whisper`) | Speech-to-text engine: the Ollama model, or local Whisper. (`gemma` still works as the old name for `ollama`.) |
| `--home PATH` | `Assistant` folder next to `src` | Where the assistant keeps its memory, conversations, reminders and settings |
| `--mic N` | system default | Microphone device number |
| `--list-mics` | – | List audio devices with their numbers, then exit |
| `--checkin MIN` | `45` | Roughly how many minutes between unprompted check-ins |
| `--away MIN` | `10` | Minutes with no keyboard/mouse input before you count as "away" |
| `--quiet H-H` | off | Quiet hours for check-ins, e.g. `22-7` or `22:30-7:00`. Reminders still fire, and so do routines with a set time. |
| `--no-proactive` | off | Never speak up on its own (reminders and the routines you set up still do) |
| `--no-learn` | off | Don't learn memories from conversations automatically |

| `--no-calendar` | off | Never read your [Outlook calendar](#your-outlook-calendar) |
| `--no-email` | off | Never read your [Outlook emails](#your-outlook-emails) |
| `--work-hours H-H` | `8-17` | Where it looks for free time in your calendar, and when it offers to [wrap up your day](#the-end-of-your-workday) (half an hour before the end), e.g. `9-18` |
| `--no-web` | off | Never use the internet: no searching, no reading of pages |
| `--searxng URL` | – | Search with your own [SearXNG](https://docs.searxng.org/) instead, e.g. `http://localhost:8888`. Tavily and `ddgs` stay the backup. |
| `--timings` | off (launchers turn it on) | Print how long transcription and the first words took |
| `--piper-cuda` | off | Run Piper on the GPU (needs `onnxruntime-gpu`) |
| `--no-ready-beep` | off | In [hands-free mode](#hands-free-mode), don't chime when it's finished and listening for your reply |
| `--no-face` | off | Don't show the animated face window |
| `--face-size N` | `1.0` | Starting size of the face window (e.g. `1.5`). Once you resize it with Bigger / Smaller, the remembered size wins; delete `Assistant/face.json` to use this again. |
| `--dictate-key KEY` | `alt_r` | The key to hold to [dictate into any app](#dictating-into-any-app), by its name in `pynput` (e.g. `menu`, `pause` or `f9`). `none` turns it off. |
| `--read-key KEY` | `shift_r` | The key to press twice to have [selected text read aloud](#reading-selected-text-aloud), by its name in `pynput` (e.g. `pause` or `f8`). `none` turns it off. |
| `--ask-key KEYS` | `<ctrl>+<alt>+<space>` | Hotkey that opens the speech bubble to type in, written the way `pynput` writes keys (e.g. `<ctrl>+<alt>+g`). `none` turns it off. |
| `--no-grab` | off | Don't copy the selected text into the speech bubble when the hotkey opens it |
| `--ask-tokens N` | `3500` | Show a warning in the quick bar when a request is longer than about this many tokens |
| `--camera N` | `0` | Which camera the quick bar uses, if you have more than one |
| `--screen` | off | Send a screenshot of the screen under the mouse with what you say (see [It can see your screen](#it-can-see-your-screen-when-you-talk)) |
| `--screen-debug` | off | Save each screenshot sent with a voice question as `last_screen.jpg` in the assistant's folder |

To find your microphone number:
```bash
python src/assistant.py --list-mics
```

### The log

What the assistant reports goes to the `logs` folder next to `src`, in a file for each day, such as `2026-12-31.log`. **Open today's log** in the tray menu shows it. Files older than a week are deleted. They have what you and the assistant said in them, so read one through before you share it. *"Forget about …"* doesn't remove anything from them.

To follow it live, quit the assistant and run `python src/assistant.py` with your options in a terminal. It then shows everything there too. When the assistant can't start without a window, a message says why.

### Troubleshooting

- **"Ollama transcription failed"**: update Ollama, or use `--stt whisper`.
- **"I can't reach Ollama"**, or connection refused on port 11434: Ollama isn't running. Start the Ollama app, or run `ollama serve`.
- **"The microphone doesn't open"**: check that it's connected, and that Windows lets desktop apps use it (Settings > Privacy & security > Microphone).
- **No sound, or the wrong mic**: run `--list-mics` and pass `--mic N`.
- **Voice file not found**: the `.onnx` and `.onnx.json` files must be in the project folder, or you must pass a full path with `--voice`.
- **"The assistant that's already running doesn't answer"**: it hangs. Quit it from the tray icon, or end its Python process in Task Manager, and start again.
- **The first reply is slow**: Ollama loads the model into memory on first use. After that it stays loaded (`keep_alive: -1`).
- **The quick bar or the speech bubble doesn't take your typing**: click inside its text box once. Windows sometimes refuses to move keyboard focus away from the app you were in.
- **The hotkey does nothing**: another app may already use Ctrl+Alt+Space. Pick another one with `--ask-key`.

### Notes for Linux / macOS

The assistant was written for Windows. On other systems it runs, but with some limits:

- **Away detection doesn't work.** Idle time is read through a Windows API, so "welcome back" greetings won't happen. Daily greetings, check-ins and reminders still work.
- **No beeps.** These come from `winsound`, which is Windows-only.
- **Tray menu:** the "Open … folder" and "Open today's log" items won't work.
- **Wayland (Linux):** global key capture through `pynput` may not work. Use an X11 session. The mic icon in the quick bar works without it.
- **Quick bar:** it opens and works, but the hotkey doesn't copy your selection (paste the text in instead), and Capture area may not work.
- **Speech bubble and clipboard:** the bubble works but may take the focus for a moment when it appears, and replies are copied through the face window (so with `--no-face` they aren't copied).
- **Screenshots with voice questions:** the whole main screen is taken rather than the one under the mouse, and the face is blacked out of it. On Wayland, screen capture may not work at all; leave it off if you see `[screen] couldn't take a screenshot`.
- **macOS:** grant your terminal **Accessibility** and **Microphone** permission so it can see the Right Ctrl key and use the mic.

---

## 2. Features

### Talking to the assistant

| Action | Result |
|---|---|
| **Hold Right Ctrl**, speak, release | It transcribes what you said, thinks, and replies out loud. There's no waiting for silence. Releasing the key sends it. |
| **Tap Right Ctrl** | Stops it mid-sentence |
| **Hold right Alt**, speak, release | Types for you in the app you're in. See [Dictating into any app](#dictating-into-any-app). |
| **Press right Shift twice** | Reads the text you selected aloud, in any app. Twice again stops it. See [Reading selected text aloud](#reading-selected-text-aloud). |
| **Double-tap Right Ctrl** | Turns do-not-disturb on or off (no check-ins, routines or welcome-backs; reminders still fire) |
| **Right Ctrl + another key** (e.g. Ctrl+C) | Ignored, so normal shortcuts don't trigger it |
| **Just answer after it speaks** (hands-free mode, off by default) | The mic stays open for about 6 seconds after it finishes, so you can reply without a key. A pause of about 1.5 seconds ends your reply. See [Hands-free mode](#hands-free-mode). |

Other details:
- Talk for as long as you like. Speech-to-text engines hear about 30 seconds at a time, so a longer recording is split between words, and the pieces are written out while you're still talking. (A recording stops by itself after an hour of holding the key, or after 5 minutes when it's hands-free.)
- It starts speaking as soon as the first sentence is generated.
- Replies are kept short and spoken naturally, without markdown, lists or links.
- A leading "Hey Gemma," or "Gemma," is removed from what you said before it's answered, so commands like "Gemma, remember that…" work.

### Dictating into any app

Hold **right Alt**, talk, and let go. What you said is written down, cleaned up by the model and pasted at your cursor, in whichever app you're in. (Windows only)

- **Cleaning up:** it corrects punctuation, spelling and grammar, leaves out "um" and repeated words, keeps only the last version when you correct yourself, and makes lists and the lines of an email. It doesn't answer what you dictate: a question stays a question.
- **A check on the model:** if the result has too many words that you didn't say, or most of yours are missing, the text is pasted as it was heard. The same goes for when Ollama doesn't answer. Three words or fewer are never sent to the model.
- **While you talk,** your words show in a small window at the bottom of the screen. It never takes the keyboard.
- **The wait** after letting go grows with what you said, because the model writes all of it again. The log file of the day (in `logs`) says how long hearing and cleaning up took, but not the text.
- **Your clipboard** is used for a moment and then put back: text, pictures and files. The dictation stays out of the clipboard history (Win+V).
- **If you go to another window** before it's done, nothing is pasted. The text is on the clipboard then. **Copy my last dictation** in the tray menu brings back the last one until you quit.
- **Private:** all of it happens on your computer. A dictation isn't remembered, and isn't part of a conversation.
- **Right Alt with another key** still works as always, also on keyboards where it's AltGr. A tap goes to the app you're in. Another key: `--dictate-key f9`. To turn it off, untick **Dictate into any app** in the tray menu.
- **Change how it writes:** *"In the dictation skill, always use British spelling"*, or edit your own copy of `skills/dictation/clean.md` (see [Skills](#skills)).
- **Where it doesn't work:** in apps that run as administrator, because Windows keeps keys from other programs out of those.

### Reading selected text aloud

Select text in any app, such as a website, a PDF or an email, and press **right Shift** twice quickly. The assistant's own voice (Piper) reads it. (Windows only)

- **To stop,** press right Shift twice again, tap Right Ctrl, or start talking. A small window at the bottom of the screen shows that it's reading.
- **It reads what's there.** No model has a part in it, so it starts quickly and changes nothing. Of a web address only the site is said, and the numbers of footnotes, such as [12], are left out. The voice is English.
- **A reminder** that comes up is said between two sentences, and then it reads on.
- **Your clipboard** is used for a moment and then put back: text, pictures and files. Windows' clipboard history (Win+V) does keep the text, if you have that on.
- **Private:** the text isn't remembered, isn't part of a conversation and isn't in the log.
- **Another key:** `--read-key f8`, which is then pressed twice too. In JetBrains apps, such as IntelliJ and PyCharm, pressing Shift twice also opens their search, so pick another key if you use those. To turn it off, untick **Read selected text aloud** in the tray menu.
- **Where it doesn't work:** in apps that run as administrator, in pictures and scanned pages, and on pages that don't allow copying. In the terminal inside VS Code, always select something first: it gets Ctrl+C, which stops a running program when nothing is selected. Windows' own terminals get a key that only copies.

### Hands-free mode

This is **off by default**: when the assistant has finished speaking, the mic stays closed, and you answer with Right Ctrl.

- **Turning it on:** right-click the tray icon and tick **Hands-free: listen for my reply after speaking**. It then chimes when it's done and listens for about 6 seconds, after each answer. Untick it to turn it off again, also while it's listening. Your choice is remembered in `settings.json`.
- **"Hey Kapil?" still listens for your yes** in either mode, because it's asking whether it may go on. See [It asks first](#speaking-up-on-its-own).

### Seeing what you both say

- **The speech bubble** opens at the bottom right of the screen, just above the taskbar (or next to the face, while that's showing):
  - when the assistant speaks up by itself: a check-in, a reminder, a greeting, a routine. It types out the words in step with the voice.
  - when you hold Right Ctrl. Your words show in its text box as they're understood, are sent when you're done, and the answer comes right under them.
  - when you press Ctrl+Alt+Space in any app: then it's ready to type in, and text you had selected is attached.
- **Answer right there:** it has the same text box as the quick bar, with the plus menu (files, screen, camera, skills) and the mic. Type and press Enter, click the mic, or hold Right Ctrl. You can go on for as long as you like without opening the quick bar.
- **It stays until you close it**, with the cross in the corner or Esc. That also stops the voice. If you say nothing after holding Right Ctrl, it closes again by itself. A tap of Right Ctrl only stops the voice; the whole text is still there to read.
- **Answering later:** a question from a check-in that you closed is there when you open the quick bar, for 12 hours or until you answer it or pick another conversation. Everything it says by itself is in the conversation of the day. When you missed *"Hey Kapil?"*, press **Yes, go ahead** in the bubble.
- **One conversation per day:** what you say in the bubble, and what the assistant brings up by itself, is together in the conversation of the day, such as *Thursday, December 31*. It isn't mixed with the conversation you were having in the quick bar. A new bubble looks empty, but the assistant knows what came up earlier that day: the day's page and the last few messages go along, not everything that was said. An attachment from an earlier bubble stops going along once it's worked into the page.
- **Nothing gets lost in it:** tasks and reminders are saved right away, and facts, decisions and news go to the [memory](#memory) and the day's page at quiet moments, spoken or typed. See [One conversation for each day](#one-conversation-for-each-day).
- **Going on in the quick bar:** the arrows next to the cross (or Ctrl+Alt+Space while you're in the bubble, a click on the tray icon, or *"open the sidebar"*) open the conversation of the day there, and you go on in it. For something that deserves a conversation of its own, click **Move this question…** under the answer.
- While the quick bar is open, that's used instead of the bubble. The bubble never takes the keyboard focus from what you're typing in, until you click in it or press Ctrl+Alt+Space, and like the face it's left out of screenshots.
- **Copied to the clipboard:** each answer to a question you asked, spoken or in the quick bar, is put on the clipboard as soon as it's finished, ready to paste. The log shows `[clipboard] reply copied`. Its own greetings, check-ins and reminders are *not* copied, so they never overwrite something you copied yourself. Neither are short confirmations like "Got it, I'll remember that."
- **Turning them off:** untick **Show what you both say (speech bubble)** or **Copy replies to the clipboard** in the tray menu. Without the bubble, holding Right Ctrl or pressing Ctrl+Alt+Space opens the quick bar. Both are on by default, and your choice is remembered in `settings.json`.

### Switching models

Right-click the tray icon and open **Model** to pick any model you have in Ollama. The one in use is marked.

- The switch happens once the current answer is finished. The old model is taken out of memory, the new one is loaded, and it tells you when it's ready. If the new one can't be loaded, it stays with the old one.
- **Comparing speed:** the log shows how long the model took to load, and with `--timings` (on in the launchers) each `[timing]` line ends with the model that answered.
- **More models:** `ollama pull <name>`; it shows up in the list within about 30 seconds. Models that can't hold a conversation, such as embedding models, are left out.
- **What each model can do** is next to its name, as Ollama reports it. The assistant makes use of three things, and the models that have all three are at the top of the list, above the line:
  - **vision**: it can look at your screen, pictures and the camera.
  - **tools**: it can do things for you, such as reminders, tasks and goals. Without it, it can only talk.
  - **thinking**: it can think before it answers (see [Thinking before it answers](#thinking-before-it-answers)).
  - **audio** is only needed with `--stt ollama`.
- **runs in the cloud** means that what you say, and your notes that go with it, are sent to Ollama's servers.
- Your choice is remembered in `settings.json`. `--model` goes before it. If you remove that model from Ollama, it starts with `gemma4:e2b` again.
- With `--stt ollama`, the model also has to understand speech. The launchers use Whisper, so there any model works.

### The context window

A model can only read so much at once: your words, its instructions, your goals and notes, the conversation, and a screenshot if there is one. Ollama's own setting is often 4k (4,096 tokens), and with a screenshot some models need more than that. Then it tells you, and names the size to pick.

- Right-click the tray icon and open **Context window**: **Ollama's default**, **4k**, **8k**, **16k** or **32k**. Sizes that are too large for the model aren't listed.
- It's for the model in use, and it's remembered for each model in `settings.json`. The model is loaded again, so it takes a moment.
- **A larger one uses more graphics memory.** What doesn't fit runs on the processor, which is much slower. Go up one step at a time; `ollama ps` shows how much of the model is on the graphics card.
- **How much is used** is at the top of the quick bar, such as *37% used*: about how much of the window the instructions, your notes and the conversation take up. Hover over it for the number of tokens, and what's free for your next question and its answer. It turns yellow when it's nearly full: press **New** or pick a larger window.
- **For conversations with `gemma4:e2b`, 8k is a good start.** The instructions, your goals, notes and the conversation nearly fill 4k. When they don't fit, the oldest messages are left out, so there's room to finish the answer, and the log says so once. If an answer still stops halfway, it tells you.
- With `--stt ollama` this is turned off, because Ollama would load the model again for everything you say. Set the context length in Ollama instead. (The launchers use Whisper.)

### Thinking before it answers

Some models, `gemma4:e2b` among them, can think silently before they answer. That can help with hard questions, but you wait longer, so it's **off** until you ask for it, out loud or in the quick bar:

| Say | What happens |
|---|---|
| "**Think carefully:** should I take on this project?" (also "think it through", "take your time", "think step by step") | It thinks before this one answer |
| "**Turn thinking on**", "always think before you answer" | It thinks before every answer, until you turn it off. Remembered in `settings.json`. |
| "**Quick answer:** what's 15% of 80?" | No thinking for this one, while it's on |
| "**Turn thinking off**", "stop thinking before you answer" | Back to answering straight away |
| "Is thinking on?" | It tells you |

- It's only for answers in conversation. Reminders, tasks, check-ins and memory work never wait for it, and neither does a "thank you".
- While it does, the speech bubble, the quick bar and the status line in a terminal say **Thinking**. For any other request they say **Working on it**. In the quick bar that's under the assistant's name, right where the answer will come, and so is anything else it's busy with, such as *Searching the web* or *Reading part 1 of 2*. When it has what it needs from the internet, that stays in front while it works out the answer: *Searched the web. Working on it*, or *Read the page. Working on it*. While the answer is being written or read out, it's just below the text.
- What it thinks isn't spoken, shown or saved. Tap Right Ctrl to stop it while it's thinking.
- With `--timings`, the `[timing]` line ends with `thinking first`, so you can compare.

### It can see your screen when you talk

This is **off by default**. Tick **Send my screen when I talk** in the tray menu to turn it on until you quit, or start with `--screen` to have it on from the start.

While it's on, whenever you talk to the face (with Right Ctrl, or by answering it hands-free), a screenshot goes along with what you said. That way *"what does this error mean?"*, *"summarize this page"* or *"which of these should I pick?"* just work.

- **Which screen:** the monitor your **mouse pointer** is on, so with several monitors it's the one you're working on. Mixed scaling (e.g. a 150% laptop screen next to a 100% monitor) is handled.
- **No face in it:** Windows is asked to leave the face window out of screen captures, so the picture shows whatever is behind it. This needs Windows 10 version 2004 or newer. On older systems the face's spot is blacked out instead, and the log says so.
- **When:** it's taken as you start talking, just before the speech bubble opens, so it adds no waiting. It's used only for normal questions, not for commands like reminders or "remember that…". Only the current question carries the picture; the saved conversation keeps just the words.
- **The quick bar isn't in it either:** Windows leaves it out, like the face. On older systems that can't be done, so there a question goes without the screen while the bar is already open; use **Capture part of the screen** in its plus menu instead. The assistant's own greetings and check-ins never send the screen.
- **The model has to read pictures.** If Ollama doesn't list "vision" for your model, voice questions go without a screenshot, and the log says so once.
- **The log shows** `[screen] attached the screen under the mouse (2560x1440)` each time. To see exactly what it saw, start with `--screen-debug`. The latest screenshot is then saved as `last_screen.jpg` in the assistant's folder.
- **Turning it off:** untick **Send my screen when I talk** in the tray menu (this also lets the face show up in screenshots again).

> **Side effect:** while this is on, the face is also left out of screen sharing (Teams, Zoom), recordings and the Snipping Tool. You still see it on your screen. To show the face in a screen share, untick **Send my screen when I talk** first.

### Written and spoken answers: the quick bar

You talk to it like you do to the face, and it answers in writing as well as out loud. It's for text you want to see or use: drafting an email reply, summarizing, fixing grammar, rewriting, translating, reading the text off a picture, or a longer back-and-forth about a document, a problem or what the camera sees.

**Opening it**

| How | What happens |
|---|---|
| **The arrows in the [speech bubble](#seeing-what-you-both-say)** | Go on in the bar with a quick exchange that started there. (Holding Right Ctrl opens the bubble, not the bar. While the bar is open, what you say goes there.) |
| **Ctrl+Alt+Space** in any app | Copies the text you have selected (an email in Outlook, a paragraph in a browser) and opens the [speech bubble](#seeing-what-you-both-say) with that text attached, ready to type in: *From Outlook: "Could we move the…" · 48 words*. Your clipboard is put back the way it was afterwards. **Press it again** in the bubble to go on in the bar. While the bar is open, that's used. |
| **Left-click the tray icon** | Opens or closes the bar |
| **Click the face** (when it's showing) | Opens or closes the bar. (Dragging still moves the face.) |
| **Right-click the face** or the **tray icon** → *Ask Gemma* | The same as Ctrl+Alt+Space, without the selected text |
| **Say** *"open the chat"* | Opens the bar |

**Using it**

- **Type** in the box at the bottom. **Enter** sends, **Shift+Enter** starts a new line, and the box grows as you write.
- **Talk:** click the **microphone** at the right of the box (or hold it down) and say what you want. Your words appear in the box one by one, with a sound wave under them that shows it hears you. Then either:
  - click the **square** (or let go, if you were holding) to stop. Your words wait in the box, so you can edit them, and **Enter** sends them.
  - click the **arrow**, or press **Enter** while you talk, to stop and send in one go.
  - press **Esc** to drop what you were saying.
- **Right Ctrl** sends your words as soon as you're done. If you had typed something first, they're added to it and wait for **Enter**.
- **Just say what you want,** for example "reply saying Thursday 2 pm works, Friday doesn't", "summarize this" or "fix the grammar".
- **The + menu** at the left of the box attaches a file, part of the screen or the camera, lists your [skills](#skills), and sets whether answers are read aloud. A skill you pick shows as a card in the box, like a file, and does your next request.
- **Esc** closes the bar. (In the [overview](#written-and-spoken-answers-the-quick-bar), it first goes back to the conversation.)
- **Paste a long text** (more than a few lines) and it becomes the text to work on. **Paste a picture** and it's attached.
- **Attach files or pictures** (+ menu, or drag them from Explorer onto the bar): a [Word, PowerPoint or PDF file](#word-powerpoint-and-pdf-files), a text file (`.txt`, `.md`, `.csv`, `.eml`, …) or a picture. You can also copy files in Explorer and press **Ctrl+V** in the bar. Each one shows as a card in the text box, with a cross to take it off, and there can be up to 5 files and 4 pictures at once. Follow-ups can be about any of them. If something is wrong with a file, the bar says so under the box.
- **Capture part of the screen** (+ menu): the screen dims; drag over the part you want, and it's attached as a picture (main screen only).
- **Camera** (+ menu): a small live preview opens in the bar. While it's on, every request you send takes a fresh picture of what the camera sees, so you just say your question. Your message in the conversation is marked *[camera 21:30:05]*. Press **Turn off** beside the preview to stop; closing the bar turns it off too, so the camera light never stays on behind it.
- **Make it bigger:** drag the diagonal grip in the bar's top-left corner up and to the left. The bar stays anchored above the face, so it grows away from it: wider, and with a taller conversation log. Double-click the grip to go back to the normal size. The size is remembered in `quickbar.json` in the assistant's folder.

**The conversation**

- Like a chat panel, the log sits at the top of the bar, with the text box and its attachments below it. What you said is in a grey bubble on the right, and the answer is plain text on the left. Each request and its answer are added at the bottom of the log, so you can keep going: "make it friendlier", "now in Spanish", "add a line about the budget".
- **The bar keeps its size,** also when you pick another conversation, short or long. A **scroll bar** appears once there's more than the log can show. If you scroll up to reread something, it stays put while a new answer is written.
- **What goes to the model** with every request: [the page](#your-conversation-as-a-page) about this conversation, at least the last 3 exchanges, and all that isn't on the page yet (10 exchanges at most, and fewer if the context window is too small for them).
- **Document** (at the top) opens that page, so you can read along while it's being written.
- **Attachments** (selected text, a file, a picture) are sent once and stay part of the conversation. If a text isn't in the messages that go to the model any more, the assistant looks in it again when your question needs that, as long as its card is in the bar. The cards stay with their conversation: they're there again when you come back to it, also after a restart. What you attached and hadn't sent yet comes along when you pick another conversation. The assistant keeps its own copy, so moving the file doesn't matter, but later changes to it only count when you attach it again. Only the newest picture is sent again with follow-ups, to keep answers quick.
- **The list on the left** has all your conversations, the one you used last at the top. Click one to go on with it: its last exchanges come back in the log, and its page goes along with what you ask. The icon next to the grip hides the list, and that's remembered.
- **Search** with the box above the list, or press **Ctrl+F**. It looks for all your words in the names, the pages and the last messages of every conversation, and shows the piece they're in. Click a result, or press **Enter** for the first one. **Esc** brings the whole list back.
- **Pin and folders** are in the menu of a conversation (point at it and click the three dots, or right-click it). **Pin** keeps it at the top. **Move to folder** puts it in a folder, or in a new one. Click a folder to fold it; its own menu starts a new conversation in it, renames it, or removes it, which puts its conversations back in the list. A folder is there as long as something is in it. This only changes the list: the files stay in the `conversations` folder.
- **You choose the conversation, not a timer.** What you say or type goes to the one that's selected, also days later, until you pick another one, press **New** or say *"new conversation"* (or *"start a new conversation about the garden"*). Pressing Ctrl+Alt+Space with text selected adds that text to it.
- **The same menu** lets you **Rename** a conversation, merge it into another one (**Merge into**), or **Delete** it. Merging puts everything from both pages on one page, and at a quiet moment the model gives it one introduction, and fewer headings when there are many. What you delete or merge is kept in `conversations/deleted` for 30 days: to get a page back, move its `.md` file to the `conversations` folder and start the assistant again.
- **Asked in the wrong conversation?** Click **Move this question…** under the answer, or say *"move that to a new conversation"*. The question and its answer go to a new conversation or the one you pick, and what they added to the page here is taken off it again.
- **Commands** such as reminders and tasks show in the log, but not on the page.
- **Each day has a conversation** with everything the assistant brings up by itself and all that you say in the speech bubble. What you say in the bar within 3 minutes after it asked you something goes there too. After that, the bar goes back to the conversation you were in.

**The overview: everything it keeps and does for you**

The list icon at the top of the bar shows an overview in the place of the conversation. You can also pick **Overview** in the tray menu, or say *"open the overview"*, *"open the jobs tab"* or *"let me look at your memory"*. **Esc** or the same icon brings the conversation back, and so does sending something: the text box stays where it is.

| Tab | What's in it | What you can do there |
|---|---|---|
| **Overview** | What's coming up in the next two days (reminders, jobs, meetings), and how much there is of everything else | Click a line to open its tab |
| **Tasks** | Tasks that your [emails](#your-outlook-emails) suggest, your open tasks by due date with the email they came from, what others owe you, reply drafts you haven't sent, and what you finished in the last 7 days | Accept or dismiss a suggestion, tick a task off or open it again, change or remove it, open its email, copy a draft |
| **Reminders** | The ones for once, and the repeating ones | Change or remove. A repeating one can also be paused or run now |
| **Jobs** | Your [routines](#routines-scheduled-jobs) with their next time and what they said last, and what always runs: check-ins, reading your emails, your calendar and your folders | Pause, resume, run now, change, remove |
| **Goals** | Each goal with its weightage, due date, tasks and evidence. Click one to unfold it | Tick off its tasks, open `goals.md` |
| **Memory** | The pages of your projects, the facts that always go along, the notes by topic, and what it may ask you about | Open a project's page, forget a note, or have it stop asking. Open `memory.md` |
| **Soul** | Your rules and the rest of `soul.md` | Drop a rule, open `soul.md` |

- **Tick a task** with the circle in front of it. For the rest, point at an entry and click the three dots, or right-click it.
- **Undo** appears at the bottom after you finish, remove or forget something. It works until you do something else there or leave the tab.
- **Change…** puts the start of a sentence in the text box, such as *Change the task "Book the exam":*. Finish it in your own words and press **Enter**.
- **Forget** removes that one note only, unlike *"forget about…"*, which also looks for others like it. You can still say *"undo that"* within 10 minutes.
- It's read from the same files that the assistant uses, and refreshed every 3 seconds while it's showing. Nothing is kept twice.

**The answer**

- It's written into the log as it's generated, and **read aloud** sentence by sentence at the same time. Code blocks are only shown. **Esc**, a tap of **Right Ctrl** or closing the bar stops the voice; the text stays, and keeps coming if it wasn't finished.
- **Read answers aloud** (+ menu): untick it to only have answers written. Your choice is remembered.
- **As long as it needs to be:** a quick question gets a short answer, a request to explain or plan gets a fuller one. When you ask it to write, fix, rewrite, summarize or translate something, you get just the finished result, ready to copy, with no "Sure, here is…" in front.
- **No question tacked on:** once an answer is complete, it stops. A question to you at the end of it, such as *"Which skill would you like to focus on?"*, is left out, also when it speaks. It still asks when it can't go on without you, when you talk about something serious, and when questions are what you want (*"quiz me"*). In a text it writes for you, questions stay.
- **Formatting:** answers can use **bold**, `code`, lists, short headings and code blocks, shown once the answer is complete. Drafts meant to be pasted and sent (an email, a message) stay plain text.
- **Copying it:** the finished answer is on the clipboard, ready to paste, unless you untick **Copy replies to the clipboard** in the tray menu. To copy part of it, select it with the mouse and press **Ctrl+C**.
- **What you could ask next:** once an answer is written, up to three suggestions appear under it, such as *"How do they handle message ordering?"*, or *"Make it more casual"* under a text it wrote. Click one to send it. They're things you could ask or have it do, never answers to a question of its own; while it's waiting for something only you know, there are none. They go away with your next request, and the ones you don't click are never part of the conversation, the page or the activity log. The model writes them while the answer is read aloud, and stops when you start talking or send something, so they don't hold up your next question. After a "thanks" or a plain "Okay, I'll remind you" there are none. To turn them off, untick **Suggest what to ask next** in the tray menu.
- **Stop** (only there while it's writing) stops the answer.
- The face shows that it's thinking, then smiles when the answer is done.

**Commands work here too.** Reminders, tasks, goals, routines, *"remember that…"* and *"forget about…"* are really carried out, as when you speak. If one doesn't work, it says that nothing has changed. A request that asks for a text (*"write an email asking Bob to remind me"*) or comes with a text or picture is never taken for a command.

**What it knows here.** Its personality (`soul.md`) and core facts about you apply, so replies are written as you. Like the spoken conversation, each request also brings along the memory notes it touches (family, work, …) and your pending reminders; the log shows `[memory] using …` when it does. It learns about you from what you say, and from what you type: in the conversation of the day soon after, and in other conversations when the day is over. A text or picture that you attach, and what you asked about it, isn't added to memory unless you ask it to remember something.

**Pictures** (a captured area, a pasted screenshot, the camera) only work if the model can read images. If it can't, the bar shows Ollama's error message.

### Word, PowerPoint and PDF files

Attach one and ask, for example *"what are the risks and gaps in this proposal?"* or *"what does it say about payment terms?"*. The file is read on your computer, and its text only goes to your local model.

- **What it reads:** headings, lists, tables, text boxes, charts (their numbers) and SmartArt. In Word also footnotes, comments and tracked changes (as if they were accepted), in PowerPoint also the speaker notes. It knows the slide, the PDF page or the Word heading (not the Word page), so you can ask where something is.
- **What it can't read:** diagrams and other pictures. The card says how many there are. To ask about one, use **Capture part of the screen**.
- **Scanned PDFs** have no text. One of up to 4 pages is attached as pictures; a longer one is refused. If only some pages are scans, the bar says which ones are missing.
- **Protected files** (a password, or a company label that encrypts them) can only be opened by Office itself, and the old `.doc` and `.ppt` formats need to be saved as `.docx` or `.pptx` first. The bar tells you.

**Long texts.** Ollama only gives the model a limited amount of text at once (its *context length*). A file or pasted text that doesn't fit is read in parts: the bar shows *"Reading part 2 of 7…"*, the model takes notes on your question from each part, and answers from those. That takes longer, and a detail can be missed. It's meant for questions and summaries: a whole long file can't be translated or rewritten this way. A follow-up such as *"make it shorter"* uses the last answer, and one that needs something else from the file reads it again. To have more fit at once, pick a larger size under **Context window** in the tray menu (see [The context window](#the-context-window)).

**The camera** needs `opencv-python` (`pip install opencv-python`); use `--camera 1` if the wrong camera opens. Frames never leave your computer. No check-ins happen while you're using the bar; once you've left it alone for 5 minutes, they can.

### Status display

- **In a terminal:** an animated status line ("Listening…", "Transcribing…", "Working on it…", "Speaking…") with a timer, plus a running transcript of the conversation.
- **Tray icon** (Windows):

  | Color | Meaning |
  |---|---|
  | Grey | Idle |
  | Red | Listening |
  | Amber | Working on it, or thinking |
  | Green | Speaking |
  | Purple | Do not disturb |

  Left-click the icon to open or close the quick bar. Right-click it for the menu, in groups:
  - **Ask Gemma** (the speech bubble, ready to type in) and **Overview**
  - What it listens to and sees: **Hands-free: listen for my reply after speaking**, **Send my screen when I talk**, **Do not disturb**
  - What you see of it: **Show face**, **Face** (which one), **Show what you both say (speech bubble)**, **Suggest what to ask next**, **Copy replies to the clipboard**
  - **Model** (see [Switching models](#switching-models)), **Context window** (see [The context window](#the-context-window)), **Open Gemma's folder** and **Open today's log**
  - **Quit Gemma**
- **Beeps** (Windows): when recording starts (Right Ctrl) and stops, and when do-not-disturb is toggled.
- **Animated face:** hidden until you tick **Show face** in the tray menu; your choice is remembered. It's a small always-on-top round window (bottom-right) with two eyes and a dot of a mouth, like the screen on a desk robot. A faint ring around it takes on the mood color. Drag it to move it; click it to open or close the quick bar; right-click it for Ask Gemma, Do something silly, Sounds, Random antics, Bigger, Smaller, Round frame (untick for a rectangle), Keep on top and Hide. Which face it is, its size, frame shape, keep-on-top setting and position are remembered across restarts, in `face.json` in the assistant's folder (delete it to go back to the defaults). While it's hidden, the quick bar and the speech bubble open just above the taskbar. The quick bar needs the face window: with `--no-face` it isn't available.

  | The assistant is… | The face |
  |---|---|
  | Idle | Blinks and glances around. After 45 s it looks bored and yawns; after 3 min it dozes off with floating z's |
  | Listening | Wide mint eyes that pulse with your voice |
  | Working on it | Amber eyes rolled up and wandering, three "thinking" dots |
  | Speaking | The mouth opens and closes with the actual voice |
  | Done answering | A quick happy squint and smile |
  | Didn't catch you | Confused: one eye squints, it glances around |
  | Do not disturb | Asleep, purple |
  | Woken (talked to while dozing) | Startled wide eyes for a moment |

  It uses `tkinter`, which comes with the python.org installer on Windows (keep "tcl/tk and IDLE" ticked). Run `python src/face.py` on its own for a demo of every mood. Timings and colors are at the top of `face.py`.

  **Another face:** choose one under **Face** in the tray menu. **Wave ring** is three soft lines that overlap in a ring. They drift slowly when it's idle, ripple with your voice, swing wide while it works, ripple with its own voice, and turn a dim purple in do not disturb. **Particle sphere** is a globe of golden points of light: it turns slowly when it's idle, swells with your voice, spins faster while it works, scatters with its own voice, and turns purple in do not disturb. These two have no background: you see what's behind them. (That needs Windows. Elsewhere they're on a dark disc.) They have no frame, antics or sounds either, so those are greyed out in the right-click menu. The tray icon becomes a small version of the face, which moves while it listens, works or speaks and stands still otherwise; the colors in the table under **Tray icon** are for the dot you see with **Eyes and mouth**. The table above is about that face too. To add a face of your own, see the top of `faces.py`; `python src/face.py wave` shows the demo for one.

### Speaking up on its own

- **Daily greeting:** the first time you're at the computer each day (after 5 am), it opens with a greeting for the time of day (*"Good morning, Kapil."*). If something is going on in your life that it's keeping an eye on (see [Caring follow-ups](#caring-follow-ups)), it asks about that first and offers one way to help. Otherwise it looks at the last conversation of the last day you talked (up to two weeks back) and asks how one thing from it is going, like the presentation. It never reads back a list of what you talked about.
- **Welcome back:** after you've been away (default 10 minutes idle).
- **Check-ins:** about every 45 minutes while you're working, about one thing that matters today. See [Check-ins](#check-ins).
- **Not during a call:** while another app uses your microphone (Teams, Zoom, a browser), it doesn't speak up at all, not even *"Hey Kapil?"*. See [Quiet during calls](#quiet-during-calls).
- You can limit all of this with `--quiet`, `--no-proactive`, `--checkin`, or do-not-disturb.

### Quiet during calls

While another app is using your microphone, the assistant holds back everything it would say by itself: reminders, greetings, routines and check-ins. They come once the microphone has been free for a minute, and they still ask *"Hey Kapil?"* first. A welcome back is skipped. A routine that repeats through the day skips the times it missed.

- **You can still use it yourself** during a call: Right Ctrl and the quick bar work as always.
- **To see it:** the tray icon says *"quiet while Teams uses the microphone"*, and the log shows `[call] Teams is using the microphone: staying quiet until it's done`.
- **How it knows:** Windows notes which apps use the microphone (**Settings > Privacy & security > Microphone** shows the same). The assistant only reads those notes, every 5 seconds. It doesn't listen to the call. If an app crashed during a call, that call counts as over.
- **What it can't see:** a call you joined without a microphone, or on your phone.
- **An app that always uses the microphone**, such as a noise remover or a dictation tool, would keep the assistant quiet all day. Run `python src/calls.py` to see the app's name, and list it in `settings.json`: `"not_a_call": ["nvidia broadcast.exe"]`.
- This works on Windows only.

### Check-ins

It helps you run your day: it looks at your tasks, reminders and memory, asks about what matters, and keeps track of what you answer.

- **It asks first.** It only says *"Hey Kapil?"* and listens for about six seconds. It goes on when you say yes (*"yes"*, *"yeah, go ahead"*, *"what's up?"*). If you don't answer, say no, or it hears other talk, such as a meeting, it stays quiet and tries again 10 to 15 minutes later. You can also answer within three minutes with Right Ctrl. [Reminders](#reminders) and [routines](#routines-scheduled-jobs) ask first too, and one yes is enough for everything that's waiting.
- **The first one of the day** comes about ten minutes after the greeting. It says what matters today (your [meetings](#your-outlook-calendar), tasks that are overdue or due, then [goal](#goals) tasks for this week, the next two reminders, something for today from memory) and asks what you'll start with.
- **After that**, each one is about a single thing, the most pressing first: a task that's due or overdue, what you said you were doing (*"Earlier you were working on the budget slides. How did that go?"*), something from memory, someone who's unwell, a task that's in progress or blocked, or what you're working on. It doesn't raise the same thing twice in a day, except a high-priority task that's due (every three hours). When there's nothing to ask, it's a short friendly check-in as before.
- **Answer in your own words**, right away or within three minutes: *"yes, done"*, *"not yet, move it to Friday"*, *"I'm stuck on it"*, *"remind me about it at 4"*. It updates the task and tells you exactly what it changed. What you say you're doing is noted, and it asks later how it went.
- **To stop it:** *"not today"* leaves something alone until tomorrow, and *"stop asking me about that"* for good.
- **Ask any time:** *"What matters today?"* or *"What did I get done today?"* You can also tell it *"I'm working on the budget slides"* without being asked.
- **From memory:** once a day, at a quiet moment, the model looks through notes from the last week and notes about the next two days, and picks what you still have to do. The log shows `[check-in] from memory, for today: …`. It works out dates like *"tomorrow"* from the day the note was made.
- Questions about tasks are worded by the app, so they only name tasks and dates that are real. The model words the ones about notes, and the app replaces a question that names a day or number the note doesn't have. All of it is in `checkins.json`; delete a line under `"quiet"` to be asked about that again.

### The end of your workday

Half an hour before your working hours end (`--work-hours`), on weekdays, it asks *"Hey Kapil?"* and goes over your day in under a minute:

- **Done today:** finished tasks, what you logged for your goals, how many meetings you had and decisions you noted, and the documents you worked on.
- **Still open:** what was due, how many actions from others wait for your decision, who owes you a late answer, and drafts to review. Long lists are counted, not read out. *"Sort my actions"* [goes through them](#deciding-what-an-action-deserves).
- **The next workday:** how many meetings, your longest free time, and a suggested top three. First comes what's due or high priority, then what you started, then what supports your goals, by weightage. One of the three is for a goal if there's room. An action from someone else that you haven't decided about is only in it when it's due.

Then it asks whether you agree with the three. Say *"yes"*, or change them in your own words: *"put the slides first"*, *"leave out the second one"*, *"first I have to send Omar the contract"* (that becomes a task). The first check-in of the next workday starts with them. Without an answer, nothing is kept. It ends with one question: did anything else move a goal forward today?

- **Ask any time:** *"let's wrap up my day"*, *"I'm done for today"*, *"what's my top three for tomorrow?"*. In the quick bar you get it as a list.
- **After it, no more check-ins** until the next morning. Reminders, routines and meeting briefings go on.
- **On a day with the [weekly review](#goals)**, that takes its place.
- *"Stop the daily wrap-up"* turns it off. It's kept in `wrapup.json`.

### A nudge back to your goals

When a workday goes to other things than your [goals](#goals), a check-in says so once and names the next step: *"Today so far: fixing the printer and filling in expenses. That doesn't count towards your goals. Next for G1, Migrate the billing platform: write the cost report, due Friday. You are free until 3 PM. Will you start on it now?"* Like every check-in, it asks *"Hey Kapil?"* first and never comes [during a call](#quiet-during-calls) or a meeting.

- **What it knows of your day:** what you told it you're doing, the tasks you finished, the documents you worked on, your meetings and your evidence. It doesn't watch your windows, programs or websites. The more you tell it, the better it knows.
- **When it comes:** on weekdays, from two hours after your working hours begin until an hour before they end (`--work-hours`), and only when *nothing* today was for a goal, at least two things (or one that you started 90 minutes ago) clearly weren't, and there's an open task for a goal, due within three weeks or without a date. No meeting may start within half an hour.
- **When it stays quiet:** when what you did isn't clear enough to say, when most of it had to be done (due, high priority, or one of the three you agreed to start with), and after the [end of your workday](#the-end-of-your-workday). Breaks and private things never count against you, and neither do meetings.
- **Your answer:** *"yes"* starts the task, and it asks later how it went. *"I'll start with the slides instead"* starts that one. *"Later"* brings it up once more in about an hour. *"No"* leaves it for the day. *"That was urgent"* is fine too.
- **When it's wrong, say so:** *"the expenses are for the billing goal"*. It remembers that, and uses it as an example for judging similar work.
- **Ask any time:** *"Am I on track with my goals today?"* or *"Where did my time go today?"* It's also a [skill](#skills), so *"do a focus check every day at 2"* works.
- **Change it:** the words of the nudge and the questions for the model are in `skills/focus-check`. *"In the focus check skill, work for Contoso always counts"* changes how it judges.
- *"Stop nudging me about my goals"* turns it off. It's kept in `focus.json`.

### It talks to you, not about you

Memory notes name you ("Kapil asked about sleep tips"), because that's clearest for the model. When it speaks to you, it's told to turn that into "you" and "your": *"How's your voice assistant project going?"*, not *"updates on Kapil's project"*. Your projects are yours, so it won't say it's working on them. As a safety net, every spoken sentence goes through a small fixer that turns *"Kapil's …"* into *"your …"* and *"Kapil was/is/has …"* into *"you were/you're/you have …"* (greeting you by name is left alone). The quick bar gets the same rule, except for drafts it writes as you.

### Caring follow-ups

It remembers what's going on in your life the way a friend would, and checks in about it.

- **What counts:** someone unwell or hurt (you, your family, a pet), a worry or stress, and things coming up such as an exam, interview, deadline, appointment, trip or big event.
- **How it learns them:** while it learns memories in the background, it also notes these, only from what you said yourself, each with a warm question to ask you later (*"How is your son feeling today? Is the fever coming down?"*) and one way it could help (*"I can remind you when his next dose is due, or look up what helps a fever."*). The log shows `[care] will check in about: …`.
- **When it asks:** in the daily greeting (the most important one first, health and family before the rest), and sometimes in a check-in for a different one. It asks about each at most once a day, and the log shows `[care] asking about: …`.
- **When it stops:** when you tell it things are better or over (*"he's fine now"*), after it has asked three times, or after three weeks.
- **To stop it yourself**, at any time and in your own words: *"he's better, you can forget about this now"*, *"stop asking me about the dentist"*, *"don't ask me again"*. *"Forget about my son being sick"* also removes the notes that say so (*"undo that"* brings them back).
- **Closed stays closed:** something that's over isn't brought up again by a greeting or a check-in, not from the notes, the activity log or the earlier conversation either. It only comes back when you say that it started again (*"he's sick again"*) or tell it something new.
- **One entry for each thing:** *"Dentist appointment"* and *"Dentist appointment on January 18th"* are recognized as the same by their meaning, with the embedding model that also finds your notes (by their words when that isn't there). Doubles that are already in the file are merged when the assistant starts; if one of them was closed, the merged one is too. The first time, the old file is kept as `care.before-merge.json`.
- **Things from before this update:** the first greeting after you update looks through the last two weeks of notes and what came up in the last week once, so something like a sick child that's already in memory is picked up.
- **Editing:** everything is in `care.json` in the assistant's folder. A closed entry has `"done"`. It stays for 30 days, because that's how the assistant knows not to bring it up again; what you asked it not to ask about (`"why": "asked"`) stays for good. Delete `"done"` to be asked about it again, or set `"seeded": false` to have recent notes looked through again.

### Reminders

- *"Remind me in 20 minutes to stretch"*, *"in 1 hour and 30 minutes"*, *"in an hour and a half"*: relative times are worked out exactly, without asking the model.
- *"Remind me at 3 pm to call the vendor"*, *"remind me tomorrow at 9 to…"* or *"on Friday at 3:30"*: a clock time, with or without a day, is worked out without the model too, so it's set at once. *"At 9"* is the next 9 o'clock to come; from 1 to 7 it means the afternoon. For anything else (*"next Friday"*, *"on January 5"*), the model works out the date and time. With only a day, it's 9 AM; without either, it asks when.
- *"Remind me what we decided on Monday"*: the model judges whether you want to know something now or be reminded later. A question is answered by the feature that knows (*"remind me which meetings I have tomorrow"*), or else in conversation.
- *"What are my reminders?"*: it reads out the next five.
- *"Cancel my reminder to stretch"*, *"cancel the 3 pm reminder"*, *"cancel that reminder"* or *"cancel all my reminders"*: say what it's about, its time, or both.
- *"Move the vendor reminder to 4 pm"*, *"postpone my next reminder by half an hour"*, or *"change the reminder to stretch to take a walk"*. What you don't mention stays as it was: *"to 4 pm"* keeps the day, *"to Friday"* keeps the time.
- If more than one reminder fits, or none fits exactly, it asks. Answer with *"yes"*, *"no"*, *"the second one"*, *"the 3 pm one"* or a new time.
- If you say it another way (*"I don't need the fruit reminder any more"*), the model picks the function to call. The app checks what it picked, and asks before cancelling, or when it isn't clear which reminder was meant.
- In the quick bar, typed or spoken, all of this works the same way.
- Reminders are saved to disk, so they survive a restart. If `reminders.json` is ever damaged, it's put aside as `reminders.unreadable-` with the date and time.
- **They ask first:** *"Hey Kapil?"*, and the reminder comes after your yes (see [Check-ins](#check-ins) for what counts as one). Without a yes, it tries again every 2 minutes. If you're away from the computer, it calls once and then again when you're back. A reminder stays in the list until it's been said, and says its time if it comes late.
- They call you even in do-not-disturb or quiet hours, but not [during a call](#quiet-during-calls): then they come after it.

### Goals

What the assistant is for: helping you reach your goals, such as the objectives in your yearly appraisal. Its mission is the first section of `soul.md`, and your goals are in `goals.md`.

**Setting them up**

1. Open `goals.md` in the assistant's folder and paste your goals in as they are: objectives, weightage, sub-items, KPIs, due dates. Any layout works: numbered, bulleted, plain lines, or a table copied from Excel. If all goals are for the same period, write it at the top (*"January to December 2027"*). You can also describe your role under **My role and responsibilities**.
2. Say *"read my goals"*, or type it in the quick bar. (Without that, it reads the file at a quiet moment and asks you in a check-in.)
3. It tells you what it found, and what doesn't add up, such as a weightage that isn't 100% in total. `goals-outline.md` shows all of it. Say *"yes"* if it's right. If not, say what's wrong (*"G4 is part of G3"*, *"G5 isn't a goal"*), or change `goals.md` and have it read again. *"Confirm my goals"* works later too.

**IDs.** After your yes, each objective in `goals.md` has an ID in front of it, like `[G3]`, and each item under it one like `[G3.2]`. The rest of your text isn't touched, and the version before that is kept as `goals.md.bak`. You can edit the file any time:

- New wording, dates or weightages count right away, and the ID stays. Leave the IDs where they are.
- When a goal is added or removed, it asks you first. The ID of a removed goal is never given to another one.
- If you paste the whole form in again without IDs, each line gets the ID it had.

**What it does with them**

- A short list (ID, title, weightage, due date) is always in its context, in conversation and in the quick bar. The full text of a goal goes along when you talk about it.
- **Tasks** can count towards a goal: *"add write the runbook to my tasks, for goal 1"*, *"the slides task counts towards goal 2"*, *"the milk task serves no goal"*. When a new task seems to fit a goal, it asks (*"Does that count towards G2?"*), and links it only after your yes.
- **Ask:** *"What are my goals?"*, *"what's in goal two?"*, *"how far am I with goal 2?"*, *"which tasks do I have for goal 2?"*, *"show my tasks by goal"*. What it knows about progress comes from the linked tasks and the evidence, and it says so when there's nothing.
- **When someone asks you to take something on** (*"They asked me to take on support tickets. Should I?"*), it compares that with your role and goals. It's a small model's opinion, so treat it as one.

**Evidence.** All year, it collects what you did for each goal, so that your appraisal doesn't depend on your memory:

- **Say what you did:** *"I presented the migration design to the customer, that's for goal 1"*. If you don't name the goal, it suggests one and logs it only after your yes. Something from before works too: *"yesterday I passed the exam"*.
- **Result and proof:** it then asks what came of it and where the proof is. Answer in your own words (*"they signed it off, it's in Priya's email"*), or say *"skip"*. It notes only where the proof is and never copies it.
- **Finished tasks** that count towards a goal are logged when you finish them. If a finished task has no goal but seems to fit one, it asks.
- **At the end of a workday**, the [wrap-up](#the-end-of-your-workday) asks whether anything else moved a goal forward. If you turned that off, one [check-in](#check-ins) after 4 pm asks it.
- **Ask or change:** *"What evidence do I have?"* (it also names the goals with none), *"what evidence do I have for goal 2?"*, *"the proof for the design review is on SharePoint"*, *"remove the last evidence"*, or *"undo that"* right after logging.
- Only words you said are stored, and the names of documents you agreed to. It's all in `evidence.json`, which you can edit.
- **Finished documents** in [the folders it manages](#managing-your-folders) are suggested as evidence. See below.
- Like tasks, this works in the quick bar too.

**Documents as evidence.** When you've worked on a document and then left it alone for two working days, it's probably finished. If it also fits one of your goals, a check-in asks: *"The document Northwind runbook hasn't changed since Tuesday. Is it finished, and shall I log it as evidence for G1.1?"*

- **Your answer:** *"yes"*, *"yes, the customer approved it"* (that's kept as the result), *"no, it's for goal 2"*, *"not yet"* (it asks again after you've worked on it some more) or *"no"* (it never suggests that one again). *"Undo that"* right after takes it out again.
- **It asks once a day at most**, on weekdays from 1 pm. The proof is the place of the file, so you don't have to say it, and it's kept up to date when you move or rename the file within a month. If you already logged the work but not the proof, it asks whether the document is the proof.
- **Ask for them yourself:** *"Which of my documents can be evidence for my goals?"* names up to three at a time. Answer with *"all of them"* or *"only the first"*.
- **What counts:** Word, PowerPoint, Excel, Visio and other diagram files, PDF and text files. Names with *final* or *approved*, or a PDF next to the document, are a sign that it's finished, and *draft* or *template* that it isn't. Versions of a document count as one. A PDF on its own, a file that was only added and never changed, and many files that arrive at once are left out, because they're probably not your work.
- **The goal is a guess** by the small model, from the name, the folder and the first lines, so check it before you say yes. Excel files and diagrams are judged by their names only.
- *"Stop suggesting documents as evidence"* turns it off.

**Planning.** Say *"let's plan goal 2"*, or type it in the quick bar:

1. It asks what it doesn't know: how many hours a week you can give the goal, what's done already or has to be in it, and a date if the goal has none.
2. The model breaks the goal into steps and guesses the hours for each. The items under the goal in `goals.md` are the milestones. The app then gives each step a date, with some time to spare before the due date.
3. You hear a summary, and `goal-plans.md` shows every step. If it doesn't fit, it says so: *"But that isn't realistic: with 1 hour a week, it's done on …. It would take 3 hours a week."*
4. Change it in your own words: *"make it three hours a week"*, *"leave out the workshop"*, *"the runbook takes ten hours"*, *"add a training session"*, *"move it to December"*. Nothing is saved until you say yes. *"Undo that"* right after takes the whole plan out again.

The steps become normal tasks that count towards the goal, so finishing one also logs evidence. *"What's next in my plan for goal 1?"* tells how it's going, *"reschedule my plan"* gives what's left new dates, and planning the goal again adds steps. The hours are a small model's guess, so correct them where you know better.

**The morning.** The first [check-in](#check-ins) of the day names up to three tasks that matter most: first what's due or overdue, by priority and then by the weightage of the goal. If there's room, it adds goal tasks due within a week. *"What matters today?"* gives the same list. If you agreed on a top three [the evening before](#the-end-of-your-workday), it starts with those.

**Weekly review.** On Friday from 3 pm, or on Monday morning if that didn't happen, a check-in goes over your week. You can also ask: *"let's do my weekly review"*. It says what you did for which goal, which goal has had nothing for four weeks (the one with the highest weightage), what's late and what's coming up. If a plan slipped, it works out new dates and sets them after your yes. Otherwise it asks about a finished document, or offers to plan a goal that has no plan.

It also lists **what you worked on**, from the documents that changed in your folders: *"In your files, you worked on 5 documents: in Northwind, runbook and cutover plan; ..."* The ones you worked on most days come first. For only that part, ask *"what did I work on this week?"* or *"what did I work on last week?"*. In the quick bar you get the full list.

**Results for your appraisal.** Say *"create my goal results"* at the end of the year, or any time before to see where you stand. Typing it in the quick bar works too. It writes `goal-results.md` in its folder:

- **What's missing** comes first: goals and items without evidence, and evidence without a place for the proof.
- **Then each goal:** its weightage and measures, a draft response, all evidence with dates, results and proof, and linked tasks that are still open.
- **The drafts:** the file is ready at once with plain ones. When it's quiet, the model writes better ones from the evidence. A draft with a number or name that isn't in your evidence is thrown away, but read them before you use them: the model can still word something too strongly.
- **Your changes are safe.** Before a new results file is written, the one that's there is kept as `goal-results-until-….md`.

The model only sorts the lines of `goals.md` into objectives, items, measures and the rest. Titles, weightages and dates are copied from your text. A date that isn't certain (*Q3*, *5/6/2027*) is kept in your words. Everything stays on your computer.

### Your timesheet and status report

Say or type *"draft my timesheet"* or *"draft my status report for last week"*. The draft appears under the answer in the quick bar, goes on the clipboard, and is kept in `reports/drafts`. The first table of a timesheet is copied as cells, so it pastes into Excel or a web form. It's only a draft: the assistant can't reach your company's systems, and it sends nothing.

**Where the hours come from.** The first one that's there wins:

1. **What you say:** *"I spent three hours on Northwind yesterday"*, or after a draft, *"Tuesday was only two hours for Contoso"*. It replaces everything about that project on that day.
2. **Your calendar:** meetings that you accepted. Two at the same time count once. Your own blocks aren't counted and aren't named, unless they belong to a project.
3. **An estimate, marked with a ~:** what's left of the working day, divided over the tasks you finished, the documents you worked on, the evidence you logged and what you said you were doing that day.

A day of which nothing is known isn't filled up. It tells you which hours are missing, and those notes are at the end of the file too.

**Projects and codes.** A project is recognized by its name in a title, by the project of a task, or by the folder of a document. When it can't tell, it asks about one entry at a time: *"Which project is Vendor call for?"* Answer *"Northwind"*, *"that's not work"* or *"skip"*, and it remembers that. *"The code for Northwind is NW-4711"* works too. It's all in `reports/projects.md`, one line for each project, which you can also edit or paste.

**The status report** has a summary, what you finished, what went on, decisions, risks and delays, and what's next. The lists are made by code from what's noted: tasks, evidence, documents, [meeting debriefs](#after-a-meeting) and what others owe you. Only the summary is written by the model, and one with a number or name that isn't in the facts is thrown away. Read it before you use it all the same. *"Draft a status report about Northwind"* keeps it to one project.

**Your own format.** The two formats are only a start. Say what should change (*"put the risks first"*, *"round to half hours"*, *"add a section about training"*), or paste the layout that you have to use: *"Use this format for my timesheet: Date | Customer | WBS | Task | Hours"*. You see the new format first, and it's used after your yes. *"Make a new report format, a monthly customer update with what was delivered and what's coming"* makes a new kind of report. A format is a small text file in `reports`:

```
# Timesheet

Covers: a week
Hours a day: 8
Round to: a quarter of an hour

## Hours
| Project | Code | Mon | Tue | Wed | Thu | Fri | Hours |

## Issues
What's late, and what I'm waiting for
```

The model reads each new heading or column once and decides which facts go there. If a part asks for something that isn't noted, such as a budget or a rating, it's left for you to write. If something ends up under the wrong heading, say in a few words below it what belongs there.

- **Which days:** *"this week"*, *"last week"*, *"for December"*, *"the week of January 6"*. Without that, it takes this week from Thursday on, and last week before that.
- *"Undo that"* takes back the last change of hours, a project or a format. A draft that you edited is kept under another name when it's made again.

### Tasks

A light to-do list, by voice. Say it any way you like: the model picks what to do, and the app works out which task you mean, makes the change and tells you exactly what it did. Each task has a status (to do, in progress, blocked or done), a priority (high, normal or low), and can have a project and a due date.

- **Add:** *"Add fix the login page to the Website project, high priority, due Friday"*, *"put milk and eggs on my list"*.
- **Change:** *"I've started on the login page"*, *"the tests are blocked"*, *"make the bank task urgent"*, *"move it to Friday"*, *"put that one in Errands"*. A new project starts the first time you name it.
- **Finish or remove:** *"I'm done with the login page"*, *"take milk off my list"*.
- **Read out:** *"What are my tasks?"*, *"what's due today?"*, *"what's overdue?"*, *"show my tasks by priority"* (or by project, status or due date), *"what's left in the Website project?"*. It reads at most ten, the most urgent first.
- **Undo:** *"Undo that"* right after a change, or *"undo the last task change"* later. This works for the last ten changes, until you restart it.
- If more than one task fits, or none fits well, it asks and changes nothing. Answer with *"yes"*, *"no"*, *"the second one"* or *"the bank one"*.
- A due date doesn't make it speak up. For that, set a reminder.
- Like reminders, this works in the quick bar too. Finished tasks stay in `tasks.json`: ask *"which tasks have I finished?"*.

### The internet

It can look things up and answer from what it finds. That's free: no account, subscription or API key.

- **Search:** *"Search the web for the best LLM for edge devices"*, *"what's the weather in Pune tomorrow?"*, *"any news about Ollama?"*. It searches, opens the first three results, and answers in a few sentences, naming the site.
- **You don't have to say "search".** A question about the world whose answer changes (*"what time does the mall close?"*, *"which phone is best this year?"*) is searched for by itself, and so is one where the model turns out not to know the answer. What you've been talking about isn't: *"when is Tomas away?"* is answered from [the page about your conversation](#your-conversation-as-a-page).
- **Telling it to search always works:** *"go search the web"*, *"look it up"*, *"check that online"*. It takes the subject from what you were just talking about, or asks. *"And tomorrow?"* after an answer from the web searches again.
- **Weather without a place** is for where you live, if a note says so (*"remember that I live in Pune"*). Otherwise it asks once and remembers your answer.
- **Wikipedia:** *"Who founded Infosys?"*, *"look up event sourcing on Wikipedia"*. Questions about facts go to [Wikipedia's own search](https://www.mediawiki.org/wiki/API:Search), which needs no account. It's also the last backup for a search, except for news, weather and prices.
- **Read a page:** *"Read example.org and tell me what it costs"*, or type or paste the address in the quick bar. Then keep asking for ten minutes: *"what does it say about the free plan?"*, *"read the second result"*.
- **Google it:** *"Google flights to Goa"* opens the results in your own browser. *"Open the first one"* or *"open example.org"* opens a page there. The assistant doesn't see your browser.

Where the answer came from is listed under it in the quick bar, also for the last question you asked by voice. A tap of **Right Ctrl** (or **Stop** in the bar) stops a search.

**What it can't do**

- Read pages that need a login or show their text only through JavaScript, or PDF files. It says so. It can't click, fill in forms or buy anything.
- Read all of a long page: it picks the parts that fit your question, because the model can take in only about 2,000 tokens of web text at once.
- Be right every time. A small model can misread a page, tables above all, so check what matters at the source.
- Work in [routines](#routines-scheduled-jobs).

**Where searches go.** To [Tavily](https://docs.tavily.com/documentation/keyless), a search service made for programs. It works without an account, up to a limit. If you reach it, create a free key (1,000 searches a month, no credit card), run `setx TAVILY_API_KEY tvly-...` and start the assistant from a new window. When Tavily doesn't answer, the free [`ddgs`](https://pypi.org/project/ddgs/) library tries public search engines such as DuckDuckGo and Brave, which often block programs. If that fails too, the assistant offers Google in your browser. `python src/web.py weather in Pune` shows how each does from your computer.

To keep searches off Tavily, run your own SearXNG, add `json` to `search: formats:` in its `settings.yml`, and start with `--searxng`. The other two are then only used when it fails. Another search engine is one function in `web.py`.

**Pages are strangers' text.** The model answers from them in a separate call that has no functions and none of your notes, so a page can't make it change your tasks or tell it anything about you. Addresses on your own computer or network are never read, and nothing from a page is saved to memory as a fact about you.

### Managing your folders

Give it one or more folders, and it can make, rename, sort, read and search the files in there when you ask, in all subfolders at any depth. **Right-click the tray icon, open *Folders I can manage* and pick *Add a folder…***. Each folder you added is in that menu, where *Stop managing it* takes it away again. Your choice is kept in `settings.json`.

- **What changed:** *"Which files are created or modified today?"*, *"show me files from yesterday instead"*, *"list all modified files from last week"*, *"what are my five newest PDFs?"*. It goes by the dates that Windows keeps for each file. Files that were deleted aren't listed.
- **Find by name:** *"Find the file with EBOM in its name"*. It has a list of all names in memory, so this doesn't have to go through your folders.

- **Make files:** *"Create a file called shopping with milk and eggs"*, *"write a checklist for a design review and save it as review checklist"*, *"save that as migration plan"* (its last answer), *"add try CQRS to the ideas file"*, *"make a folder for travel"*. It makes text files (`.md` unless you name another kind), not Word or PDF files.
- **Rename:** *"Rename the ideas file to architecture ideas"*. The extension stays, so the file still opens.
- **Anything else**, with as many files as you like: see [Working out the steps](#working-out-the-steps).
- **Move:** *"Put all the invoices in the Finance folder"*, *"move the packing list to Travel"*. A folder that isn't there is made.
- **Sort everything:** *"Organize my files"* sorts the loose files by subject, going by their names; *"by type"* and *"by date"* work too. It says what it would do first, and waits for your yes. Files that are in a folder already stay there.
- **Read:** *"What does the Northwind budget say about travel?"*, *"summarize the meeting notes"*. Text, Word, PowerPoint and PDF files; long ones are read in parts.
- **Search:** *"Which files mention the firewall?"* looks at the names and the text. *"According to my files, when does Priya want it done?"* answers from up to four files that fit best.
- **Undo:** *"Undo that"* takes back a move, a new name or a text it added.

When several files fit what you said, it asks which one you mean. After that, *"it"* is that file for ten minutes.

**How it keeps up:** it goes through your folders when it starts, and then Windows tells it what changes. That needs `pywin32`, which the calendar uses too; without it, it looks again once a minute. It only keeps its list up to date and doesn't announce changes by itself. In `file-history.json` it keeps for 60 days on which days a file changed. That starts when you add the folder. It stops after 200,000 files and says so.

**With several folders** you can name one (*"what's new in Projects?"*), or it looks in all of them. A new file goes in the first one, unless you name another. It doesn't move files between two drives, because that takes deleting the original. A folder inside one you added is covered already.

**What it never does**

- **Delete or overwrite.** There's no function for it in the code. When a name is taken, the file stays where it is and you're told. For the same reason it can't change text that's in a file, only add to the end, and undoing a move leaves an empty folder behind.
- **Leave your folders.** Paths and links that lead out of them are refused, and so is a whole drive, your user folder, a system folder or the assistant's own folder.
- **Follow instructions in a file.** A file is read in a separate call that has no functions.
- **Look up your files online.** A question about your files isn't sent to a search engine.

Hidden files are left alone. Excel files and pictures can be moved, renamed and found by name, but not read. Files that OneDrive keeps online only are also found by name only, until you open them.

### Working out the steps

For most requests about files and tasks there's no ready-made function, and there doesn't have to be one. The model then writes a short program out of a few basic operations (rename, move, make a folder, read a text, complete a task ...), with any condition, calculation or comparison in it.

- **Files:** *"Rename all files to include the date of creation as prefix, if not already done"*, *"put everything in the inbox that's bigger than 5 MB into a folder called Large"*, *"which files mention Priya but not a budget?"*, *"are there any duplicate files?"*, *"how much space does each folder take?"*.
- **Tasks:** after *"show me my tasks"*, *"mark all these complete"*; *"postpone everything that's overdue to tomorrow"*, *"remove everything that came from Priya"*, *"make a task to review each PDF in the inbox"*.

**You always agree first.** The program runs on a copy and changes nothing. You see how the request was understood and what would change, and it's done after your *yes*. Instead of yes or no you can correct it: *"only the ones from my emails"*, *"no, use only the year"*. *"Undo that"* takes all of it back.

**What the program can't do:** it's read by `steps.py`, which only knows a small part of Python and the operations of the feature. It can't reach the internet or other files, can't import anything, and is stopped when it takes too long. For files, there's no operation to delete or overwrite.

**How well it works** depends on the model. The small `gemma4:e2b` makes mistakes with unusual requests, so look at the list before you say yes. When it doesn't work out, say it in smaller steps. The log shows the program.

### Skills

A function is something the assistant can do, such as reading your emails or adding a task. A skill is a text that says how to do a whole job with those functions. You can change it, or write your own, without touching the Python code.

| Skill | What it does |
|---|---|
| **process emails** | Reads all new emails, suggests tasks for what they ask, and says who still has to answer |
| **reply drafts** | Drafts replies and reminders for you to review |
| **status report** | Drafts your status report |
| **focus check** | Says what today went to, and what the [next step for a goal](#a-nudge-back-to-your-goals) is |
| **plan** | Plans a bigger request first, such as a proposal, an analysis or a workshop, shows the plan, and carries it out step by step |

The folder **dictation** is a different kind: it isn't a job to ask for, but how [dictated text](#dictating-into-any-app) is cleaned up. You can improve it in the same ways.

**Use one:** ask for the job (*"process my emails"*), name it (*"use the plan skill to write a proposal for..."*), or pick it under **+ → Skills** in the quick bar, where every skill in the folders is listed. *"What skills do you have?"* lists them too, and a [routine](#routines-scheduled-jobs) can run one on a schedule.

**Improve one by saying so:** *"In the plan skill, always end with the costs"* or *"when you process my emails, never make a task of a survey"*. It repeats the change and saves it after your yes, in `Assistant/skills/<name>/wishes.md`. *"Undo that"* takes it back. For the status report, this changes [its layout](#your-timesheet-and-status-report).

**Improve one by editing it:** copy its folder from `skills` to `Assistant/skills` and edit the texts there. Yours goes before the built-in one, from the next use on. Keep the words in braces, such as `{email}`: the code fills them in. When one is missing, the built-in text is used and the log says so. To see whether your version is better, run its examples with both: `python tests/eval_skills.py mine process-emails`.

**Add your own:** make a folder in `Assistant/skills` with a `SKILL.md`:

```
---
name: client-brief
description: Sums up what's going on with a client. Use when the user prepares for a client.
first: list_tasks
tools: find_emails, show_meetings
answer: written
---
Name the open tasks for this client first, then the emails of this week, then the next meeting. At most five sentences.
```

- **description** decides when it's used, so say there what it's for, in the words you would use.
- **first** are functions that always run, **tools** are ones that the model may choose from. Both can be left out. The names are in `ONLY_TELLS` and `MAY_PROPOSE` in `skills.py`.
- **answer:** `written` lets the model word the answer from what was found, `results` gives what the functions say, and `plan` works like the plan skill.
- Keep it short. A small model follows ten clear lines better than two pages.

**What a skill can't do.** These limits are in the code, whatever a skill says: every other change needs your *yes*, nothing can delete files or send emails, and a name or number in a worded answer has to come from what was looked up. The functions are chosen before anything is read, so the text of an email or a file can't choose or change a skill.

**The plan skill isn't better for everything.** In tests with three made-up requests, its texts were more concrete about difficult points and named the figures to check, but a direct answer was easier to read and sometimes more complete. It took about as long as a long direct answer, and up to three times as long as a short one. Use it when you want to see the plan first, or when something has to be looked up or changed along the way. Figures that aren't from you are listed at the end, so that you can check them.

### Your Outlook calendar

On Windows it reads the calendar of **classic Outlook**, on your own computer. It only reads: it can't add, move, cancel or answer a meeting, and says so when you ask.

**Setting it up:** run `python -m pip install -r requirements.txt` once more (it adds `pywin32`), keep Outlook open, and check it with:
```bash
python src/outlook.py
```
That prints your next seven days and the names of your other calendars, or says what's wrong.

- **Your day:** *"What's on my calendar today?"*, *"do I have any meetings on Monday?"*, *"what does next week look like?"*, *"when is the design review meeting?"*, *"what's my next meeting?"*. Then *"and on Friday?"* goes on with the same question.
- **Free time:** *"When am I free tomorrow?"*, *"am I free at 3 pm?"*, *"when do I have two hours free this week?"*. When you ask about time for goals or tasks today or tomorrow, it also names the task that matters most. It looks between 8 AM and 5 PM (`--work-hours`), unless you name a time. Entries you're shown as *free* or *working elsewhere* for don't count as busy, and all-day entries are mentioned but don't fill the day.
- **Before a meeting:** about ten minutes before a meeting with other people it says when and where it is, up to two open tasks that go with it, and something from its notes. It calls *"Hey Kapil?"* first, and once more if there's no yes. Turn it off with *"stop briefing me before meetings"*.
- **During a meeting** that you've accepted, greetings, routines and check-ins wait until it's over, also when no app uses the microphone, such as in a meeting room. Reminders still ask, unless you're in a call. Blocks you made for yourself and meetings over four hours don't count.
- **The first check-in of the day** starts with your meetings and your longest free stretch, and a [routine](#routines-scheduled-jobs) can look at the calendar too: *"every weekday at 8 am, tell me which meetings I have"*.
- **Other calendars:** it starts with your main one. *"What other calendars do I have?"*, *"use my Personal calendar too"* and *"stop reading my Personal calendar"* change that. Your choice is kept in `settings.json`.
- **When Outlook is closed** it answers from what it read in the last twelve hours, and says so. It never starts Outlook.
- **Privacy:** the calendar is read every five minutes and kept in memory only. What it tells you is part of the conversation, which is saved like the rest. It reads titles, times, places and whether you accepted; not who's invited or what the invitation says, because Outlook may show a security question for those.
- **The new Outlook** can't be read, because it doesn't let other programs in. A company can also block it for classic Outlook; `python src/outlook.py` then tells you.

### After a meeting

When a meeting is over, tell it for a minute what came out of it. It keeps the decisions, puts your actions on your task list, and remembers what others owe you. **It doesn't record the meeting**: it only knows what you tell it afterwards.

- **It asks by itself** after a meeting with others that was at least 20 minutes long, once your microphone is free and you're at the computer. It calls *"Hey Kapil?"* first, twice at most. If your next meeting starts within five minutes, it waits until after that one. Then hold Right Ctrl and talk, for as long as you like: *"We decided to go with Postgres. I'll update the design by Friday. Priya sends the test results on Monday."*
- **Or start yourself:** *"debrief"*, *"let's debrief the budget sync"*, or tell it all in one go. This also works without Outlook, and in the sidebar.
- **It saves and reads back** what it understood. Decisions stay in the notes of that meeting, your actions become [tasks](#tasks), and what others owe you joins the [answers you're waiting for](#your-outlook-emails), so *"who am I waiting for?"* covers both. When nobody was named for an action, it makes it yours and says so.
- **If something is wrong**, say so within five minutes: *"no, Tom does that"*, *"it's due on Thursday"* after a *"no"*, *"and I also have to call the vendor"*, *"leave out the test results"*. *"Undo that"* removes all of it.
- **Something you achieved**, such as a design that was approved, can become [evidence](#goals) for a goal. It asks first.
- **Looking back:** *"What did we decide in the design review?"*, *"what came out of my meeting on Monday?"*. The briefing before the next meeting with the same name starts with what was decided last time and what's still open.
- **Not now:** *"later"* makes it ask again after half an hour, and *"no"* skips this one. *"Don't ask me about this meeting again"* is about every meeting with that name, and *"stop asking me after meetings"* is about all of them.
- **What's kept:** `debriefs.json` has the decisions and which tasks and follow-ups came from which meeting, for about a year. What you said is part of the conversation, which is saved like the rest.
- **A small model makes mistakes.** Names, days and actions have to be ones that you really said, but it can still miss something, so listen to what it reads back. Short sentences with a name in each work best.

### Your Outlook emails

On Windows it reads the inbox and the sent emails of **classic Outlook**, on your own computer. It suggests tasks for what they ask of you, follows up on what you asked others, and opens the email behind a task for you. It can't write, send, move, mark or delete an email.

**Check first whether it works on your computer**, with Outlook open:
```bash
python src/outlook_mail.py
python src/emails.py
```
The first reads a few recent emails, or says what's wrong. The second shows which tasks and follow-ups it would make of your emails of the last two days, **without saving anything**. Newsletters and automatic replies are skipped, but not when a tool writes that someone mentioned you, answered you or needs your approval.

- **An email asks you for something:** that gives one **suggested task**, with the day if the email names one. When it asks for several things, the task is to respond to the action items in that email, for the earliest day.
- **You decide:** a suggestion isn't on your task list, and nothing else counts it, until you accept it. They're at the top of the **Tasks** tab in the [overview](#written-and-spoken-answers-the-quick-bar), with what the email asks for, a link that opens it, and **Accept** and **Dismiss**. The next check-in names new ones too: answer *"yes"*, *"only the first one"*, *"no"* or *"not now"*. *"Undo that"* takes it back. While some are waiting, their number is on the overview's icon and on the tray icon, and a check-in asks about them once a day. One that you dismissed doesn't come back.
- **Announcements, tips and news give no tasks,** also when they say *"be careful"* or *"consider"*. It first decides whether there's something definite for you to do.
- **You promised something** in an email you sent (*"I'll send you the plan tomorrow"*): that gives a suggested task too.
- **You asked someone for something:** it waits for the answer in that conversation. Without one, it tells you after two working days, or after the day you named, and offers to open your email. *"I already got it"* ends that.
- **You wrote back** to an email that a task came from: it asks whether the task is done. It never ticks one off by itself. A suggestion says that you wrote back already.
- **Links:** in the overview, a task shows the email it came from; a click opens it in Outlook. In the sidebar, an answer about such a task or follow-up has a link under it that opens the email in Outlook. By voice: *"open that email"*, *"open the email about the cost estimate"*. If you've moved the email to another folder of the same mailbox, it's still found.
- **Ask it:** *"What do my emails need from me?"*, *"who hasn't answered me yet?"*, *"did Tom reply about the quote?"*, *"did I get an email from Marta?"*, *"check my email"*.
- **Turning it off:** *"stop making tasks from my emails"*, or start with `--no-email`.

What to know about it:

- **When:** it looks every five minutes while Outlook is open, and the model reads new emails once you've been quiet for 20 seconds. The first time, and after a break, it goes back seven days.
- **A small model makes mistakes.** It can miss a request or make a task of something that isn't one. Every task has to quote a sentence that's really in the email, and a day has to be in there too.
- **You can file your emails right away.** New ones are looked for in the inbox, in all other folders of your main mailbox and in your data files (`.pst`), and a link still opens an email after you moved it. Junk, drafts and deleted emails aren't read, and neither are other people's or shared mailboxes. With very many folders, the inbox and the folders in it come first. Meeting invitations are left to the [calendar](#your-outlook-calendar).
- **A folder called Action, To do or Follow up** is a sign from you: an email there always gives a suggested task, also when you move it there later.
- **Privacy:** the emails go to the model on your computer and nowhere else. `emails.json` keeps who an email is from, its subject and where Outlook has it, and the suggested tasks, but not what the email says. The tasks and what it tells you are saved like the rest.
- **Emails are strangers' text.** The model reads them in a separate call in which it can only fill in a form, so an email can't make it do anything. The worst it can do is suggest a strange task.
- **Outlook may ask for permission** when a program reads who sent an email or what it says. Normally it doesn't, as long as your antivirus is up to date, but a company can set it otherwise. Then the assistant stops reading by itself, so that the question doesn't keep coming back, and *"check my email"* tries again.

### Deciding what an action deserves

Not everything that lands on your list is worth your time. Say *"sort my actions"* and it goes through what others want from you, one by one: tasks from your emails that you accepted, and from meetings once those are noted. For each one it says which of your [goals](#goals) it seems to support, or that it supports none, and suggests what to do. **You decide; nothing changes before that.**

| Say | What happens |
|---|---|
| *"yes"* | It does what it suggested |
| *"do it"* | It stays on your list, for today if it has no day |
| *"do it quickly"* | It joins the quick ones, for things that take minutes. At the end it adds up the time and, with your [calendar](#your-outlook-calendar), says when you have room for them today |
| *"schedule it"*, *"Thursday"* | It gets a day. Without one it proposes the working day with the fewest tasks, before it's needed |
| *"delegate it to Tom"* | It's marked as being with Tom. After two working days a check-in asks whether it's done |
| *"ignore it"* | It's taken off your list |
| *"skip"*, *"why?"*, *"undo that"*, *"that's enough for now"* | Leaves it open, explains, takes back the last decision, or stops |

- **People who owe you an answer** come after that, once it's late: *"remind"*, *"wait until Monday"* or *"drop it"*. Any time: *"send Tom a reminder about the quote"*.
- **Drafts:** a decision about something that a person asked for comes with a reply: that you're on it and by when, that it'll be later, that Tom takes over (and a request to Tom), or a polite no (not for a survey). A reminder is drafted too. The draft is shown in the sidebar with a link to the email, and it's on your clipboard, unless you've turned that off. **It never sends anything:** open the email, choose Reply, paste and check it.
- **Working on drafts:** *"show my drafts"*, *"read me the draft"*, *"make it shorter"*, *"say that I need the settings first"*, *"copy draft 2"*. Where only you know the answer there's a gap, such as `[your answer]`. A draft goes away once you've written to that person in the same conversation, when the task is done, or after two weeks.
- **One at a time:** *"delegate the supplier list to Tom"*, *"does the survey support my goals?"*, *"what have I delegated?"*, *"what are my quick ones?"*.
- **By itself:** a check-in tells you, at most once a day, that actions are waiting for a decision, and asks whether to go through them.
- **The suggestion is an estimate.** The model reads only the title of the action and the subject of the email, and judges the kind of work, the size, the goal and your role. Fixed rules make the suggestion of that: leisure and surveys are ignored, minutes are done quickly, office work that anybody could do is delegated, and what's needed within two working days is done now. Without goals in `goals.md` it can't compare, and says so.

### Routines (scheduled jobs)

Give the assistant a role, or something to keep an eye on, and it does that regularly on its own. Say what to do and how often:

- *"Every weekday at 9, go through my tasks and tell me what matters most"*
- *"Keep an eye on my overdue tasks. Check every two hours between 9 and 5, and only tell me if there's something"*
- *"Be my fitness coach. Every morning at 7, ask me whether I worked out"*
- *"Every Friday at 5 pm, review what I finished and what we talked about"*
- *"Remind me every day at 10 pm to take my vitamins"* (a repeating reminder is a routine)

It tells you what it set up and when it runs first. If you gave no time, it picks 9 AM and says so.

- **Manage them:** *"What are my routines?"*, *"move the evening journal to 9 pm"*, *"pause the morning review"*, *"resume it"*, *"do the morning review now"*, *"remove the water break"* (it asks first).
- **Schedules it knows:** every day, weekday, weekend or named days; every other Friday, every 3 days; the 1st, the last day or the first Monday of every month; every so many minutes or hours (15 minutes at least), all day or between two times. You can say *"starting Monday"*. It can't end one by itself on a given day.
- **What it can look at:** your tasks, your reminders, your [Outlook calendar](#your-outlook-calendar) where it can read that, what came up in your conversations, and its memory notes. It has no access there to the internet, email, files or other apps, so for *"tell me the weather every morning"* it says it can't, and sets nothing up.
- **It can use a skill:** *"Process my emails every weekday at 8 am"*, *"every Friday at 3 pm, draft my status report"*, or *"every Monday at 9 use the client brief skill"*. It then does what that [skill](#skills) does, emails included, and tells you which skill it set up. A result that's too long to say is in the quick bar, and your clipboard is left alone.
- **It never changes anything by itself.** If something should change, it asks (*"Shall I mark the invoice as done?"*), and your *"yes"* does it.
- **It asks first**, like a [check-in](#check-ins): *"Hey Kapil?"*, and it goes on only after a yes. Otherwise it tries again 10 to 15 minutes later. It doesn't call you when there's nothing to say. A repeating reminder (*"remind me every day…"*) tries again after 2 minutes, like any other [reminder](#reminders), and is never skipped. A routine you start by hand doesn't ask.
- **When it speaks:** one thing at a time. Reminders come first, then the daily greeting or welcome back, then routines, then check-ins. A routine waits until nobody has spoken for a minute, and a check-in waits its full time after a routine that spoke. Do-not-disturb and being away hold routines back. Quiet hours hold back only those without a set time, such as *"every hour"*.
- **If the computer was off:** a daily routine still runs later the same day, and a weekly or monthly one up to three days late. Older ones are skipped.
- The log shows `[routine] …`, also when there was nothing to say. Everything is in `routines.json`. Like reminders, you can also set them up in the quick bar.

### Memory

The assistant remembers you across sessions:

- **Automatic learning:** after a conversation, while you're quiet (about 20 seconds of idle time), it picks out lasting facts about you and files them by topic. Examples are people in your life, work, preferences, routines and important dates. This happens in the background so it never slows a conversation down.
- **Voice commands:**
  - *"Remember that my sister's name is Priya"*. It's saved at once, in your words, in `general.md`. When it's quiet, the model turns it into a fact under the topic where it belongs.
  - *"Forget about Priya"* removes the notes that mention Priya. Every meaningful word you say has to be in a note, as a whole word, so *"forget that I work with Kafka"* leaves your other work notes alone. When one note is removed, it reads it back to you; the log always lists what was removed.
  - **Other words work too:** *"forget about my uncle's sleeping time"* finds *"Sam's uncle sleeps at 2 p.m."*, and *"delete the note about…"* or *"remove … from your memory"* do the same. When it isn't sure which note you mean, it reads out the closest one and asks before removing it. When it finds nothing, it says so. What was forgotten also leaves the current conversations and the [activity log](#what-came-up-on-which-day), so it doesn't come back from there. Lines in the old journal stay.
  - *"Undo that"*, within 10 minutes, or *"restore that memory"*, any time in the next 30 days, brings back what was last forgotten. Say it again to go one step further back.
  - *"Forget it"*, *"forget that"* and *"forget everything"* don't say which note you mean, so they remove nothing.
  - *"What do you remember about my sister?"* reads out the notes about her as they are, and it says so when there are none.
  - *"What do you know about me?"*
- **Only relevant memories are sent.**
  - The first 8 core facts in `memory.md` are always in its context. Keep the most important ones on top (name, where you live, job, close family); the others are searched like all other notes.
  - From the topic files (`family.md`, `work.md`, …), only the notes that fit your question go along: usually a few, at most 10. Name a topic (*"how is my health?"*) and up to 15 more of its newest notes come too. All together it's never more than about 3,000 characters, so the prompt stays small however much it learns.
  - **They're found by meaning.** A small extra model, `embeddinggemma`, compares what you just said with every note. It understands indirect references: *"is this satay okay for me?"* finds the note about a peanut allergy. A follow-up like *"and what about her sister?"* is compared together with what you said before it.
  - **And by exact words.** A note with the same words as your question moves up, most of all for words that few notes have, such as names and project codes (*PAY-417*).
  - The log shows what went along, by topic: `[memory] using 4 notes (work 3, projects 1)`.
  - This takes a few hundredths of a second, on the processor, so it uses no graphics memory. It's skipped for short reactions like *"thank you"* or *"haha, that's funny"*, which need no notes. With `--timings`, the log splits the wait: `[timing] transcribe 0.8s, memory choice 0.1s, answer 2.0s (first words 2.1s) with gemma4:e2b`.
  - **The model reads ahead.** Right after an answer, and when you pick another conversation, it reads its instructions and the conversation so far, so when you ask something it only has to read what you said. If something is still unread when you start talking, it's read then. A model that doesn't fit on the graphics card uses the processor too, where Whisper runs, so then it stops reading while your words are being shown, or they'd appear late. After each answer, `--timings` also shows what the time went on: `[timing] read 3,400 tokens (2,850 of them earlier) in 1.7s, wrote 40 in 1.2s, loading 0.0s`.
  - **Without `embeddinggemma`** (or if Ollama can't keep it loaded next to the chat model), all core facts are sent, and the chat model picks up to 3 whole topics by their descriptions (the lines under **## Topics** in `memory.md`). That works too, but takes seconds per question. The log says so when it starts.
  - This works the same in the quick bar.
- **Every note is dated.** Each fact is stored with when it was noted: `- [2026-12-23 01:02] Has a sister named Priya.` The model sees the date (*"(noted 2026-12-23) Has a sister named Priya."*) and is told that when notes disagree, the newer one is right, so it can tell a fresh fact from one that may be out of date. Notes from older versions, or ones you add by hand without a date, still work.
- **Notes say what they are.** Behind the date is the kind of note, its status and the conversation that it's from, as far as that's known: `- [2026-12-23 01:02 | plan, open | from Trip to Lisbon] Flies to Lisbon on May 4.`
  - The kinds are `preference`, `plan` and `promise`. A note without one is just a fact.
  - A plan or a promise is `open` until you say that it's done or cancelled. Then its note becomes `done`: the model sees that it's over, and check-ins don't bring it up any more. What you say twice becomes `confirmed`.
  - The conversation is only named when it had a name by the time the note was made. When you have something forgotten, the name of a conversation about it goes too.
  - The model fills this in while it learns, so it costs no extra call. You can change it in the file. Older notes stay as they are.
  - The **Memory** tab of the overview shows it under each note.
- **No duplicates when learning.** The model that picks out new facts also sees what's already known (newest first, about 4,000 characters), and is told never to note something twice, even in other words. When something you said changes a known fact (a new job, a move, a changed plan), it names the old fact, which is removed, and the new one is added with today's date. If a note it adds is word for word what's already there, apart from small wording, the old note just gets today's date (it's been confirmed). Names and numbers must match exactly for that, so *"Birthday is March 3"* never swallows *"Birthday is March 13"*.
- **Weekly tidy (Sunday).** Once a week, at the first quiet moment after Sunday 00:00, the model goes through every topic file: it merges notes that say the same thing in different words and drops ones a newer note has replaced. A merged note keeps the newest date of the notes it came from. Near-duplicate core facts are merged too. If the computer was off or busy at midnight, it runs as soon as it's quiet, so a week is never skipped; if you start talking, it stops and runs again at the next quiet moment. The log shows `[memory] weekly tidy …`. The first tidy happens on the first quiet moment after you update.
- **Also between Sundays:** a topic file that grows past 40 notes is tidied straight away.
- **Safety:** before a file is tidied, the old version is saved as `memories/<topic>.backup.txt`. A tidy that would throw away most of a file is ignored.
- **Forgotten notes stay on disk for a while:** they're kept in `forgotten.json` so they can be restored, and are cleared by the first weekly tidy after 30 days. To remove them for good right away, delete that file (and the topic's `.backup.txt`, if there is one).

### Joining the dots across your work

What it learns about your work ends up in different places: decisions from [meetings](#after-a-meeting), the [pages of your conversations](#your-conversation-as-a-page), tasks, what others owe you, evidence, emails and files. A question about your work is answered from all of them together: *"Why did we postpone the go-live?"* can put the decision from a meeting next to the problem that came up in a conversation the day before.

- **Nothing to do for it.** It looks by itself with every question. When nothing it collected is about your question, nothing goes along. *"Bring me up to speed on Northwind"*, *"What's holding up the scanner order?"* and *"Why did we choose Keycloak?"* are good ones to try.
- **Sources:** under the answer it shows which meeting, conversation or email it used, with the day. An email is a link that opens it. They aren't read aloud.
- **Likely reasons:** when nothing says outright why something was decided, it says *"probably because …"*. Check the sources when it matters.
- **What it knows of emails and files** is little: who an email is from, its subject and its day, and the names of files. For what's in a file, [ask for the file](#managing-your-folders).
- **Not from the internet:** a question that it has something about isn't searched for on the web, unless the answer changes all the time, such as a price or the latest version.
- **It costs no extra call to the language model** when it's clear that you ask about past work. The small model that also finds your memory notes looks up the pieces, in about a quarter of a second. New pieces are read at quiet moments, on the processor. Without that small model, it looks for the same words.
- **Files:** `knowledge.npz` has the numbers that make this quick, and none of the texts. You can delete it: it's made again.
- **Forgetting:** what you have it forget doesn't come back from here either, also when it's still on the page of an older conversation. `knowledge-forgotten.json` keeps track of that, without the words. To see it again, say *"restore that memory"*.

### A page for each project

For a project that keeps coming up it keeps one short page: where it stands, the decisions, what happened and why, who does what, and what's still open. A question about the project is answered with that page, so the assistant doesn't have to piece the story together while you wait.

- **Nothing to do for it.** A project of your tasks, or one in `reports/projects.md`, gets a page once four things came up about it, on two days or more. So does a name that keeps coming up in your work, after the model judged that it's a project and not a person or a product. There are at most 12 pages, and a project that nothing came up about for 60 days isn't updated any more.
- **When:** at quiet moments, a few pieces at a time, and at most once an hour for each project. That's one call to the language model each time. When you start talking, it stops and goes on later.
- **To see one:** the **Memory** tab of the [overview](#written-and-spoken-answers-the-quick-bar) has them under *Projects*, or open `Assistant/projects/<name>.md`. Behind each line is where it comes from.
- **Yours to change.** What you write on a page stays, and it goes on from there. A page that you delete isn't made again. The part *Open* comes from your tasks and from what others owe you, so change it there.
- **What it can't do wrong:** a line with a number or a name that none of its sources has isn't used, a decision can't be left out, and no line is written again: one that doesn't hold any more keeps its words and says since when it was replaced. It can still put things together that don't belong together, so check the source when it matters.
- **Conversations that don't name the project** are used too, when they were about the same thing as a decision in the weeks before it.
- **Forgetting** takes the lines out of the pages too, and *"forget about Northwind"* takes away its page. *"Restore that memory"* brings them back at the next quiet moment.
- **Change how it writes them:** the questions for the model are in `skills/project-page`. Put a changed copy in `Assistant/skills/project-page/`.

### Your conversation as a page

The model only knows what's sent along with each question. Sending everything that was said would soon fill its context window, so the assistant keeps **one page for each conversation**: not who said what, but what it came to, with a heading for each subject and a bullet for each point. When you change your mind, the line changes with you. The page goes along with each question, together with the last 3 exchanges word for word, so "make that shorter" still works.

- **Read along:** click **Document** at the top of the quick bar, or say *"show me the conversation document"*. The window follows the page while you talk, and when you pick another conversation. It's a Markdown file in the `conversations` folder, named after the day it started and the subject; **Open the file** opens it in the program you use for those. You can change it there, too: that counts from the next time you pick that conversation or start the assistant.
- **It's a little behind.** It's updated at quiet moments (after 20 seconds of quiet when there are 2 new exchanges, or after a minute when there's one), so it never makes you wait. If you talk on without a pause, it's updated once 3 exchanges are waiting, while an answer is being read out or right after it. It stops when you talk. What isn't on it yet goes along word for word.
- **It stays one page.** A pause doesn't end a conversation: it goes on until you [pick another one or start a new one](#written-and-spoken-answers-the-quick-bar). Small talk that led to nothing gets no page.
- **Going on with another one:** click it in the list, or say *"let's continue about the trip"* or *"back to where we left off with the laptop"*. The model only sees the page of the conversation you're in. What matters in the long run is in its [memory](#memory) and [what came up on which day](#what-came-up-on-which-day) anyway. *"Call this conversation Appraisal"* renames it.
- **Pages from before you could choose** are in the list too. If one conversation was split over several of them, merge them.
- **What's on it:** mainly what the answers said, and your facts, choices and corrections. It reads like notes on the subject, without who asked or said what. The assistant is called "AI" on it, whatever its name is.
- **Lists stay as they were written:** a template, an outline or the slides of a presentation goes on the page as it was in the answer, with its sub-points. When you have one part refined (*"refine slide 5"*), the new version goes under slide 5 and takes the place of the old one, and a list about the same slides is added to those slides.
- **How it's updated:** the model gets the page with a number for each line, and says which lines to change and what to add. A line about something you cancelled says so. All other lines stay exactly as they are, because a small model that rewrites a whole page loses facts on the way. When there are too many headings, the lines are put under fewer. The page itself can be about 14,000 characters long. The model gets at most about 1 character for each token of its context window (8,000 with 8k): when the page is longer, the examples and the deepest points of the lists are left out of what it gets, but they stay on the page. Only when that isn't enough, the longest section is shortened, and lines with a name or a number that would get lost stay.
- **What you've closed** ("forget about the …") isn't sent along, even if it's still on the page.
- **From before there were pages:** the one summary that older versions kept is a conversation of its own, *Earlier conversations*, at the end of the list.

Only your new message can carry a screenshot; earlier ones are never sent again. The page and the messages start at a fixed point until the page changes, so Ollama can reuse what it has read and answers start sooner.

### One conversation for each day

What you say in the speech bubble and what the assistant brings up by itself go to the conversation of the day. A new day has a new one, so it never gets so long that it fills the context window. Older days stay in the list, and you can search them. A day ends at 4 in the morning, so a late evening still belongs to it.

- **During the day**, what you say or type there is worked into the day's page and learned from at quiet moments, so what you say at 10 can help at 3.
- **When the day is over**, or after the evening wrap-up, the assistant goes over what nothing was learned from yet: what you typed in other conversations, anything that came with a command (*"move the demo to Friday, the client is travelling"*), and what was still waiting when the computer was switched off. That waits in `conversations/to-learn.json` until it's done, so it doesn't matter if the computer is off at night. The log shows `[memory] from Thursday: …`.
- **A note gets the date on which you said it**, also when it's learned a day later.
- **From before there was one for each day:** *Check-ins* and *Quick chats* are ordinary conversations now, and what's left in Quick chats is learned from once.

### What came up on which day

A page is about its subject and changes in place, so it doesn't show when something came up. The activity log does: for each day, which conversations you had and what was new in them. It's one small file for each month in `activity/`, for the app rather than for reading. It takes the place of the journal.

- **It costs nothing extra:** when a page is updated, the code sees which points are new or changed and writes those down, without another call to the model. If something changes again the same day, only the last version stays. The day is the one on which you said it.
- **What isn't in it:** commands, such as reminders and tasks, which have their own lists, and small talk.
- **Asking about the past.** Ask *"what did we talk about yesterday?"*, *"what was I working on last week?"*, *"what did we talk about on Monday?"* or *"what did I say on December 20th?"*, out loud or in the quick bar. What came up on those days goes along with your question, with the names of the conversations, and the log shows `[activity] using …`. Messages that aren't on a page yet are included too. If nothing was written down for those days, it says so instead of guessing.
- **Picking up where you left off:** the daily greeting asks how something from the last conversation is going, check-ins look at what names a day, and routines can look at it (see [Speaking up on its own](#speaking-up-on-its-own)).
- **Your old journal** in `journal/` stays as it is, and is still read for the days it's about. Nothing is added to it.

**What it understands:** yesterday, *N* days ago, last week (Monday to Sunday), this week, lately / recently / the past week, the other day / the last few days, a weekday (the most recent one), a date (*December 20*, *the 5th of Dec*), and today / this morning. The question has to be about the past (*did*, *was*, *talked*, *last*, *ago*, …), so *"reply saying Monday works"* doesn't load anything. At most about 2,500 characters go with one question; for a long stretch, that's less of each conversation.

### Everything lives in one editable folder

```
Assistant/
  settings.json         the assistant's name ({"name": "Gemma"}), the speech bubble and clipboard
                        choices ("hands_free", "speech_bubble", "suggest_prompts", "copy_reply", "read_quick_bar"), the model you picked ("model"), its context window ("context"), "thinking", the calendars it reads ("calendar"), whether it reads your emails ("email"), whether it asks after meetings ("debrief"), the folders it may manage ("folders")
                        and when memory was last tidied
                        ("not_a_call": apps that use the microphone without it being a call)
  soul.md               its mission, who it is and how it talks ({name} = its name; edit to change its personality)
  soul-backups/         soul.md as it was before each rule you added by voice
  memory.md             index: core facts + one line per topic file
  memories/*.md         one file per topic, created as it learns
  activity/YYYY-MM.json what was new in which conversation on each day, for the app
  journal/*.md          the same from earlier versions: still read, not written any more
  conversations/*.md    the page of each conversation
  conversations/messages/  its last messages, for the app
  conversations/attachments/  the texts and pictures attached to each
  conversations/deleted/   what you deleted or merged, for 30 days
  conversations/to-learn.json  what you said and typed that nothing was learned from yet
  conversation.json     which conversation is selected
  knowledge.npz         numbers for finding what it collected about your work by its meaning (not text; it's made again if you delete it)
  knowledge-forgotten.json  what mustn't come back from there, because you had it forget that (without the words)
  projects/*.md         a page for each project that comes up often
  projects.json         which pieces are on those pages already (without the words), and which names are projects
  choices.json          which features your requests were offered to, for 30 days (see "Adding functions")
  reminders.json        pending reminders
  goals.md              your goals, pasted in by you; it adds the IDs once you confirm them
  goals-outline.md      how it read your goals, to check (written again each time)
  goals.json            the same for the app, including goals you removed and their IDs
  evidence.json         what you did for your goals, and where the proof is
  finished.json         which documents it looked at as evidence, and what you answered
  goal-plans.md         the plans for your goals, with dates (written by the assistant)
  plans.json            the hours a week you gave each plan, and new due dates
  reviews.json          the day of the last weekly review
  goal-results.md       everything you did for your goals, for your appraisal form (made when you ask)
  reports/              the formats of your reports, projects.md with your projects and codes, and the drafts
  skills/               your own skills, and your changes to the built-in ones
  reports.json          hours that you told, and how it reads the parts of your formats
  tasks.json            your task list
  debriefs.json         what you told after meetings: decisions, and which tasks and follow-ups came from them
  wrapup.json           the last day you wrapped up, and the top three you agreed on
  focus.json            whether what you worked on was for a goal, and what you said about that
  triage.json           what it thinks of the actions others want from you, and the drafts of replies and reminders
  file-history.json     on which days the files in your folders were changed (names, not what's in them)
  emails.json           which emails your tasks came from, suggested tasks, and whose answers you are waiting for (not what the emails say)
  checkins.json         what it asked you about, and what you said you were doing
  routines.json         what it does regularly on a schedule
  care.json             things going on in your life it will ask about (a sick child, an exam)
  face.json             whether the face is showing, which one it is, and its size, frame shape, keep-on-top and position
  quickbar.json         the quick bar's size, if you've resized it, whether its list is hidden, and which folders are folded
```

All but `knowledge.npz` are plain text, and you can edit them any time:

- **Rename it:** use `--name`, or edit `settings.json` (see [Choosing a name](#choosing-a-name)).
- **Change its mission or personality:** edit `soul.md`. A `soul.md` from before there was a mission gets that section added once; your own text stays, and the old version is kept as `soul.before-mission.md`. Write `{name}` wherever the name should appear.
- **It's formal and to the point:** no jokes, small talk or standard closing questions. A standard offer at the end of an answer (*"Is there anything else I can help you with?"*) is dropped before it's said or shown, but text it writes for you, such as an email, keeps its last line. The tone is the section **## How you talk to me** in `soul.md`, and a line to the same effect goes along with each spoken request (`FORMAL` in `assistant.py`), because a small model forgets the tone otherwise. The long, joking `soul.md` of earlier versions is replaced by the short one once, at the first start. Rules you set by voice, a mission you changed and sections you added stay; lines you changed in the other sections don't. The old file is kept as `soul.before-formal.md`.
- **Tell it how to behave:** say *"from now on, keep your answers short"*, *"stop asking me how I slept"* or *"call me captain"*. It reads the rule back and writes it to `soul.md` only after your yes, in a section of its own, **## How I've asked you to behave**. It can't change the rest of the file.
  - *"What have I asked you to change?"* reads the rules out. *"Forget the rule about short answers"* drops one, and *"undo that"* takes back the last change.
  - It keeps up to 12 rules, and they go before its usual character. *"Be a bit more casual"* works too. A small model won't follow every rule every time.
  - Rules count in conversation, greetings, routines and the quick bar, but you set them by speaking, or in the quick bar with words like *"from now on"* or *"always"*. Fixed sentences, such as *"Okay, I'll remind you …"*, don't change.
  - Each change first saves the file to `soul-backups` (the last 20 are kept). You can also edit the section by hand.
- **Fix a memory:** edit the line in `memories/…`. Keep the `[date time]` at the start if it's there; it tells the assistant how old the note is.
- **Set your own name:** the first time it runs, the assistant creates `memory.md` with a placeholder name ("Name is Kapil."). Change it to your own name under **## Core**.

If an older `Gemma` folder sits next to `src` from an earlier version, it is renamed to `Assistant` automatically. An even older `soul.md` / `memory.md` there is moved into the folder too.

### Privacy and performance

- **Local, except for the web:** your voice, notes, tasks and the model stay on your computer. When you ask for something from [the internet](#the-internet), or ask a question that needs it, the search words go to Tavily, Wikipedia or a public search engine, and the sites it opens see an ordinary visit. `--no-web` turns that off; then the only network traffic is to Ollama on `localhost`, plus one-time model downloads.
- **Screenshots** sent with voice questions go only to Ollama on your computer. They aren't saved anywhere (unless you use `--screen-debug`), and they aren't kept in the conversation or in memory.
- **Quick replies:**
  - The model stays loaded in memory.
  - The system prompt changes rarely, so Ollama can reuse it from cache.
  - Whisper runs on the CPU, so the GPU (e.g. a 4 GB card) is left entirely to the language model.

---

## 3. Running the tests

The tests need no microphone, voice, model or running Ollama, and they never touch your `Assistant` folder. Install what they need once:
```bash
pip install -r requirements-dev.txt
```

Then, in the project folder:
```bash
python -m pytest
ruff check .
```

The second one finds names that don't exist and things that aren't used, without running anything. GitHub runs both for each pull request, the tests on Windows and on Linux (`.github/workflows/tests.yml`).

Tests listed as `xfailed` are known bugs: each describes what should happen, and starts failing the run once the bug is fixed, so that its marker gets removed.

### Adding functions

Things the assistant can do are functions the model picks from. Each feature keeps its own in its own file, as a list of `Tool`s, and is added with one line in `Assistant.__init__`: `self.toolbox.register(feature)`. From then on the model is told about them. The top of `toolbox.py` describes what a feature needs; `Reminders` in `reminders.py`, `Tasks` in `tasks.py`, `Checkins` in `checkins.py` and `Routines` in `routines.py` are examples.

The model only sees the functions of the features a request could be for, because a small model chooses better from few. Each feature says so by its own words (`about`). They miss what's put differently: *"I owe Priya the slides"* is for the tasks. So each feature also has a few examples (`sounds_like`), and `choosing.py` compares those with a request by meaning, with `embeddinggemma`. At most three features are added that way, and none when the request is closer to small talk. So `about` only needs the plain words for a feature, such as *calendar* or *meeting*, and what's put in another way belongs in `sounds_like`. A feature can rule itself out (`rules_out`), for example while no folder is picked. Without `embeddinggemma`, and in the first moments after the start, only the words count.

What was chosen for a request, and which function was called, is noted in `choices.json` in the assistant's folder. The notes have what you asked, stay on your computer, go after 30 days, and leave out what you have it forget. With `--no-learn` there are none. To see where the meaning made a difference:
```bash
python src/choosing.py
```

Don't add a function for each way of asking. A function does one simple thing; for everything with several items, conditions or calculations, a feature offers its items and basic operations to `steps.py` as a kit. `TaskKit` in `taskkit.py` is a small example, and the top of the class `Steps` lists what a kit has.

To see how reliably a model picks the right one, with Ollama running:
```bash
python tests/eval_tools.py gemma4:e2b functiongemma     # reminders
python tests/eval_choosing.py --call gemma4:e2b          # is a request offered to the right feature?
python tests/eval_remind_me.py --model gemma4:e4b       # is "remind me" a question or a reminder?
python tests/eval_tasks.py gemma4:e2b functiongemma     # tasks
python tests/eval_checkins.py gemma4:e2b                # check-ins
python tests/eval_routines.py gemma4:e2b                # routines: setting them up, and doing them
python tests/eval_personality.py                         # tone: formal, short, and still right
python tests/eval_behaviour.py gemma4:e2b               # rules for how it behaves
python tests/eval_thinking.py gemma4:e2b                # turning thinking on and off
python tests/eval_web.py                                 # the internet; add --live to really search
python tests/eval_memory.py                              # finding the right memory notes
python tests/eval_calendar.py                            # the calendar, with made-up meetings
python tests/eval_debrief.py                             # what it makes of meetings told afterwards, made-up ones
python tests/eval_wrapup.py                              # the end of the workday, and changing the top three
python tests/eval_focus.py                               # the nudge back to your goals: what's for a goal, and your answers
python tests/eval_triage.py                              # what it suggests for made-up actions (--voice: spoken decisions, --drafts: changing a draft)
python tests/eval_emails.py                              # what it makes of emails, made-up ones (--voice: questions about them)
python tests/eval_skills.py                              # skills: picking one, changing one, on a schedule (plan: next to a direct answer)
python tests/eval_steps.py                               # requests that take several steps, with made-up files and tasks
python tests/eval_filing.py                              # managing your folders, with made-up files
python tests/eval_goals.py                               # goals: reading a form, correcting it, linking tasks, talking
```
