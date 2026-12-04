# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Backward compatibility with the tool's former name, AHVTools (versions 1.x).

Everything that existing users may have set up keeps working:
  * environment variables  AHVTOOLS_*  (HCITOOLS_* wins when both are set)
  * the settings folder    ~/.ahvtools  or  %APPDATA%\\AHVTools  (copied to the new location once)
  * OS credential store    entries saved under the "AHVTools:<server>" service
  * password tokens        _AHVPWD1: / _AHVPWD2:
  * the `ahvtools` command (prints a one-line rename notice)
"""

from __future__ import annotations

import os

OLD_NAME, NEW_NAME = "AHVTools", "HCITools"
OLD_ENV, NEW_ENV = "AHVTOOLS_", "HCITOOLS_"


def env(name: str, default: str | None = None) -> str | None:
    """HCITOOLS_<name>, falling back to the legacy AHVTOOLS_<name>."""
    v = os.environ.get(NEW_ENV + name)
    if v is None:
        v = os.environ.get(OLD_ENV + name)
    return default if v is None else v
