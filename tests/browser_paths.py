"""Locate a Chromium browser for local and CI smoke tests."""

import os
import shutil
import sys
from pathlib import Path


def find_chromium() -> str | None:
    for name in ("google-chrome", "chromium", "chrome", "msedge"):
        executable = shutil.which(name)
        if executable:
            return executable

    if sys.platform != "win32":
        return None

    for folder in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(folder)
        if not base:
            continue
        for relative in (
            "Google/Chrome/Application/chrome.exe",
            "Microsoft/Edge/Application/msedge.exe",
        ):
            executable = Path(base) / relative
            if executable.is_file():
                return str(executable)

    return None
