# Gemma – a local voice assistant

Gemma is a push-to-talk voice assistant that runs on your own computer. You hold **Right Ctrl** in any app, speak, let go, and she answers out loud. For longer text work (reply to an email, summarize, fix grammar) there's also a **quick bar** you type into, and a **chat window** for longer working sessions, with pictures and the camera. Nothing is sent to the cloud:

- **Ollama** runs the `gemma4:e2b` model, which does the thinking and can also transcribe your speech.
- **Whisper** (via `faster-whisper`) can transcribe your speech instead.
- **Piper** gives her a natural-sounding voice.

The project is four Python files plus whatever you download:

| File | What it is |
|---|---|
| `gemma_assistant.py` | The assistant itself |
| `gemma_face.py` | The animated face window (keep it next to `gemma_assistant.py`) |
| `gemma_quickbar.py` | The quick bar for typed requests (keep it next to the others) |
| `gemma_chat.py` | The chat window for working sessions (keep it next to the others) |
| `Start Gemma.bat` | Windows launcher (starts Gemma in a minimized window) |
| `start_gemma.sh` | Linux/macOS launcher |
| `requirements.txt` | Python dependencies |
| `en_US-lessac-medium.onnx` (+ `.onnx.json`) | Piper voice, downloaded during setup |
| `Gemma/` | Gemma's memory folder, created on first run |

---

## 1. Deployment

### Step 1 – Install Ollama

Ollama runs the language model locally and serves it on `http://localhost:11434`.

- **Windows / macOS:** download and run the installer from <https://ollama.com/download>. Ollama then runs in the background (look for the llama icon in the tray / menu bar).
- **Linux:**
  ```bash
  curl -fsSL https://ollama.com/install.sh | sh
  ```
  The installer sets Ollama up as a service. If it isn't running, start it with `ollama serve` (the `start_gemma.sh` script does this for you).

Check it works:
```bash
ollama --version
```

> Use a recent version of Ollama. Gemma's built-in speech-to-text (`--stt gemma`) uses Ollama's `/v1/audio/transcriptions` endpoint. On an older Ollama that call fails, and you should either update Ollama or use `--stt whisper`.

### Step 2 – Download the Gemma 4 E2B model

```bash
ollama pull gemma4:e2b
```

