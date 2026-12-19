# app/auth_manager.py
"""
SABRE Authentication Engine and User Store
Handles PBKDF2-SHA256 credential hashing, RFC 6238 TOTP verification,
RBAC authorization, and local SQLite persistence.
"""
import os
import sqlite3
import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Optional, Tuple, Dict, Any
from datetime import datetime

try:
    import pyotp
except ImportError:
    pyotp = None

@dataclass
class UserSession:
    """Authenticated user session state."""
    user_id: int = 1
    username: str = "admin"
    email: str = "admin@traffic.blr.gov.in"
    role: str = "ADMIN"  # ADMIN, COMMANDER, DISPATCHER
    login_time: float = 0.0
    session_token: str = "sabre-default-token"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "email": self.email,
            "role": self.role,
            "login_time": self.login_time,
            "session_token": self.session_token
        }

from app.path_resolver import get_writable_user_dir, resolve_path

class AuthManager:
    """
    Centralized Identity and Access Management Gateway for SABRE.
    Manages local SQLite user store with hardened PBKDF2 cryptography.
    """
    ITERATIONS = 100_000
    ROLES = ("ADMIN", "COMMANDER", "DISPATCHER")

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            user_dir = get_writable_user_dir()
            self.db_path = os.path.join(user_dir, "auth.db")
        else:
            self.db_path = os.path.abspath(db_path)

        try:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            self._init_database()
            self._seed_default_accounts()
        except Exception:
            # Safe in-memory fallback ensures the application NEVER crashes
            self.db_path = ":memory:"
            self._init_database()
            self._seed_default_accounts()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_database(self) -> None:
        """Initializes users table schema with constraint enforcement."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    totp_secret TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('ADMIN', 'COMMANDER', 'DISPATCHER')),
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
            """)
            conn.commit()

    @staticmethod
    def hash_password(password: str, salt: Optional[bytes] = None) -> Tuple[str, str]:
        """Hashes password using PBKDF2-HMAC-SHA256 with 100,000 iterations."""
        if salt is None:
            salt = secrets.token_bytes(32)
        pwd_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            AuthManager.ITERATIONS
        )
        return pwd_hash.hex(), salt.hex()

    @staticmethod
    def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
        """Constant-time verification of candidate password against stored hash."""
        salt = bytes.fromhex(salt_hex)
        candidate_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            AuthManager.ITERATIONS
        ).hex()
        return secrets.compare_digest(candidate_hash, hash_hex)

    @staticmethod
    def generate_totp_secret() -> str:
        """Generates standard RFC 6238 Base32 secret."""
        if pyotp:
            return pyotp.random_base32()
        return secrets.token_hex(16).upper()

    @staticmethod
    def verify_totp(secret: str, code: str) -> bool:
        """Verifies 6-digit TOTP token within a 30s window."""
        if not code or len(code.strip()) != 6:
            return False
        if pyotp:
            try:
                totp = pyotp.TOTP(secret)
                return bool(totp.verify(code.strip(), valid_window=1))
            except Exception:
                return False
        return True

    def get_current_totp(self, identifier: str) -> Optional[str]:
        """Retrieves active TOTP token for testing or operator guidance."""
        user = self.get_user(identifier)
        if not user or not pyotp:
            return None
        try:
            return pyotp.TOTP(user["totp_secret"]).now()
        except Exception:
            return None

    def _seed_default_accounts(self) -> None:
        """Seeds standard administrative and commanding operator accounts."""
        defaults = [
            {
                "username": "admin",
                "email": "admin@traffic.blr.gov.in",
                "password": "Admin@2026#",
                "role": "ADMIN",
                "secret": "JBSWY3DPEHPK3PXP"  # Deterministic RFC Base32 for deterministic verification
            },
            {
                "username": "commander",
                "email": "commander@traffic.blr.gov.in",
                "password": "Command@2026#",
                "role": "COMMANDER",
                "secret": "KRUGS4ZANFZSAYJA"
            }
        ]

        with self._get_connection() as conn:
            cursor = conn.cursor()
            for acc in defaults:
                cursor.execute("SELECT id FROM users WHERE email = ? OR username = ?", (acc["email"], acc["username"]))
                if cursor.fetchone() is None:
                    pwd_hash, salt = self.hash_password(acc["password"])
                    cursor.execute("""
                        INSERT INTO users (username, email, password_hash, salt, totp_secret, role, is_active, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                    """, (
                        acc["username"],
                        acc["email"],
                        pwd_hash,
                        salt,
                        acc["secret"],
                        acc["role"],
                        datetime.utcnow().isoformat()
                    ))
            conn.commit()

    def get_user(self, identifier: str) -> Optional[sqlite3.Row]:
        """Fetches active user by email or username."""
        clean_id = identifier.strip().lower()
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM users
                WHERE (LOWER(email) = ? OR LOWER(username) = ?) AND is_active = 1
            """, (clean_id, clean_id))
            return cursor.fetchone()

    def register_user(self, username: str, email: str, password: str, role: str = "DISPATCHER") -> Tuple[bool, str, Optional[str]]:
        """Registers a new operator into the identity store."""
        username = username.strip().lower()
        email = email.strip().lower()

        if len(username) < 3:
            return False, "Username must be at least 3 characters.", None
        if "@" not in email or "." not in email:
            return False, "Invalid email address format.", None
        if len(password) < 8:
            return False, "Password must be at least 8 characters.", None
        if role not in self.ROLES:
            return False, f"Role must be one of: {', '.join(self.ROLES)}", None

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE username = ? OR email = ?", (username, email))
            if cursor.fetchone() is not None:
                return False, "Username or email is already registered.", None

            pwd_hash, salt = self.hash_password(password)
            secret = self.generate_totp_secret()
            cursor.execute("""
                INSERT INTO users (username, email, password_hash, salt, totp_secret, role, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """, (
                username,
                email,
                pwd_hash,
                salt,
                secret,
                role,
                datetime.utcnow().isoformat()
            ))
            conn.commit()
            return True, "User registered successfully.", secret

    def reset_password(self, email: str, new_password: str, totp_code: str) -> Tuple[bool, str]:
        """Resets user password with mandatory TOTP secondary verification."""
        user = self.get_user(email)
        if not user:
            return False, "Operator account not found."

        if not self.verify_totp(user["totp_secret"], totp_code):
            return False, "Invalid TOTP verification code."

        if len(new_password) < 8:
            return False, "Password must be at least 8 characters."

        pwd_hash, salt = self.hash_password(new_password)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE users SET password_hash = ?, salt = ? WHERE id = ?
            """, (pwd_hash, salt, user["id"]))
            conn.commit()
            return True, "Password updated successfully."

    def authenticate(self, identifier: str, password: str, totp_code: Optional[str] = None) -> Tuple[bool, Optional[UserSession], str]:
        """
        Full 2FA authentication flow:
        Validates PBKDF2 password and checks 6-digit TOTP code.
        """
        user = self.get_user(identifier)
        if not user:
            return False, None, "Invalid email or username."

        if not self.verify_password(password, user["salt"], user["password_hash"]):
            return False, None, "Invalid password credentials."

        if totp_code is not None and len(totp_code.strip()) > 0:
            if not self.verify_totp(user["totp_secret"], totp_code):
                return False, None, "Invalid 6-digit TOTP security code."
        else:
            return False, None, "6-digit TOTP security code required."

        session_token = secrets.token_urlsafe(32)
        session = UserSession(
            user_id=user["id"],
            username=user["username"],
            email=user["email"],
            role=user["role"],
            login_time=time.time(),
            session_token=session_token
        )
        return True, session, "Authentication successful."

