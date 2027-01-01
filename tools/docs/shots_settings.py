"""Screenshot of Edit > Application Settings > Modules with the Inference Engine's folder
under Additional module paths, for the install steps of the guides.

    xvfb-run -a -s "-screen 0 1600x1050x24" Slicer --no-splash \\
        --python-script tools/docs/shots_settings.py

The folder shown is the one the guides tell users to add (a placeholder home folder,
``/Users/you``); nothing is installed, and the settings are not saved.
"""

import os
import sys

import qt

import slicer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shotlib as S  # noqa: E402

FOLDER = "/Users/you/InferenceEngine/lib/Slicer-5.8/qt-scripted-modules"


def main():
    try:
        run()
    except Exception:
        import traceback

        S.log(traceback.format_exc())
    S.finish(0)


def run():
    S.setup_window()
    dialog = slicer.app.settingsDialog()
    dialog.show()
    S.pump(1.0)
    dialog.setCurrentPanel("Modules")
    S.pump(1.0)
    for widget in dialog.findChildren(qt.QWidget):
        if widget.objectName == "AdditionalModulePathsView":
            break
    else:
        widget = None
    if widget is not None:
        # Only the folder the guide adds: the extensions this test Slicer has
        # installed are listed there too, under scratch paths.
        widget.setDirectoryList([FOLDER])
    else:
        lists = [w for w in dialog.findChildren(qt.QListView) if w.isVisible()]
        S.log("list views:", [w.objectName for w in lists])
    S.pump(1.0)
    S.grab(dialog, "settings-modules", "_settings")
    dialog.reject()


main()
