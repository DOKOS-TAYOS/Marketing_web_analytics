# Local desktop development preview

The desktop launcher reuses the existing authenticated web viewer and HTTPS crawler. It is an optional interface for the canonical project, not a hosted service and not yet a certified or installed Microsoft Store release.

## Start from a reviewed source checkout

Windows PowerShell, Python 3.11+ with Tkinter (3.13 is the existing Windows CI target). Run from the repository root in an environment you own. No model, GPU, Google account, provider key or external server is required for the offline viewer and crawler. Search Console is separately optional.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[server]"
.\.venv\Scripts\python.exe -m marketing_web_analytics.desktop
```

Linux, with Tkinter available for your Python and a graphical session:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install '.[server]'
.venv/bin/python -m marketing_web_analytics.desktop
```

The native window presents four independent choices:

1. **Create offline demo** creates a fresh synthetic graph and analytics database. It makes no non-loopback network request.
2. **Open local dataset** selects an existing directory containing `graph.json` and optionally `analytics.sqlite` from Marketing Web Analytics. A database must contain one Search Console property, matching the graph chosen by the operator. The application rejects invalid inputs instead of modifying them. The viewer reads the graph and database in place; do not select untrusted or changing inputs.
3. **Crawl authorized website** accepts a DNS hostname such as `example.com` (HTTPS is added automatically), a hostname with a path, or a full `https://` URL. Invalid or out-of-scope addresses are rejected before the confirmation; explicit HTTP and other schemes are not upgraded or accepted. Review the hostname and explicitly authorize the HTTPS crawl before any request or dataset creation. The current bounded crawler runs directly from the user's computer, respects robots.txt, uses a minimum one-second download delay, excludes known sensitive routes, and retains results under a new directory. Its limits and coverage are not a guarantee of a complete website. Cancel requests cooperative stopping; a retained partial crawl is not silently described as complete. No credentials or AI are used.
4. **Collect Search Console** (optional): install the existing `requirements-gsc.txt`, then choose the trusted dataset folder, your own Google Desktop OAuth JSON, the exact authorized property and a bounded ISO date range. Review the confirmation before the isolated worker starts. The Google sign-in opens directly in your browser and uses a read-only scope with an ephemeral loopback callback. The JSON is read from your chosen path; neither the launcher nor the publisher stores OAuth access tokens. Completed days commit locally and are reused on retries; cancel stops the worker. A different property cannot be appended to an existing one-property dataset. Treat the JSON, SQLite and local data folder as private.

Install optional Google authentication for your own authorized account, without installing model extras:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-gsc.txt
```

On Linux use `.venv/bin/python -m pip install -r requirements-gsc.txt`. Follow [Search Console setup](search-console.md) for your own Desktop client registration. No shared application account or developer credential is provided. Real OAuth/API acceptance and policy review are separate from synthetic tests.

For any ready panel, select **Copy session password**, then **Open local panel**. If prompted by the browser, enter username `operator` and the copied random password. Clear the clipboard after logging in. The address uses a fresh OS-selected port on `127.0.0.1`; there is no exposure through a user-configurable host or tunnel. The browser may offer to save credentials; decline, because the password changes when the panel restarts. Stop the panel before opening a different dataset or closing the launcher. Session passwords are not stored in configuration or environment variables.

Generated datasets are under `%LOCALAPPDATA%/MarketingWebAnalytics` on Windows, or `$XDG_DATA_HOME/marketing-web-analytics` (default `~/.local/share/marketing-web-analytics`) on Linux. Each demo and crawl has its own new subdirectory. Existing files are not overwritten. Use your file manager to back up or remove datasets you own. The Microsoft Store's installed data path and uninstall/retention behavior must be tested separately.

## Scope and distribution boundary

- This preview runs a single authenticated read-only local dataset panel at a time; it does not activate the existing web acquisition endpoints, knowledge tools, optional analytics classification or AI profiles. The native crawler remains available independently.
- Persistent multiple-site management, provider setup, local or cloud inference, enhanced restart-safe job recovery and final browser/credential onboarding require separate increments. Existing CLI and server modes are unchanged; their commands and documentation remain in the README. No tests use real website data, clouds or model providers.
- `marketing_web_analytics.desktop` is upstream product code. The Windows freezer, manifests, MSIX, Store terms, exact dependency and OS compatibility and installed acceptance belong in the distribution hub. Its entry point dispatches `--mwa-http-worker` for the HTTP protocol and `--mwa-gsc-worker collect-gsc ...` for the existing isolated collection process when frozen. A frozen launcher must preserve standard input/output pipes for that private worker; a windowless GUI bootloader must not be used without validating an appropriate worker strategy.
- The developer does not operate a service or receive user data through this launcher. Existing local diagnostics are not a remote telemetry service. Search Console and any future inference integration must be opt-in, use the user's own credentials and direct connections, and independently validate permitted data use, secrets, retention, support and obligations. No shared API key, account, hosted proxy or model download is planned.

## Synthetic verification

With the server extra installed, from the checkout root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_desktop.py -v
```

The tests exercise the real authenticated socket, assets, restart, original read-only bytes, disabled analysis, mocked crawl and Google collection invocation, no-network completed-day resume, worker cancellation and the private HTTP worker's denied literal-address input. A native graphical session, frozen worker pipes, default-browser opening, clean Windows installation and the separate Store review remain required. Do not claim those based on headless source tests.
