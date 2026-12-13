"""Copy the canonical shared viewer sources into wheels without duplicating them in Git."""

from pathlib import Path
from setuptools import setup
from setuptools.command.build_py import build_py

WEB_FILES = (
    "portable.html", "portable.css", "page-identity.js", "portable.js", "analyst.js", "office.js",
    "hierarchy.js", "chat.js", "links.js", "server.js", "server.css", "server-chat.html",
    "server-intelligence.html", "server-intelligence.js", "server-chat.js",
    "redirect-audit.js", "hierarchical-graph.js",
)


class BuildPy(build_py):
    def run(self):
        super().run()
        source = Path(__file__).resolve().parent / "web"
        target = Path(self.build_lib) / "marketing_web_analytics" / "_web"
        self.mkpath(str(target))
        for name in WEB_FILES:
            self.copy_file(str(source / name), str(target / name))


setup(cmdclass={"build_py": BuildPy})
