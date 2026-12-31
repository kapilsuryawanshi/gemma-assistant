# Memory

The assistant remembers you from one day to the next. Everything it knows is in text files on your own computer.

## Teach it something

- **By itself:** when you've stopped talking for about 20 seconds, it picks lasting facts out of what you said: people, work, preferences, dates.
- **By asking:** *"Remember that my sister's name is Priya"*. That's saved at once.

For a plan or a promise, it also keeps whether it's still open. Tell it when something is done or off, such as *"The Lisbon trip is off"*, and it stops bringing it up.

You don't have to repeat yourself. It finds the notes that fit your question, also when you use other words.

## Ask what it knows

- *"What do you know about me?"*
- *"What do you remember about my sister?"*
- *"What did we talk about yesterday?"*
- *"What was I working on last week?"*
- *"What did we talk about on Monday?"*

The **Memory** tab of the [overview](quick-bar.md) lists every note, with what kind it is and the conversation it's from.

## Ask about your work

It also looks through everything it has collected about your work: what was decided in meetings, your conversations, tasks, emails and evidence. One answer can put all of these together.

- *"Why did we postpone the go-live?"*
- *"Bring me up to speed on Northwind"*
- *"What's holding up the scanner order?"*

Under the answer you see which meeting, conversation or email it's from. Click an email to open it. When it says *"probably"*, no source says it outright, so check them when it matters.

It can only join what it knows. Tell it what came out of your [meetings](calendar-and-meetings.md), and the answers get better.

## See where a project stands

For a project that comes up often, it keeps a short page by itself: where it stands, what was decided and why, who does what, and what's still open. It updates the page at quiet moments.

- *"Where does Northwind stand?"* is answered from it.
- To read the page, open the [overview](quick-bar.md), go to **Memory** and click **Open the page** under the project.
- You can change the page. What you write stays. If you delete it, it isn't made again.

Behind each line you see which meeting, conversation or email it's from.

## Make it forget

| Say | What happens |
|---|---|
| *"Forget about Priya"* | Removes the notes about Priya |
| *"Delete the note about my uncle's sleeping time"* | Removes that note |
| *"Undo that"* | Brings back what it just forgot (within 10 minutes) |
| *"Restore that memory"* | Does the same, for up to 30 days |

*"Forget it"* alone removes nothing, because it doesn't say what.

Forgotten notes stay in `forgotten.json` for at least 30 days, so that you can get them back. To remove them for good right away, delete that file.

## Correct it by hand

Right-click the tray icon and choose **Open Gemma's folder**.

- `memory.md` has the most important facts. The first eight always go along with your question, so keep your name, place and job at the top.
- `memories` has one file per subject. Change or delete a line there, and keep the date at the start of it.

## When it learns

| What | When it's learned |
|---|---|
| What you say, and what you type in the speech bubble | Soon after, when it's quiet |
| What you type in other conversations, and news that came with a command | When the day is over, or after the evening wrap-up |
| Texts and pictures that you attach | Only when you ask it to remember something |

To stop it from learning by itself, start it with `--no-learn`. *"Remember that…"* still works.
