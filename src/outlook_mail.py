"""Reads the emails in classic Outlook on this computer, and opens one there when you ask. Nothing leaves the computer.

It works like outlook.py, which explains why this is a small program of its own. It has no code that writes, moves,
marks, deletes or sends an email. To check that it works on your computer:

    python src/outlook_mail.py

Two things about emails that the calendar doesn't have:

    Outlook may ask   Who sent an email and what it says are fields that Outlook protects. As long as Windows says that
                      your antivirus is on and up to date, Outlook lets a program on this computer read them, unless
                      your company has set it otherwise. Then it asks you each time, or refuses. When it asks,
                      emails.py stops reading by itself, so that the question doesn't keep coming back. (Microsoft:
                      learn.microsoft.com/office/vba/outlook/how-to/security/security-behavior-of-the-outlook-object-model)
    Emails move       An email's own number in Outlook can change when it goes to another folder or an archive. So its
                      internet ID, which stays the same, is kept too, and opening looks for that one if needed.
                      New emails are looked for in all your folders, because you may have filed them already.
"""

import ctypes
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta

import outlook

SECONDS = 60             # longest that a reading may take
MOST_LOOKED_AT = 2000    # in one folder
MOST_READ = 40           # emails in one reading; the rest comes with the next one
MOST_TEXT = 12000        # characters of one email
INBOX, SENT = 6, 5       # olFolderInbox, olFolderSentMail
MINIMIZED, NORMAL = 1, 2 # olMinimized, olNormalWindow
MAIL_ITEMS = 0           # olMailItem: what a mail folder holds
PROPERTY = "http://schemas.microsoft.com/mapi/proptag/"
MESSAGE_ID, HEADERS, TO_ME, CC_ME = "0x1035001F", "0x007D001F", "0x0057000B", "0x0058000B"
ASKING = "[reading protected fields]"   # written to stderr before the first one, so that a question can be recognized
READ_ONE = "[read one]"                 # ... and after the first email: it wasn't a question, it's only slow
MOST_SECONDS = 25                       # for finding the new emails in all folders; the inbox and its folders come first
NOT_FILED = (3, 4, 5, 16, 19, 20, 21, 22, 23)   # deleted, outbox, sent, drafts, conflicts and other sync problems, junk
PUBLIC = 2                              # olExchangePublicFolder
NOT_EXCHANGE = 3                        # olNotExchange: a data file, among others
# A folder in the inbox where you put what you have to do something about
ACTION_FOLDER = re.compile(r"(?:^|/)[\W\d_]*(?:actions?|action (?:required|needed|items?)|to[- ]?do|follow[- ]?ups?|(?:needs|for) (?:action|follow[- ]?up))[\W\d_]*$", re.I)

WHY = {  # what's said when it doesn't work
    "windows": "I can only read the emails in Outlook on Windows.",
    "pywin32": "To read your emails I need the pywin32 package. Run pip install pywin32, then start me again.",
    "closed": "Outlook isn't open, so I can't get to your emails. Please open Outlook and ask me again.",
    "missing": "I can't find classic Outlook on this computer. The new Outlook doesn't let other programs read emails.",
    "blocked": outlook.WHY["blocked"],
    "asks": "Outlook asks for permission each time a program reads emails, so I've stopped reading them by myself. "
            "Your company or your antivirus settings decide that. Once it's changed, say check my email.",
    "denied": "Outlook refused to let me read your emails, so I've stopped trying. Your company may not allow it. "
              "If that changes, say check my email.",
    "busy": "Outlook is busy or shows a question, so I can't get to your emails right now. Please look at Outlook, then ask me again.",
    "gone": "I can't find that email in Outlook any more. It may have been deleted, or moved to another mailbox.",
    "failed": "Something went wrong with your Outlook emails. The details are in my window."}


class MailError(Exception):
    """why: a key of WHY. str() is what to say, detail is for the console."""
    def __init__(self, why, detail=""):
        self.why = why if why in WHY else "failed"
        self.detail = detail
        super().__init__(WHY[self.why])


# ================================================================ for the assistant

def read(since, known=None, back=None, seconds=SECONDS, most=MOST_READ):
    """The emails that came into the inbox (and those filed in a folder or a data file) and that were sent since a moment, oldest first.
    known: {'id': 'folder'} of those that needn't be read again, unless they're in another folder now.
    back: from when on in a folder for actions, where you may put an email days after it came.
    Returns {"mails": [...], "more": bool}: with more, there are newer ones that didn't fit."""
    got = _ask({"do": "read", "since": f"{since:%Y-%m-%d %H:%M}", "back": f"{min(back or since, since):%Y-%m-%d %H:%M}", "known": dict(known or {}), "most": most}, seconds)
    return {"mails": got["mails"], "more": got["more"]}


