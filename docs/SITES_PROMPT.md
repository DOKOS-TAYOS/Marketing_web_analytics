# Work / Sites: reusable creation and update prompt

Create or update the existing **private** ChatGPT Site named Marketing
Web Analytics using @Sites. Do not create another Site if the existing
one can be edited. Preserve its URL, private sharing settings, runtime
secrets and access policies on update. Do not publish publicly.

Use the approved revision of the GitHub repository
DOKOS-TAYOS/Marketing_web_analytics as the source of truth. Read
docs/SITES.md, docs/api-servidor.md, marketing_web_analytics/server/sites_gateway.py,
marketing_web_analytics/server/web_ui.py, web/ and the tests in
tests/test_sites_gateway.py. If repository access is unavailable, ask for
those files (no credentials) and do not invent the contract.

**The Site is a transport layer, not a new dashboard.** It must look and
behave exactly like the existing authenticated local web application.
Use the actual HTML from GET / and actual CSS/JavaScript from
GET /assets/portable.css, /assets/server.css and /assets/viewer.js through
the gateway. Deliver the bytes to the browser on the same origin and
same paths as the Site, without wrapper layout, design changes, component
recreation, inline injection, iframes or another inference implementation.
Preserve the original Content-Type, CSP, no-store, Referrer-Policy,
X-Frame-Options and X-Content-Type-Options. Keep the original API paths
unchanged so existing JavaScript runs without modification. If the Sites
runtime cannot serve the original root HTML dynamically, determine whether
it supports the exact exported HTML and assets plus the same-origin API
proxy. If neither mechanism is supported, report the limitation; do not
silently build an approximation or claim visual parity.

Create or reuse two server-side runtime settings: MWA_BACKEND_URL
(the current HTTPS base URL from Cloudflare) and MWA_SITE_API_TOKEN (the
private independent token). Never ask me to put values in the prompt or
browser code. The backend URL must be an administrator-configured HTTPS
origin without credentials, path, query or fragment; for the trial accept
only the configured trycloudflare.com hostname. Never accept a destination
from a visitor or follow redirects. Read settings at runtime. Allow the
owner to update the backend URL in Site settings without modifying code.
Do not rotate the token just because the temporary hostname changes.

Use a fixed server-side route/method allowlist matching docs/SITES.md
including /, the three assets, health/readiness and the documented v1 API.
Remove GET /api/v1/status, /api/v1/diagnostics, /api/v1/diagnostics/events
and /api/v1/ai/usage from the Site allowlist. Reject them with 404, never
proxy them or expose host resource metrics, global budgets or other users'
events. Keep per-chat sanitized error code/reason, status and request ID.
Do not add a diagnostic dashboard or a privileged bypass.
Do not implement an unrestricted reverse proxy. Before every route,
authenticate and authorize the visitor on the server; verify named
private access, including an invited non-editor and unauthorized/revoked
users. Protect browser POSTs with session authorization and CSRF/origin
checks. For requests to the gateway, set Authorization: Bearer from the
server secret; do not forward the browser's cookies, authorization,
Origin, Sec-Fetch-Site, arbitrary headers or actor value. For POST
reconstruct the exact X-MWA-Request and appropriate Content-Type, and
derive X-MWA-Site-Actor (32–64 lowercase hex characters) from the actual
authenticated user's stable ID using a server-side pseudonymization
mechanism, e.g. domain-separated HMAC-SHA256. If trusted user identity,
server-side authorization or CSRF is not available, keep POST disabled and
report that constraint; never fake the actor. Enforce gateway request,
response, rate and timeout limits and preserve status, Content-Type,
Content-Security-Policy, X-MWA-Request-ID and Retry-After. Never log
secrets, query values or bodies. Reject redirects. Do not store analytical
data, chat history or API results in the Site's database. Use no-store
responses; isolate browser sessions, verify the existing chat history
behavior on sign-out/account switch and avoid sharing a browser profile.

For the existing Site, update the explicit route/method allowlist with GET
/api/v1/acquisition and POST /api/v1/acquisition, following
docs/acquisition-ui.md (including kind=cancel, exact job_id and service-account-only remote Collect). For this POST only authorized acquisition operators
may proceed (not all invited viewers); require both gateway flags and
server-side authorization/CSRF. Set X-MWA-Request: acquisition, derive the
actor as above, and forward the original bounded JSON (site_id, kind,
confirm_authorized=true). Keep the original Collect/Crawl buttons and
polling from the backend assets, not a second implementation. Preserve
HTTP 202/403/409 and show that Google authorization may be needed on the
host computer. Never collect corporate data as a test or automate a Google
login. If operator authorization is not enforceable, deny POST. Test with
synthetic fixtures and do not claim unattended Google collection.

For live chat progress, add exactly GET /api/v1/chat/progress to the
allowlist, subject to the same authenticated visitor and enabled-chat
policy as POST /api/v1/chat. Derive X-MWA-Site-Actor server-side from the
same verified identity for both paths. Forward the optional browser
X-MWA-Chat-Progress header on POST /api/v1/chat only if it is exactly 32
lowercase hexadecimal characters; ignore invalid optional values without
breaking the existing POST. Require exactly one valid header for the GET
route, with no body or query string. Do not forward browser-supplied actor
headers, X-MWA-Progress-Actor or other arbitrary headers. The gateway
reconstructs the internal actor-scoped progress key. Forward the bounded
JSON response and no-store policy unchanged. No new Site-side inference,
storage, SSE, polling logic or UI is needed: the original updated
viewer.js already polls approximately once per second while its single
chat POST is pending and falls back to the original indicator if progress
is unavailable. Do not retry the POST, even if a progress read fails.
Ensure the Site runtime permits concurrent GET and POST requests without
serializing all requests for the same visitor.

First verify the connection in private preview using synthetic data:
GET /health and /ready, incorrect/missing token, unauthorized visitor
denial and actual page/asset bytes. Test the original interface on desktop
and mobile, comparing against the local server with the same viewport,
theme and data. Exercise catalog, graph, dates, metrics, tables, export,
chat/provider switch, commercial intelligence, jobs, review
and cancellation where available. Verify the four operator-only routes
are denied for all Site visitors, the diagnostics button stays hidden and
an individual chat error still shows its own safe cause and request ID.
Do not use paid inference or real data.
For chat progress, verify with a delayed synthetic inference that the
original page shows actual stage changes, only the submitting session can
read its progress, and the indicator disappears on success or error.
Confirm two separate authorized sessions, no token in browser devtools
or storage, CSRF, timeout, 429/Retry-After, offline/reconnection and
revocation. Do not retry POST automatically after an uncertain result;
refresh backend state first. If the connection is unavailable, display
a truthful offline state without mock results. Test updating only
MWA_BACKEND_URL to a new temporary tunnel while keeping the same Site and
token. The existing backend uses one worker and shared catalog, jobs and
budget; do not claim independent tenant access or durable per-user audit.

Do not modify the Python repository or its local application. Keep the
existing Site private; deliver the preview and precise instructions for
setting/updating its two runtime values, sharing with authorized viewers
and verifying access. On future updates, read the approved repo revision
again, compare the gateway allowlist and API, preserve working connection
and sharing settings, and re-run parity checks before publishing. Report
what was actually tested versus any platform constraints or remaining
acceptance tasks.
