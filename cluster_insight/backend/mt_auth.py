"""
Multi-tenant auth utilities: password hashing, JWT, encryption.
"""

import os
import base64
import json
from datetime import datetime, timedelta
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext
from cryptography.fernet import Fernet

# ---------- Config ----------

SECRET_KEY = os.getenv("SECRET_KEY", "changeme-super-secret-key-32chars!!")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))

# Fernet key for encrypting K8s credentials at rest
_raw = os.getenv("CREDENTIAL_ENCRYPTION_KEY", "")
if _raw:
    FERNET_KEY = _raw.encode()
else:
    # Derive a stable key from SECRET_KEY (dev only — use a real key in prod)
    import hashlib
    digest = hashlib.sha256(SECRET_KEY.encode()).digest()
    FERNET_KEY = base64.urlsafe_b64encode(digest)

_fernet = Fernet(FERNET_KEY)
_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ---------- Password ----------

def hash_password(plain: str) -> str:
    return _pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return _pwd_context.verify(plain, hashed)


# ---------- JWT ----------

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])


# ---------- Credential Encryption ----------

def encrypt_credential(plain_text: str) -> str:
    """Encrypt a K8s token or kubeconfig before storing in DB."""
    if not plain_text:
        return ""
    return _fernet.encrypt(plain_text.encode()).decode()


def decrypt_credential(cipher_text: str) -> str:
    """Decrypt a stored K8s credential."""
    if not cipher_text:
        return ""
    return _fernet.decrypt(cipher_text.encode()).decode()