def show(mail, seconds=SECONDS):
    """Opens an email in Outlook. mail: {"id", "store", "mid"} as they were read. Returns {"id", "store"}: where it is now."""
    try:  # you've just asked for it, so Outlook's window may come to the front
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except Exception:
        pass
    return _ask({"do": "show", **{k: mail.get(k) or "" for k in ("id", "store", "mid")}}, seconds)["mails"][0]


def read_again(mail, seconds=SECONDS):
    """One email with its text, as read() gives them. mail: {"id", "store", "mid", "box"}."""
    got = _ask({"do": "again", "box": mail["box"], **{k: mail.get(k) or "" for k in ("id", "store", "mid")}}, seconds)
    return got["mails"][0]


def _ask(request, seconds):
    if sys.platform != "win32":
        raise MailError("windows")
    try:
        done = outlook.run_apart(__file__, request, seconds)
    except subprocess.TimeoutExpired as e:
        asks = ASKING.encode() in (e.stderr or b"") and READ_ONE.encode() not in (e.stderr or b"")
        raise MailError("asks" if asks else "busy", f"no answer in {seconds} seconds") from None
    except OSError as e:
        raise MailError("failed", str(e)) from e
    return _result(done.stdout, done.stderr)


def _result(out, err=b""):
    try:
        answer = json.loads(out)
        if "error" not in answer:
            return {"mails": answer["mails"], "more": answer["more"]}
    except (ValueError, KeyError, TypeError):
        raise MailError("failed", (err or out).decode("utf-8", "replace").strip()[-500:]) from None
    raise MailError(answer["error"], answer.get("detail", ""))


# ================================================================ in the process of its own

def _property(item, tag, otherwise=""):
    """A field that has no name of its own. Many emails don't have it, which is an error for Outlook."""
    try:
        return item.PropertyAccessor.GetProperty(PROPERTY + tag)
    except Exception as e:
        if outlook._why(e) != "failed":
            raise
        return otherwise


def _guarded(told=[]):  # noqa: B006  (one process, one reading: the list remembers that it was said)
    if not told:
        told.append(True)
        sys.stderr.write(ASKING + "\n")
        sys.stderr.flush()


def _sender(item):
    return {"name": str(item.SenderName or ""), "address": str(item.SenderEmailAddress or "")}


def _full(item, box, meta):
    """Everything about one email. This reads the protected fields."""
    _guarded()
    headers = str(_property(item, HEADERS) or "")
    return {**meta, "box": box, "mid": str(_property(item, MESSAGE_ID) or ""), "from": _sender(item),
            "to": [{"name": str(r.Name or ""), "address": str(r.Address or ""), "copy": int(r.Type) != 1} for r in item.Recipients],
            "me": "to" if _property(item, TO_ME, False) else "copy" if _property(item, CC_ME, False) else "",
            "bulk": bool(re.search(r"^(?:List-Unsubscribe:|Precedence:\s*(?:bulk|junk))", headers, re.I | re.M)),
            "auto": ".oof" in meta["kind"].lower() or bool(re.search(r"^Auto-Submitted:\s*auto-replied", headers, re.I | re.M)),
            "text": str(item.Body or "")[:MOST_TEXT]}


def _open_fields(item, at, store):
    """What Outlook doesn't protect."""
    return {"id": str(item.EntryID), "store": store, "at": f"{at:%Y-%m-%d %H:%M}", "subject": str(item.Subject or ""),
            "conversation": str(item.ConversationID or ""), "kind": str(item.MessageClass)}


def _tried(get, otherwise=None):
    """What Outlook gives, or otherwise when it doesn't have that. Raises when Outlook refuses or is gone."""
    try:
        return get()
    except Exception as e:
        if outlook._why(e) != "failed":
            raise
        return otherwise


def _with_folders(top, name="", but=()):
    """Yields (folder, its name) for a folder and the mail folders in it. but: the EntryIDs of those to leave out."""
    todo = [(top, name)]
    while todo:
        parent, path = todo.pop(0)
        yield parent, path
        for folder in _tried(lambda: list(parent.Folders), []):
            if _tried(lambda: folder.DefaultItemType) == MAIL_ITEMS and str(folder.EntryID) not in but:
                todo.append((folder, f"{path}/{folder.Name}".strip("/")))


