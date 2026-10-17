from cryptography.fernet import Fernet


class Cipher:
    """Symmetric encryption for secrets stored at rest (tenants' LLM API keys)."""

    def __init__(self, secret_key: str):
        self._fernet = Fernet(secret_key.encode())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        return self._fernet.decrypt(token.encode()).decode()
