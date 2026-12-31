# When something goes wrong

Right-click the tray icon and choose **Open today's log**. It shows what the assistant did and what went wrong. Look there first. If there is no tray icon, open the newest file in the `logs` folder in the project folder.

There is a file for each day, kept for a week. It has what you both said in it, so read it through before you share it.

## It doesn't hear me

1. Hold **Right Ctrl**, not the left one, and keep it down while you talk.
2. In Windows, open **Settings > Privacy & security > Microphone** and let desktop apps use it.
3. If it listens to the wrong microphone, run `python src/assistant.py --list-mics` in the project folder, and start the assistant with `--mic` and the number of the right one.

## Dictation doesn't type anything

- Hold **right Alt**, not the left one, and check that **Dictate into any app** is ticked in the tray menu.
- Close other dictation tools that use the same key.
- An app that runs as administrator doesn't take text from the assistant. Choose **Copy my last dictation** in the tray menu and press **Ctrl+V** there.
- If it takes too long, [a smaller model](settings.md#pick-another-model) is faster but corrects less.

## It doesn't read my selected text

- Press the **right** Shift key twice, quickly, with no other key in between. Check that **Read selected text aloud** is ticked in the tray menu.
- If it says to select some text first, press **Ctrl+C** and paste it somewhere. If that gives you nothing, the app or page doesn't let you copy, or it's a picture of text.
- It can't get text from an app that runs as administrator.

## It understood me wrong

- Say *"undo that"* right away.
- Try again in one short sentence with one request, and use the exact name of the task or file: *"Move the budget slides task to Friday"*.
- For names and codes that it keeps hearing wrong, type them in the quick bar.
- If this happens a lot, try [a larger model](settings.md#pick-another-model).

## It answers but does nothing

It says when nothing has changed. If it only talks about what you asked, say it more directly: *"Add call the bank to my tasks"* instead of "I should call the bank some time". Also check under **Model** in the tray menu that your model has *tools*.

## It never speaks up

- A purple tray icon means do not disturb. Double-tap **Right Ctrl**.
- If the tray icon says *quiet while … uses the microphone*, that app keeps it quiet. For a noise remover or dictation tool, run `python src/calls.py` to see its name, and add it to `settings.json` in the assistant's folder: `"not_a_call": ["nvidia broadcast.exe"]`. Then restart.
- Check that you didn't start it with `--no-proactive` or `--quiet`.

## It's slow

- The first answer after a start is slow, because the model is being loaded.
- Pick a smaller [context window](settings.md#give-the-model-more-room) or a smaller model.
- Run `ollama pull embeddinggemma` once if you haven't. Without it, each answer starts seconds later.
- Turn thinking off: *"turn thinking off"*.

## It forgets what I just said

Look at the top of the quick bar. If the part that's used is yellow, the oldest messages are being left out. Press **New** for a new subject, or pick a larger context window.

## It can't read my calendar or emails

- Open classic Outlook. The new Outlook can't be read.
- Run `python src/outlook.py` for the calendar or `python src/outlook_mail.py` for emails. They say what's wrong.
- Your company may block it. Then it can't be used on that computer.

## It can't look at a picture or a file

- For pictures, your model needs *vision* (see the **Model** menu).
- A file with a password, or a company label that encrypts it, can't be read.
- A long scanned PDF has no text to read. Attach a few pages as pictures.

## It says that it can't reach Ollama

Start the Ollama app, or run `ollama serve`.

## Start it again

Right-click the tray icon, choose **Quit Gemma**, and start it again. If it hangs, end its Python process in Task Manager. Nothing that was saved is lost.

More is under [Troubleshooting](../README.md#troubleshooting) in the main README.
