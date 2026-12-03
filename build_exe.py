"""Build a single-file executable (AHVTools.exe on Windows) with PyInstaller.

    pip install .[build]
    python build_exe.py

Run it on the target OS: PyInstaller does not cross-compile. Double-clicking the
result opens the GUI; with arguments it behaves exactly like the `ahvtools` CLI.
"""

import os

import PyInstaller.__main__

SEP = ";" if os.name == "nt" else ":"

PyInstaller.__main__.run([
    "ahvtools/__main__.py",
    "--name", "AHVTools",
    "--onefile",
    "--console",
    "--add-data", f"ahvtools/gui/viewer.html{SEP}ahvtools/gui",
    "--collect-submodules", "ahvtools",
    "--hidden-import", "cryptography.fernet",
])