def _mail_folders(session):
    """Yields (folder, its name): the inbox, which is called "", the folders in it, and then every other place where an
    email can be filed: the other folders of your mailbox, and your data files. Not other people's mailboxes."""
    inbox = session.GetDefaultFolder(INBOX)
    yield from _with_folders(inbox)
    home = inbox.Store
    others = [s for s in _tried(lambda: list(session.Stores), []) if s.StoreID != home.StoreID and _is_data_file(s)]
    for store in [home, *others]:
        mine = store is home
        root = _tried(store.GetRootFolder)
        if root is None:
            continue
        but = {str(f.EntryID) for n in NOT_FILED if (f := _tried(lambda: store.GetDefaultFolder(n))) is not None}
        if mine:
            but.add(str(inbox.EntryID))
        folders = _with_folders(root, "" if mine else str(store.DisplayName), but)
        next(folders)  # the top itself holds no emails
        yield from folders


def _is_data_file(store):
    return _tried(lambda: store.ExchangeStoreType) == NOT_EXCHANGE and str(_tried(lambda: store.FilePath, "")).lower().endswith(".pst")


def _new_ones(folder, stamp, since, known, name=""):
    """The emails in a folder since then, newest first: what isn't protected. (The emails themselves aren't
    held on to: a mail server only lets a program have a few hundred open at a time.)"""
    items = folder.Items
    items.Sort(f"[{stamp}]", True)
    store, out, broken, item = folder.StoreID, [], None, items.GetFirst()
    for _ in range(MOST_LOOKED_AT):
        if item is None:
            break
        try:
            at = outlook._plain(getattr(item, stamp))
            if at < since:
                break
            if str(item.MessageClass).upper().startswith("IPM.NOTE") and known.get(str(item.EntryID)) != name:  # not an invitation or a delivery report
                out.append({**_open_fields(item, at, store), "folder": name})
        except Exception as e:
            if outlook._why(e) != "failed":
                raise
            broken = e  # one broken item doesn't hide the others
        item = items.GetNext()
    if broken and not out:
        raise broken
    return out


def read_mails(session, request):
    since, known = datetime.strptime(request["since"], "%Y-%m-%d %H:%M"), request["known"]
    back = datetime.strptime(request["back"], "%Y-%m-%d %H:%M")
    found, until = [], time.monotonic() + MOST_SECONDS
    for folder, name in _mail_folders(session):
        if name and time.monotonic() > until:
            sys.stderr.write("not all folders were looked at: Outlook is slow\n")
            break
        try:
            found += [("in", meta) for meta in _new_ones(folder, "ReceivedTime", back if ACTION_FOLDER.search(name) else since, known, name)]
        except Exception as e:
            if not name or outlook._why(e) != "failed":
                raise  # (one folder that can't be read doesn't hide the inbox)
    found += [("sent", meta) for meta in _new_ones(session.GetDefaultFolder(SENT), "SentOn", since, known)]
    found.sort(key=lambda f: f[1]["at"])
    mails = []
    for box, meta in found[:request["most"]]:
        try:
            item = session.GetItemFromID(meta["id"], meta["store"])
            if box == "in" and meta["folder"] and _from_you(session, item):
                box = "sent"  # one of yours, filed with the rest
            mails.append(_full(item, box, meta))
            if len(mails) == 1:
                sys.stderr.write(READ_ONE + "\n")
                sys.stderr.flush()
        except Exception as e:
            if outlook._why(e) != "failed":
                raise
            mails.append({**meta, "box": box, "broken": True})  # so that it isn't tried again and again
    if mails and all(m.get("broken") for m in mails):
        raise RuntimeError("not one email could be read")
    return {"mails": mails, "more": len(found) > request["most"]}


def _from_you(session, item):
    _guarded()
    you = str(_tried(lambda: session.CurrentUser.Address, "") or "").lower()
    return bool(you) and str(_tried(lambda: item.SenderEmailAddress, "") or "").lower() == you


def _find(session, request):
    """The email itself. If it isn't where it was, it's looked for in that mailbox, and then in the others. Raises MailError('gone')."""
    try:
        item = session.GetItemFromID(request["id"], request["store"])
    except Exception as e:
        if outlook._why(e) != "failed":
            raise
        item = _look_for(session, request["store"], request["mid"])
        if item is None and request["mid"]:
            others = [s for s in _tried(lambda: list(session.Stores), []) if s.StoreID != request["store"] and _tried(lambda: s.ExchangeStoreType) != PUBLIC]
            for store in sorted(others, key=lambda s: not _is_data_file(s)):  # (another mailbox can be slow)
                if (item := _look_for(session, store.StoreID, request["mid"])) is not None:
                    break
    if item is None:
        raise MailError("gone")
    return item


