# Calendar and meetings

The assistant reads the calendar of **classic Outlook** on Windows. It only reads: to book, move or answer a meeting, use Outlook.

## Set it up

1. Keep Outlook open.
2. In the project folder, run `python src/outlook.py`. It prints your next seven days, or says what's wrong.
3. If it says that something is missing, run `python -m pip install -r requirements.txt` and try again.

It starts with your main calendar. For others:

- *"What other calendars do I have?"*
- *"Use my Personal calendar too"*
- *"Stop reading my Personal calendar"*

## Ask about your day

- *"What's on my calendar today?"*, then *"and on Friday?"*
- *"What's my next meeting?"*
- *"When is the design review meeting?"*
- *"What does next week look like?"*

## Find time

- *"When am I free tomorrow?"*
- *"Am I free at 3 pm?"*
- *"When do I have two hours free this week?"*

It looks within your [working hours](settings.md#set-when-it-may-speak-up), unless you name a time.

## Before a meeting

About ten minutes before a meeting with others it tells you where it is, which open tasks go with it and what you decided last time. Turn that off with *"stop briefing me before meetings"*.

## After a meeting

It doesn't record meetings. It asks you afterwards, and you tell it in a minute what came out.

1. After a meeting of at least 20 minutes, it calls your name when your microphone is free. Or start yourself: *"let's debrief the budget sync"*.
2. Tell it in short sentences, with a name in each:
   > "We decided to go with Postgres. I'll update the design by Friday. Priya sends the test results on Monday."
3. Listen to what it reads back. Correct it within five minutes: *"no, Tom does that"*, *"leave out the test results"*, *"and I also have to call the vendor"*.

| What you said | Where it goes |
|---|---|
| What was decided | The notes of that meeting |
| What you'll do | [Your tasks](reminders-and-tasks.md#tasks) |
| What others will do | The [answers you're waiting for](emails.md#chase-answers) |
| What you achieved | [Evidence](goals.md#collect-evidence-all-year) for a goal, after your yes |

This also works without Outlook: just start yourself.

**Not now?** *"Later"* makes it ask again after half an hour, and *"no"* skips this meeting. *"Stop asking me after meetings"* turns it off.

## Look back

- *"What did we decide in the design review?"*
- *"What came out of my meeting on Monday?"*
