# Specialized and legacy configuration examples

For regular native usage start with
[config.workspace.example.toml](../../config.workspace.example.toml) and the
[scenario-based quick start](../../docs/puesta-en-marcha.md). These files
retain the earlier schemas and limits for compatibility:

| File | Use |
| --- | --- |
| config.example.toml | Small direct single-site crawler schema |
| config.pilot.example.toml | Restricted pilot |
| config.production.example.toml | Direct single-site expanded crawler |
| config.server.example.toml | Server-only catalog (including synthetic demo or imported graph without workspace scope) |

Copy the selected file to a private configuration at the repository root
before editing; relative paths resolve from that copy, not this directory.
Existing private configurations and CLI options still work. Do not copy
these over an existing workspace. Docker-specific files remain in deployment/.
