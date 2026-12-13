#!/usr/bin/env bash
# pr-merge.sh
# Carries a `pr`-mode ship through the merge when CI is green (#760).
#
# `pr` mode used to stop at "PR open, awaiting review". In a repo where
# nobody reviews and the operator merges on green CI, that left the merge,
# the pull, the deploy and the cleanup to be typed by hand, and the skill's
# gates went unused with it. `.skills/pr_merge` = `on-green` opts in:
# Step 7's PR is merged here once every check on its head is green, and the
# post-merge pass runs in the same invocation.
#
# THE KNOB is one word, `review` or `on-green`, read from the primary
# checkout as `.skills/merge_mode` is (`primary_checkout`, from
# _command-knob.sh). Absent means `review`, the behaviour before the knob.
# Present but unusable is exit 2, never `review` and never `on-green`.
#
# GREEN is every check run and every commit status on the exact head SHA
# ended `success`, `skipped` or `neutral`, seen twice in a row. Only that
# set counts, not GitHub's required checks: auto-merge (`--auto`) waits on
# required checks alone, and a repo that requires a PR can require no
# check, so auto-merge would wait on nothing. NO CHECK AT ALL IS NOT GREEN: a path-filtered workflow can
# run nothing, so that stops and asks (exit 3) instead of merging untested.
#
# THE MERGE names the SHA it waited on (`--match-head-commit`), so a push
# that lands during the wait is refused by GitHub rather than merged unseen,
# and uses a method both the base branch's rulesets and the repository
# allow. A PR that needs an approval is refused here: this path is for
# repos where nobody reviews.
#
# gh's stderr is never redirected: a failed call is said in gh's own words,
# then exit 2. Nothing here retries or fixes a red check.

set -euo pipefail

