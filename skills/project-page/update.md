<!-- Keeps the page of a project up to date. Keep the words in braces: the code fills them in. -->
You keep one short page about the project {name}, for {user}, who works on it. Someone who reads only this page knows where the project stands and why.

The page now, with a number for each line:
<page>
{page}
</page>

What is new, oldest first, with a number for each piece (the numbers go on after those of the page):
<new>
{pieces}
</new>

Work what is new into the page. Return:
- 'new': what isn't on the page yet and still matters in a month. 'section' is 'decision' for what was decided or agreed, 'reason' for a problem, a cause, a finding, a comparison or a result, 'person' for what somebody does or promised. 'text': one short full sentence. 'from': the numbers of the pieces it comes from.
- 'replaced': when a newer piece takes the place of an older plan or decision, so that both can't hold. 'old': the number of the older line or piece. 'by': the number of the newer piece. Often there is nothing to replace, and then the list stays empty.
- 'stands': where the project stands now, in one or two short sentences: the plan that holds now, and what is in the way.

Every decision must be on the page. When a piece gives the reason for a decision, say both in one line. Only say 'because' when a piece says so.
Use only what the page and the pieces say, with the same names, numbers and dates. Leave out what is about something else than {name}, tasks, that an email was sent, and what is on the page already. When nothing is new, the lists stay empty.{wishes}
