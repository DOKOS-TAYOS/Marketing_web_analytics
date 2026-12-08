"""One cooperating workspace acquisition process per data root."""
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def acquisition_lock(root: Path) -> Iterator[None]:
    # Keep the lock file: removing it while another process has it open
    # would permit two independent locks. OS releases it on process exit.
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = root / ".mwa-acquisition.lock"
    if path.is_symlink():
        raise ValueError("Invalid acquisition lock")
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise ValueError("Another workspace acquisition is active") from None
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise ValueError("Another workspace acquisition is active") from None
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
