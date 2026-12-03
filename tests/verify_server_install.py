"""Exercise the installed wheel's web assets and offline preflight outside the checkout."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["MWA_OPERATOR_PASSWORD"] = "synthetic-password-for-ci-only"
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        subprocess.run([sys.executable, "-m", "marketing_web_analytics", "demo",
                        "--output", "data/demo"], cwd=root, env=env, check=True, timeout=30)
        (root / "server.toml").write_text(
            '[server]\ndata_root="data"\nhosts=["127.0.0.1"]\nusername="operator"\n'
            '[[datasets]]\nid="demo"\nlabel="Demo"\ngraph="demo/graph.json"\n'
            'database="demo/analytics.sqlite"\nproperty="sc-domain:example.com"\n',
            encoding="utf-8")
        result = subprocess.run([sys.executable, "-m", "marketing_web_analytics.server.app",
                                 "--config", "server.toml", "--check-config"],
                                cwd=root, env=env, check=True, timeout=30,
                                capture_output=True, text=True)
        data = json.loads(result.stdout)
        assert data["status"] == "configuration_valid", data
        assert data["sites"][0]["id"] == "demo", data
        assert data["network_checked"] is False, data
    print("Installed server package smoke passed")


if __name__ == "__main__":
    main()
