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
# THE CLOSING GUARDS (#768) are steps here, not prose, since an on-green
# ship ran past all three when they were prose and a `Refs` issue closed at
# the merge and stayed closed. An intended close is a body line that reads
# exactly `Closes #N`; any other closing keyword in the body still closes
# its issue (#565). `check-body` refuses a body file with such a keyword
# before the PR opens or its body is edited. `check-pr`, and `merge` both
# before the wait and just before the merge, refuse when GitHub's
# closingIssuesReferences differs from those lines, either way. `post-merge`
# reopens each issue the merge closed that no `Closes` line declares.
#
# THE SUBJECT (#762) is GitHub's default unless `--subject` names one or the
# primary checkout's `.skills/pr_merge_subject` holds a one-line template
# with `{number}` and `{title}`, so a host keeps its own convention, or a
# release flow its `release:` subject. Neither changes what is merged or
# when; with neither, the merge's argv is exactly what it was.
#
# gh's stderr is never redirected: a failed call is said in gh's own words,
# then exit 2. Nothing here retries or fixes a red check.

set -euo pipefail

usage() {
  cat <<EOF
Usage: bash "$0" mode
       bash "$0" merge <pr> <sha> [--timeout S] [--interval S] [--settle S]
                                  [--method merge|squash|rebase]
                                  [--allow-no-checks] [--subject T] [--body T]
       bash "$0" wait-main <sha> [--timeout S] [--interval S] [--settle S]
                                 [--allow-no-checks]
       bash "$0" requires-pr [<branch>]
       bash "$0" check-body <file>
       bash "$0" check-pr <pr>
       bash "$0" post-merge <pr>

mode
  Prints 'review' or 'on-green', from the primary checkout's .skills/pr_merge.
  An absent file means 'review'. Grammar: one word; blank lines and
  whole-line '#' comments are ignored.

merge <pr> <sha>
  Waits until every check run and commit status on <sha>, the head that was
  pushed, has ended success, skipped or neutral, then merges PR <pr> with
  --match-head-commit <sha>. Refuses a PR that is not open, is a draft,
  needs an approval or has changes requested, is behind, conflicts or is
  blocked, sits behind a merge queue, or whose head is not <sha>. Refuses,
  before the wait and again just before the merge, a PR whose
  closingIssuesReferences differs from its body's 'Closes #N' lines.
    --timeout S        stop waiting after S seconds (default 1800)
    --interval S       seconds between polls (default 20)
    --settle S         seconds to wait for a first check to appear, and the
                       least time before green counts (default 90)
    --method M         merge with M; refused unless the rules allow it.
                       Default: the first allowed of merge, squash, rebase
    --allow-no-checks  merge a head with no check at all (after the user
                       said yes to exit 3)
    --subject T        the merge commit's subject (merge or squash). Without
                       it, the primary checkout's .skills/pr_merge_subject,
                       one line with {number} and {title}, renders one; with
                       neither, GitHub's default
    --body T           the merge commit's body (merge or squash)
  Stdout, tab-separated: one 'check' or 'status' line per check
  (kind, result, name, URL), then on a merge one line:
    merged <method> <merge-commit-sha> <deleteBranchOnMerge true|false>

wait-main <sha>
  After a merge, before the pull: waits, as merge does, until every check
  run and commit status on <sha>, the merge commit, has ended green: the
  default branch's push run. Once green it reads the default branch's tip,
  and waits on that too if it moved; a run cancelled while the tip moved on
  (a concurrency group) is waited past, on the tip. Prints each check line,
  then:
    green <sha-proved>
  The pull fast-forwards to exactly that SHA. Exits 1, 3 and 4 mean what
  they mean for merge, except that the merge is done and nothing was pulled:
  1 red, 3 no push-triggered check (on a yes, --allow-no-checks), 4 still
  pending at --timeout (run wait-main again).

requires-pr [<branch>]
  Prints 'required' when a ruleset on <branch> (default: the repository's
  default branch) needs a pull request and this user can't bypass it,
  'bypassable' when every such ruleset lets this user push past it, and
  'none' when no ruleset asks for one. Classic branch protection is not
  read: it needs admin to see.

check-body <file>
  Reads a PR body file. An intended close is a line that reads exactly
  'Closes #N'; each is printed as 'closes <N>'. Any other line with a
  closing keyword (close, fix, resolve and their forms, before #N,
  owner/repo#N or an issue URL) is printed as 'stray <line> <text>', and
  that is exit 5: GitHub closes its issue at the merge.

check-pr <pr>
  Prints 'closes <N>' per 'Closes #N' line of PR <pr>'s body, and exits 5
  when GitHub's closingIssuesReferences, sidebar links included, is not
  exactly those issues.

post-merge <pr>
  After PR <pr> merged: asks GitHub who closed each candidate (the body's
  'Closes' lines and other closing keywords, closingIssuesReferences, and
  the issues closed in the five minutes after the merge), and reopens,
  with a comment, each this PR closed that no 'Closes #N' line declares.
  Prints, tab-separated, 'closed <N>' or 'open <N>' per declared issue
  and 'reopened <N>' per reopened one.

Exit codes:
  0  mode/requires-pr: the answer is printed. merge: the PR is merged (also
     when it was already merged, at <sha>). check-body/check-pr: every
     close is declared. post-merge: done; its lines say each issue's state.
     wait-main: the 'green' line's SHA is proved; pull exactly it
  1  merge: a check is red. Its lines say which; nothing was merged.
     wait-main: a check on the merge commit or the tip is red; nothing was
     pulled
  2  No verdict: a bad argument, an unusable .skills/pr_merge, or git or gh
     failed (gh's own message is above)
  3  merge: no check or status at all on <sha> after --settle. Ask before
     merging; on a yes, run again with --allow-no-checks. wait-main: the
     same, on the merge commit; ask before pulling
  4  merge: checks still pending at --timeout. Nothing was merged; run
     again to resume. wait-main: nothing was pulled; run wait-main again
  5  merge: refused, for the reason printed. Nothing was merged.
     check-body/check-pr: a close the body doesn't declare, or a declared
     one GitHub doesn't link. post-merge: the PR hasn't merged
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

# A closing keyword as GitHub parses one (#565): the keyword, up to three
# characters that are neither alphanumeric nor `#`, then `#N`,
# `owner/repo#N` or an issue URL. `\b` works under -E on BSD grep 2.6.0 and
# GNU grep 3.11. The one line that declares an intended close is
# CLOSES_LINE, alone on its line.
CLOSING_ERE='\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b[^[:alnum:]#]{0,3}([[:alnum:]_.-]+/[[:alnum:]_.-]+#|#|https?://[^[:space:]]+/issues/)[0-9]+'
CLOSES_LINE='^Closes #([0-9]+)[[:space:]]*$'

# Who closed an issue: the closing PR, or the PRs that brought the closing
# commit in. Nothing printed is a manual close or a commit pushed straight
# to the branch. `issueOrPullRequest`, so a number that names a PR prints
# nothing rather than failing the query; the first line is the issue's state.
# The `$o`, `$r` and `$n` are GraphQL's variables, for gh to fill, not bash's.
# shellcheck disable=SC2016
CLOSER_QUERY='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issueOrPullRequest(number:$n){... on Issue{state timelineItems(itemTypes:[CLOSED_EVENT],last:1){nodes{... on ClosedEvent{closer{... on PullRequest{number} ... on Commit{associatedPullRequests(first:5){nodes{number}}}}}}}}}}}'
CLOSER_JQ='.data.repository.issueOrPullRequest | select(.state != null) | .state, (.timelineItems.nodes[0].closer | .number // .associatedPullRequests.nodes[]?.number)'

lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }

# DECLARED := ` N N … `, the issues on the body's `Closes #N` lines; STRAY :=
# one `stray <line> <text>` line per other line with a closing keyword;
# STRAY_REFS := ` N … `, this repository's issues those lines name.
scan_body() {
  local text=$1 hits rc=0 line n=0 hit at ref
  DECLARED=" " STRAY="" STRAY_REFS=" "
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}
    if [[ $line =~ $CLOSES_LINE ]]; then
      case $DECLARED in *" ${BASH_REMATCH[1]} "*) ;; *) DECLARED="$DECLARED${BASH_REMATCH[1]} " ;; esac
    fi
  done <<<"$text"
  hits=$(grep -niE "$CLOSING_ERE" <<<"$text") || rc=$?
  [ "$rc" -le 1 ] || die "grep failed (exit $rc) reading the PR body"
  [ -n "$hits" ] || return 0
  while IFS= read -r hit; do
    at=${hit%%:*}
    line=${hit#*:}
    line=${line%$'\r'}
    [[ $line =~ $CLOSES_LINE ]] && continue
    STRAY="${STRAY}stray"$'\t'"$at"$'\t'"$line"$'\n'
    while IFS= read -r ref; do
      [ -n "$ref" ] || continue
      n=$(own_issue "$ref") || continue
      case $STRAY_REFS in *" $n "*) ;; *) STRAY_REFS="$STRAY_REFS$n " ;; esac
    done <<<"$(grep -oiE "$CLOSING_ERE" <<<"$line" || true)"
  done <<<"$hits"
}

