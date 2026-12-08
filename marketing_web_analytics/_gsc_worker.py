"""Private child entry point; no credentials or tokens are passed on the command line."""
import sys

from .cli import main
from .gsc_oauth import enable_worker_auth_deadline

if __name__ == "__main__":
    if not sys.argv[1:] or sys.argv[1] != "collect-gsc":
        raise SystemExit(2)
    enable_worker_auth_deadline()
    raise SystemExit(main(sys.argv[1:], _collection_worker=True))