def read_one(session, request):
    item = _find(session, request)
    at = outlook._plain(item.ReceivedTime if request["box"] == "in" else item.SentOn)
    return {"mails": [_full(item, request["box"], _open_fields(item, at, request["store"]))], "more": False}


def show_mail(session, request):
    """Opens it in a window of Outlook."""
    item = _find(session, request)
    item.Display()
    try:
        window = item.GetInspector
        if window.WindowState == MINIMIZED:
            window.WindowState = NORMAL
        window.Activate()
        to_front(str(window.Caption))
    except Exception as e:
        sys.stderr.write(f"the email is open, but not in front: {type(e).__name__}: {e}\n")
    try:
        place = {"id": str(item.EntryID), "store": str(item.Parent.StoreID)}
    except Exception:
        place = {k: request[k] for k in ("id", "store")}  # it's open, and that's what counts
    return {"mails": [place], "more": False}


def to_front(title, kind="rctrl_renwnd32"):
    """Puts the window with this title in front; one of Outlook's, unless kind says otherwise. Clicking the sidebar doesn't make the assistant the app in front, and
    Windows only lets that one hand over its place. So this borrows the input of the app that has it, for a moment."""
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user.FindWindowW.argtypes, user.FindWindowW.restype = [ctypes.c_wchar_p, ctypes.c_wchar_p], ctypes.c_void_p
    user.GetForegroundWindow.restype = ctypes.c_void_p
    user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user.BringWindowToTop.argtypes = user.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    window = user.FindWindowW(kind, title)
    if not window:
        return False
    front = user.GetForegroundWindow()
    thread, me = user.GetWindowThreadProcessId(front, None) if front else 0, kernel.GetCurrentThreadId()
    attached = bool(thread and thread != me and user.AttachThreadInput(me, thread, True))
    try:
        user.BringWindowToTop(window)
        user.SetForegroundWindow(window)
    finally:
        if attached:
            user.AttachThreadInput(me, thread, False)
    return user.GetForegroundWindow() == window


def _look_for(session, store, mid):
    if not mid:
        return None
    wanted = '@SQL="' + PROPERTY + MESSAGE_ID + "\" = '" + mid.replace("'", "''") + "'"
    try:
        root = session.GetStoreFromID(store).GetRootFolder()
    except Exception as e:
        if outlook._why(e) != "failed":
            raise
        return None
    folders = [root]
    while folders:
        folder = folders.pop(0)
        try:
            if folder.DefaultItemType == MAIL_ITEMS and (item := folder.Items.Find(wanted)) is not None:
                return item
            folders += list(folder.Folders)
        except Exception as e:
            if outlook._why(e) != "failed":
                raise
    return None


def answer(request, app=None):
    session = (app or outlook._connect()).GetNamespace("MAPI")
    return {"show": show_mail, "again": read_one, "read": read_mails}[request["do"]](session, request)


def _try(request):
    """answer(), but again when Outlook was just busy, and with what's wrong instead of an exception."""
    for wait in (0.5, 1, 2, 4, None):
        try:
            return answer(request)
        except (outlook.OutlookError, MailError) as e:
            return {"error": e.why, "detail": e.detail}
        except Exception as e:
            why = outlook._why(e)
            if wait is None or why != "busy":
                return {"error": why, "detail": f"{type(e).__name__}: {e}"}
            time.sleep(wait)


def main():
    if sys.argv[1:] == ["--answer"]:
        sys.stdout.write(json.dumps(_try(json.loads(sys.stdin.buffer.read()))))
        return
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print("Reading a few recent emails. If Outlook shows a question about a program that wants to use it, you can choose Allow.")
    started = time.time()
    try:
        got = read(datetime.now() - timedelta(days=3), seconds=120, most=10)
    except MailError as e:
        print(f"\nIt doesn't work: {e}")
        if e.detail:
            print(f"Details: {e.detail}")
        sys.exit(1)
    mails = [m for m in got["mails"] if not m.get("broken")]
    print(f"\nIt works: {len(mails)} emails from the last three days, in {time.time() - started:.0f} seconds." +
          (" There are more, which is fine." if got["more"] else ""))
    for m in mails:
        who = m["from"]["name"] if m["box"] == "in" else "to " + ", ".join(t["name"] for t in m["to"])[:40]
        print(f"  {m['at']}  {who}: {m['subject'][:60]}  ({len(m['text'])} characters)")
    print("\nIf Outlook did ask you something, it will ask again each time, and the assistant can't read emails by itself.\n"
          "To see which tasks it would make of your emails, without saving any, run: python src/emails.py")


if __name__ == "__main__":
    main()
