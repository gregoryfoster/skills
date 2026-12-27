"""Copied into the app's checkout: its own seeded server, held for the trial."""

import json
import os
import time
from pathlib import Path


def test_hold(a11y_env, a11y_base_url):
    held = Path(os.environ["HOLD_TO"])
    held.write_text(json.dumps({"url": a11y_base_url, "ids": a11y_env[1]}))
    end = time.monotonic() + 1200
    while held.exists() and time.monotonic() < end:
        time.sleep(1)
