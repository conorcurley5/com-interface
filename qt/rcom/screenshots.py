"""Move console captures from its writable cache into instrument Images."""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import sys


MAX_SCREENSHOT_BYTES = 16 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def screenshot_cache():
    default = "/var/cache/rcom/screenshots" if sys.platform == "linux" else str(Path.home() / ".cache/rcom/screenshots")
    return Path(os.environ.get("RCOM_SCREENSHOT_CACHE", default))


def import_screenshot(inbox, images, name):
    if not isinstance(name, str) or not re.fullmatch(r"screenshot-\d{8}-\d{6}-[0-9a-f]{12}\.png", name):
        raise ValueError("Invalid screenshot filename")
    inbox, images = Path(inbox), Path(images)
    if inbox.is_symlink() or images.is_symlink():
        raise ValueError("Screenshot folders must not be symbolic links")
    source, target = inbox / name, images / name
    descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        original = os.fstat(descriptor)
        if not stat.S_ISREG(original.st_mode) or original.st_uid != os.getuid():
            raise ValueError("Screenshot must be a regular file owned by the console account")
        if not len(PNG_SIGNATURE) < original.st_size <= MAX_SCREENSHOT_BYTES:
            raise ValueError("Screenshot is empty or too large")
        reader = os.fdopen(descriptor, "rb")
    except Exception:
        os.close(descriptor)
        raise
    with reader:
        pixels = reader.read(MAX_SCREENSHOT_BYTES+1)
        after = os.fstat(reader.fileno())
        if not pixels.startswith(PNG_SIGNATURE) or len(pixels) != original.st_size or after.st_mtime_ns != original.st_mtime_ns:
            raise ValueError("Screenshot is invalid or changed while being saved")
    created = False
    try:
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as writer:
            created = True
            writer.write(pixels)
            writer.flush()
            os.fsync(writer.fileno())
    except Exception:
        if created:
            target.unlink(missing_ok=True)
        raise
    # The control service can read the console cache but its sandbox cannot
    # remove files there. The console removes its staged PNG after acknowledgement.
    return name
