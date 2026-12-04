# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""AHVTools -> HCITools (2.0.0): everything set up for 1.x must keep working."""

import os
import threading

import keyring
import pytest

from hcitools import secret
from hcitools.cli import main, main_legacy
from hcitools.mock import make_server

from test_credentials import MemoryKeyring


@pytest.fixture
def clean_env(tmp_path, monkeypatch):
    for p in ("AHVTOOLS_", "HCITOOLS_"):
        for v in ("PASSWORD", "API_KEY", "USER", "HOME"):
            monkeypatch.delenv(p + v, raising=False)
    monkeypatch.setenv("HCITOOLS_HOME", str(tmp_path / "home"))
    old = keyring.get_keyring()
    kr = MemoryKeyring()
    keyring.set_keyring(kr)
    yield kr
    keyring.set_keyring(old)


@pytest.fixture(scope="module")
def pc():
    srv = make_server(port=0, api="v4", num_vms=10, num_clusters=1)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _run(pc, tmp_path, *extra, fn=main):
    return fn(["-s", pc, "-NoVerifySSL", "-d", str(tmp_path), "-f", "o.xlsx", "-quiet", *extra])


def test_legacy_env_vars(clean_env, pc, tmp_path, monkeypatch):
    monkeypatch.setenv("AHVTOOLS_USER", "admin")
    monkeypatch.setenv("AHVTOOLS_PASSWORD", "nutanix/4u")
    assert _run(pc, tmp_path) == 0
    monkeypatch.setenv("HCITOOLS_PASSWORD", "wrong")  # the new name wins when both are set
    assert _run(pc, tmp_path) == 1


def test_legacy_keyring_entry(clean_env, pc, tmp_path):
    clean_env.set_password(f"AHVTools:{pc}", "admin", "nutanix/4u")  # saved by AHVTools 1.x
    assert _run(pc, tmp_path, "-u", "admin") == 0
    assert secret.cred_delete(pc, "admin") and clean_env.store == {}


def test_legacy_tokens():
    new = secret._encrypt_v1("pw")
    legacy = new.replace("_HCIPWD1:", "_AHVPWD1:", 1)  # exactly what 1.x produced
    assert secret.is_token(legacy) and secret.decrypt(legacy) == "pw"
    tok = secret.encrypt("pw2")
    assert tok.startswith(("_HCIPWD1:", "_HCIPWD2:")) and secret.decrypt(tok) == "pw2"
    if os.name == "nt":
        assert secret.decrypt(tok.replace("_HCIPWD2:", "_AHVPWD2:", 1)) == "pw2"


def test_settings_folder_migrates(tmp_path, monkeypatch):
    from hcitools import prefs

    for p in ("AHVTOOLS_HOME", "HCITOOLS_HOME"):
        monkeypatch.delenv(p, raising=False)
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else p)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    old = (tmp_path / "AHVTools") if os.name == "nt" else (tmp_path / ".ahvtools")
    old.mkdir()
    (old / "preferences.json").write_text('{"snapshot_age_days": 30}')
    assert prefs.load()["snapshot_age_days"] == 30
    assert prefs.config_dir().name in ("HCITools", ".hcitools")
    assert (old / "preferences.json").exists()  # the old folder is left untouched


def test_ahvtools_command_alias(clean_env, pc, tmp_path, capsys):
    assert _run(pc, tmp_path, "-u", "admin", "-p", "nutanix/4u", fn=main_legacy) == 0
    assert "now HCITools" in capsys.readouterr().err
