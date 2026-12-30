# Routines and skills

A **routine** is something it does regularly by itself. A **skill** says how it does a whole job. They work together: a routine can use a skill.

## Set up a routine

Say what to do and how often:

- *"Every weekday at 9, go through my tasks and tell me what matters most"*
- *"Keep an eye on my overdue tasks. Check every two hours between 9 and 5, and only tell me if there's something"*
- *"Be my fitness coach. Every morning at 7, ask me whether I worked out"*
- *"Every weekday at 8 am, tell me which meetings I have"*

It tells you what it set up and when it runs first.

**Tip:** say *am* or *pm* with the time. If nothing is set up, say the time that way and try once more. *"What are my routines?"* shows what's there.

**A routine can look at** your tasks, reminders, calendar, conversations and notes. It can't use the internet, and it only reads emails with the *process emails* skill. If you ask for more, such as the weather every morning, it says that it can't.

**It never changes anything by itself.** It asks, and your yes does it.

## Manage your routines

Each routine gets a name, such as *morning review*. You can give it one yourself: *"Every weekday at 9, do a morning review: go through my tasks and tell me what matters most"*.

- *"What are my routines?"*
- *"Move the morning review routine to 10 am"*
- *"Pause the morning review"*, and later *"resume the morning review"*
- *"Do the morning review now"*
- *"Remove the morning review"*

## Use a skill

| Skill | What it does | Say |
|---|---|---|
| process emails | Reads new emails, suggests tasks, says who still has to answer | *"Process my emails"* |
| reply drafts | Drafts replies and reminders | *"Use the reply drafts skill"* |
| status report | Drafts your status report | *"Draft my status report"* |
| focus check | Says what today went to, and the next step for a goal | *"Do a focus check"* |
| plan | Plans a bigger request, shows the plan and carries it out | *"Use the plan skill to write a proposal for moving our order interface to events"* |

You can also pick one under **+**, **Skills** in the quick bar and then type your request. *"What skills do you have?"* lists them.

**When to use plan:** when you want to see the plan first, or when things have to be looked up along the way. For a short text, just ask. That's faster and often as good.

## Put a skill on a schedule

- *"Process my emails every weekday at 8 am"*
- *"Every Friday at 3 pm, draft my status report"*

## Change how a skill works

Say what it should do differently, with the name of the skill:

- *"In the plan skill, always end with the costs"*
- *"When you process my emails, never make a task of a survey"*

It repeats the change and saves it after your *"yes"*.

## Make your own skill

You need no programming for this, only a text file.

1. In the assistant's folder, open `skills` and make a folder called `client-brief`. (Make `skills` first if it isn't there.)
2. In it, make a file `SKILL.md` with this text:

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
3. Say *"Use the client brief skill for Contoso"*.

- **description** decides when it's used, so put it in the words that you'd say.
- **first** are functions that always run, and **tools** are ones that it may choose from. The names are in the lists `ONLY_TELLS` and `MAY_PROPOSE` near the top of `src/skills.py`.
- Keep the text short: ten clear lines at most.

More about this is in [Skills](../README.md#skills) in the main README.
