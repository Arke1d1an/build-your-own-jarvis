"""Encryption at rest for your assistant: every secret and memory file is sealed with AES-256-GCM.

Algorithms (NSA CNSA suite, the set approved for TOP SECRET):
  - AES-256 in GCM mode (authenticated encryption: tampering is detected, not just hidden)
  - HKDF with SHA-384 derives a separate key for each purpose from one 256-bit master key
  - HMAC-SHA-384 signs every message between your computers and the assistant (Hands)
This is the same algorithm set, not a FIPS 140-3 validated module; see SECURITY.md.

Master key: /data/keys/master.key (32 random bytes, mode 600). Point JARVIS_MASTER_KEY at another path (for example a
USB stick or a separate encrypted volume) to keep the key apart from the data. Without the key the data cannot be read.
"""
import json, os, secrets
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

DATA = os.environ.get("JARVIS_DATA", "/data")
KEY_FILE = os.environ.get("JARVIS_MASTER_KEY", os.path.join(DATA, "keys", "master.key"))
MAGIC = b"BYOJ1"


def _master():
    if not os.path.exists(KEY_FILE):
        os.makedirs(os.path.dirname(KEY_FILE), mode=0o700, exist_ok=True)
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    k = open(KEY_FILE, "rb").read()
    if len(k) != 32:
        raise RuntimeError("the master key file is damaged")
    return k


def key_for(purpose):
    """A 256-bit key used only for `purpose` (HKDF-SHA-384 from the master key)."""
    return HKDF(algorithm=hashes.SHA384(), length=32, salt=None, info=b"byoj:" + purpose.encode()).derive(_master())


def seal(purpose, data: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    aad = MAGIC + purpose.encode()
    return MAGIC + nonce + AESGCM(key_for(purpose)).encrypt(nonce, data, aad)


def open_sealed(purpose, blob: bytes) -> bytes:
    if blob[:len(MAGIC)] != MAGIC:
        raise RuntimeError("not an encrypted file of this assistant")
    n = len(MAGIC)
    return AESGCM(key_for(purpose)).decrypt(blob[n:n + 12], blob[n + 12:], MAGIC + purpose.encode())


def write_json(path, purpose, obj, keep=0):
    """Encrypt `obj` to `path` atomically; keep the last `keep` versions as path.1 .. path.N."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    blob = seal(purpose, json.dumps(obj, ensure_ascii=False).encode())
    if keep and os.path.exists(path):
        for i in range(keep - 1, 0, -1):
            if os.path.exists(f"{path}.{i}"):
                os.replace(f"{path}.{i}", f"{path}.{i + 1}")
        os.replace(path, path + ".1")
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(blob)
    os.replace(tmp, path)


def read_json(path, purpose, default=None):
    if not os.path.exists(path):
        return default
    return json.loads(open_sealed(purpose, open(path, "rb").read()))


# ------------------------------------------------------------------ secrets (API key and the like)
SECRETS = os.path.join(DATA, "secrets.enc")


def get_secret(name, default=None):
    return (read_json(SECRETS, "secrets", {}) or {}).get(name, default)


def set_secret(name, value):
    d = read_json(SECRETS, "secrets", {}) or {}
    if value is None:
        d.pop(name, None)
    else:
        d[name] = value
    write_json(SECRETS, "secrets", d)
