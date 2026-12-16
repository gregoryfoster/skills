# reviewing-code fold fixtures (#536)

`baseline-gather-context.sh` is `skills/reviewing-code/scripts/gather-context.sh`
as it stood at `abcd2178`, before the fold rewrote it in place. The parity
harness (`tests/structural/test_reviewing_code_parity.py`) runs it as the old
side for a repo with no detected stack, the one shape whose cohort link was the
baseline. Frozen on purpose: never edit it. It goes with the harness in
release 2.