usage() {
  cat <<EOF
Usage: bash "$0" mode
       bash "$0" merge <pr> <sha> [--timeout S] [--interval S] [--settle S]
                                  [--method merge|squash|rebase]
                                  [--allow-no-checks]
       bash "$0" requires-pr [<branch>]

mode
  Prints 'review' or 'on-green', from the primary checkout's .skills/pr_merge.
  An absent file means 'review'. Grammar: one word; blank lines and
  whole-line '#' comments are ignored.

merge <pr> <sha>
  Waits until every check run and commit status on <sha>, the head that was
  pushed, has ended success, skipped or neutral, then merges PR <pr> with
  --match-head-commit <sha>. Refuses a PR that is not open, is a draft,
  needs an approval or has changes requested, is behind, conflicts or is
  blocked, sits behind a merge queue, or whose head is not <sha>.
    --timeout S        stop waiting after S seconds (default 1800)
    --interval S       seconds between polls (default 20)
    --settle S         seconds to wait for a first check to appear, and the
                       least time before green counts (default 90)
    --method M         merge with M; refused unless the rules allow it.
                       Default: the first allowed of merge, squash, rebase
    --allow-no-checks  merge a head with no check at all (after the user
                       said yes to exit 3)
  Stdout, tab-separated: one 'check' or 'status' line per check
  (kind, result, name, URL), then on a merge one line:
    merged <method> <merge-commit-sha> <deleteBranchOnMerge true|false>

requires-pr [<branch>]
  Prints 'required' when a ruleset on <branch> (default: the repository's
  default branch) needs a pull request and this user can't bypass it,
  'bypassable' when every such ruleset lets this user push past it, and
  'none' when no ruleset asks for one. Classic branch protection is not
  read: it needs admin to see.

Exit codes:
  0  mode/requires-pr: the answer is printed. merge: the PR is merged (also
     when it was already merged, at <sha>)
  1  merge: a check is red. Its lines say which; nothing was merged
  2  No verdict: a bad argument, an unusable .skills/pr_merge, or git or gh
     failed (gh's own message is above)
  3  merge: no check or status at all on <sha> after --settle. Ask before
     merging; on a yes, run again with --allow-no-checks
  4  merge: checks still pending at --timeout. Nothing was merged; run
     again to resume
  5  merge: refused, for the reason printed. Nothing was merged
EOF
}

die() {
  echo "pr-merge: $*" >&2
  exit 2
}

refuse() {
  echo "pr-merge: refused: $*" >&2
  exit 5
}

# Through the symlink chain first (CR 1841), as run-pre-restart.sh does: a
# consumer's per-script symlink puts this file's link in a directory with no
# _command-knob.sh beside it, while the target has one.
script_dir() {
  local self="${BASH_SOURCE[0]}" t n=0
  while [ -L "$self" ] && [ "$n" -lt 10 ]; do
    t=$(readlink "$self") || break
    case "$t" in
      /*) self="$t" ;;
      *) self="$(dirname "$self")/$t" ;;
    esac
    n=$((n + 1))
  done
  SCRIPT_DIR=$(cd -P "$(dirname "$self")" && pwd -P) || die "could not resolve this script's directory (from $self)"
}

cmd_mode() {
  [ "$#" -eq 0 ] || die "mode takes no argument (see --help)"
  script_dir
  [ -f "$SCRIPT_DIR/_command-knob.sh" ] || die "_command-knob.sh not found next to this script in $SCRIPT_DIR"
  # shellcheck source=_command-knob.sh
  . "$SCRIPT_DIR/_command-knob.sh"
  primary_checkout
  local knob="$PRIMARY/.skills/pr_merge" remedy line word="" count=0
  local -a words
  remedy="write one word, 'review' or 'on-green', or delete the file for the default ('review')"
  if [ ! -e "$knob" ] && [ ! -L "$knob" ]; then
    echo review
    return 0
  fi
  { [ -f "$knob" ] && [ -r "$knob" ]; } || die "$knob is present but not a readable file: $remedy"
  # A checked open (docs/STYLE.md, `exec 3<`), as merge-mode.sh reads its knob.
  if ! exec 3<"$knob"; then
    die "could not open $knob: $remedy"
  fi
  while IFS= read -r line <&3 || [ -n "$line" ]; do
    line=${line%$'\r'}
    read -r -a words <<<"$line"
    [ "${#words[@]}" -gt 0 ] || continue
    case ${words[0]} in \#*) continue ;; esac
    count=$((count + ${#words[@]}))
    word=${words[0]}
  done
  exec 3<&-
  [ "$count" -gt 0 ] || die "$knob names no mode: $remedy"
  [ "$count" -eq 1 ] || die "$knob has $count words; it takes one: $remedy"
  case $word in
    review | on-green) echo "$word" ;;
    *) die "$knob says '$word', which is not a pr_merge mode: $remedy" ;;
  esac
}

# The repository, as gh resolves it from this checkout: REPO, and the merge
# methods its settings allow (REPO_METHODS) and whether it deletes a merged
# branch itself (AUTO_DELETE).
repo_facts() {
  local out m s r
  out=$(gh repo view --json nameWithOwner,mergeCommitAllowed,squashMergeAllowed,rebaseMergeAllowed,deleteBranchOnMerge,defaultBranchRef \
    --jq '[.nameWithOwner, (if .mergeCommitAllowed then "merge" else "-" end), (if .squashMergeAllowed then "squash" else "-" end), (if .rebaseMergeAllowed then "rebase" else "-" end), (.deleteBranchOnMerge|tostring), .defaultBranchRef.name] | join(" ")') ||
    die "gh repo view failed: the repository and its merge settings are unknown"
  read -r REPO m s r AUTO_DELETE DEFAULT_BRANCH <<<"$out"
  [ -n "${DEFAULT_BRANCH:-}" ] || die "gh repo view answered '$out', not a repository and its settings"
  REPO_METHODS=" $m $s $r "
}

# The rules on a branch, one line per rule: `<type> <ruleset_id> <approvals>
# <code-owner-review> <methods,comma-separated|*>`. `*` is a pull_request
# rule that lists no methods, which GitHub reads as all three.
branch_rules() {
  gh api "repos/$REPO/rules/branches/$1" --paginate \
    --jq '.[] | [.type, (.ruleset_id // 0 | tostring), (.parameters.required_approving_review_count // 0 | tostring), (.parameters.require_code_owner_review // false | tostring), ((.parameters.allowed_merge_methods // ["*"]) | join(","))] | join(" ")'
}

cmd_requires_pr() {
  [ "$#" -le 1 ] || die "requires-pr takes at most one branch (see --help)"
  repo_facts
  local branch=${1:-$DEFAULT_BRANCH} rules type id _a _c _m bypass seen=0
  rules=$(branch_rules "$branch") || die "gh api could not read the rules on $branch"
  while read -r type id _a _c _m; do
    [ "$type" = pull_request ] || continue
    seen=1
    bypass=$(gh api "repos/$REPO/rulesets/$id?includes_parents=true" --jq '.current_user_can_bypass // "never"') ||
      die "gh api could not read ruleset $id, so whether this user can bypass it is unknown"
    case $bypass in
      always | exempt) ;;
      *)
        echo required
        return 0
        ;;
    esac
  done <<<"$rules"
  if [ "$seen" -eq 1 ]; then echo bypassable; else echo none; fi
}

# PR_* := the PR's fields, read in one call.
pr_facts() {
  local out
  out=$(gh pr view "$PR" --json state,isDraft,headRefOid,baseRefName,mergeable,mergeStateStatus,reviewDecision,mergeCommit \
    --jq '[.state, (.isDraft|tostring), .headRefOid, .baseRefName, .mergeable, .mergeStateStatus, (.reviewDecision // "" | if . == "" then "NONE" else . end), (.mergeCommit.oid // "-")] | join(" ")') ||
    die "gh pr view $PR failed"
  read -r PR_STATE PR_DRAFT PR_HEAD PR_BASE PR_MERGEABLE PR_MERGE_STATE PR_REVIEW PR_MERGE_SHA <<<"$out"
  [ -n "${PR_MERGE_SHA:-}" ] || die "gh pr view $PR answered '$out', not a PR's fields"
}

# Stops on what makes the PR no longer the one that was waited on.
pr_still_ours() {
  [ "$PR_HEAD" = "$SHA" ] || refuse "PR #$PR's head is $PR_HEAD, not $SHA, the head that was pushed and waited on. Pull, re-run the gate, and push again"
  case $PR_STATE in
    OPEN) ;;
    MERGED) return 1 ;;
    *) refuse "PR #$PR is $PR_STATE" ;;
  esac
  [ "$PR_DRAFT" = false ] || refuse "PR #$PR is a draft"
  case $PR_REVIEW in
    REVIEW_REQUIRED | CHANGES_REQUESTED) refuse "PR #$PR's review decision is $PR_REVIEW: a reviewer, not this path, merges it" ;;
  esac
}

# CHECKS := one line per check run and commit status on $SHA; counts in
# N_TOTAL, N_PENDING, N_RED.
poll_checks() {
  local runs statuses line kind result
  runs=$(gh api "repos/$REPO/commits/$SHA/check-runs?per_page=100" --paginate \
    --jq '.check_runs[] | ["check", (if .status == "completed" then .conclusion else .status end), .name, .html_url] | join("\t")') ||
    die "gh api could not list the check runs on $SHA"
  statuses=$(gh api "repos/$REPO/commits/$SHA/status?per_page=100" --paginate \
    --jq '.statuses[] | ["status", .state, .context, (.target_url // "-")] | join("\t")') ||
    die "gh api could not read the commit statuses on $SHA"
  CHECKS=$(printf '%s\n%s\n' "$runs" "$statuses" | sed '/^$/d')
  N_TOTAL=0 N_PENDING=0 N_RED=0
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    N_TOTAL=$((N_TOTAL + 1))
    kind=${line%%$'\t'*}
    result=${line#*$'\t'}
    result=${result%%$'\t'*}
    case $kind:$result in
      check:success | check:skipped | check:neutral | status:success) ;;
      check:queued | check:in_progress | check:waiting | check:requested | check:pending | status:pending)
        N_PENDING=$((N_PENDING + 1))
        ;;
      *) N_RED=$((N_RED + 1)) ;;
    esac
  done <<<"$CHECKS"
}

cmd_merge() {
  local timeout=1800 interval=20 settle=90 method="" allow_none=0
  [ "$#" -ge 2 ] || die "merge needs <pr> and <sha> (see --help)"
  PR=$1 SHA=$2
  shift 2
  case $PR in '' | *[!0-9]*) die "<pr> must be a PR number, not '$PR'" ;; esac
  case $SHA in *[!0-9a-f]* | '') die "<sha> must be a full commit SHA, not '$SHA'" ;; esac
  [ "${#SHA}" -eq 40 ] || [ "${#SHA}" -eq 64 ] || die "<sha> must be a full commit SHA, not '$SHA'"
  while [ "$#" -gt 0 ]; do
    case $1 in
      --timeout | --interval | --settle | --method)
        [ "$#" -ge 2 ] || die "$1 needs a value"
        case $1 in
          --method) method=$2 ;;
          *)
            case $2 in '' | *[!0-9]*) die "$1 takes whole seconds, not '$2'" ;; esac
            case $1 in
              --timeout) timeout=$2 ;;
              --interval) interval=$2 ;;
              --settle) settle=$2 ;;
            esac
            ;;
        esac
        shift 2
        ;;
      --allow-no-checks)
        allow_none=1
        shift
        ;;
      *) die "unknown argument: $1 (see --help)" ;;
    esac
  done
  case $method in '' | merge | squash | rebase) ;; *) die "--method takes merge, squash or rebase, not '$method'" ;; esac

  repo_facts
  pr_facts
  if ! pr_still_ours; then
    printf 'merged\t-\t%s\t%s\n' "$PR_MERGE_SHA" "$AUTO_DELETE"
    echo "pr-merge: PR #$PR was already merged, at $SHA" >&2
    return 0
  fi

  # The rules are read before the wait, so a refusal costs no CI time.
  local rules type _id approvals owners methods allowed=" merge squash rebase " m kept
  rules=$(branch_rules "$PR_BASE") || die "gh api could not read the rules on $PR_BASE"
  while read -r type _id approvals owners methods; do
    case $type in
      pull_request)
        [ "$approvals" = 0 ] || refuse "the rules on $PR_BASE require $approvals approving review(s): a reviewer, not this path, merges it"
        [ "$owners" = false ] || refuse "the rules on $PR_BASE require code-owner review: a reviewer, not this path, merges it"
        if [ "$methods" != "*" ]; then
          kept=" "
          for m in merge squash rebase; do
            case ",$methods," in *",$m,"*) case $allowed in *" $m "*) kept="$kept$m " ;; esac ;; esac
          done
          allowed=$kept
        fi
        ;;
      merge_queue) refuse "$PR_BASE merges through a merge queue: GitHub merges it, not this path" ;;
    esac
  done <<<"$rules"
  kept=" "
  for m in merge squash rebase; do
    case $allowed in *" $m "*) case $REPO_METHODS in *" $m "*) kept="$kept$m " ;; esac ;; esac
  done
  allowed=$kept
  if [ -n "$method" ]; then
    case $allowed in
      *" $method "*) ;;
      *) refuse "--method $method is not allowed on $PR_BASE (the rules and the repository allow:${allowed% })" ;;
    esac
  else
    for m in merge squash rebase; do
      case $allowed in *" $m "*)
        method=$m
        break
        ;;
      esac
    done
    [ -n "$method" ] || refuse "no merge method is allowed on $PR_BASE by both its rules and the repository's settings"
  fi

  # The wait: green twice in a row, and not before --settle has passed.
  local start=$SECONDS greens=0 last_pending=-1 blocked_since=-1
  while :; do
    poll_checks
    if [ "$N_RED" -gt 0 ]; then
      printf '%s\n' "$CHECKS"
      echo "pr-merge: $N_RED check(s) on $SHA are red; nothing was merged" >&2
      exit 1
    fi
    if [ "$N_TOTAL" -eq 0 ]; then
      greens=0
      if [ "$allow_none" -eq 1 ]; then
        :
      elif [ $((SECONDS - start)) -ge "$settle" ]; then
        echo "pr-merge: no check run or commit status on $SHA after ${settle}s: nothing tested this head. Ask before merging; on a yes, run again with --allow-no-checks" >&2
        exit 3
      fi
    elif [ "$N_PENDING" -gt 0 ]; then
      greens=0
      if [ "$N_PENDING" -ne "$last_pending" ]; then
        echo "pr-merge: waiting on $N_PENDING of $N_TOTAL check(s) on $SHA" >&2
        last_pending=$N_PENDING
      fi
    else
      greens=$((greens + 1))
    fi
    if { [ "$greens" -ge 2 ] && [ $((SECONDS - start)) -ge "$settle" ]; } ||
      { [ "$N_TOTAL" -eq 0 ] && [ "$allow_none" -eq 1 ]; }; then
      pr_facts
      if ! pr_still_ours; then
        [ -z "$CHECKS" ] || printf '%s\n' "$CHECKS"
        printf 'merged\t-\t%s\t%s\n' "$PR_MERGE_SHA" "$AUTO_DELETE"
        echo "pr-merge: PR #$PR was merged by someone else during the wait, at $SHA" >&2
        return 0
      fi
      case $PR_MERGEABLE:$PR_MERGE_STATE in
        MERGEABLE:CLEAN | MERGEABLE:HAS_HOOKS) break ;;
        CONFLICTING:* | *:DIRTY) refuse "PR #$PR conflicts with $PR_BASE (mergeable $PR_MERGEABLE, $PR_MERGE_STATE)" ;;
        *:BEHIND) refuse "PR #$PR is behind $PR_BASE, which requires it to be up to date: update the branch, re-run the gate, push" ;;
        *:BLOCKED)
          # A required check that just went green can leave the PR BLOCKED
          # for a few seconds: refused only once it has held for --settle.
          [ "$blocked_since" -ge 0 ] || blocked_since=$SECONDS
          [ $((SECONDS - blocked_since)) -lt "$settle" ] ||
            refuse "GitHub reports PR #$PR BLOCKED with every check green: a requirement on $PR_BASE is unmet (a review, conversation resolution, a deployment, signed commits)"
          ;;
        *:DRAFT) refuse "PR #$PR is a draft" ;;
      esac
      # UNKNOWN (GitHub still computing) or UNSTABLE (its view lagging ours):
      # pending, until the timeout.
      greens=0
    fi
    if [ $((SECONDS - start)) -ge "$timeout" ]; then
      [ -z "$CHECKS" ] || printf '%s\n' "$CHECKS"
      echo "pr-merge: still waiting after ${timeout}s ($N_PENDING of $N_TOTAL check(s) pending; mergeable ${PR_MERGEABLE}, ${PR_MERGE_STATE}); nothing was merged. Run again to resume" >&2
      exit 4
    fi
    sleep "$interval"
  done

  [ -z "$CHECKS" ] || printf '%s\n' "$CHECKS"
  gh pr merge "$PR" "--$method" --match-head-commit "$SHA" >&2 ||
    die "gh pr merge $PR --$method failed, so whether it merged is unknown. Read gh's message above; running this again answers 0 if it did merge (already merged at $SHA)"
  pr_facts
  [ "$PR_STATE" = MERGED ] || die "gh pr merge exited 0 but PR #$PR is $PR_STATE, not MERGED"
  printf 'merged\t%s\t%s\t%s\n' "$method" "$PR_MERGE_SHA" "$AUTO_DELETE"
}

case "${1:-}" in
  --help | -h)
    usage
    exit 0
    ;;
  mode)
    shift
    cmd_mode "$@"
    ;;
  merge)
    shift
    cmd_merge "$@"
    ;;
  requires-pr)
    shift
    cmd_requires_pr "$@"
    ;;
  "") die "a subcommand is needed: mode, merge or requires-pr (see --help)" ;;
  *) die "unknown subcommand: $1 (see --help)" ;;
esac