# The issue number a closing-keyword match names, when it is in $REPO.
own_issue() {
  local m=$1 n path repo
  n=$(printf '%s' "$m" | grep -oE '[0-9]+$') || return 1
  case $m in
    *github.com/*/issues/*)
      path=${m#*github.com/}
      repo=${path%/issues/*}
      ;;
    */*\#*)
      repo=${m%\#*}
      repo=${repo##*[!A-Za-z0-9_./-]}
      ;;
    *) repo=$REPO ;;
  esac
  [ "$(lower "$repo")" = "$(lower "$REPO")" ] || return 1
  printf '%s\n' "$n"
}

# CL_STATE, CL_MERGED_AT, CL_WINDOW_END (five minutes after the merge),
# CL_REFS (` owner/repo#N … `, what GitHub links the PR to close) and
# CL_BODY, in one read. A gh without the closingIssuesReferences field is
# no verdict, never an empty list.
closing_facts() {
  local out
  out=$(gh pr view "$PR" --json state,mergedAt,body,closingIssuesReferences \
    --jq '.state, (.mergedAt // "-"), (if .mergedAt then (.mergedAt | fromdateiso8601 + 300 | todate) else "-" end), "refs " + ([.closingIssuesReferences[] | "\(.repository.owner.login)/\(.repository.name)#\(.number)"] | join(" ")), .body') ||
    die "gh pr view $PR could not read what its merge closes (closingIssuesReferences, a field an older gh lacks). Nothing is merged or reopened without it"
  {
    IFS= read -r CL_STATE && IFS= read -r CL_MERGED_AT && IFS= read -r CL_WINDOW_END &&
      IFS= read -r CL_REFS && CL_BODY=$(cat)
  } <<<"$out" || die "gh pr view $PR answered '$out', not a PR's closing facts"
  case $CL_REFS in "refs "*) ;; *) die "gh pr view $PR answered '$out', not a PR's closing facts" ;; esac
  [ -n "$CL_STATE" ] || die "gh pr view $PR answered no state"
  CL_REFS=" ${CL_REFS#refs } "
}

