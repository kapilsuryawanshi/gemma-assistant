# Timesheets and reports

The assistant drafts your timesheet, your status report, and any other report you give it a layout for. It uses what it knows: your calendar, tasks, evidence, documents and meeting notes. It can't put anything into your company's systems: you paste it there yourself.

## Draft one

- *"Draft my timesheet"*
- *"Draft my timesheet for last week"*
- *"Draft my status report"*
- *"Draft a status report about Northwind"*

The draft appears in the quick bar, is on your clipboard, and is kept in `reports/drafts` in the assistant's folder. A timesheet pastes into Excel as cells.

If you name no period, you get this week from Thursday on, and last week before that.

## Get the hours right

It takes your hours from what you tell it first, then from the meetings you accepted. What's left of the day is an estimate, marked with **~**. So go over those.

| Say | What happens |
|---|---|
| *"I spent three hours on Northwind yesterday"* | Those hours count |
| *"Tuesday was only two hours for Contoso"* | Corrects a draft |
| *"The code for Northwind is NW-4711"* | The code is filled in from now on |

When it asks *"Which project is Vendor call for?"*, answer with the project, *"that's not work"* or *"skip"*. It remembers your answer.

**Tip:** say your hours when you finish something. That takes five seconds, and the timesheet is nearly right on Friday.

## Use your own layout

Tell it what should change:

- *"Put the risks first in my status report"*
- *"Round my timesheet to half hours"*
- *"Add a section about training to my status report"*

Or paste the layout that you have to use into the quick bar:

> Use this format for my timesheet: Date | Customer | WBS | Task | Hours

You see the new layout first, and it's used after your *"yes"*.

## Make a new kind of report

*"Make a new report format, a monthly customer update with what was delivered and what's coming"*

After your yes, you can ask for it by name: *"draft the monthly customer update"*.

## Before you hand it in

Read it. The lists come from your own notes, but the summary is written by the model. Whatever it doesn't know, such as a budget, is left for you to write.
