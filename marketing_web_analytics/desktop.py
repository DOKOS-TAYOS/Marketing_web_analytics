"""Local-only desktop entry point for the existing viewer and authorized crawler."""

import argparse
import importlib.util
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from threading import Event, Thread
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from uuid import uuid4

if TYPE_CHECKING:
    from .config import Config
    from .server.settings import Dataset


_DISTRIBUTION_METADATA_FILENAME = "mwa-distribution-metadata.json"
_DISTRIBUTION_METADATA_SCHEMA = "mwa-distribution-metadata/v1"
_FROZEN_NOTICES_FILENAME = "THIRD_PARTY_NOTICES_AND_SOURCE_ACCESS.txt"
_METADATA_MAX_BYTES = 16 * 1024
_NOTICES_MAX_BYTES = 256 * 1024


@dataclass(frozen=True)
class _DesktopDistributionState:
    frozen: bool
    policy_url: str | None
    notices_text: str | None
    issues: tuple[str, ...]


def _validated_https_policy_url(value: object) -> str | None:
    """Accept only unambiguous HTTPS URLs with a syntactically valid host."""
    if not isinstance(value, str) or not value or value != value.strip():
        return None
    if "\\" in value or any(
        character.isspace() or ord(character) < 0x20 or 0x7F <= ord(character) <= 0x9F
        for character in value
    ):
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() != "https" or not parsed.netloc or "@" in parsed.netloc:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    host = parsed.hostname
    if not host or "%" in host or parsed.netloc.endswith(":"):
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        try:
            ascii_host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
        if len(ascii_host) > 253 or ascii_host.endswith("."):
            return None
        labels = ascii_host.split(".")
        label_pattern = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
        if any(not label_pattern.fullmatch(label) for label in labels):
            return None
        if all(label.isdecimal() for label in labels):
            return None
    if port is not None and not 1 <= port <= 65535:
        return None
    return value


def _read_confined_text(root: Path, relative_path: str, max_bytes: int) -> str | None:
    """Read a bounded UTF-8 resource that resolves beneath one application root."""
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    try:
        resolved_root = root.resolve(strict=True)
        unresolved = resolved_root / relative
        if unresolved.is_symlink():
            return None
        candidate = unresolved.resolve(strict=True)
        candidate.relative_to(resolved_root)
        if not candidate.is_file():
            return None
        with candidate.open("rb") as stream:
            content = stream.read(max_bytes + 1)
        if len(content) > max_bytes:
            return None
        text = content.decode("utf-8")
    except (OSError, UnicodeError, ValueError):
        return None
    return text if text.strip() else None


def _metadata_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate top-level metadata keys."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate metadata key")
        result[key] = value
    return result


def _frozen_policy_url(root: Path) -> str | None:
    """Load the fixed, bounded distribution metadata file beside the real EXE."""
    text = _read_confined_text(root, _DISTRIBUTION_METADATA_FILENAME, _METADATA_MAX_BYTES)
    if text is None:
        return None
    try:
        metadata = json.loads(text, object_pairs_hook=_metadata_object)
    except (TypeError, ValueError):
        return None
    if not isinstance(metadata, dict) or set(metadata) != {"schema", "privacy_policy_url"}:
        return None
    if metadata["schema"] != _DISTRIBUTION_METADATA_SCHEMA:
        return None
    return _validated_https_policy_url(metadata["privacy_policy_url"])


def _desktop_distribution_state() -> _DesktopDistributionState:
    """Resolve source-preview or frozen-package metadata without opening a UI."""
    if getattr(sys, "frozen", False):
        try:
            executable = Path(sys.executable).resolve(strict=True)
            if not executable.is_file():
                raise OSError("Executable path is not a file")
            root = executable.parent
        except OSError:
            return _DesktopDistributionState(True, None, None, ("invalid_executable_root",))
        policy_url = _frozen_policy_url(root)
        notices_text = _read_confined_text(root, _FROZEN_NOTICES_FILENAME, _NOTICES_MAX_BYTES)
        issues = tuple(
            issue
            for issue, missing in (
                ("missing_or_invalid_metadata", policy_url is None),
                ("missing_or_invalid_notices", notices_text is None),
            )
            if missing
        )
        return _DesktopDistributionState(True, policy_url, notices_text, issues)

    source_root = Path(__file__).resolve().parent.parent
    policy_url = _validated_https_policy_url(os.environ.get("MWA_PRIVACY_POLICY_URL"))
    notices_path = os.environ.get("MWA_THIRD_PARTY_NOTICES_PATH", "THIRD_PARTY_NOTICES.md")
    notices_text = _read_confined_text(source_root, notices_path, _NOTICES_MAX_BYTES)
    return _DesktopDistributionState(False, policy_url, notices_text, ())