# Refuses (exit 5) when what GitHub will close is not exactly DECLARED.
closing_matches() {
  local key n extra="" missing="" own refs_lc
  own=$(lower "$REPO")
  refs_lc=$(lower "$CL_REFS")
  for key in $CL_REFS; do
    case $(lower "$key") in
      "$own#"*)
        n=${key##*#}
        case $DECLARED in *" $n "*) ;; *) extra="$extra #$n" ;; esac
        ;;
      *) extra="$extra $key" ;;
    esac
  done
  for n in $DECLARED; do
    case $refs_lc in *" $own#$n "*) ;; *) missing="$missing #$n" ;; esac
  done
  [ -z "$extra" ] ||
    refuse "PR #$PR's merge would close$extra, which no 'Closes #N' line of its body declares. Reword the keyword in the body ('check-body' finds it), or unlink the issue in the PR's Development sidebar, then run again"
  [ -z "$missing" ] ||
    refuse "PR #$PR's body declares 'Closes'$missing, but GitHub links no such close, so the merge would leave it open: a PR into a branch other than the default closes nothing"
}

# Refuses (exit 5) when <text> carries a closing keyword for one of this
# repository's issues that the body's `Closes` lines don't declare (CR 4170).
# A commit message closes its issue once the merge lands it on the default
# branch, whatever the PR body says, and so do --body and the subject.
undeclared_in() {
  local what=$1 text=$2 declared=$DECLARED n extra=" "
  scan_body "$text"
  for n in $DECLARED $STRAY_REFS; do
    case $declared in *" $n "*) continue ;; esac
    case $extra in *" #$n "*) ;; *) extra="$extra#$n " ;; esac
  done
  DECLARED=$declared
  [ "$extra" = " " ] ||
    refuse "$what carry a closing keyword for${extra% }, which no 'Closes #N' line of PR #$PR's body declares, and it closes once the merge lands on the default branch. Reword it (a commit: amend or rebase, push, and re-run the gate), or declare the close"
}

