"""maintaining-host-disk: a first run after an update is read from the window (#808).

The installer's `daemon-reload` re-draws the GC timer's `RandomizedDelaySec`,
so a next elapse measured before an update no longer holds: on
CannObserv/broker#194 it moved from 05:29:50Z to 05:44:01Z with the unit files
unchanged. verifying.md says to read the whole window, not that time.
"""

from __future__ import annotations

from tests.structural import maintaining_host_disk_rig as rig


def test_verifying_says_the_reload_redraws_the_next_elapse():
    text = (rig.SKILL / "references" / "verifying.md").read_text()
    assert "RandomizedDelaySec" in text
    assert "daemon-reload" in text
    assert "broker/issues/194" in text
