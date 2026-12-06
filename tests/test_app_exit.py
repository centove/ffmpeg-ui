"""The app must exit cleanly after File options dialogs have analyzed files.

Dialogs used to stay alive (hidden, parented to the main window) after they
closed. With a few analyzed files open that way, PySide crashed while
tearing the window down, and the app kept running after its window closed.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

from PySide6.QtWidgets import QApplication

SCRIPT = textwrap.dedent(
    """
    import sys
    from pathlib import Path

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from ffmpeg_ui.app import load_main_window
    from ffmpeg_ui.core import binaries, settings
    from ffmpeg_ui.core.binaries import find_on_path
    from ffmpeg_ui.core.project import Project
    from ffmpeg_ui.ui.file_options_dialog import FileOptionsDialog

    media, work = Path(sys.argv[1]), Path(sys.argv[2])
    binaries.default_registry_path = lambda: work / "installs.json"
    settings.default_settings_path = lambda: work / "settings.json"

    app = QApplication([])
    window = load_main_window()
    window.show()
    project = Project("Exit", media.parent, work / "out", find_on_path())
    project.add_file(media.name)
    window.projects.show_project(project, project.save(work / "exit"))
    window.projects.files_tree.topLevelItem(0).setSelected(True)

    analyzed = []
    real_exec = FileOptionsDialog.exec

    def exec_until_analyzed(self):
        # Keep no reference to the dialog object: the crash needed the Python
        # wrappers to be gone while the dialogs lived on.
        def close_when_done():
            if self.info is None and not self.error:
                QTimer.singleShot(20, close_when_done)
            else:
                analyzed.append(self.error or "ok")
                self.dialog.reject()
        QTimer.singleShot(20, close_when_done)
        return real_exec(self)

    FileOptionsDialog.exec = exec_until_analyzed

    def run():
        for _ in range(8):
            window.projects.edit_file_options()
        assert analyzed == ["ok"] * 8, analyzed
        window.close()

    QTimer.singleShot(0, run)
    print("exec returned", app.exec(), flush=True)
    """
)


def test_app_exits_after_file_options(system_install, multi_audio_media, tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    # The crash did not happen on every run, so try a few times.
    for _ in range(3):
        proc = subprocess.run(
            [sys.executable, "-c", SCRIPT, str(multi_audio_media), str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        assert "exec returned 0" in proc.stdout, proc.stderr
        assert proc.returncode == 0, f"exit code {proc.returncode}\n{proc.stderr[-2000:]}"


def test_dialog_is_deleted_after_exec(qtbot, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from ffmpeg_ui.core.project import SourceFile
    from ffmpeg_ui.ui.file_options_dialog import FileOptionsDialog

    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.Rejected)
    dialog = FileOptionsDialog([SourceFile(Path("a.mp4"))], lambda s: s.path)
    destroyed = []
    dialog.dialog.destroyed.connect(lambda: destroyed.append(True))
    dialog.exec()
    QApplication.sendPostedEvents(None, 0)  # run the deferred delete
    qtbot.waitUntil(lambda: bool(destroyed), timeout=2000)