# The guard before a merge: the links against the body's `Closes` lines,
# then the PR's commit messages against them.
closing_guard() {
  local commits
  closing_facts
  scan_body "$CL_BODY"
  closing_matches
  commits=$(gh pr view "$PR" --json commits --jq '.commits[] | .messageHeadline, .messageBody') ||
    die "gh pr view $PR could not read its commits' messages, so whether one closes an undeclared issue is unknown"
  undeclared_in "PR #$PR's commit messages" "$commits"
}

print_declared() {
  local n
  for n in $DECLARED; do printf 'closes\t%s\n' "$n"; done
}

cmd_check_body() {
  [ "$#" -eq 1 ] || die "check-body takes one PR body file (see --help)"
  local file=$1 text
  { [ -f "$file" ] && [ -r "$file" ]; } || die "$file is not a readable file"
  text=$(cat -- "$file") || die "could not read $file"
  REPO=""
  scan_body "$text"
  print_declared
  if [ -n "$STRAY" ]; then
    printf '%s' "$STRAY"
    refuse "each 'stray' line above closes the issue it names when the PR merges, whatever the sentence says. Reword it (Refs #N, or the issue without a keyword), and put each intended close on its own line, exactly 'Closes #N'"
  fi
}

check_pr_args() {
  [ "$#" -eq 1 ] || die "$CMD takes one PR number (see --help)"
  PR=$1
  case $PR in '' | *[!0-9]*) die "<pr> must be a PR number, not '$PR'" ;; esac
}

cmd_check_pr() {
  CMD=check-pr check_pr_args "$@"
  repo_facts
  closing_guard
  print_declared
}

