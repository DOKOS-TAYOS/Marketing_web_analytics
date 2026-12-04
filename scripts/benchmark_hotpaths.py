"""Reproduce the lexical and trace-search optimizations without network or AI.

Run from the checkout root: python -m scripts.benchmark_hotpaths
Timings are informational, not hardware-independent CI thresholds.
"""

import json
import sqlite3
import statistics
import sys
import tempfile
import tracemalloc
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from time import perf_counter

from marketing_web_analytics.intelligence.taxonomy import Category, Taxonomy, load_taxonomy, normalize
from marketing_web_analytics.telemetry import Telemetry


def measure(operation: Callable, repetitions: int) -> tuple[float, object]:
    operation()
    timings = []
    result = None
    for _ in range(repetitions):
        start = perf_counter()
        result = operation()
        timings.append((perf_counter() - start) * 1000)
    return statistics.median(timings), result


def compare(name: str, original: Callable, optimized: Callable, repetitions: int) -> None:
    before, expected = measure(original, repetitions)
    after, actual = measure(optimized, repetitions)
    if actual != expected:
        raise AssertionError(f"Result mismatch: {name}")
    print(f"{name}: baseline={before:.3f}ms optimized={after:.3f}ms "
          f"delta={(after / before - 1) * 100:.1f}% repetitions={repetitions}", flush=True)


def original_classify(taxonomy: Taxonomy, term: str) -> tuple[str, ...]:
    padded = " " + normalize(term) + " "
    return tuple(category.id for category in taxonomy.categories
                 if any(" " + alias + " " in padded for alias in category.aliases))


def benchmark_taxonomy() -> None:
    base = load_taxonomy(Path(__file__).resolve().parents[1] / "config.taxonomy.example.toml")
    categories = base.categories
    terms = [
        f"{categories[i % len(categories)].aliases[i % len(categories[i % len(categories)].aliases)] if i % 4 else 'industrial services'} "
        f"{('supplier', 'solution', 'energy', '2026', 'research')[i % 5]} {i}"
        for i in range(20_000)
    ]
    themes = ("robotics sensors automation manufacturing materials aerospace automotive logistics "
              "healthcare battery chemical plastics metal textile construction food water cybersecurity "
              "software analytics simulation optics acoustics electronics semiconductor embedded edge "
              "cloud database maintenance safety sustainability efficiency recycling agriculture mining "
              "maritime rail transport inspection quality welding machining printing additive control "
              "instrumentation metrology testing training consulting engineering design research").split()
    extra = tuple(Category(f"extra_{i}", "test", theme,
                           tuple(f"{theme} {suffix}" for suffix in
                                 ("system", "technology", "solutions", "service", "design",
                                  "research", "consulting", "equipment", "software", "training")))
                  for i, theme in enumerate(themes[:53]))
    for taxonomy in (base, Taxonomy("expanded", "synthetic", categories + extra)):
        compare(f"taxonomy ({len(taxonomy.categories)} categories, {len(terms)} queries)",
                lambda: [original_classify(taxonomy, term) for term in terms],
                lambda: [taxonomy.classify(term) for term in terms], 7)


def original_recent(telemetry: Telemetry, identifier: str, limit: int) -> list[dict]:
    with closing(telemetry.connect()) as db:
        rows = db.execute("SELECT payload FROM operational_event ORDER BY seq DESC LIMIT ?",
                          (telemetry.max_events,)).fetchall()
    events = [json.loads(row[0]) for row in rows]
    return [event for event in events if identifier in
            (event.get("request_id"), event.get("job_id"),
             event.get("attempt_id"), event.get("reservation_id"))][:limit]


def python_peak(operation: Callable) -> float:
    tracemalloc.start()
    try:
        operation()
        return tracemalloc.get_traced_memory()[1] / 1024**2
    finally:
        tracemalloc.stop()


def benchmark_telemetry() -> None:
    with tempfile.TemporaryDirectory() as directory:
        telemetry = Telemetry(Path(directory) / "telemetry.sqlite")
        identifier = "a" * 32
        with closing(telemetry.connect()) as db, db:
            rows = []
            for i in range(20_000):
                event = {
                    "timestamp": "2026-12-04T00:00:00+00:00", "instance": "b" * 32,
                    "event": "http" if i % 4 else "ai_finished",
                    "request_id": identifier if i % 1901 == 0 else f"{i:032x}",
                    "job_id": None, "attempt_id": f"{i+123:032x}" if not i % 4 else None,
                    "reservation_id": None, "status": 200, "elapsed_ms": 12.5,
                }
                rows.append((json.dumps(event, separators=(",", ":")),))
            db.executemany("INSERT INTO operational_event(payload) VALUES (?)", rows)
        def original() -> list[dict]:
            return original_recent(telemetry, identifier, 500)

        def optimized() -> list[dict]:
            return telemetry.recent(500, identifier=identifier)

        compare("telemetry (20000 events, sparse correlation)", original, optimized, 9)
        print(f"telemetry traced Python peak MiB: baseline={python_peak(original):.3f} "
              f"optimized={python_peak(optimized):.3f}", flush=True)


if __name__ == "__main__":
    print(f"Python {sys.version.split()[0]}, SQLite {sqlite3.sqlite_version}", flush=True)
    benchmark_taxonomy()
    benchmark_telemetry()
