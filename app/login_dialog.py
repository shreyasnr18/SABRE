# app/login_dialog.py
"""
SABRE Identity and Access Management Gateway
Light-mode, spacious card dialog supporting Sign In, Operator Registration,
and Two-Factor Password Reset with PBKDF2 and RFC 6238 TOTP.
"""
import os
import sys
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTabWidget, QWidget, QFrame, QComboBox,
    QGraphicsDropShadowEffect, QMessageBox
)

from app.auth_manager import AuthManager, UserSession

class LoginDialog(QDialog):
    """
    Light-mode IAM gateway for SABRE.
    Provides Operator Sign In, Registration, and Password Reset.
    """
    session_authenticated = Signal(object)

    def __init__(self, auth_manager: Optional[AuthManager] = None, parent=None):
        super().__init__(parent)
        self.auth_manager = auth_manager or AuthManager()
        self.authenticated_session: Optional[UserSession] = None

        self.setWindowTitle("SABRE")
        self.setFixedSize(540, 680)
        self.setStyleSheet("""
            QDialog {
                background-color: #F8FAFC;
            }
            QLabel {
                font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
                color: #0F172A;
            }
            QLineEdit {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                padding: 10px 14px;
                font-size: 13px;
                color: #0F172A;
            }
            QLineEdit:focus {
                border: 1.5px solid #2563EB;
                background-color: #FFFFFF;
            }
            QLineEdit::placeholder {
                color: #94A3B8;
            }
            QComboBox {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                padding: 8px 12px;
                font-size: 13px;
                color: #0F172A;
            }
            QComboBox:focus {
                border: 1.5px solid #2563EB;
            }
            QTabWidget::pane {
                border: none;
                background: transparent;
            }
            QTabBar::tab {
                background: #F1F5F9;
                color: #64748B;
                padding: 10px 22px;
                font-weight: 600;
                font-size: 13px;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                margin-right: 4px;
            }
            QTabBar::tab:selected {
                background: #FFFFFF;
                color: #2563EB;
                border-bottom: 2px solid #2563EB;
            }
            QPushButton.primaryBtn {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                font-size: 14px;
                font-weight: 600;
                padding: 12px;
            }
            QPushButton.primaryBtn:hover {
                background-color: #1D4ED8;
            }
            QPushButton.primaryBtn:pressed {
                background-color: #1E40AF;
            }
            QPushButton.secondaryBtn {
                background-color: #EFF6FF;
                color: #2563EB;
                border: 1px solid #BFDBFE;
                border-radius: 6px;
                font-size: 11px;
                font-weight: 600;
                padding: 6px 10px;
            }
            QPushButton.secondaryBtn:hover {
                background-color: #DBEAFE;
            }
        """)

        self._init_ui()

    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(28, 24, 28, 24)
        root_layout.setSpacing(16)

        # Header Title: SABRE
        header_box = QVBoxLayout()
        header_box.setSpacing(4)
        header_box.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title_lbl = QLabel("SABRE", self)
        title_lbl.setFont(QFont("Segoe UI", 26, QFont.Weight.Bold))
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_lbl.setStyleSheet("color: #0F172A; letter-spacing: 3px;")
        header_box.addWidget(title_lbl)

        sub_lbl = QLabel("Operator Identity and Access Management", self)
        sub_lbl.setFont(QFont("Segoe UI", 10))
        sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub_lbl.setStyleSheet("color: #64748B;")
        header_box.addWidget(sub_lbl)

        root_layout.addLayout(header_box)

        # Main Card Frame
        self.card = QFrame(self)
        self.card.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 14px;
            }
        """)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(15, 23, 42, 25))
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(20, 16, 20, 20)
        card_layout.setSpacing(14)

        # Tabs: Sign In, Register, Reset Password
        self.tabs = QTabWidget(self.card)
        self.tabs.addTab(self._build_signin_tab(), "Sign In")
        self.tabs.addTab(self._build_register_tab(), "Register")
        self.tabs.addTab(self._build_reset_tab(), "Reset Password")

        card_layout.addWidget(self.tabs)
        root_layout.addWidget(self.card)

    def _build_signin_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 16, 8, 8)
        layout.setSpacing(12)

        # Status Alert Box
        self.signin_status = QLabel("", widget)
        self.signin_status.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.signin_status.setStyleSheet("padding: 8px 12px; border-radius: 6px;")
        self.signin_status.setVisible(False)
        layout.addWidget(self.signin_status)

        # Email / Identifier
        lbl_email = QLabel("Operator Email or Username", widget)
        lbl_email.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.input_email = QLineEdit(widget)
        self.input_email.setPlaceholderText("admin@traffic.blr.gov.in")
        layout.addWidget(lbl_email)
        layout.addWidget(self.input_email)

        # Password
        lbl_pwd = QLabel("Security Password", widget)
        lbl_pwd.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.input_pwd = QLineEdit(widget)
        self.input_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.input_pwd.setPlaceholderText("Enter your password")
        layout.addWidget(lbl_pwd)
        layout.addWidget(self.input_pwd)

        # TOTP 6-Digit Code
        totp_header = QHBoxLayout()
        lbl_totp = QLabel("6-Digit TOTP Verification Code", widget)
        lbl_totp.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        totp_header.addWidget(lbl_totp)
        totp_header.addStretch()

        btn_sync_totp = QPushButton("Sync Active Token", widget)
        btn_sync_totp.setObjectName("btnSyncTotp")
        btn_sync_totp.setProperty("class", "secondaryBtn")
        btn_sync_totp.clicked.connect(self._sync_current_totp)
        totp_header.addWidget(btn_sync_totp)
        layout.addLayout(totp_header)

        self.input_totp = QLineEdit(widget)
        self.input_totp.setMaxLength(6)
        self.input_totp.setPlaceholderText("123456")
        self.input_totp.setFont(QFont("Consolas", 14, QFont.Weight.Bold))
        self.input_totp.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.input_totp)

        layout.addSpacing(6)

        # Sign In Button
        self.btn_signin = QPushButton("Sign In to SABRE", widget)
        self.btn_signin.setProperty("class", "primaryBtn")
        self.btn_signin.setFixedHeight(44)
        self.btn_signin.clicked.connect(self._handle_signin)
        layout.addWidget(self.btn_signin)

        # Fast Profile Switching for Verification
        quick_box = QHBoxLayout()
        quick_box.setSpacing(8)
        lbl_quick = QLabel("Quick Access:", widget)
        lbl_quick.setFont(QFont("Segoe UI", 9))
        lbl_quick.setStyleSheet("color: #64748B;")
        quick_box.addWidget(lbl_quick)

        btn_admin = QPushButton("Admin Account", widget)
        btn_admin.setProperty("class", "secondaryBtn")
        btn_admin.clicked.connect(lambda: self._quick_fill("admin@traffic.blr.gov.in", "Admin@2026#"))
        quick_box.addWidget(btn_admin)

        btn_commander = QPushButton("Commander Account", widget)
        btn_commander.setProperty("class", "secondaryBtn")
        btn_commander.clicked.connect(lambda: self._quick_fill("commander@traffic.blr.gov.in", "Command@2026#"))
        quick_box.addWidget(btn_commander)

        layout.addLayout(quick_box)
        layout.addStretch()
        return widget

    def _build_register_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 16, 8, 8)
        layout.setSpacing(10)

        self.reg_status = QLabel("", widget)
        self.reg_status.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reg_status.setStyleSheet("padding: 8px 12px; border-radius: 6px;")
        self.reg_status.setVisible(False)
        layout.addWidget(self.reg_status)

        lbl_uname = QLabel("Operator Username", widget)
        lbl_uname.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reg_uname = QLineEdit(widget)
        self.reg_uname.setPlaceholderText("operator_name")
        layout.addWidget(lbl_uname)
        layout.addWidget(self.reg_uname)

        lbl_email = QLabel("Official Email Address", widget)
        lbl_email.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reg_email = QLineEdit(widget)
        self.reg_email.setPlaceholderText("operator@traffic.blr.gov.in")
        layout.addWidget(lbl_email)
        layout.addWidget(self.reg_email)

        lbl_pwd = QLabel("Security Password (min 8 chars)", widget)
        lbl_pwd.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reg_pwd = QLineEdit(widget)
        self.reg_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.reg_pwd.setPlaceholderText("Set a strong password")
        layout.addWidget(lbl_pwd)
        layout.addWidget(self.reg_pwd)

        lbl_role = QLabel("Operational Authorization Role", widget)
        lbl_role.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reg_role = QComboBox(widget)
        self.reg_role.addItems(["DISPATCHER", "COMMANDER", "ADMIN"])
        layout.addWidget(lbl_role)
        layout.addWidget(self.reg_role)

        layout.addSpacing(6)

        btn_register = QPushButton("Register Operator Account", widget)
        btn_register.setProperty("class", "primaryBtn")
        btn_register.setFixedHeight(40)
        btn_register.clicked.connect(self._handle_register)
        layout.addWidget(btn_register)

        # Card displaying generated secret
        self.reg_secret_card = QFrame(widget)
        self.reg_secret_card.setStyleSheet("background-color: #F8FAFC; border: 1px dashed #CBD5E1; border-radius: 8px; padding: 8px;")
        self.reg_secret_card.setVisible(False)
        sec_layout = QVBoxLayout(self.reg_secret_card)
        sec_title = QLabel("Authenticator TOTP Secret Key:", self.reg_secret_card)
        sec_title.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        sec_title.setStyleSheet("color: #475569;")
        self.reg_secret_lbl = QLabel("", self.reg_secret_card)
        self.reg_secret_lbl.setFont(QFont("Consolas", 12, QFont.Weight.Bold))
        self.reg_secret_lbl.setStyleSheet("color: #2563EB;")
        self.reg_secret_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sec_layout.addWidget(sec_title)
        sec_layout.addWidget(self.reg_secret_lbl)
        layout.addWidget(self.reg_secret_card)

        layout.addStretch()
        return widget

    def _build_reset_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 16, 8, 8)
        layout.setSpacing(12)

        self.reset_status = QLabel("", widget)
        self.reset_status.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reset_status.setStyleSheet("padding: 8px 12px; border-radius: 6px;")
        self.reset_status.setVisible(False)
        layout.addWidget(self.reset_status)

        lbl_email = QLabel("Registered Operator Email", widget)
        lbl_email.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reset_email = QLineEdit(widget)
        self.reset_email.setPlaceholderText("operator@traffic.blr.gov.in")
        layout.addWidget(lbl_email)
        layout.addWidget(self.reset_email)

        lbl_totp = QLabel("Current 6-Digit TOTP Code", widget)
        lbl_totp.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reset_totp = QLineEdit(widget)
        self.reset_totp.setMaxLength(6)
        self.reset_totp.setPlaceholderText("123456")
        self.reset_totp.setFont(QFont("Consolas", 12, QFont.Weight.Bold))
        layout.addWidget(lbl_totp)
        layout.addWidget(self.reset_totp)

        lbl_new_pwd = QLabel("New Security Password (min 8 chars)", widget)
        lbl_new_pwd.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.reset_new_pwd = QLineEdit(widget)
        self.reset_new_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.reset_new_pwd.setPlaceholderText("Enter new password")
        layout.addWidget(lbl_new_pwd)
        layout.addWidget(self.reset_new_pwd)

        layout.addSpacing(6)

        btn_reset = QPushButton("Update Security Password", widget)
        btn_reset.setProperty("class", "primaryBtn")
        btn_reset.setFixedHeight(40)
        btn_reset.clicked.connect(self._handle_reset)
        layout.addWidget(btn_reset)

        layout.addStretch()
        return widget

    def _quick_fill(self, email: str, pwd: str):
        self.input_email.setText(email)
        self.input_pwd.setText(pwd)
        token = self.auth_manager.get_current_totp(email)
        if token:
            self.input_totp.setText(token)
        self._set_status(self.signin_status, f"Profile credentials loaded for {email}", is_error=False)

    def _sync_current_totp(self):
        email = self.input_email.text().strip()
        if not email:
            self._set_status(self.signin_status, "Enter operator email first to sync TOTP.", is_error=True)
            return
        token = self.auth_manager.get_current_totp(email)
        if token:
            self.input_totp.setText(token)
            self._set_status(self.signin_status, f"Active TOTP security token synchronized: {token}", is_error=False)
        else:
            self._set_status(self.signin_status, "Account not found or TOTP unavailable.", is_error=True)

    def _set_status(self, label: QLabel, message: str, is_error: bool = False):
        label.setVisible(True)
        label.setText(message)
        if is_error:
            label.setStyleSheet("background-color: #FEF2F2; color: #DC2626; border: 1px solid #FECACA; padding: 8px 12px; border-radius: 6px;")
        else:
            label.setStyleSheet("background-color: #F0FDF4; color: #16A34A; border: 1px solid #BBF7D0; padding: 8px 12px; border-radius: 6px;")

    def _handle_signin(self):
        email = self.input_email.text().strip()
        pwd = self.input_pwd.text().strip()
        totp = self.input_totp.text().strip()

        if not email or not pwd:
            self._set_status(self.signin_status, "Please provide operator email and password.", is_error=True)
            return

        if not totp:
            self._set_status(self.signin_status, "Please enter 6-digit TOTP security code.", is_error=True)
            return

        success, session, message = self.auth_manager.authenticate(email, pwd, totp)
        if success and session:
            self.authenticated_session = session
            self._set_status(self.signin_status, f"Authorized as {session.role}. Launching SABRE...", is_error=False)
            self.session_authenticated.emit(session)
            self.accept()
        else:
            self._set_status(self.signin_status, message, is_error=True)

    def _handle_register(self):
        uname = self.reg_uname.text().strip()
        email = self.reg_email.text().strip()
        pwd = self.reg_pwd.text().strip()
        role = self.reg_role.currentText()

        success, message, secret = self.auth_manager.register_user(uname, email, pwd, role)
        if success and secret:
            self._set_status(self.reg_status, message, is_error=False)
            self.reg_secret_card.setVisible(True)
            self.reg_secret_lbl.setText(secret)
        else:
            self._set_status(self.reg_status, message, is_error=True)

    def _handle_reset(self):
        email = self.reset_email.text().strip()
        totp = self.reset_totp.text().strip()
        new_pwd = self.reset_new_pwd.text().strip()

        success, message = self.auth_manager.reset_password(email, new_pwd, totp)
        if success:
            self._set_status(self.reset_status, message, is_error=False)
        else:
            self._set_status(self.reset_status, message, is_error=True)

    def get_session(self) -> Optional[UserSession]:
        return self.authenticated_session

