"""Internal atomic publication of text and binary output files."""

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, IO, Literal


@contextmanager
def atomic_output(destination: Path, *, mode: Literal["w", "wb"] = "w",
                  newline: str | None = None) -> Iterator[IO[Any]]:
    """Publish only after a successful write, flush and close."""
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode=mode, encoding="utf-8" if mode == "w" else None,
            newline=newline, dir=destination.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
