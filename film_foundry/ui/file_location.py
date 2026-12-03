"""Open a catalog member's location using the desktop shell."""
import sys
from pathlib import Path

from film_foundry.ui.qt import QtCore, QtGui


def open_file_location(filename, *, select=False):
    if not filename:
        return False
    path = Path(filename).absolute()
    if select and sys.platform == 'win32' and path.is_file():
        # Explorer parses /select and its quoted path as a single native switch.
        process = QtCore.QProcess()
        process.setProgram('explorer.exe')
        process.setNativeArguments(f'/select,"{path}"')
        started, _ = process.startDetached()
        if started:
            return True
    return path.parent.is_dir() and QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path.parent)))
