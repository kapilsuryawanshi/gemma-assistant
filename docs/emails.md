# Emails and what others want

The assistant reads the inbox and sent emails of **classic Outlook** on Windows. It makes tasks of what they ask, remembers who owes you an answer, and drafts replies. It can't send, move or delete an email.

## Set it up

1. Keep Outlook open.
2. In the project folder, run `python src/outlook_mail.py`. It reads a few recent emails, or says what's wrong.
3. Run `python src/emails.py`. It shows which tasks it would make of the last two days, without saving anything.

From then on it looks every five minutes. The first time, it goes back a week.

To stop it: *"stop making tasks from my emails"*.

## Get tasks out of your emails

This happens by itself. The next check-in tells you what's new. To do it now, say *"process my emails"*.

| In the email | What happens |
|---|---|
| Somebody asks you for something | It becomes a task, with the day if there is one |
| You promised something | That becomes a task too |
| You asked somebody for something | It [waits for the answer](#chase-answers) with you |
| News, tips, newsletters | Nothing |

**Tip:** make an Outlook folder called **Action**, **To do** or **Follow up**. An email that you put there always becomes a task.

- *"What do my emails need from me?"*
- *"Did I get an email from Marta?"*
- *"Open the email about the cost estimate"* opens it in Outlook. In the quick bar, you can click the link under the answer.
- *"That's not for me"* removes a task that isn't yours.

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
