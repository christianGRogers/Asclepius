"""Helpers for the guide screenshot scripts that run inside Slicer (``tools/docs/shots_*.py``).

Not a test and not used by the modules. Every image is saved as PNG at the size Slicer
draws it; crops are taken from widget geometry, so a re-run gives the same framing.
"""

import json
import os
import time
import traceback

import qt

import slicer

OUT = os.environ.get("GUIDE_SHOTS_OUT", os.path.abspath("guide-shots"))
WORK = os.environ.get("GUIDE_SHOTS_WORK", "")
URL = os.environ.get("GUIDE_SHOTS_URL", "http://127.0.0.1:8099")
#: Shown in the server box in screenshots taken before logging in: the address the
#: guides tell users to type (the local test server is typed in just before Log in).
PUBLIC_URL = "https://janus.bradensbay.com"
LOG = []


def log(*args):
    line = " ".join(str(a) for a in args)
    LOG.append(line)
    print("[shots]", line, flush=True)


def passwords():
    with open(os.path.join(WORK, "accounts.json"), encoding="utf-8") as handle:
        return json.load(handle)


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        slicer.app.processEvents()
        time.sleep(0.01)


def wait_for(predicate, timeout=120.0, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        slicer.app.processEvents()
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    log("timed out waiting for", what)
    return False


def save(pixmap, name, subdir):
    folder = os.path.join(OUT, subdir)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name + ".png")
    pixmap.save(path)
    log("saved", os.path.relpath(path, OUT), pixmap.width(), "x", pixmap.height())
    return path


def grab(widget, name, subdir, rect=None):
    """``widget`` drawn now (the whole widget, scrolled parts included when it is
    inside a scroll area), or the part ``rect`` of it, in widget coordinates."""
    pump(0.2)
    pixmap = widget.grab(rect) if rect is not None else widget.grab()
    return save(pixmap, name, subdir)


def rect_of(widgets, within, margin=6):
    """The rectangle in ``within``'s coordinates that holds every widget in ``widgets``."""
    box = None
    for w in widgets:
        if w is None or not w.isVisible():
            continue
        top_left = w.mapTo(within, qt.QPoint(0, 0))
        r = qt.QRect(top_left, w.size)
        box = r if box is None else box.united(r)
    if box is None:
        return None
    box.adjust(-margin, -margin, margin, margin)
    return box.intersected(qt.QRect(qt.QPoint(0, 0), within.size))


def main_window():
    return slicer.util.mainWindow()


def setup_window(width=1700, height=1050, panel=600):
    mw = main_window()
    mw.showNormal()
    mw.resize(width, height)
    mw.move(0, 0)
    dock = mw.findChild(qt.QDockWidget, "PanelDockWidget")
    if dock is not None:
        mw.resizeDocks([dock], [panel], qt.Qt.Horizontal)
    slicer.util.setDataProbeVisible(False)
    try:
        slicer.util.setPythonConsoleVisible(False)
    except Exception:
        pass
    pump(0.5)


def panel_scroll():
    """The scroll area the module panels sit in."""
    mw = main_window()
    for area in mw.findChildren(qt.QScrollArea):
        if area.objectName == "ModulePanel" or area.parent() and "ModulePanel" in str(
                area.parent().objectName):
            return area
    return None


class Dialogs:
    """Answers the modal dialogs a step raises, grabbing each one first.

    ``expect(name, button)``: the next modal dialog is saved as ``name`` (if given) and
    answered by pressing the button whose text is ``button``. Unexpected dialogs are
    saved as ``unexpected-N`` in the log folder, logged with their text, and closed with
    the first of OK / Yes / Close / No found."""

    def __init__(self, subdir):
        self.subdir = subdir
        self.queue = []
        self.seen = []
        self.unexpected = 0
        self.timer = qt.QTimer()
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def expect(self, name, button, before=None):
        self.queue.append((name, button, before))

    def _text(self, widget):
        return " | ".join(label.text for label in widget.findChildren(qt.QLabel)
                          if label.text)[:400]

    def _press(self, widget, wanted):
        for b in widget.findChildren(qt.QAbstractButton):
            text = b.text.replace("&", "")
            if text == wanted:
                b.click()
                return True
        return False

    def _tick(self):
        widget = qt.QApplication.activeModalWidget()
        if widget is None or isinstance(widget, qt.QProgressDialog):
            return  # "Loading file ..." progress: not a question
        self.timer.stop()
        try:
            pump(0.4)
            text = self._text(widget)
            self.seen.append(text)
            if self.queue:
                name, button, before = self.queue.pop(0)
                log("dialog:", text)
                if before is not None:
                    before(widget)
                    pump(0.2)
                if name:
                    save(widget.grab(), name, self.subdir)
                if not self._press(widget, button):
                    log("no button", button, "in dialog; closing it")
                    widget.reject() if hasattr(widget, "reject") else widget.close()
            else:
                self.unexpected += 1
                log("UNEXPECTED dialog:", text)
                save(widget.grab(), f"unexpected-{self.unexpected}", "_log")
                for wanted in ("OK", "Yes", "Close", "No", "Cancel"):
                    if self._press(widget, wanted):
                        break
                else:
                    widget.close()
        except Exception:
            log(traceback.format_exc())
        finally:
            self.timer.start()


def finish(code=0):
    os.makedirs(os.path.join(OUT, "_log"), exist_ok=True)
    with open(os.path.join(OUT, "_log", "shots.log"), "a", encoding="utf-8") as handle:
        handle.write("\n".join(LOG) + "\n")
    slicer.util.exit(code)