cmd_post_merge() {
  CMD=post-merge check_pr_args "$@"
  repo_facts
  closing_facts
  [ "$CL_STATE" = MERGED ] || refuse "PR #$PR is $CL_STATE, not MERGED: the post-merge check runs once it has merged"
  scan_body "$CL_BODY"
  local cands="$DECLARED${STRAY_REFS# }" key n found sorted out state closer by_this own rc
  own=$(lower "$REPO")
  for key in $CL_REFS; do
    case $(lower "$key") in
      "$own#"*) cands="$cands${key##*#} " ;;
      *) echo "pr-merge: PR #$PR also links $key, in another repository: check it by hand" >&2 ;;
    esac
  done
  # The widening (#565): a link dropped from the sidebar or an edited-out
  # keyword is in neither the body nor the links, yet the merge closes it.
  found=$(gh issue list --state closed --limit 100 --json number --search "closed:$CL_MERGED_AT..$CL_WINDOW_END" --jq '.[].number') ||
    die "gh issue list could not search the issues closed after the merge"
  while IFS= read -r n; do
    [ -z "$n" ] || cands="$cands$n "
  done <<<"$found"
  sorted=$(tr ' ' '\n' <<<"$cands" | sed '/^$/d' | sort -nu)
  while IFS= read -r n <&3; do
    [ -n "$n" ] || continue
    rc=0
    out=$(gh api graphql -f query="$CLOSER_QUERY" -f o="${REPO%%/*}" -f r="${REPO#*/}" -F n="$n" --jq "$CLOSER_JQ") || rc=$?
    if [ "$rc" -ne 0 ]; then
      # On a GraphQL error gh prints the raw response, not the filter's
      # answer. A number that names nothing (a typo in the body) is skipped,
      # not the end of the check (CR 4169); gh's own message is above.
      case $out in
        *'"type":"NOT_FOUND"'*'"issueOrPullRequest"'*)
          echo "pr-merge: #$n names no issue or pull request in $REPO; skipped" >&2
          continue
          ;;
      esac
      die "gh api graphql could not read who closed #$n, so whether to reopen it is unknown"
    fi
    [ -n "$out" ] || continue
    state=${out%%$'\n'*}
    by_this=0
    while IFS= read -r closer; do
      if [ "$closer" = "$PR" ]; then by_this=1; fi
    done <<<"$(printf '%s\n' "$out" | sed 1d)"
    case $DECLARED in
      *" $n "*)
        if [ "$state" = CLOSED ]; then printf 'closed\t%s\n' "$n"; else printf 'open\t%s\n' "$n"; fi
        ;;
      *)
        if [ "$state" != CLOSED ] || [ "$by_this" -eq 0 ]; then continue; fi
        gh issue reopen "$n" --comment "Reopened: PR #$PR closed this issue when it merged, but no \`Closes #$n\` line of its body declares it, so a closing keyword elsewhere in its body or in one of its commits, or a link in its Development sidebar, closed it (\`pr-merge.sh post-merge\`)." >&2 ||
          die "gh issue reopen $n failed: #$n stays closed though PR #$PR's body doesn't declare it. Reopen it by hand"
        printf 'reopened\t%s\n' "$n"
        ;;
    esac
  done 3<<<"$sorted"
}

# CHECKS := one line per check run and commit status on $SHA; counts in
# N_TOTAL, N_PENDING, N_RED, and N_CANCELLED of the red.
poll_checks() {
  local runs statuses line kind result
  runs=$(gh api "repos/$REPO/commits/$SHA/check-runs?per_page=100" --paginate \
    --jq '.check_runs[] | ["check", (if .status == "completed" then .conclusion else .status end), .name, .html_url] | join("\t")') ||
    die "gh api could not list the check runs on $SHA"
  statuses=$(gh api "repos/$REPO/commits/$SHA/status?per_page=100" --paginate \
    --jq '.statuses[] | ["status", .state, .context, (.target_url // "-")] | join("\t")') ||
    die "gh api could not read the commit statuses on $SHA"
  CHECKS=$(printf '%s\n%s\n' "$runs" "$statuses" | sed '/^$/d')
  N_TOTAL=0 N_PENDING=0 N_RED=0 N_CANCELLED=0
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
      check:cancelled)
        N_RED=$((N_RED + 1))
        N_CANCELLED=$((N_CANCELLED + 1))
        ;;
      *) N_RED=$((N_RED + 1)) ;;
    esac
  done <<<"$CHECKS"
}

