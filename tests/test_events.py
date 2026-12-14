"""Run with python3 tests/test_events.py on a host with GTK installed."""
import runpy
from pathlib import Path

app = runpy.run_path(str(Path(__file__).resolve().parents[1] / "volume-control.py"), run_name="volume_test")
match = app["relevant_event"]
for name in ("sink", "server", "card"):
    assert match(f"Event 'change' on {name} #1\n")
for name in ("sink-input", "source-output", "client", "source"):
    assert not match(f"Event 'new' on {name} #1")
print("PASS event filters")
