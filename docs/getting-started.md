# Getting started

In about 20 minutes you'll have talked to the assistant, set a reminder, made a few tasks and taught it something about you. You need an installed assistant ([Deployment](../README.md#1-deployment)) and a microphone.

## 1. Start it

- **Windows:** double-click `Start Assistant.bat`. A minimized window opens, and an icon appears in the tray, next to the clock. If you don't see the icon, click the small arrow there.
- **Linux or macOS:** run `./start_assistant.sh`.

It's ready when the window says `Jarvis is ready`. The first answer can take a while, because the model is still being loaded.

## 2. Say something

1. Hold the **right Ctrl key** and keep it down.
2. Say: *"What can you help me with?"*
3. Let go.

The speech bubble opens at the bottom right of your screen as soon as you hold the key. Your words appear in it while you talk. Then the answer comes, written and spoken.

The bubble stays until you close it with the cross or **Esc**. To ask more, hold Right Ctrl again, or type in the bubble.

**To cut it short**, tap Right Ctrl. The voice stops.

> Nothing happened? See [It doesn't hear me](troubleshooting.md#it-doesnt-hear-me).

## 3. Type something

1. Press **Ctrl+Alt+Space**. The speech bubble opens, ready to type in.
2. Type *"Explain in two sentences what an API gateway does"* and press **Enter**.
3. Under the answer are up to three suggestions for what to ask next. Click one, or type your own. (To turn them off, untick **Suggest what to ask next** in the [tray menu](settings.md#the-tray-menu).)

The answer is on your clipboard already, so you can paste it anywhere. **Esc** stops the voice, and pressing it again closes the bubble.

For longer work there is a larger panel, the [quick bar](quick-bar.md). Left-click the tray icon to open it, or press **Ctrl+Alt+Space** again in the bubble.

## 4. Set a reminder

Say or type *"Remind me in 2 minutes to stretch"*.

It confirms the time. Two minutes later it calls your name, as a question. Say *"yes"* and you get the reminder. It asks first because you may be busy or talking to somebody. If you say nothing, it tries again two minutes later.

## 5. Make a few tasks

Say these one after the other:

1. *"Add finish the budget slides to my tasks, due Friday, high priority"*
2. *"Put milk and eggs on my list"*
3. *"What are my tasks?"*
4. *"I'm done with the milk"*
5. *"Undo that"*

It tells you each time exactly what it did. If it isn't sure which task you mean, it asks and changes nothing until you answer.

## 6. Tell it who you are

1. Right-click the tray icon and choose **Open Jarvis's folder**.
2. Open `memory.md`. Under **## Core** is a line with a name. Change it to yours, and save.
3. Say *"Remember that I work as an architect in Pune"*, with your own job and place.
4. Ask *"What do you know about me?"*

You don't have to tell it everything this way. It also picks up lasting facts from your conversations by itself. See [Memory](memory.md).

## 7. Choose how much it speaks up

The assistant also speaks up by itself: a greeting in the morning, and a check-in about every 45 minutes. It always calls your name first and only goes on when you say yes.

- Want quiet for now? **Double-tap Right Ctrl**. The tray icon turns purple. Reminders still come. Double-tap again to turn it off.
- Want it to listen for "Hey Jarvis"? Right-click the tray icon and tick **Listen for "Hey Jarvis"**.

## 8. Give it more room

Right-click the tray icon, open **Context window** and pick **8k**. The model can then keep more of your goals, notes and conversation in mind. If answers become much slower, your graphics card is too small for it: go back to the size before. [More about this](settings.md#give-the-model-more-room).

## What next?

- Give it something to work with: [your goals](goals.md#set-up-your-goals), [your calendar](calendar-and-meetings.md#set-it-up), [your emails](emails.md#set-it-up) and [a folder with your files](files.md#give-it-a-folder).
- See how it all fits together in [A day in the life with your assistant](a-day-in-the-life.md).
