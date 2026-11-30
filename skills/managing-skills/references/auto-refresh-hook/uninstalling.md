# Uninstalling the auto-refresh hook by hand

Read this when removing the hook without `install-refresh.sh --uninstall`, or to see which of its files in `.git/` outlive a run. The hook's other mechanics are in [the parent reference](../auto-refresh-hook.md).

## Uninstalling by hand

`install-refresh.sh --uninstall` does both halves. The manual equivalent:

Remove the symlink:

```bash
git rm .claude/hooks/skills-submodule-update.sh
```

Strip the matching entry from `.claude/settings.json`, preserving any other `SessionStart` entries. The `if .hooks.SessionStart then ... else . end` guard makes this safe to run against an already-uninstalled file or one that never had a `hooks` block, and the `contains` test — rather than string equality — removes an entry written in either command form, so an install predating [#110](https://github.com/gregoryfoster/skills/issues/110) is still removable. It strips matching **hooks** and drops only a group it emptied, never a whole matcher group — a group can hold several hooks, and dropping it silently deletes its group-mates' registrations ([#222](https://github.com/gregoryfoster/skills/issues/222)).

```bash
jq 'if .hooks.SessionStart then
      .hooks.SessionStart |= map(
        if (.hooks | type) == "array"
        then (.hooks | length) as $n
           | (.hooks |= map(select((.command? // "") | tostring
               | contains("skills-submodule-update.sh") | not)))
           | select($n == 0 or (.hooks | length) > 0)
        else . end)
    else . end' \
   .claude/settings.json > .claude/settings.json.tmp \
  && mv .claude/settings.json.tmp .claude/settings.json
```

Stage and commit:

```bash
git add .claude/settings.json
git commit -m "chore: disable skills auto-refresh hook"
```

You may also want to delete the hook's files in `.git/` if you don't plan to reinstall. All but the lock, the log, the kill count (`commit-kills`) and the render key (`renders`, `pr` mode only) are transient files the hook removes itself (the `pr-index` pair and `pr-doctor` in `pr` mode only), so they survive only a run or heal that died mid-flight:

```bash
rm -f .git/skills-update.lock .git/skills-update.log .git/skills-status.err .git/skills-update.staging \
  .git/skills-update.commit-kills .git/skills-update.commit-kills.tmp .git/skills-update.log.tmp .git/skills-update.pr-index .git/skills-update.pr-index.lock \
  .git/skills-update.pr-doctor .git/skills-update.renders
find .git -maxdepth 1 -name 'skills-update.staging.heal.*' -delete
```
