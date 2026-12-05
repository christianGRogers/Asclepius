"""The panel's best-effort server calls, off the UI thread (#417).

The heartbeat (every 5 minutes) and the case notes refresh (every 90 seconds) ran
on the UI thread before 0.25.12, so Slicer froze for as long as the server took to
answer -- up to the client's 120-second read timeout on a server that had stopped
answering. Neither call's answer is needed to keep working: the heartbeat's is
ignored, and the notes only redraw a panel.

``Background.run(key, work, on_done)`` runs ``work()`` on a worker thread. The UI
thread calls ``drain()`` (from a short ``QTimer``), which hands each finished
call's ``(result, error)`` to its ``on_done`` there, so the panel is only ever
touched from the UI thread. A call is not started again while the last one with
the same ``key`` is still running, so a hung server costs one thread, not one per
tick.

``work`` must not share state with the UI thread: it is given a client of its own
(``SegQueue14Client.detached``), with its own HTTP session.

Free of Slicer, Qt and VTK, so pytest checks it. Python 3.9-clean.
"""

import queue
import threading


class Background:
    """Worker threads for calls whose answers the UI thread collects later."""

    def __init__(self):
        self._finished = queue.Queue()
        #: Keys with a call running. Read and written on the UI thread only.
        self._running = set()

    def busy(self, key):
        return key in self._running

    def run(self, key, work, on_done=None):
        """Start ``work()`` on a worker thread, unless ``key`` is still running.

        Returns whether it was started. ``on_done(result, error)`` is called by a
        later ``drain``, on the caller's thread: ``error`` is the exception
        ``work`` raised, or None.
        """
        if key in self._running:
            return False
        self._running.add(key)

        def target():
            try:
                outcome = (work(), None)
            except Exception as exc:
                outcome = (None, exc)
            self._finished.put((key, on_done) + outcome)

        thread = threading.Thread(target=target, name="segqueue14-" + key)
        thread.daemon = True  # a hung server never keeps Slicer from quitting
        thread.start()
        return True

    def drain(self):
        """Hand every finished call its result. Call on the UI thread; returns how
        many finished. What an ``on_done`` raises is swallowed: these calls are
        best-effort, and a timer must never raise."""
        count = 0
        while True:
            try:
                key, on_done, result, error = self._finished.get_nowait()
            except queue.Empty:
                return count
            self._running.discard(key)
            count += 1
            if on_done is not None:
                try:
                    on_done(result, error)
                except Exception:
                    pass