# Every occurrence of $2 in $1 becomes $3, into REPLACED. Prefix and suffix
# removal, not ${1//…}: bash 3.2 keeps the quotes of a quoted replacement,
# and bash 5.2 reads an unquoted `&` in one as the match.
replace_all() {
  local text=$1 token=$2 value=$3 out=""
  while :; do
    case $text in
      *"$token"*)
        out="$out${text%%"$token"*}$value"
        text=${text#*"$token"}
        ;;
      *) break ;;
    esac
  done
  REPLACED="$out$text"
}

# TEMPLATE := the primary checkout's .skills/pr_merge_subject, or empty when
# it is absent. One line, `merge_mode`'s grammar otherwise (blank lines and
# whole-line `#` comments ignored); a placeholder other than {number} and
# {title} is exit 2, as an unusable knob is.
read_subject_template() {
  script_dir
  [ -f "$SCRIPT_DIR/_command-knob.sh" ] || die "_command-knob.sh not found next to this script in $SCRIPT_DIR"
  # shellcheck source=_command-knob.sh
  . "$SCRIPT_DIR/_command-knob.sh"
  primary_checkout
  local knob="$PRIMARY/.skills/pr_merge_subject" remedy line lines=0 rest
  remedy="write one line such as 'Merge PR #{number}: {title}', or delete the file for GitHub's default subject"
  TEMPLATE=""
  if [ ! -e "$knob" ] && [ ! -L "$knob" ]; then
    return 0
  fi
  { [ -f "$knob" ] && [ -r "$knob" ]; } || die "$knob is present but not a readable file: $remedy"
  if ! exec 4<"$knob"; then
    die "could not open $knob: $remedy"
  fi
  while IFS= read -r line <&4 || [ -n "$line" ]; do
    line=${line%$'\r'}
    # Blanks trimmed at both ends, so an indented comment is a comment and
    # a leading tab isn't in the subject (CR 4173); a blank line is skipped.
    line=${line%"${line##*[![:space:]]}"}
    line=${line#"${line%%[![:space:]]*}"}
    [ -n "${line//[[:space:]]/}" ] || continue
    case $line in \#*) continue ;; esac
    lines=$((lines + 1))
    TEMPLATE=$line
  done
  exec 4<&-
  [ "$lines" -gt 0 ] || die "$knob holds no subject: $remedy"
  [ "$lines" -eq 1 ] || die "$knob has $lines lines; it takes one: $remedy"
  replace_all "$TEMPLATE" "{number}" ""
  replace_all "$REPLACED" "{title}" ""
  rest=$REPLACED
  case $rest in
    *"{"*"}"*) die "$knob says '$TEMPLATE', with a placeholder other than {number} and {title}: $remedy" ;;
  esac
}

