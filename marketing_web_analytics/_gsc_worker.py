"""Private child entry point; no credentials or tokens are passed on the command line."""
import sys

from .cli import main

if __name__ == "__main__":
    if not sys.argv[1:] or sys.argv[1] != "collect-gsc":
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1:], _collection_worker=True))
