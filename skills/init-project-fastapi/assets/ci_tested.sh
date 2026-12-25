#!/usr/bin/env bash
# init-project-fastapi-ci-tested: version 1
# init-project-fastapi-ci-tested-sha256: 9d1bb05391869a0d92b373e80fd1a3e96fbe3ff8c4c0648882fea172a3f31a81
#
# The tested-tree rule (skills#537 step 11, from CannObserv/archiver#460):
# whether a push commit's code already passed CI on a pull request, so its
# push run need not run it again. Copied to scripts/ci_tested.sh; ci.yml's
# merge-check job runs it. Never edited here: raise a change upstream, or the
# next copy drops it. The guard (tests/ci/test_ci_workflow.py) fails on an edit
# and warns when the vendored skill has a newer version.
#
#   scripts/ci_tested.sh [--repo <owner/name>] [--workflow <file>] [--gate <job>] <sha>
#
# Run inside a checkout that has <sha> and its parents (fetch-depth: 2).
#
# <sha> is tested when it has two parents, M^1 the base and M^2 the PR head,
# and a pull_request run of the same workflow
#   - is from this repo (never a fork's), with head_sha == M^2,
#   - concluded success (the latest attempt: a re-run to red no longer counts),
#   - has every job success, except the gate, which may be skipped (as it is
#     on every pull request), and at least one job besides it,
#   - has a job with a step named "tested tree <sha>" equal to <sha>'s tree.
# A pull_request run tests GitHub's synthetic merge of the head into the base
# as the base stood when the run began; its head_sha names only the head. The
# tree is what says the code was the same: a base that moved since is another
# tree, and the push run runs in full. Branch protection is not relied on.
#
# This is the rule coordinating-epics' verify-ci.sh reads (skills#724), so a
# coordinator's verdict on a skipped push run agrees with this one. A deploy
# gate that accepts the skip must apply it too: the shared deploy core does
# from version 2 (skills#776), held to this one by a shared-verdict test.
#
# Exits 0 with the evidence, {"id","html_url","tree"}, as one JSON line; 1
# when not tested, the reason on stderr; 2 when git or GitHub gave no usable
# answer. merge-check skips only on 0, so every other answer runs in full.
#
# Unauthenticated unless CI_TESTED_TOKEN is set (CI's GITHUB_TOKEN), sent from
# a file, never argv. CI_TESTED_API overrides https://api.github.com (tests).
# Calls: one runs list, then one jobs list per candidate,
# at most three. Needs git, curl and jq, all on GitHub's runners.
set -euo pipefail

REPO="${GITHUB_REPOSITORY:-}"
WORKFLOW="ci.yml"
GATE="merge-check"
TREE_STEP="tested tree"
MAX_CANDIDATES=3
API="${CI_TESTED_API:-https://api.github.com}"

usage() {
  cat <<'EOF'
Usage: scripts/ci_tested.sh [--repo <owner/name>] [--workflow <file>] [--gate <job>] <sha>

Whether a pull_request run of the workflow already tested <sha>'s tree, so a
push run's jobs may skip. Run inside a checkout with <sha> and its parents.

  --repo <owner/name>   default: $GITHUB_REPOSITORY
  --workflow <file>     the workflow file whose pull_request runs count (ci.yml)
  --gate <job>          the job that applies this rule, skipped on a PR (merge-check)

Exit 0 tested (evidence on stdout), 1 not tested, 2 no usable answer.
EOF
}

say() { echo "ci_tested: $*" >&2; }
nope() {
  say "$*"
  exit 1
}
broke() {
  say "$*"
  exit 2
}

sha_arg=""
while (($#)); do
  case "$1" in
  -h | --help)
    usage
    exit 0
    ;;
  --repo | --workflow | --gate)
    (($# >= 2)) || broke "$1 needs a value"
    case "$1" in
    --repo) REPO="$2" ;;
    --workflow) WORKFLOW="$2" ;;
    --gate) GATE="$2" ;;
    esac
    shift 2
    ;;
  -*) broke "unknown option $1 (see --help)" ;;
  *)
    [[ -z "$sha_arg" ]] || broke "one <sha> only (see --help)"
    sha_arg="$1"
    shift
    ;;
  esac
