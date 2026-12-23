"""Observe drive visibility without changing mappings or credentials."""
import ctypes
import ntpath
import os
from pathlib import Path
import sqlite3

import config


def visible_drives():
    if os.name != "nt":
        return []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [f"{chr(65 + i)}:/" for i in range(26) if mask & (1 << i)]


def required_material_drives():
    database = config.DATA_DIR / "hub.db"
    if not database.is_file():
        return set()
    connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    try:
        paths = connection.execute("SELECT path_norm FROM project").fetchall()
    finally:
        connection.close()
    drives = set()
    for (path,) in paths:
        drive, _ = ntpath.splitdrive(path or "")
        if len(drive) == 2 and drive[1] == ":":
            drives.add(drive.upper() + "/")
    return drives
