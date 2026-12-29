"""Text with simple formatting in a tkinter window: **bold**, `code`, lists, headings and code blocks. Used by
the quick bar's answers and by the page about the conversation."""

import os
import re

PANEL, MUTED = "#1A1F28", "#9AA4B2"
INLINE = re.compile(r"(\*\*[^*\n]+\*\*|`[^`\n]+`)")   # **bold** and `code` inside a line


class Formatted:
    """For a class with self.out, a tk.Text with a mark "answer" where the text starts, and self.font."""

    def _format_tags(self):
        self.out.tag_configure("b", font=self.font(10, "bold"))
        self.out.tag_configure("h", font=self.font(11, "bold"), spacing1=4)
        mono = ("Consolas", 10) if os.name == "nt" else ("DejaVu Sans Mono", 9)
        self.out.tag_configure("code", font=mono, background=PANEL)
        self.out.tag_configure("bullet", lmargin1=10, lmargin2=26)

    def _render(self, text):
        """Write an answer at the end of the log: **bold**, `code`, lists, headings, code blocks."""
        o, in_code = self.out, False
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
                self._inline(m.group(1), ("h",))
                o.insert("end", nl, "h")
                continue
            m = re.match(r"\s*(?:[-*\u2022]|(\d+[.)]))\s+(.*)", line)
            if m:
                o.insert("end", (m.group(1) or "\u2022") + "  ", "bullet")
                self._inline(m.group(2), ("bullet",))
                o.insert("end", nl, "bullet")
                continue
            self._inline(line, ())
            o.insert("end", nl)
        while o.compare("end-2c", ">", "answer") and o.get("end-2c") == "\n":
            o.delete("end-2c")  # no blank lines left over at the end (e.g. after a code block)

    def _inline(self, line, tags):
        for part in INLINE.split(line):
            if not part:
                continue
            if len(part) > 4 and part.startswith("**") and part.endswith("**"):
                self.out.insert("end", part[2:-2], tags + ("b",))
            elif len(part) > 2 and part.startswith("`") and part.endswith("`"):
                self.out.insert("end", part[1:-1], tags + ("code",))
            else:
                self.out.insert("end", part, tags)
