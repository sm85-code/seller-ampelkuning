"""Authenticated encryption with purpose/account binding and fail-closed key parsing."""
import base64
import json
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

class SecretError(ValueError):
    pass

class SecretBox:
    def __init__(self, key: bytes):
        if len(key) != 32:
            raise SecretError("invalid encryption key")
        self._cipher = AESGCM(key)

    @classmethod
    def from_env(cls):
        try:
            key = base64.b64decode(os.environ["SECRET_ENCRYPTION_KEY"], altchars=b"-_", validate=True)
            return cls(key)
        except Exception:
            raise SecretError("invalid encryption configuration") from None

    @staticmethod
    def _aad(purpose, account_id):
        if purpose not in {"credential", "cookie", "request", "push"} or not account_id:
            raise SecretError("invalid secret context")
        return json.dumps(["v1", purpose, account_id], separators=(",", ":")).encode()

    def seal(self, value, *, purpose, account_id):
        nonce = os.urandom(12)
        try:
            data = json.dumps(value, separators=(",", ":")).encode()
            return "v1." + base64.urlsafe_b64encode(nonce + self._cipher.encrypt(nonce, data, self._aad(purpose, account_id))).decode()
        except Exception:
            raise SecretError("encryption failed") from None

    def open(self, ciphertext, *, purpose, account_id):
        try:
            if not ciphertext.startswith("v1."):
                raise ValueError()
            raw = base64.b64decode(ciphertext[3:], altchars=b"-_", validate=True)
            return json.loads(self._cipher.decrypt(raw[:12], raw[12:], self._aad(purpose, account_id)))
        except Exception:
            raise SecretError("decryption failed") from None
