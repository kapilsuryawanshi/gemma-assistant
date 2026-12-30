# Goals

This is what the assistant is for: helping you reach your goals, such as the objectives in your yearly appraisal. You give it your goals once. During the year it collects what you did for them, and at the end you get a file to fill in your form from.

## Set up your goals

1. Right-click the tray icon, choose **Open Jarvis's folder**, and open `goals.md`.
2. Paste your goals under **My goals**, as they are: objectives, weightage, sub-items, measures, due dates. A list, plain lines or a table from Excel all work. If they're all for the same period, write that at the top, such as *January to December 2027*.
3. Describe your role under **My role and responsibilities**. It uses that when you ask whether to take something on.
4. Save, and say *"read my goals"*.
5. It tells you what it found, and what doesn't add up, such as weightages that aren't 100% in total. Open `goals-outline.md` in the same folder to see all of it.
6. Say *"yes"* if it's right. If not, say what's wrong: *"G4 is part of G3"* or *"G5 isn't a goal"*.

After your yes, each goal in `goals.md` has an ID in front of it, such as `[G3]`. You can change the text any time, but leave the IDs where they are.

A made-up example of the file:

```
# My role and responsibilities
Solution architect for the Northwind and Contoso accounts.

# My goals
January to December 2027

1. Delivery excellence (60%)
   a. Finish the Northwind migration by June 30
   b. No critical incidents after go-live
2. Pass the cloud architect certification (40%), by September 30
```

## Ask about them

- *"What are my goals?"*
- *"What's in goal two?"*
- *"How far am I with goal 2?"*
- *"Which tasks do I have for goal 2?"*
- *"They asked me to take on support tickets. Should I?"* It compares that with your role and goals. It's an opinion, and the decision is yours.

## Collect evidence all year

| When | What to do |
|---|---|
| You did something worth noting | *"I presented the migration design to the customer, that's for goal 1"* |
| It asks what came of it and where the proof is | *"they signed it off, it's in Priya's email"*, or *"skip"* |
| You finish a task that counts towards a goal | Nothing: it's logged by itself |
| It asks whether a finished document is evidence | *"yes"*, *"yes, the customer approved it"*, *"no, it's for goal 2"*, *"not yet"* or *"no"* |

It keeps only *where* the proof is, such as an email or a file. It doesn't copy it, so keep the original.

**Look and correct**

- *"What evidence do I have?"* also names the goals that have none.
- *"What evidence do I have for goal 2?"*
- *"The proof for the design review is on SharePoint"*
- *"Remove the last evidence"*
- *"Which of my documents can be evidence for my goals?"* looks through [your folders](files.md).
- *"Stop suggesting documents as evidence"* turns those questions off.

## Plan a goal

1. Say *"let's plan goal 2"*.
2. Answer its questions: how many hours a week you have, what's done already or has to be in it, and a date if the goal has none.
3. It proposes steps with hours and dates, and says so when they don't fit in the time you have. The whole plan is in `goal-plans.md`.
4. Change it until it's right: *"make it three hours a week"*, *"leave out the workshop"*, *"the runbook takes ten hours"*, *"add a training session"*.
5. Say *"yes"*. The steps are now tasks on your list.

The hours are guesses, so correct the ones you know better.

Later: *"What's next in my plan for goal 1?"*, or *"reschedule my plan"* when you've fallen behind.

## Review your week

On Friday from 3 pm, or on Monday morning if that didn't happen, it offers a weekly review. You can also ask: *"let's do my weekly review"*.

You hear what you did for which goal, which goal has had no attention for four weeks, what's late and what's next. For only the documents you worked on, ask *"what did I work on this week?"*

## Get the results for your appraisal

Say *"create my goal results"*. The file `goal-results.md` has:

1. what's missing: goals without evidence, and evidence without proof
2. for each goal, a draft response, all evidence with dates, and open tasks

The file is there at once with plain drafts. When it's quiet, the model writes better ones, so look again after some minutes. **Read them before you use them**: they can say something too strongly.

Do this a few times a year, not only at the end. Then there's still time to fill the gaps.