cmd_merge() {
  local timeout=1800 interval=20 settle=90 method="" allow_none=0 subject="" body="" has_subject=0 has_body=0
  [ "$#" -ge 2 ] || die "merge needs <pr> and <sha> (see --help)"
  PR=$1 SHA=$2
  shift 2
  case $PR in '' | *[!0-9]*) die "<pr> must be a PR number, not '$PR'" ;; esac
  case $SHA in *[!0-9a-f]* | '') die "<sha> must be a full commit SHA, not '$SHA'" ;; esac
  [ "${#SHA}" -eq 40 ] || [ "${#SHA}" -eq 64 ] || die "<sha> must be a full commit SHA, not '$SHA'"
  while [ "$#" -gt 0 ]; do
    case $1 in
      --timeout | --interval | --settle | --method | --subject | --body)
        [ "$#" -ge 2 ] || die "$1 needs a value"
        case $1 in
          --method) method=$2 ;;
          --subject | --body)
            [ -n "$2" ] || die "$1 needs a value, not an empty one"
            if [ "$1" = --subject ]; then subject=$2 has_subject=1; else body=$2 has_body=1; fi
            ;;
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
  if [ "$method" = rebase ] && [ $((has_subject + has_body)) -gt 0 ]; then
    die "--method rebase makes no merge commit for --subject or --body to name"
  fi
  TEMPLATE=""
  [ "$has_subject" -eq 1 ] || read_subject_template

  repo_facts
  pr_facts
  if ! pr_still_ours; then
    printf 'merged\t-\t%s\t%s\n' "$PR_MERGE_SHA" "$AUTO_DELETE"
    echo "pr-merge: PR #$PR was already merged, at $SHA" >&2
    return 0
  fi

  # What the merge will close, before the wait and again just before the
  # merge, since a sidebar link can be added during the wait (#768).
  closing_guard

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
  if [ "$method" = rebase ]; then
    [ $((has_subject + has_body)) -eq 0 ] ||
      die "the rules on $PR_BASE allow only a rebase, which makes no merge commit for --subject or --body to name"
    if [ -n "$TEMPLATE" ]; then
      echo "pr-merge: a rebase makes no merge commit, so .skills/pr_merge_subject is not applied" >&2
      TEMPLATE=""
    fi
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

  closing_guard
  local title
  local -a extra=()
  if [ -n "$TEMPLATE" ]; then
    # Its own read: the title has spaces, which pr_facts' one-line read splits.
    title=$(gh pr view "$PR" --json title --jq .title) || die "gh pr view $PR could not read its title for .skills/pr_merge_subject"
    replace_all "$TEMPLATE" "{number}" "$PR"
    replace_all "$REPLACED" "{title}" "$title"
    subject=$REPLACED has_subject=1
  fi
  if [ "$has_subject" -eq 1 ]; then
    undeclared_in "The merge subject" "$subject"
    extra+=(--subject "$subject")
  fi
  if [ "$has_body" -eq 1 ]; then
    undeclared_in "The merge body (--body)" "$body"
    extra+=(--body "$body")
  fi
  [ -z "$CHECKS" ] || printf '%s\n' "$CHECKS"
  gh pr merge "$PR" "--$method" --match-head-commit "$SHA" ${extra[@]+"${extra[@]}"} >&2 ||
    die "gh pr merge $PR --$method failed, so whether it merged is unknown. Read gh's message above; running this again answers 0 if it did merge (already merged at $SHA)"
  pr_facts
  [ "$PR_STATE" = MERGED ] || die "gh pr merge exited 0 but PR #$PR is $PR_STATE, not MERGED"
  printf 'merged\t%s\t%s\t%s\n' "$method" "$PR_MERGE_SHA" "$AUTO_DELETE"
}