This is the default model. You can try another Ollama model with `--model <name>`. Test it on its own:
```bash
ollama run gemma4:e2b "Say hello in one sentence."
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
| `sounddevice` | Recording from the mic and playing Gemma's voice |
| `piper-tts` | Piper text-to-speech (version 1.3 or newer) |
| `pynput` | The global Right Ctrl push-to-talk key |
| `faster-whisper` | Whisper speech-to-text (`--stt whisper`) |
| `pystray`, `Pillow` | Tray icon (optional; Gemma runs without it) |
| `opencv-python` | The camera in the quick bar and the chat window (optional) |
| `onnxruntime-gpu` *(commented out)* | Only if you want Piper on an NVIDIA GPU (`--piper-cuda`) |

`winsound` (for the beeps) is part of Python on Windows and isn't installed with pip.

> **If you use a virtual environment on Windows:** `Start Gemma.bat` calls plain `python`. Either install the requirements without a venv, or add `call .venv\Scripts\activate` to the `.bat` before the `start` line.

### Step 5 – Download a Piper voice

Gemma needs a Piper voice model: an `.onnx` file plus its matching `.onnx.json` config file, both in the project folder. The launchers use **`en_US-lessac-medium`**.

With your virtual environment active, run this in the project folder:
```bash
python -m piper.download_voices en_US-lessac-medium
```

You can also download the two files by hand from the Piper voices collection on Hugging Face (<https://huggingface.co/rhasspy/piper-voices>, under `en/en_US/lessac/medium/`). Save `en_US-lessac-medium.onnx` and `en_US-lessac-medium.onnx.json` next to `gemma_assistant.py`.

To use a different voice (for example `en_US-amy-medium`), download it the same way and start Gemma with `--voice en_US-amy-medium.onnx`.

### Step 6 – Whisper model (automatic)

With `--stt whisper`, which both launchers use, `faster-whisper` downloads the `base.en` model (about 150 MB) from Hugging Face the first time it runs. It runs on the CPU, which leaves the GPU free for Gemma. No other setup is needed.

### Step 7 – Start Gemma

**Windows:** double-click **`Start Gemma.bat`**. It opens Gemma in a minimized window, and a tray icon shows what she's doing. To quit, right-click the tray icon and choose **Quit Gemma**.

**Linux / macOS:**
```bash
chmod +x start_gemma.sh     # first time only
./start_gemma.sh
```
The script:
- activates `.venv` if there is one
- starts `ollama serve` if Ollama isn't running
- pulls `gemma4:e2b` if it's missing
- checks that the Piper voice is present
- launches the assistant

Press **Ctrl+C** in the terminal to quit.

**Directly, from any OS:**
```bash
python gemma_assistant.py --stt whisper --voice en_US-lessac-medium.onnx
```

When you see `Gemma is ready`, hold **Right Ctrl** and talk.

### Startup options

Both launchers start Gemma with these defaults:
```
--timings --stt whisper --voice en_US-lessac-medium.onnx
```
Any options you add after the launcher name are passed through to the assistant. If you repeat an option, the last one wins, so the defaults can be overridden:

```bat
Start Gemma.bat --checkin 30 --quiet 22-7
Start Gemma.bat --stt gemma
```
```bash
./start_gemma.sh --no-proactive --mic 2
```

The only exception is `--timings`. It is a plain on/off switch, so to turn it off you need to remove it from the launcher.

| Option | Default | What it does |
|---|---|---|
| `--model NAME` | `gemma4:e2b` | Which Ollama model to use |
| `--voice PATH` | `en_US-lessac-medium.onnx` | Path to the Piper `.onnx` voice |
| `--stt {gemma,whisper}` | `gemma` (launchers use `whisper`) | Speech-to-text engine: Gemma through Ollama, or local Whisper |
| `--home PATH` | `Gemma` folder next to the script | Where Gemma keeps her memory, journal and reminders |
| `--mic N` | system default | Microphone device number |
| `--list-mics` | – | List audio devices with their numbers, then exit |
| `--checkin MIN` | `45` | Roughly how many minutes between unprompted check-ins |
| `--away MIN` | `10` | Minutes with no keyboard/mouse input before you count as "away" |
| `--quiet H-H` | off | Quiet hours for check-ins, e.g. `22-7`. Reminders still fire. |
| `--no-proactive` | off | Never speak up on her own (reminders still fire) |
| `--no-learn` | off | Don't learn memories from conversations automatically |
| `--smart-memory` | off | Let the model pick which memory files to load each turn. More accurate, about a second slower. |
| `--timings` | off (launchers turn it on) | Print how long transcription and the first words took |
| `--piper-cuda` | off | Run Piper on the GPU (needs `onnxruntime-gpu`) |
| `--no-face` | off | Don't show the animated face window |
| `--face-size N` | `1.0` | Starting size of the face window (e.g. `1.5`). Once you resize it with Bigger / Smaller, the remembered size wins; delete `Gemma/face.json` to use this again. |
| `--ask-key KEYS` | `<ctrl>+<alt>+<space>` | Hotkey that opens the quick bar, written the way `pynput` writes keys (e.g. `<ctrl>+<alt>+g`). `none` turns it off. |
| `--no-grab` | off | Don't copy the selected text into the quick bar when the hotkey opens it |
| `--ask-tokens N` | `3500` | Show a warning in the quick bar when a request is longer than about this many tokens |
| `--camera N` | `0` | Which camera the quick bar and the chat window use, if you have more than one |

To find your microphone number:
```bash
python gemma_assistant.py --list-mics
```

### Troubleshooting

- **"Ollama transcription failed"**: update Ollama, or use `--stt whisper`.
- **Connection refused on port 11434**: Ollama isn't running. Start the Ollama app, or run `ollama serve`.
- **No sound, or the wrong mic**: run `--list-mics` and pass `--mic N`.
- **Voice file not found**: the `.onnx` and `.onnx.json` files must be in the project folder, or you must pass a full path with `--voice`.
- **The first reply is slow**: Ollama loads the model into memory on first use. After that it stays loaded (`keep_alive: -1`).
- **The quick bar doesn't take your typing**: click inside its text box once. Windows sometimes refuses to move keyboard focus away from the app you were in.
- **The quick bar hotkey does nothing**: another app may already use Ctrl+Alt+Space. Pick another one with `--ask-key`.

### Notes for Linux / macOS

The assistant was written for Windows. On other systems it runs, but with some limits:

- **Away detection doesn't work.** Idle time is read through a Windows API, so "welcome back" greetings won't happen. Daily greetings, check-ins and reminders still work.
- **No beeps.** These come from `winsound`, which is Windows-only.
- **Tray menu:** the "Open Gemma's folder" item won't work.
- **Wayland (Linux):** global key capture through `pynput` may not work. Use an X11 session.
- **Quick bar:** it opens and works, but the hotkey doesn't copy your selection (paste the text in instead), and Capture area may not work.
- **macOS:** grant your terminal **Accessibility** and **Microphone** permission so it can see the Right Ctrl key and use the mic.

---

## 2. Features

### Talking to Gemma

| Action | Result |
|---|---|
| **Hold Right Ctrl**, speak, release | Gemma transcribes what you said, thinks, and replies out loud. There's no waiting for silence. Releasing the key sends it. |
| **Tap Right Ctrl** | Stops Gemma mid-sentence |
| **Double-tap Right Ctrl** | Turns do-not-disturb on or off (no check-ins or welcome-backs; reminders still fire) |
| **Right Ctrl + another key** (e.g. Ctrl+C) | Ignored, so normal shortcuts don't trigger her |
| **Just answer after she speaks** | The mic stays open for about 6 seconds after she finishes, so you can reply hands-free. A one-second pause ends your reply. |

Other details:
- Clips can be up to about 28 seconds long.
- She starts speaking as soon as the first sentence is generated.
- Replies are kept short and spoken naturally, without markdown, lists or links.

### Typing instead of talking: the quick bar

For anything you'd rather not say out loud, or text too long to read out: drafting an email reply, summarizing, fixing grammar, rewriting, translating, or reading the text off a picture.

**Opening it**

| How | What happens |
|---|---|
| **Ctrl+Alt+Space** in any app | Copies the text you have selected (an email in Outlook, a paragraph in a browser) and opens the bar next to the face with that text in it: *From Outlook: "Could we move the…" · 48 words*. Your clipboard is put back the way it was afterwards. |
| **Click the face** | Opens or closes the bar. (Dragging still moves the face.) |
| **Right-click the face** or the **tray icon** → *Ask Gemma* | Opens the bar |

**Using it**

- **Just say what you want:** type (or say) the request, for example "reply saying Thursday 2 pm works, Friday doesn't", "summarize this" or "fix the grammar".
- **Icons under the box** (hover over one to see its name): paper clip = **Attach**, corner brackets = **Capture screen area**, camera = **Camera**, microphone = **Mic**. **Send** is still a button.
- **Enter** sends, **Shift+Enter** starts a new line, **Esc** closes the bar.
- **Say it instead:** while the bar is open, hold **Right Ctrl** and speak. What you say becomes the instruction and is sent, and the answer is written, not spoken.
- **Paste a long text** (more than a few lines) and it becomes the text to work on. **Paste a picture** and it's attached.
- **Attach** (paper clip): a text file (`.txt`, `.md`, `.csv`, `.eml`, …) or a picture. For a PDF or Word file, copy its text and paste it.
- **Capture screen area** (corner brackets): the screen dims; drag over the part you want, and it's attached as a picture (main screen only).
- **Camera** (camera icon): a small live preview opens in the bar and the icon lights up. While it's on, every request you send takes a fresh picture of what the camera sees, so you just type (or say) your question and send it. The question above the answer is marked *[camera 21:30:05]*. Press **Turn off** or the camera icon again to stop; closing the bar turns it off too, so the camera light never stays on behind it.
- **Mic** (microphone icon): hold it while you talk, or click once to start and again to stop. It turns red while recording.

**The answer**

- It's written into the bar as it's generated, ready to copy, with no "Sure, here is…" in front. Typed requests get written answers; Gemma doesn't read them out.
- **Copy**, **Speak it** (reads it out after all), **Shorter**, and **Stop** while she's writing.
- **Follow-ups** such as "make it friendlier" continue the same little conversation. **New** starts over, as does opening the bar on newly selected text, or coming back after more than 3 minutes.
- **Expand** moves the conversation into the chat window, to keep working on it there.
- The face shows that she's thinking, then smiles when the answer is done.

**What she knows here.** Her personality (`soul.md`) and core facts about you apply, so replies are written as you. The spoken conversation doesn't: each quick-bar task stands on its own, and nothing from it is added to the spoken conversation or to her memory.

**Pictures** (a captured area, a pasted screenshot, the camera) only work if the model can read images. If it can't, the bar shows Ollama's error message.

**Long texts.** Ollama only gives the model a limited amount of text at once (its *context length*). If you paste something long, the bar warns you, and the model may ignore part of it. To allow more, set `OLLAMA_CONTEXT_LENGTH` before Ollama starts, then restart Ollama:
```bat
setx OLLAMA_CONTEXT_LENGTH 8192
```
A larger context uses more GPU memory, so on a 4 GB card go up a step at a time. It's set in Ollama rather than in Gemma on purpose: if different requests asked for different sizes, Ollama would reload the model between them.

### A working session: the chat window

For longer back-and-forth: working through a document, several drafts, questions about pictures or what the camera sees.

**Opening it:** double-click the face, press **Expand** in the quick bar, choose **Open chat** from the face's right-click menu or the tray menu, or say *"open the chat"*.

**It's a session.** Opening the window starts one, and only what's said and typed in it is in Gemma's mind. Her personality and what she knows about you still apply, but the day's other conversation doesn't come along.
- The last 10 exchanges go to the model. Older ones stay on screen but drop out of what she's holding. The window's title bar says so.
- **End session** (or closing the window) ends it. She goes back to her usual self, and the spoken conversation carries on where it was.
- **Reopen within 5 minutes** and the same session continues, so closing the window by accident costs nothing.
- After that, if **Save a short summary to her journal** is ticked, one or two sentences about the session go into today's journal. Nothing from a session is added to her memory.
- When you press **Expand** in the quick bar, the text you were working on and the answer so far come along.

**Talking in a session.** While the window is open, hold **Right Ctrl** and speak. What you say appears in the window marked *spoken*, and she answers in writing and out loud. Typed messages get written answers only, unless **Read replies aloud** is ticked. No check-ins happen while the window is open.

**Answers** show simple formatting (bold, lists, code) and have **Copy** and **Speak it** buttons. **Stop** (the Send button while she's writing) cuts an answer short.

**Pictures and files**
- **Paste** a screenshot, **Attach…** a picture or text file (its text goes into your message), or **Capture area** of the screen.
- **Camera:** press **Camera** (or **Turn on** in the side panel) to see a live preview. While it's on, every message you send, typed or spoken, automatically takes a fresh picture of what the camera sees at that moment; there's no snapshot to take first. The Camera button reads **● Camera on** as a reminder. Turn it off when you want to send text only; ending the session turns it off too. Frames never leave your computer. The camera needs `opencv-python` (`pip install opencv-python`); use `--camera 1` if the wrong camera opens.
- The quick bar and the chat window share one webcam, so both can have it on at once.
- To keep things quick, only the newest picture is sent again with follow-up questions. Older ones are noted as "a picture was attached here".
- As in the quick bar, pictures only work if the model can read images.

### Status display

- **Console:** an animated status line ("Listening…", "Transcribing…", "Thinking…", "Speaking…") with a timer, plus a running transcript of the conversation.
- **Tray icon** (Windows):

  | Color | Meaning |
  |---|---|
  | Grey | Idle |
  | Red | Listening |
  | Amber | Thinking |
  | Green | Speaking |
  | Purple | Do not disturb |

  Right-click the icon for **Ask Gemma** (the quick bar), **Open chat**, **Do not disturb**, **Open Gemma's folder** and **Quit Gemma**.
- **Beeps** (Windows): when recording starts and stops, and when do-not-disturb is toggled.
- **Animated face:** a small always-on-top round window (bottom-right) with two eyes and a dot of a mouth, like the screen on a desk robot. A faint ring around it takes on her mood color. Drag it to move it; click it to open the quick bar; double-click it to open the chat window; right-click it for Ask Gemma, Open chat, Bigger, Smaller, Round frame (untick for a rectangle), Keep on top and Hide. Its size, frame shape, keep-on-top setting and position are remembered across restarts, in `face.json` in Gemma's folder (delete it to go back to the defaults). The tray menu has **Show / hide face**. The quick bar and the chat window need the face window: with `--no-face` they aren't available.

  | Gemma is… | The face |
  |---|---|
  | Idle | Blinks and glances around. After 45 s she looks bored and yawns; after 3 min she dozes off with floating z's |
  | Listening | Wide mint eyes that pulse with your voice |
  | Thinking | Amber eyes rolled up and wandering, three "thinking" dots |
  | Speaking | The mouth opens and closes with her actual voice |
  | Done answering | A quick happy squint and smile |
  | Didn't catch you | Confused: one eye squints, she glances around |
  | Do not disturb | Asleep, purple |
  | Woken from a doze | Startled wide eyes for a moment |

  It uses `tkinter`, which comes with the python.org installer on Windows (keep "tcl/tk and IDLE" ticked). Run `python gemma_face.py` on its own for a demo of every mood. Timings and colors are at the top of `gemma_face.py`.

### Speaking up on her own

- **Daily greeting:** the first time you're at the computer each day (after 5 am), she says hello and mentions any reminders for today.
- **Welcome back:** after you've been away (default 10 minutes idle).
- **Check-ins:** about every 45 minutes while you're working. She asks how it's going, suggests a break, or follows up on something you talked about.
- You can limit all of this with `--quiet`, `--no-proactive`, `--checkin`, or do-not-disturb.

### Reminders

- *"Remind me in 20 minutes to stretch"*: relative times are worked out exactly, without asking the model.
- *"Remind me at 3 pm to call the vendor"* or *"remind me tomorrow at 9 to…"*: the model works out the date and time.
- *"What are my reminders?"*: she reads out the next five.
- Reminders are saved to disk, so they survive a restart.
- They always fire, even in do-not-disturb or quiet hours.

### Memory

Gemma remembers you across sessions:

- **Automatic learning:** after a conversation, while you're quiet (about 20 seconds of idle time), she picks out lasting facts about you and files them by topic. Examples are people in your life, work, preferences, routines and important dates. This happens in the background so it never slows a conversation down.
- **Voice commands:**
  - *"Remember that my sister's name is Priya"*
  - *"Forget about Priya"*
  - *"What do you know about me?"*
- **Only relevant memories are loaded.**
  - Core facts (name, where you live, job, close family) are always in her context.
  - Topic files (`family.md`, `work.md`, …) are loaded only when the conversation touches them. Topics from the previous turn stay loaded for follow-up questions.
  - Matching is done by keywords by default; with `--smart-memory` the model chooses instead.
- **Self-tidying:** when a topic file grows past 40 facts, she merges duplicates and drops outdated facts, and keeps a backup.

### One ongoing conversation

- The last 12 messages are kept word for word.
- Older messages are folded into a short rolling summary, so the conversation can go on forever without the prompt growing.
- Each summary step also adds a line to a **daily journal**.

### Everything lives in one editable folder

```
Gemma/
  soul.md               who Gemma is and how she talks (edit to change her personality or name)
  memory.md             index: core facts + one line per topic file
  memories/*.md         one file per topic, created as she learns
  journal/YYYY-MM-DD.md short summaries of each day's conversations and chat sessions
  conversation.json     recent turns + rolling summary
  reminders.json        pending reminders
  face.json             the face window's size, frame shape, keep-on-top and position
```

All of these are plain text, and you can edit them any time:

- **Rename her:** change "You are Gemma" in `soul.md`.
- **Fix a memory:** edit the line in `memories/…`.
- **Set your own name:** the first time she runs, Gemma creates `memory.md` with a placeholder name ("Name is Kapil."). Change it to your own name under **## Core**.

If an older `soul.md` / `memory.md` sits next to the script from an earlier version, it is moved into this folder automatically.

### Privacy and performance

- **Fully local:** the only network traffic is to Ollama on `localhost`, plus one-time model downloads.
- **Quick replies:**
  - The model stays loaded in memory.
  - The system prompt changes rarely, so Ollama can reuse it from cache.
  - Whisper runs on the CPU, so the GPU (e.g. a 4 GB card) is left entirely to Gemma.
