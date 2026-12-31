# Settings

Most settings are in the tray menu: right-click the tray icon. Others are options that you add when you start the assistant. Your choices in the tray menu are remembered, unless it says otherwise below.

## The tray menu

| Item | What it does |
|---|---|
| **Ask Gemma** | Opens the [speech bubble](talking.md#go-on-in-the-speech-bubble), ready to type in |
| **Overview** | [Everything it keeps and does for you](quick-bar.md#see-everything-it-keeps-and-does-for-you) |
| **Hands-free: listen for my reply after speaking** | [Answer without a key](talking.md#have-a-conversation-without-keys) |
| **Send my screen when I talk** | [Lets it see your screen](talking.md#let-it-see-your-screen), until you quit |
| **Dictate into any app (hold right Alt)** | [Typing by voice in other apps](dictation.md) |
| **Copy my last dictation** | Puts it on the clipboard. It's there once you've dictated something. |
| **Read selected text aloud (press right Shift twice)** | [Listening to a text from any app](reading-aloud.md) |
| **Do not disturb** | [Keeps it quiet](talking.md#keep-it-quiet), until you quit |
| **Show face** | An animated face on your screen |
| **Face** | Which face that is: [eyes and a mouth, the wave ring or the particle sphere](talking.md#see-its-face). Choosing one also shows it. |
| **Show what you both say (speech bubble)** | [The speech bubble](talking.md#go-on-in-the-speech-bubble). Without it, holding Right Ctrl or pressing Ctrl+Alt+Space opens the quick bar. |
| **Suggest what to ask next** | Shows up to three suggestions under an answer, which you can click to send. Untick it to have none. |
| **Copy replies to the clipboard** | Puts each answer on the clipboard |
| **Model** | [Another model](#pick-another-model) |
| **Context window** | [How much it can read at once](#give-the-model-more-room) |
| **Folders I can manage** | [The folders it may work in](files.md#give-it-a-folder) |
| **Open Gemma's folder** | Its memory, goals, reports and settings |
| **Open today's log** | [What it did and what went wrong](troubleshooting.md) |
| **Quit Gemma** | Stops it |

## Pick another model

Open **Model** and choose one. It switches after the current answer and tells you when it's ready.

- The menu says what each model can do. The ones above the line can do everything the assistant needs: **vision** (pictures), **tools** (tasks, reminders and everything else it does for you) and **thinking**.
- To add one, run `ollama pull` with its name. It appears within about 30 seconds.
- *runs in the cloud* means that what you say, and your notes that go with it, leave your computer.

A larger model makes fewer mistakes but is slower.

## Give the model more room

Open **Context window** and pick a size. **8k** is a good start. More room lets it take in more of your goals, notes, conversation and files, but needs more memory on your graphics card. Go up one step at a time. If answers become much slower, go back.

## Change how it talks

Say what you want, and say *"yes"* when it reads the rule back:

- *"From now on, keep your answers short"*
- *"From now on, call me captain"*
- *"What have I asked you to change?"*
- *"Forget the rule about short answers"*

It keeps up to 12 rules. They're in `soul.md` in the assistant's folder, with its mission and tone, and you can edit that file.

## Give it another name

Start it once with the name:

```bat
"Start Assistant.bat" --name Friday
```

It remembers that.

## Set when it may speak up

Add these when you start it:

| Option | What it does |
|---|---|
| `--checkin 30` | A check-in about every 30 minutes instead of 45 |
| `--quiet 22-7` | No check-ins between 22:00 and 7:00 |
| `--work-hours 9-18` | Your working hours, for free time and the wrap-up |
| `--no-proactive` | Nothing by itself, except reminders and your routines |

To use an option each time, make a shortcut to `Start Assistant.bat` and add the option at the end of **Target** in its properties.

## Turn a part off

| To stop… | Do this |
|---|---|
| dictating with right Alt | Untick **Dictate into any app** in the tray menu. For another key, start with `--dictate-key f9` |
| reading selected text aloud | Untick **Read selected text aloud** in the tray menu. For another key to press twice, start with `--read-key f8` |
| the internet | Start with `--no-web` |
| reading your calendar | Start with `--no-calendar` |
| reading your emails | *"Stop making tasks from my emails"*, or start with `--no-email` |
| learning from conversations | Start with `--no-learn` |
| briefings before meetings | *"Stop briefing me before meetings"* |
| questions after meetings | *"Stop asking me after meetings"* |
| nudges about your goals | *"Stop nudging me about my goals"* |
| the wrap-up | *"Stop the daily wrap-up"* |

[All options](../README.md#startup-options) are in the main README.

## Back up what it knows

Everything it knows about you is in the `Assistant` folder in the project folder. Quit the assistant and copy that folder. To move to another computer, put the copy in the same place there. It has private notes in it, so keep it somewhere safe.
