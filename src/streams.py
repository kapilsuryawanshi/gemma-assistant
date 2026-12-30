"""Opening and closing sound streams safely.

PortAudio, the library under sounddevice, isn't made for several threads: two of them opening or
closing streams at the same moment can hang or crash the whole program. The microphone, the voice
and the face's sounds each have their own thread, so they all go through here, one at a time.

One more rule: only the thread that uses a stream stops and closes it. Another thread that wants it
to stop sets a flag, and never touches the stream (so no sd.play() with sd.stop())."""

import threading

_one_at_a_time = threading.Lock()


def open_stream(kind, **options):
    """A started stream. kind: sounddevice.InputStream or OutputStream."""
    with _one_at_a_time:
        stream = kind(**options)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
    return stream


def close_stream(stream, now=False):
    """Let what's been written play out, then close. now: drop it instead. Never raises."""
    try:
        stream.abort() if now else stream.stop()
    except Exception:
        pass
    with _one_at_a_time:
        try:
            stream.close()
        except Exception:
            pass