def _desktop_distribution_gate() -> tuple[bool, tuple[str, ...]]:
    """Only frozen metadata presence can pass; source previews are never Store-ready."""
    state = _desktop_distribution_state()
    if not state.frozen:
        return False, ("source_preview_is_not_store_readiness",)
    return not state.issues, state.issues


def data_directory() -> Path:
    """Keep generated user data outside the application/install directory."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            raise ValueError("LOCALAPPDATA is not available")
        return Path(base) / "MarketingWebAnalytics"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "marketing-web-analytics"


def dataset_from_folder(folder: Path) -> "Dataset":
    """Select an existing, trusted graph and optional single-property database read-only."""
    from ._sqlite import read_analytics
    from .gsc import validate_property
    from .server.settings import Dataset
    from .snapshot import load_snapshot

    folder = folder.resolve(strict=True)
    graph = (folder / "graph.json").resolve(strict=True)
    if graph.parent != folder or not graph.is_file():
        raise ValueError("Invalid graph location")
    load_snapshot(graph)
    database = folder / "analytics.sqlite"
    if not database.exists() and not database.is_symlink():
        return Dataset("local", "Local dataset", graph, None, None)
    database = database.resolve(strict=True)
    if database.parent != folder or not database.is_file():
        raise ValueError("Invalid analytics database location")
    with read_analytics(database.as_uri() + "?mode=ro", deadline_seconds=5) as connection:
        properties = connection.execute("SELECT DISTINCT property FROM collection LIMIT 2").fetchall()
    if len(properties) != 1:
        raise ValueError("Select a database containing exactly one property")
    return Dataset("local", "Local dataset", graph, database, validate_property(properties[0][0]))


def create_desktop_demo(root: Path) -> Path:
    """Create a fresh synthetic dataset, never reuse or overwrite a prior one."""
    from .demo import create_demo

    root.mkdir(parents=True, exist_ok=True)
    directory = root / ("demo-" + uuid4().hex)
    create_demo(directory)
    return directory


def _desktop_crawl_config(url: str, directory: Path) -> "Config":
    """Validate a desktop seed without filesystem or network access."""
    from .config import Config, CrawlLimits
    from .scope import Scope

    url = url.strip()
    if not url.lower().startswith("https://"):
        # A bare DNS hostname may include the default port, path or query.
        # Do not reinterpret explicit schemes or ambiguous authorities.
        if not re.fullmatch(r"[A-Za-z0-9.-]+(?::443)?(?:[/?#].*)?", url):
            raise ValueError("An HTTPS website address is required")
        url = "https://" + url
    return Config(url, CrawlLimits(download_delay=1.0), directory, Scope(
        exclude_paths=("/admin", "/login", "/logout", "/account", "/cart", "/checkout",
                       "/wp-admin", "/wp-login.php"),
        exclude_query_parameters=("utm_source", "utm_medium", "utm_campaign", "utm_content",
                                  "utm_term", "gclid", "fbclid"),
    ))


def crawl_site(url: str, root: Path, *, authorized: bool, cancel: Event) -> tuple[Path, int]:
    """Run the existing bounded HTTPS crawler only after explicit user authorization."""
    from .cli import run_crawl

    if not authorized:
        raise ValueError("Explicit authorization is required")
    directory = root / ("crawl-" + uuid4().hex)
    config = _desktop_crawl_config(url, directory)
    if cancel.is_set():
        return directory, 130
    root.mkdir(parents=True, exist_ok=True)
    directory.mkdir(exist_ok=False)
    return directory, run_crawl(config, cancel, publish_current=True)


def collect_search_console(folder: Path, credentials: Path, property_id: str,
                           start: date, end: date, *, authorized: bool, cancel: Event) -> int:
    """Use a user-selected Google Desktop client; no token or secret is persisted by the launcher."""
    from urllib.parse import urlsplit

    from ._sqlite import read_analytics
    from .acquisition_lock import acquisition_lock
    from .gsc_oauth import load_client_config
    from .gsc_process import run_worker
    from .gsc_runner import validate_range
    from .snapshot import load_snapshot

    if not authorized:
        raise ValueError("Explicit Search Console authorization required")
    validate_range(property_id, start, end, 200, 25000, 0.5)
    if cancel.is_set():
        return 130
    folder = folder.resolve(strict=True)
    graph = (folder / "graph.json").resolve(strict=True)
    if graph.parent != folder or not graph.is_file():
        raise ValueError("Invalid graph location")
    site = load_snapshot(graph)["site"]
    if property_id.startswith("sc-domain:"):
        domain = property_id.removeprefix("sc-domain:").lower().rstrip(".")
        host = (urlsplit(site).hostname or "").lower().rstrip(".")
        if host != domain and not host.endswith("." + domain):
            raise ValueError("Search Console property does not cover this graph")
    elif not site.startswith(property_id):
        raise ValueError("Search Console property does not cover this graph")
    # URL-prefix matching must not admit lookalike hosts, ports, or schemes.
    if not property_id.startswith("sc-domain:"):
        seed, prefix = urlsplit(site), urlsplit(property_id)
        if (seed.scheme, seed.netloc) != (prefix.scheme, prefix.netloc):
            raise ValueError("Search Console property does not cover this graph")
    credentials = credentials.resolve(strict=True)
    database = folder / "analytics.sqlite"
    if credentials in (graph, database.resolve()) or database.is_symlink():
        raise ValueError("Credentials and data must be separate local files")
    # Only Desktop OAuth in this GUI; existing service-account CLI is unchanged.
    load_client_config(credentials)
    with acquisition_lock(folder):
        if database.exists():
            if not database.is_file():
                raise ValueError("Invalid analytics database location")
            with read_analytics(database.as_uri() + "?mode=ro", deadline_seconds=5) as connection:
                rows = connection.execute("SELECT DISTINCT property FROM collection LIMIT 2").fetchall()
            if rows and rows != [(property_id,)]:
                raise ValueError("Database belongs to a different or multiple properties")
        arguments = ["collect-gsc", "--client-secrets", str(credentials), "--database", str(database),
                     "--property", property_id, "--start", start.isoformat(), "--end", end.isoformat(),
                     "--max-requests", "200", "--confirm-authorized", "--resume"]
        return run_worker(arguments, cancel=cancel)


class LocalServer:
    """One read-only panel on an OS-selected IPv4 loopback port; no AI or acquisition API."""

    def __init__(self, dataset: "Dataset") -> None:
        import uvicorn

        from .server.app import create_app
        from .server.preflight import check
        from .server.settings import Settings

        self.username = "operator"
        self.password = secrets.token_urlsafe(32)
        settings = Settings((dataset,), ("127.0.0.1",), self.username, self.password)
        check(settings)
        config = uvicorn.Config(create_app(settings), host="127.0.0.1", port=0,
                                http="h11", loop="asyncio", ws="none", lifespan="on",
                                access_log=False, proxy_headers=False, log_config=None,
                                limit_concurrency=8, timeout_keep_alive=5,
                                timeout_graceful_shutdown=5)
        self._server = uvicorn.Server(config)
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self._socket.bind(("127.0.0.1", 0))
            self._socket.listen()
            self.address = f"http://127.0.0.1:{self._socket.getsockname()[1]}/"
            self._thread = Thread(target=self._serve, name="mwa-local-panel")
            self._thread.start()
        except BaseException:
            self._socket.close()
            raise
        deadline = time.monotonic() + 10
        while self._thread.is_alive() and not self._server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        if not self._server.started or not self._thread.is_alive():
            self.stop()
            raise RuntimeError("Local panel did not start")

    def _serve(self) -> None:
        try:
            self._server.run(sockets=[self._socket])
        finally:
            self._socket.close()

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=15)
        if self._thread.is_alive():
            raise RuntimeError("Local panel has not stopped; retry")


def launch() -> None:
    """Use the system browser; files and session credentials stay on this computer."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    window = tk.Tk()
    window.title("Marketing Web Analytics")
    window.minsize(620, 455)
    frame = ttk.Frame(window, padding=20)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.columnconfigure(1, weight=1)
    ttk.Label(frame, text="Marketing Web Analytics", font=("Segoe UI", 18, "bold")).grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
    ttk.Label(frame, text="Local data · AI disabled · No publisher service", wraplength=530).grid(
        row=1, column=0, columnspan=2, sticky="w")
    distribution = _desktop_distribution_state()
    policy_url = distribution.policy_url
    notices_text = distribution.notices_text
    if not distribution.frozen:
        gate_text = "Source preview. Store distribution readiness is not evaluated in source mode."
    elif policy_url is not None and notices_text is not None:
        gate_text = "Distribution metadata is present. This does not certify or approve a release."
    elif policy_url is not None:
        gate_text = (
            "Distribution metadata is present, but the fixed third-party notices resource is "
            "missing or invalid. This package is not ready."
        )
    else:
        gate_text = "Frozen distribution metadata is missing or invalid. This package is not ready."
    ttk.Label(frame, text=gate_text, wraplength=560).grid(
        row=2, column=0, columnspan=2, sticky="w", pady=(6, 8))

    def open_privacy_policy() -> None:
        if policy_url is None:
            messagebox.showinfo(
                "Privacy policy unavailable",
                "This distribution has not supplied an approved HTTPS privacy-policy address. "
                "No page was opened. Local use reads selected graph/SQLite files and stores generated "
                "demo, crawl and analytics files on this computer. Crawl and Search Console require "
                "separate consent and use direct connections. This summary is not a privacy policy. "
                "Ask the distributor for the approved policy. "
                "Distribution readiness remains blocked until that metadata is supplied.",
                parent=window,
            )
            return
        try:
            opened = webbrowser.open(policy_url, new=2)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            messagebox.showwarning(
                "Could not open privacy policy",
                "The configured privacy-policy address could not be opened. No data was sent by the launcher.",
                parent=window,
            )

    def show_notices() -> None:
        if notices_text is None:
            messagebox.showwarning(
                "Third-party notices unavailable",
                "The application's third-party notices resource is missing or unreadable. "
                "No user-selected file was used. Distribution readiness remains blocked.",
                parent=window,
            )
            return
        dialog = tk.Toplevel(window)
        dialog.title("Third-party notices")
        dialog.minsize(620, 420)
        dialog.transient(window)
        content = ttk.Frame(dialog, padding=12)
        content.pack(fill="both", expand=True)
        text = tk.Text(content, wrap="word", height=20, width=80, takefocus=True)
        scrollbar = ttk.Scrollbar(content, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.insert("1.0", notices_text)
        text.configure(state="disabled")
        text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        close_button = ttk.Button(content, text="Close", command=dialog.destroy)
        close_button.pack(anchor="e", pady=(10, 0))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        text.focus_set()

    policy_label = "Privacy policy" if policy_url is not None else "Privacy policy (not configured)"
    notices_label = "Third-party notices" if notices_text is not None else "Third-party notices (unavailable)"
    ttk.Button(frame, text=policy_label, command=open_privacy_policy).grid(
        row=3, column=0, sticky="ew", padx=(0, 5), pady=4)
    ttk.Button(frame, text=notices_label, command=show_notices).grid(
        row=3, column=1, sticky="ew", pady=4)
    status = tk.StringVar(value="Choose a dataset or create a synthetic demo.")
    ttk.Label(frame, textvariable=status, wraplength=530).grid(
        row=10, column=0, columnspan=2, sticky="w", pady=(15, 0))
    service: LocalServer | None = None
    job: Thread | None = None
    cancel = Event()
    closing = False
    result: list[object] = []
    action_buttons: list[ttk.Button] = []
    google_enabled = importlib.util.find_spec("google_auth_oauthlib") is not None

    def sync() -> None:
        busy = job is not None
        for button in action_buttons:
            button.configure(state="disabled" if busy or service is not None else "normal")
        if not google_enabled:
            collect_button.configure(state="disabled")
        enabled = service is not None and not busy and service.running
        open_button.configure(state="normal" if enabled else "disabled")
        password_button.configure(state="normal" if enabled else "disabled")
        stop_button.configure(state="normal" if not busy and service is not None else "disabled")
        cancel_button.configure(state="normal" if busy else "disabled")

    def begin(task: Callable[[], object], message: str) -> None:
        nonlocal job
        cancel.clear()
        result.clear()

        def work() -> None:
            try:
                result.append(task())
            except Exception as exc:
                # Avoid printing paths, website URLs, or credentials from errors.
                result.append(type(exc).__name__)

        status.set(message)
        job = Thread(target=work, name="mwa-desktop-task")
        job.start()
        sync()

    def start(folder: Path) -> LocalServer:
        if cancel.is_set():
            raise RuntimeError("Cancelled")
        return LocalServer(dataset_from_folder(folder))

    def demo() -> None:
        begin(lambda: start(create_desktop_demo(data_directory())), "Creating synthetic demo…")

    def existing() -> None:
        folder = filedialog.askdirectory(parent=window, title="Folder containing graph.json")
        if folder:
            begin(lambda: start(Path(folder)), "Validating local dataset…")

    def crawl() -> None:
        url = simpledialog.askstring("Authorized website", "Website address (HTTPS; e.g. example.com):",
                                     parent=window)
        if url is None:
            return
        try:
            config = _desktop_crawl_config(url, Path("."))
        except ValueError:
            status.set("Enter a valid HTTPS website address within the allowed crawl scope (e.g. example.com).")
            return
        if not messagebox.askyesno("Authorization required",
                                   f"Hostname: {config.allowed_host}\n\n"
                                   "I am authorized to crawl this website. "
                                   "The crawler contacts the site directly from this computer over HTTPS, respects "
                                   "robots.txt, and stores results locally. Start?", parent=window):
            return

        def acquire() -> object:
            folder, code = crawl_site(config.start_url, data_directory(), authorized=True, cancel=cancel)
            if code == 130:
                return "Crawl cancelled. Any retained partial snapshot is in the local data folder."
            if code not in (0, 1):
                return "Crawl did not finish. Check the local data folder."
            return start(folder), code

        begin(acquire, "Crawling authorized site… You may cancel.")

    def collect() -> None:
        folder = filedialog.askdirectory(parent=window, title="Folder containing graph.json")
        if not folder:
            return
        credentials = filedialog.askopenfilename(parent=window, title="Your Google Desktop OAuth JSON",
                                                  filetypes=(("JSON", "*.json"),))
        if not credentials:
            return
        property_id = simpledialog.askstring("Search Console", "Exact authorized property (URL or sc-domain:example.com):",
                                             parent=window)
        if not property_id:
            return
        last_day = date.today() - timedelta(days=4)
        first = simpledialog.askstring("Start date", "First day (YYYY-MM-DD):",
                                       initialvalue=(last_day - timedelta(days=29)).isoformat(), parent=window)
        if not first:
            return
        last = simpledialog.askstring("End date", "Last day (YYYY-MM-DD):",
                                      initialvalue=last_day.isoformat(), parent=window)
        if not last:
            return
        try:
            start_day, end_day = date.fromisoformat(first), date.fromisoformat(last)
        except ValueError:
            status.set("Enter ISO calendar dates (YYYY-MM-DD).")
            return
        if not messagebox.askyesno("Google authorization", "You own or are authorized to access this property. "
                                   "The application uses your own Google Desktop client directly, requests read-only "
                                   "Search Console access, and saves analytics locally. No credentials or data are sent "
                                   "to the application publisher. Continue?", parent=window):
            return

        def acquire() -> object:
            code = collect_search_console(Path(folder), Path(credentials), property_id.strip(), start_day,
                                          end_day, authorized=True, cancel=cancel)
            if code == 0:
                return start(Path(folder)), 2
            if code == 130:
                return "Collection cancelled; completed days retained locally"
            return "Collection incomplete or failed; completed days retained. Reopen or retry the dataset"

        begin(acquire, "Collecting Search Console. Complete Google authorization in your browser if prompted.")

    def open_panel() -> None:
        if service is not None and service.running:
            try:
                if sys.platform == "win32":
                    os.startfile(service.address)
                elif not webbrowser.open(service.address):
                    status.set("Open this address in your browser: " + service.address)
            except (OSError, webbrowser.Error):
                status.set("Open this address in your browser: " + service.address)

    def copy_password() -> None:
        if service is not None:
            window.clipboard_clear()
            window.clipboard_append(service.password)
            status.set("Session password copied. Browser username: operator. "
                       "Clear your clipboard after signing in.")

    def stop() -> None:
        if service is not None:
            begin(lambda: (service.stop(), "Stopped")[1], "Stopping local panel…")

    def close() -> None:
        nonlocal closing
        closing = True
        cancel.set()
        if job is None:
            if service is not None:
                stop()
            else:
                window.destroy()

    def poll() -> None:
        nonlocal job, service, closing
        if job is not None and not job.is_alive():
            job.join()
            job = None
            value = result.pop() if result else "Task did not complete"
            if isinstance(value, LocalServer):
                service = value
                status.set("Panel ready. Copy the session password and open the browser. "
                           "Username: operator. " + service.address)
            elif isinstance(value, tuple) and isinstance(value[0], LocalServer):
                service = value[0]
                prefix = ("Crawl complete." if value[1] == 0 else "Search Console collection complete."
                          if value[1] == 2 else "Partial crawl; coverage is limited.")
                status.set(prefix + " Copy session password and open the panel. Username: operator.")
            elif value == "Stopped":
                service = None
                status.set("Panel stopped. Local datasets were preserved.")
            else:
                status.set(str(value) + ". No existing dataset was overwritten.")
            sync()
            if closing:
                if service is not None and isinstance(value, str) and value != "Stopped":
                    closing = False
                    status.set("Shutdown not completed. Retry Stop panel or close again.")
                else:
                    close()
                    if job is None:
                        return
        elif job is None and service is not None and not service.running:
            service = None
            status.set("Panel stopped. You may reopen your dataset.")
            sync()
        window.after(100, poll)

    for row, (label, command) in enumerate((("Create offline demo", demo), ("Open local dataset", existing),
                                            ("Crawl authorized website", crawl), ("Collect Search Console", collect)), start=2):
        button = ttk.Button(frame, text=label, command=command)
        button.grid(row=row + 2, column=0, columnspan=2, sticky="ew", pady=4)
        action_buttons.append(button)
    collect_button = action_buttons[-1]
    if not google_enabled:
        collect_button.configure(text="Collect Search Console (optional Google libraries missing)")
    open_button = ttk.Button(frame, text="Open local panel", command=open_panel)
    open_button.grid(row=8, column=0, sticky="ew", padx=(0, 5), pady=4)
    password_button = ttk.Button(frame, text="Copy session password", command=copy_password)
    password_button.grid(row=8, column=1, sticky="ew", pady=4)
    stop_button = ttk.Button(frame, text="Stop panel", command=stop)
    stop_button.grid(row=9, column=0, sticky="ew", padx=(0, 5), pady=4)
    cancel_button = ttk.Button(frame, text="Cancel task", command=cancel.set)
    cancel_button.grid(row=9, column=1, sticky="ew", pady=4)
    window.protocol("WM_DELETE_WINDOW", close)
    sync()
    window.after(100, poll)
    window.mainloop()


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments == ["--mwa-http-worker"]:
        from ._http_worker import main as worker_main
        worker_main()
        return 0
    if arguments[:1] == ["--mwa-gsc-worker"]:
        if arguments[1:2] != ["collect-gsc"]:
            return 2
        from .cli import main as cli_main
        from .gsc_oauth import enable_worker_auth_deadline
        enable_worker_auth_deadline()
        return cli_main(arguments[1:], _collection_worker=True)
    argparse.ArgumentParser(description=__doc__).parse_args(arguments)
    launch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
