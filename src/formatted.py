"""Text with simple formatting in a tkinter window: **bold**, `code`, lists, headings and code blocks, and
links to emails. Used by the quick bar's answers and by the page about the conversation."""

import os
import re

PANEL, MUTED = "#1A1F28", "#9AA4B2"
BULLETS = ("bullet", "bullet2", "bullet3", "bullet4")  # by how many others they're under
INLINE = re.compile(r"(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\(email:\w+\))")   # **bold**, `code` and a link to an email inside a line
EMAIL_LINK = re.compile(r"\[([^\]\n]+)\]\(email:(\w+)\)")
LINK = "#6EE1FF"


class Formatted:
    """For a class with self.out, a tk.Text with a mark "answer" where the text starts, self.font,
    and self.reading: the font for answers (looks.py)."""
    on_email = None  # on_email(key): a link to an email (emails.py) was clicked

    def _format_tags(self):
        self.out.tag_configure("b", font=self.reading(10, "bold"))
        self.out.tag_configure("h", font=self.reading(11, "bold"), spacing1=4)
        mono = ("Consolas", 10) if os.name == "nt" else ("DejaVu Sans Mono", 9)
        self.out.tag_configure("code", font=mono, background=PANEL)
        for deep in range(4):  # a bullet, and those under another one
            self.out.tag_configure(BULLETS[deep], lmargin1=10 + 18 * deep, lmargin2=26 + 18 * deep)
        self.out.tag_configure("link", foreground=LINK, font=self.font(9, "underline"))
        self.out.tag_bind("link", "<Enter>", lambda _e: self.out.configure(cursor="hand2"))
        self.out.tag_bind("link", "<Leave>", lambda _e: self.out.configure(cursor="arrow"))

    def _render(self, text):
        """Write an answer at the end of the log: **bold**, `code`, lists, headings, code blocks."""
        o, in_code, indents = self.out, False, []
        lines = text.split("\n")
        for i, line in enumerate(lines):
            nl = "\n" if i < len(lines) - 1 else ""
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                o.insert("end", line + nl, "code")
                continue
            m = re.match(r"\s*#{1,6}\s+(.*)", line)
            if m:
                indents = []
                self._inline(m.group(1), ("h",))
                o.insert("end", nl, "h")
                continue
            m = re.match(r"(\s*)(?:[-*\u2022]|(\d+[.)]))\s+(.*)", line)
            if m:
                indent = len(m.group(1).expandtabs(4))
                while indents and indent < indents[-1]:
                    indents.pop()
                if not indents or indent > indents[-1]:
                    indents.append(indent)
                tag = BULLETS[min(len(indents), len(BULLETS)) - 1]
                o.insert("end", (m.group(2) or "\u2022") + "  ", tag)
                self._inline(m.group(3), (tag,))
                o.insert("end", nl, tag)
                continue
            if indents and line.strip() and line.startswith("  "):  # a paragraph under a bullet
                tag = BULLETS[min(len(indents), len(BULLETS) - 1)]
                self._inline(line.strip(), (tag,))
                o.insert("end", nl, tag)
                continue
            if line.strip():
                indents = []  # a list that comes after this starts again
            self._inline(line, ())
            o.insert("end", nl)
        while o.compare("end-2c", ">", "answer") and o.get("end-2c") == "\n":
            o.delete("end-2c")  # no blank lines left over at the end (e.g. after a code block)

    def _inline(self, line, tags):
        for part in INLINE.split(line):
            if not part:
                continue
            if m := EMAIL_LINK.fullmatch(part):
                key, tag = m[2], f"email-{m[2]}"
                self.out.tag_bind(tag, "<ButtonRelease-1>", lambda _e, key=key: self.on_email and self.on_email(key))
                self.out.insert("end", m[1], tags + ("link", tag))
            elif len(part) > 4 and part.startswith("**") and part.endswith("**"):
                self.out.insert("end", part[2:-2], tags + ("b",))
            elif len(part) > 2 and part.startswith("`") and part.endswith("`"):
                self.out.insert("end", part[1:-1], tags + ("code",))
            else:
                self.out.insert("end", part, tags)