# After the merge (#766): where the main checkout is a unit's
# `WorkingDirectory=`, the post-merge pull is production, and with strict
# required checks off (or an attested PR's skipped `test`) the default
# branch's push run on the merge commit is the first test of the tree that
# lands. So the pull waits for it, with the merge's own green.
cmd_wait_main() {
  local timeout=1800 interval=20 settle=90 allow_none=0
  [ "$#" -ge 1 ] || die "wait-main needs <sha>, the merge commit (see --help)"
  SHA=$1
  shift
  case $SHA in *[!0-9a-f]* | '') die "<sha> must be a full commit SHA, not '$SHA'" ;; esac
  [ "${#SHA}" -eq 40 ] || [ "${#SHA}" -eq 64 ] || die "<sha> must be a full commit SHA, not '$SHA'"
  while [ "$#" -gt 0 ]; do
    case $1 in
      --timeout | --interval | --settle)
        [ "$#" -ge 2 ] || die "$1 needs a value"
        case $2 in '' | *[!0-9]*) die "$1 takes whole seconds, not '$2'" ;; esac
        case $1 in
          --timeout) timeout=$2 ;;
          --interval) interval=$2 ;;
          --settle) settle=$2 ;;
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

  repo_facts
  local start=$SECONDS since=$SECONDS greens=0 last_pending=-1 tip merged=$SHA proved="" note
  while :; do
    poll_checks
    if [ "$N_RED" -gt 0 ] && [ "$N_RED" -eq "$N_CANCELLED" ]; then
      # A push workflow's concurrency group cancels a run when a later push
      # lands (CR 4166): superseded, not red, once the tip has moved on.
      tip=$(gh api "repos/$REPO/branches/$DEFAULT_BRANCH" --jq .commit.sha) ||
        die "gh api could not read $DEFAULT_BRANCH's tip, so whether $SHA's cancelled run was superseded is unknown"
      if [ "$tip" != "$SHA" ]; then
        echo "pr-merge: $SHA's run was cancelled and $DEFAULT_BRANCH moved to $tip: waiting on $tip, which holds it" >&2
        SHA=$tip since=$SECONDS greens=0 last_pending=-1
        sleep "$interval"
        continue
      fi
    fi
    if [ "$N_RED" -gt 0 ]; then
      printf '%s\n' "$CHECKS"
      if [ "$SHA" = "$merged" ]; then
        echo "pr-merge: $N_RED check(s) on $SHA, on $DEFAULT_BRANCH after the merge, are red. The merge is done and nothing was pulled: production stays where it was. A revert PR is the user's call" >&2
      else
        # CR 4172: a later merge's run, not this one's.
        note=""
        [ -z "$proved" ] || note=" $proved was proved green; fast-forwarding to it alone is the user's call."
        echo "pr-merge: $N_RED check(s) on $SHA, $DEFAULT_BRANCH's tip, are red: a later merge than $merged. Nothing was pulled.$note" >&2
      fi
      exit 1
    fi
    if [ "$N_TOTAL" -eq 0 ]; then
      greens=0
      if [ "$allow_none" -eq 0 ] && [ $((SECONDS - since)) -ge "$settle" ]; then
        echo "pr-merge: no check run or commit status on $SHA after ${settle}s: no push-triggered workflow tested the merge, and nothing was pulled. Ask before pulling; on a yes, run wait-main again with --allow-no-checks" >&2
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
    # The user's yes to no checks was for the merge commit; a later tip gets
    # --settle to show a run first (CR 4168).
    if { [ "$greens" -ge 2 ] && [ $((SECONDS - since)) -ge "$settle" ]; } ||
      { [ "$N_TOTAL" -eq 0 ] && [ "$allow_none" -eq 1 ] &&
        { [ "$SHA" = "$merged" ] || [ $((SECONDS - since)) -ge "$settle" ]; }; }; then
      [ -z "$CHECKS" ] || printf '%s\n' "$CHECKS"
      # The pull lands the tip, not the merge commit: a later merge whose
      # run hasn't reported is waited on too, within the same timeout.
      tip=$(gh api "repos/$REPO/branches/$DEFAULT_BRANCH" --jq .commit.sha) ||
        die "gh api could not read $DEFAULT_BRANCH's tip, so what a pull would land is unknown"
      if [ "$tip" = "$SHA" ]; then
        printf 'green\t%s\n' "$SHA"
        return 0
      fi
      echo "pr-merge: $DEFAULT_BRANCH moved from $SHA to $tip during the wait; waiting on $tip too" >&2
      proved=$SHA SHA=$tip since=$SECONDS greens=0 last_pending=-1
      sleep "$interval"
      continue
    fi
    if [ $((SECONDS - start)) -ge "$timeout" ]; then
      [ -z "$CHECKS" ] || printf '%s\n' "$CHECKS"
      echo "pr-merge: still waiting after ${timeout}s ($N_PENDING of $N_TOTAL check(s) on $SHA pending). The merge is done and nothing was pulled. Run wait-main again to resume" >&2
      exit 4
    fi
    sleep "$interval"
  done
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
  check-body)
    shift
    cmd_check_body "$@"
    ;;
  check-pr)
    shift
    cmd_check_pr "$@"
    ;;
  post-merge)
    shift
    cmd_post_merge "$@"
    ;;
  wait-main)
    shift
    cmd_wait_main "$@"
    ;;
  "") die "a subcommand is needed: mode, merge, wait-main, requires-pr, check-body, check-pr or post-merge (see --help)" ;;
  *) die "unknown subcommand: $1 (see --help)" ;;
esac
