---
title: patching-hosts + using-mayfly-chat — does a scheduled patch run need a channel? (#825)
date: 2026-12-24
status: approved
---

# Does a scheduled patch run need a channel? (#825)

## Problem

A person still relays a channel's URL to each agent in a patch cycle. #825 asks for one channel per scheduled run, delivered without that relay. The brief asks first whether a run needs one.

## What the runs show

Read 2026-12-24 from the host repos' records and this repo's process log. The brief's table has three of these.

| Run | Channel | What it gave | Interruption, and the callers after it |
|---|---|---|---|
| broker, 2026-10-13 (broker#67) | all 5 callers joined | each caller's reconnect bounds, for the first time; a restart bug replicator then filed; one claim corrected | bus down 0.5 s, then 10.6 s; all back unaided |
| broker, 2026-10-28 (broker#119) | 4 joined, 1 told on its tracker | four "clear"s. The step waited about 3 h for them | tailnet cut 2.7 s; no caller logged a backoff |
| broker, 2026-11-11 (broker#141) | 4 joined, 1 told on its tracker | four "clear"s; one stale bound in the runbook corrected | 13.2 s; all back unaided |
| broker, 2026-11-26 (broker#153) | none: told on their trackers, two days ahead | – | 8.9 s; all back unaided |
| broker, 2026-12-01 (broker#155) | opened, nobody joined | nothing | 8.6 s; all back unaided |
| two-host cycle, 2026-12-08 (processor#175) | both hosts' agents | **both hosts were refused, and the agents read why from each side within minutes** | nothing applied |
| the re-run, 2026-12-09 (processor#179, replicator#314) | both hosts' agents | **one host was dropped on drift; its session pushed a fresh report, and it was planned again and patched within the hour** | both hosts patched |
| two-host cycle, 2026-12-15 (processor#196, replicator#331) | both joined, 5.6 h and 7.8 h after it opened | push and health confirmations, which the report and the post-boot checks also give; the timing for one unrelated read | both hosts done |
| two-host cycle, 2026-12-22 (processor#238, replicator#415) | the records mention none | – | both hosts done |
| broker, 2026-12-23 (#849) | none: the owner told them | – | 7.9 s; all back within about 5 s |

- **On broker, no caller's answer changed whether a step ran.** Once, it changed when: the 3-hour wait. The runs without a caller on a channel ended the same way.
- **What it did give is mostly durable:** reconnect bounds belong in the host's docs, where the next run can read them.
- **The real exception is a failure** both sides must work on at once: 12-08 and 12-09. Each time the gate had refused the host with nothing applied, so a channel opened at the failure would have served, given a person to relay it. 12-09's cause was drift, which `envelope policy` now takes (#753), and a drop is now planned again the same day (replicator#412).

**Delivery isn't the bottleneck; waking is.** Nothing wakes an agent, so a person must start each session whatever the delivery, and the URL is one more line in that prompt. Anything that could wake the agent could hand it the run's issue instead, which needs no secret and doesn't expire.

**The durable half is now automatic for the scheduled hosts.** From this week, the scheduling service opens one issue per host per patch day in the host's own repo, the day before (replicator#412, processor#234). The first real one is due 2026-12-24 12:00Z.

## Approach

**No run gets a channel by default, and the skills build no delivery.** The notice goes on the run's issue, and answers come back there. An owner can still open a channel by hand, when `using-mayfly-chat`'s Phase 0 tests pass: a first run whose callers' behaviour nobody has written down, or a failure two sides must read together. The Iron Law stays as it is. The change is text only.

The brief's six points:

1. **Which runs:** none by default. The rest get the notice, as now.
2. **Who creates one, and when:** the run's own session, at the owner's request, on the day, once the window is set. So the 24-hour idle limit doesn't matter. The notice is posted first.
3. **Delivery:** by hand, as today. The options are compared below.
4. **Waking:** nothing does, and this adds nothing. A scheduled session per host is out: it would act on input from a channel that authenticates nobody, which the skill already refuses.
5. **Who owns what:** the skill owns what a notice says and when it's due. The scheduling service owns posting it: one issue per host per patch day, before the window, where the knob's `records` says. It never holds a URL.
6. **Clean-up:** there's no file to delete. For a channel an owner opens, each session deletes its own file at goodbye, as now.

### The text

- **`run.md`, the caller gate** (212 tokens free; replaces the 12-01 example): a run opens no channel by default. Right before an interruption, the session reads the replies on the notice and shows the owner any objection. A reply can prompt the owner to stop a run. It never approves one.
- **`executor.md`** (3,139 free): a new paragraph. The page says nothing today about who tells a host's callers when the approval is a plan or a standing line. The service posts the notice before the window: the window, the expected outage, and what each caller does meanwhile. A private caller is told apart, never named in a public repo. The scripts don't check any of it.
- **`using-mayfly-chat/SKILL.md`** (86 free, so new text replaces old): the broadcast's example is "a maintenance notice to every consumer of a shared resource", which sends an agent to open exactly this channel. The shape of 12-08 replaces it: two hosts' agents reading one failure. "Not in v1" links to the reasons below.
- **`security.md`** (7,234 free): the delivery options, why none is built here, and a link to #871.
- **`field-notes.md` and `templates.md`:** the later broadcasts, in brief. `templates.md` still says "the one broadcast so far".

## Delivery options compared

| Option | The Iron Law | On a leak | Host with no session | Cost |
|---|---|---|---|---|
| **A. Ciphertext on the issue** (`age` to each session's SSH key) | must be amended: it's a durable store | a stolen key opens each live channel posted to it. Old ciphertext opens nothing once its channel expires. The file carries a tag of each recipient's public key, so it shows who takes part | nothing happens | a key list to keep and rotate, plus `age` on every host |
| **B. A pull** from an authenticated endpoint | holds | a stolen fetch credential opens **every later** channel, not one | nothing happens | an endpoint, a client, and a new secret per session user, since the report's key is root's |
| **C. A push** into `~/.mayfly/` | holds | that run's channel only | an unread live URL is left, and no session deletes it | write access to every participant's host |
| **D. The relay as one action** (the owner copies the file to each host) | holds, and keeps the URL out of the prompts | that run's channel only | as C | a recipe. The owner still prompts every session, so it saves little |
| **E. No channel by default** (recommended) | untouched | nothing to leak | the issue waits for the next session | text |

## Tradeoffs / alternatives

- **A channel only for held steps on a shared data store:** rejected. That's broker alone today, and its last three runs went ahead without a caller on a channel. It also needs a delivery option and a person to wake five sessions.
- **A channel per cycle as insurance against a 12-08 or 12-09:** rejected. The relay would be paid every week for a case that can open its own channel when it happens.
- **Close #825 with no change:** rejected. The skill's own example would keep sending agents to open one.

**What this leaves out:** live answers before a step, unless the owner opens a channel. A caller that starts a deploy without reading the issue isn't heard; the host's own evidence (its client list, and no workflow running in a caller's repo) stays the check.

**What would reopen it:** a run where a caller's answer would have changed a step and the host couldn't have shown it, or something that can start a cohort agent's session on demand.

## Decisions

**All four taken as recommended, 2026-12-24.** The owner also asked for a design issue on agents exchanging a channel's URL themselves, for any use of the skill: #871. It isn't a condition of this plan.

- **D1. Which runs get a channel?** Recommended: none by default; the owner can open one. Otherwise: held steps on a shared data store, which then needs a choice from A to D.
- **D2. The Iron Law and delivery.** Recommended: unchanged, build nothing, record why in `security.md`. Otherwise: also write up D's recipe, which is untested.
- **D3. The callers' notice when a plan or standing line approves the run.** Recommended: add the `executor.md` paragraph here. Otherwise: file it as its own issue.
- **D4. #825 itself.** Its done-when won't be met: participants won't join without a relay, because they won't need to join. Recommended: close it with this reason when the text ships. Otherwise: leave it open until a few automatic patch-day issues have worked.

## Steps, once decided

1. A test first, in its own `tests/structural/test_run_channel_default.py`: the caller gate says no channel by default, `executor.md` says who posts the notice, and the broadcast example isn't a maintenance notice. Red, then green.
2. The `patching-hosts` text, then the `using-mayfly-chat` text, each file re-anchored in `.skills/context-token-counts` with an exact count.
3. A code review from CR 5866, then the full gate, not at the same time as B16's.
4. Stop for the owner before pushing.
5. After the merge, two notes, drafted here and posted only on the owner's go: broker's run notes, which still say to relay a channel, and the scheduling service, whose reserved channel line stays empty.

## Not verified

- The scheduling service's patch-day issues have not yet run on a real day.
- That the 12-09 re-push was arranged on the channel: inferred from the cycle's closing notes, which record both.
- That 2026-12-22 had no channel: its records mention none, which isn't proof.
- Option D's copy, on any host. Option A's recipient tag is from `age`'s README, not a test.
- What each caller logged is the caller's own account, as the records quote it.
