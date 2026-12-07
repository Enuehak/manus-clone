import os
from cryptography.fernet import Fernet
from .config import settings

def _fernet() -> Fernet:
    k = settings.secret_key
    if not k:
        p = os.path.join(settings.data_dir, ".fernet.key")
        if not os.path.exists(p):
            os.makedirs(settings.data_dir, exist_ok=True)
            with open(os.open(p, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as f:
                f.write(Fernet.generate_key())
        k = open(p, "rb").read().decode()
    return Fernet(k.encode() if isinstance(k, str) else k)

def enc(s: str) -> bytes: return _fernet().encrypt(s.encode())
def dec(b: bytes) -> str: return _fernet().decrypt(b).decode()
