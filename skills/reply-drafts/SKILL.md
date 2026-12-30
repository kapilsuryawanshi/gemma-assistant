---
name: reply-drafts
description: Drafts replies and reminders to people for the user to review. Use when the user wants reminders to people who haven't answered, or wants to see or change the drafts.
tools: remind_person, show_drafts, change_draft
answer: results
---
- When someone owes the user an answer and the user wants to follow up, call remind_person. Without a name, it drafts one for everybody who is late.
- When the user wants to see or hear the drafts, call show_drafts.
- When the user wants the text of a draft to be different, call change_draft.

Drafts are never sent. The texts are in the other files:

- replies.md: the text of each kind of reply
- change.md: how a draft is rewritten when the user asks for that
