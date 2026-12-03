"""Machine-bound password encryption (equivalent of RVToolsPasswordEncryption).

`ahvtools encrypt` turns a password into a token like "_AHVPWD1:gAAAA...".
The token can be passed with -p in scheduled tasks; it only decrypts on the
same machine and for the same OS user that created it, so a copied script or
task definition does not leak a usable password.
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import os
import platform
import subprocess
from pathlib import Path

PREFIX = "_AHVPWD1:"


def _machine_id() -> str:
    for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            v = Path(p).read_text().strip()
            if v:
                return v
        except OSError:
            pass
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography")
            return winreg.QueryValueEx(k, "MachineGuid")[0]
        except Exception:  # noqa: BLE001
            pass
    if platform.system() == "Darwin":
        try:
            out = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                                 capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    return line.split('"')[-2]
        except Exception:  # noqa: BLE001
            pass
    return platform.node()


def _key() -> bytes:
    material = f"{_machine_id()}|{getpass.getuser()}".encode()
    raw = hashlib.pbkdf2_hmac("sha256", material, b"ahvtools-pwd-v1", 200_000, dklen=32)
    return base64.urlsafe_b64encode(raw)


def encrypt(password: str) -> str:
    from cryptography.fernet import Fernet

    return PREFIX + Fernet(_key()).encrypt(password.encode()).decode()


def decrypt(token: str) -> str:
    if not token or not token.startswith(PREFIX):
        return token
    from cryptography.fernet import Fernet, InvalidToken

    try:
        return Fernet(_key()).decrypt(token[len(PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Encrypted password was created on another machine or by another user - "
                         "re-run 'ahvtools encrypt' here") from exc
