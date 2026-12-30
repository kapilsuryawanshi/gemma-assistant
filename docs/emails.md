# Emails and what others want

The assistant reads the inbox and sent emails of **classic Outlook** on Windows. It suggests a task when an email asks something of you, remembers who owes you an answer, and drafts replies. It can't send, move or delete an email.

## Set it up

1. Keep Outlook open.
2. In the project folder, run `python src/outlook_mail.py`. It reads a few recent emails, or says what's wrong.
3. Run `python src/emails.py`. It shows which tasks it would suggest from the last two days, without saving anything.

From then on it looks every five minutes. The first time, it goes back a week.

To stop it: *"stop making tasks from my emails"*.

## Get tasks out of your emails

It looks for them by itself and **suggests** them. Nothing is on your task list until you accept it. To look now, say *"process my emails"*.

| In the email | What happens |
|---|---|
| Somebody asks you for one thing | It suggests that as a task, with the day if there is one |
| Somebody asks you for several things | Still one task: *respond to the 4 action items in the email from Priya Shah about Kick-off*, for the earliest day |
| You promised something | It suggests a task for that too |
| You asked somebody for something | It [waits for the answer](#chase-answers) with you |
| News, tips, newsletters | Nothing |

**Accept or dismiss them** in the [overview](quick-bar.md#see-everything-it-keeps-and-does-for-you), at the top of the **Tasks** tab under **Suggested from your emails**. You see what the email asks for, and a link that opens it in Outlook. **Undo** takes your choice back.

Or answer when a check-in names them: *"yes"*, *"only the first one"*, *"dismiss both"*, *"not now"*. *"Undo that"* works here too. What you don't decide stays there: a small number on the overview's icon and on the tray icon shows how many wait, and a check-in asks about them once a day. What you dismiss doesn't come back.

![Suggested tasks in the overview, with Accept and Dismiss](images/suggested-tasks.png)

A task that you accepted keeps the link to its email in the overview.

**Tip:** make an Outlook folder called **Action**, **To do** or **Follow up**. An email that you put there always gives a suggested task.

- *"What do my emails need from me?"*
- *"Did I get an email from Marta?"*
- *"Open the email about the cost estimate"* opens it in Outlook. In the quick bar, you can click the link under the answer.
- *"That's not for me"* dismisses a suggestion that it has just named.

![Links to the emails under an answer](images/email-links.png)

## Decide what each request deserves

Say *"sort my actions"*. For each thing that others want from you, it says which goal it seems to support and suggests what to do. Nothing changes until you decide:

| Say | What happens |
|---|---|
| *"yes"* | It does what it suggested |
| *"do it"* | It stays on your list, for today if it has no day |
| *"do it quickly"* | It joins the things that take minutes |
| *"schedule it for Thursday"* | It gets that day |
| *"delegate it to Tom"* | It's marked as being with Tom, and it asks about it after two working days |
| *"ignore it"* | It's taken off your list |
| *"skip"*, *"why?"*, *"that's enough for now"* | Leaves it open, explains, or stops |

You can also do one at a time: *"delegate the supplier list to Tom"*, *"does the survey support my goals?"*, *"what have I delegated?"*

The suggestion is an estimate from the title and the subject only.

## Reply

When you decide about something that a person asked for, you get a draft: that you're on it, that it'll be later, that Tom takes over, or a polite no.

1. Change it if you like: *"make it shorter"*, *"say that I need the settings first"*.
2. Click the link to open the email in Outlook, and choose Reply there.
3. Paste. The draft is on your clipboard.
4. Fill any gaps, such as `[your answer]`, read it, and send it yourself.

*"Show my drafts"* lists the drafts that you haven't used yet.

## Chase answers

- *"Who hasn't answered me yet?"*
- *"Did Tom reply about the quote?"*
- *"Send Tom a reminder about the quote"* drafts one. Sending it is up to you.
- *"I already got it"* ends the waiting.

It also tells you by itself when an answer hasn't come after two working days, or after the day you named.
