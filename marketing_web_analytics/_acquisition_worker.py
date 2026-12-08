"""Private child entry point for the web acquisition supervisor."""
import signal
import sys

from .cli import main


def _interrupt(_signum: int, _frame: object) -> None:
    signal.raise_signal(signal.SIGINT)


if __name__ == "__main__":
    if not sys.argv[1:] or sys.argv[1] not in ("crawl", "collect"):
        raise SystemExit(2)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _interrupt)
    # Collect executes the existing desktop OAuth routine directly in this
    # child, rather than starting an independently managed grandchild.
    raise SystemExit(main(sys.argv[1:], _collection_worker=True))
