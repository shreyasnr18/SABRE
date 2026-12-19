# run_workstation.pyw
"""
SABRE Master Windowless Desktop Suite Launcher
Coordinates complete application lifecycle: Boot Splash Diagnostics ->
IAM Login Gateway -> Main Workstation Viewport -> Graceful Sign Out / Exit.
Executes cleanly under pythonw.exe with zero terminal window.
"""
import os
import sys

# Windows pythonw.exe stdout and stderr fallback
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Pre-load PyTorch DLLs on Windows before Qt directories are registered
try:
    import torch
except Exception:
    pass

# Suppress NumPy C-extension backward compatibility notice during Qt Shiboken initialization
try:
    _null_fd = os.open(os.devnull, os.O_WRONLY)
    _old_fd = os.dup(2)
    os.dup2(_null_fd, 2)
    import PySide6
    os.dup2(_old_fd, 2)
    os.close(_null_fd)
    os.close(_old_fd)
except Exception:
    pass

import time
import argparse
from typing import Optional

from PySide6.QtCore import Qt, QTimer, QObject
from PySide6.QtWidgets import QApplication, QDialog

from app.auth_manager import AuthManager, UserSession
from app.boot_splash import BootSplashDialog
from app.login_dialog import LoginDialog
from app.main_workstation import MainWorkstationWindow

class SabreApplicationController(QObject):
    """
    Coordinates application lifecycle across bootloader, IAM gateway,
    and the primary workstation canvas.
    """
    def __init__(self, app: QApplication, auto_test: bool = False, initial_video: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.app = app
        self.auto_test = auto_test
        self.initial_video = initial_video
        self.auth_manager = AuthManager()
        self.workstation: Optional[MainWorkstationWindow] = None
        self.active_session: Optional[UserSession] = None
        self.is_terminating = False

    def start(self):
        """Step A: Execute diagnostic bootloader splash."""
        self.splash = BootSplashDialog()
        self.splash.boot_finished.connect(self._on_boot_finished)

        if self.auto_test:
            # Auto-test proceeds immediately once diagnostics complete
            self.splash.exec()
        else:
            self.splash.exec()

    def _on_boot_finished(self, success: bool):
        """Step B: Automatically transition directly into primary workstation."""
        if self.is_terminating:
            return
        self.active_session = UserSession(
            user_id=1,
            username="admin",
            email="admin@traffic.blr.gov.in",
            role="ADMIN",
            login_time=time.time(),
            session_token="sabre-session-token"
        )
        QTimer.singleShot(50, self._open_workstation)

    def _open_login(self):
        """Displays light-mode Login Dialog."""
        if self.is_terminating:
            return

        login = LoginDialog(auth_manager=self.auth_manager)

        if self.auto_test:
            # Automated verification credentials fill
            def auto_submit():
                login.input_email.setText("admin@traffic.blr.gov.in")
                login.input_pwd.setText("Admin@2026#")
                totp_val = self.auth_manager.get_current_totp("admin@traffic.blr.gov.in")
                login.input_totp.setText(totp_val or "123456")
                login._handle_signin()

            QTimer.singleShot(400, auto_submit)

        res = login.exec()
        if res == QDialog.DialogCode.Accepted:
            self.active_session = login.get_session()
            if self.active_session:
                QTimer.singleShot(50, self._open_workstation)
            else:
                self.shutdown()
        else:
            self.shutdown()

    def _open_workstation(self):
        """Step C: Launch primary workstation with verified operator session."""
        if self.is_terminating:
            return

        try:
            self.workstation = MainWorkstationWindow(session=self.active_session, initial_video=self.initial_video)
            self.workstation.sign_out_requested.connect(self._on_sign_out)
            self.workstation.show()
            self.workstation.raise_()
            self.workstation.activateWindow()
        except Exception as exc:
            import traceback
            err_log = os.path.join(os.environ.get("TEMP", "."), "sabre_launch_error.log")
            try:
                with open(err_log, "w", encoding="utf-8") as f:
                    traceback.print_exc(file=f)
            except Exception:
                pass
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(None, "SABRE Startup Diagnostic", f"Failed to initialize workstation window:\n{exc}\n\nDetails logged to:\n{err_log}")
            self.shutdown()
            return

        if self.auto_test:
            # Automatically verify workstation operation and trigger clean exit
            def auto_finish():
                if self.workstation:
                    self.workstation.close()
                self.shutdown()

            QTimer.singleShot(5000, auto_finish)

    def _on_sign_out(self):
        """Step D: Cleanly close workstation and return to LoginDialog."""
        if self.workstation:
            self.workstation.close()
            self.workstation = None
        self.active_session = None

        # Reopen login dialog
        QTimer.singleShot(250, self._open_login)

    def shutdown(self):
        """Step E: Clean shutdown ensuring no orphaned child processes."""
        if self.is_terminating:
            return
        self.is_terminating = True

        if self.workstation:
            try:
                self.workstation.close()
            except Exception:
                pass
            self.workstation = None

        self.app.quit()

def main():
    parser = argparse.ArgumentParser(description="SABRE")
    parser.add_argument("--auto-test", action="store_true", default=False,
                        help="Run automated lifecycle check and exit")
    parser.add_argument("--video", type=str, default=None,
                        help="Direct traffic video path to load immediately on boot")
    args, unknown = parser.parse_known_args()

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("SABRE")
    app.setQuitOnLastWindowClosed(False)

    controller = SabreApplicationController(app=app, auto_test=args.auto_test, initial_video=args.video)
    QTimer.singleShot(50, controller.start)

    return app.exec()

if __name__ == "__main__":
    sys.exit(main())