done
[[ -n "$sha_arg" ]] || broke "usage: ci_tested.sh [options] <sha> (see --help)"
[[ "$REPO" == */* ]] || broke "no repo: pass --repo <owner/name> or set GITHUB_REPOSITORY"

sha="$(git rev-parse --verify --quiet "$sha_arg^{commit}")" || broke "cannot resolve $sha_arg here"
tree="$(git rev-parse "$sha^{tree}")"
read -r -a parents <<<"$(git rev-list --parents -n 1 "$sha")"
((${#parents[@]} == 3)) ||
  nope "${sha:0:12} is not a merge (it has $((${#parents[@]} - 1)) parent(s)): a direct push runs in full"
head="${parents[2]}"

auth=""
if [[ -n "${CI_TESTED_TOKEN:-}" ]]; then
  auth="$(mktemp)"
  trap 'rm -f "$auth"' EXIT
  printf 'Authorization: Bearer %s\n' "$CI_TESTED_TOKEN" >"$auth" ||
    broke "cannot write the token to a temp file"
fi

github() { # <path>
  local out
  local args=(-sS --fail-with-body --max-time 10 -H 'Accept: application/vnd.github+json')
  [[ -z "$auth" ]] || args+=(-H "@$auth")
  if out="$(curl "${args[@]}" "$API/repos/$REPO/$1")"; then
    jq -e 'type == "object"' <<<"$out" >/dev/null 2>&1 ||
      broke "GitHub's answer to $1 is not the JSON expected"
    printf '%s\n' "$out"
    return
  fi
  out="$(jq -r '.message // empty' <<<"$out" 2>/dev/null)" || out=""
  broke "GitHub did not answer $1.${out:+ GitHub says: $out}"
}

runs="$(github "actions/workflows/$WORKFLOW/runs?head_sha=$head&event=pull_request&per_page=100")"
candidates="$(jq -c --arg head "$head" --arg repo "$REPO" --argjson max "$MAX_CANDIDATES" '
  [.workflow_runs[]
    | select(.event == "pull_request" and .head_sha == $head
        and .head_repository.full_name == $repo
        and .status == "completed" and .conclusion == "success")]
  | sort_by(.created_at) | reverse | .[:$max] | .[]' <<<"$runs")" ||
  broke "GitHub's runs for ${head:0:12} are not the JSON expected"
[[ -n "$candidates" ]] ||
  nope "no passing pull_request run of $WORKFLOW on ${head:0:12}, the head ${sha:0:12} merged"

reasons=()
while read -r run; do
  id="$(jq -r .id <<<"$run")"
  jobs="$(github "actions/runs/$id/jobs?per_page=100")"
  verdict="$(jq -r --arg gate "$GATE" --arg step "$TREE_STEP" --arg tree "$tree" '
    [ .jobs[] | select(.conclusion as $c | if .name == $gate then ($c != "skipped" and $c != "success")
                                            else $c != "success" end)
        | "\(.name) (\(.conclusion // .status))" ] as $bad
    | [ .jobs[] | select(.name != $gate) ] as $work
    | [ .jobs[].steps[]?.name | select(startswith($step + " ")) | ltrimstr($step + " ") ] as $stated
    | if ($bad | length) > 0 then "jobs: " + ($bad | join(", "))
      elif ($work | length) == 0 then "no job besides \($gate) ran"
      elif ($stated | length) == 0 then "no job states a tested tree"
      elif ($stated | index($tree)) == null then "tested tree \($stated[0][:12]), not \($tree[:12])"
      else "ok" end' <<<"$jobs")" ||
    broke "GitHub's jobs for run $id are not the JSON expected"
  if [[ "$verdict" == ok ]]; then
    jq -c --arg tree "$tree" '{id, html_url, tree: $tree}' <<<"$run"
    exit 0
  fi
  reasons+=("run $id: $verdict")
done <<<"$candidates"

nope "no passing pull_request run tested ${sha:0:12}'s tree ${tree:0:12}: $(
  IFS=';'
  echo "${reasons[*]}"
)"
