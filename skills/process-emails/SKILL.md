---
name: process-emails
description: Processes the new Outlook emails, writes down what they ask for, and tells who still has to answer. Use when the user wants their emails or inbox processed or worked through.
first: process_emails, waiting_for
instead_of: check_email, email_tasks
answer: results
---
Read all new emails to the end. Then say which tasks came out of them, and which answers from others are still missing.

The questions that the model gets about each email are in the other files:

- kind.md: is there something to do at all?
- received.md: what does an email to the user ask for?
- sent.md: what did the user ask others for, and promise?
- answered.md: is this the answer that the user was waiting for?
