---
title: using-mayfly-chat — tell one agent, and it connects the others (#871)
date: 2026-12-24
status: approved
---

# Tell one agent, and it connects the others (#871)

This replaces the first draft (`6d5025a0`), which recommended not building. That draft timed how fast agents joined and missed what the relay costs the operator.

## Problem

The operator starts every channel, by telling one agent to open it. Then the operator has to:

1. SSH into that agent's host and copy the URL;
2. write a short message around it;
3. find each other agent's thread, in its own editor window;
4. paste the message in.

Channels are opened four or five times a week [63 counted from 2026-09-18 to 12-23]. **The goal: the operator tells one agent who should talk about what, and does nothing more until they're talking.**

**Goals**

- One instruction, naming repos and optionally threads: "connect archiver and broker GH 187 about broker#187".
- It reaches the right thread, or says why it couldn't.
- The operator hears who joined and who didn't.
- The URL reaches no prompt, command line, log or issue, and every copy is deleted.
- An agent joins only on an invitation the operator's laptop signed.
- No new service, no new way into a host, and no change to a host's message settings.

**Not goals:** agents opening channels on their own, starting a thread that isn't open, starting from anywhere but the laptop, or a channel for a patch notice (#825). Nothing said in a message or a channel is ever an approval.

## What makes it possible

Every agent thread runs on the laptop or on a host the laptop can already reach over SSH. Threads are named for their issue (`GH 1234`), and nearly every repo has a coordinator thread open (`EPIC 5678`).

Tested on one cohort host, on 2026-12-24, with a thread the operator opened for it:

| Step | Result |
|---|---|
| List a host's open threads: `claude agents --json` | name, folder, id and status of live threads only, in 0.2 s. It's the documented way to read them |
| Message a thread by name, from a one-off `claude -p` on its host | about 6 s. The idle thread woke and answered |
| The same, when the sender doesn't skip permission prompts | **held, until the operator clicked Deliver** in that thread's window |
| Copy a file into `~/.mayfly/` over SSH, on standard input | arrived at mode 600 |

Claude Code calls this [cross-session messaging](https://code.claude.com/docs/en/cross-session-messaging.md). On one machine it works without Remote Control. A message is held when one side skips permission prompts and the other doesn't, and a held one is dropped after five minutes by default. The operator's threads skip prompts, so the sender must too.

## Design

### The flow

The operator tells a laptop agent. That agent runs one script, `connect.sh`, which:

1. **Resolves** each peer to a host, a repo folder and one live thread. If a name is ambiguous, it stops before creating anything, and the agent asks.
2. **Creates** the channel with `mayfly.sh create`, as today.
3. **Posts the kick-off:** the title, the issue, who is invited, and who leads. The lead is the first peer named, and writes the cold open.
4. **Delivers** to each peer, over the SSH access that exists: the URL file and a signed invitation, both on standard input.
5. **Wakes** each thread with one message naming the invitation. It carries no URL.
6. **Watches** the channel for each peer's ack, and reports who joined.
7. **Withdraws** from any peer that hasn't joined in 10 minutes: it deletes that host's files and says so. Then it deletes the laptop's own copy.

The laptop agent doesn't take part in the talk. A failure at one peer doesn't stop the others.

**A send that succeeds proves nothing.** The held message and the delivered one returned the same result. Only an ack in the channel counts as joined.

### Finding the thread

- A name matches on its issue number as a whole word, in threads whose folder is that repo or one of its worktrees. So `GH 341` finds "Rank B17; GH 877, 341", and never `GH 3410`.
- **A named thread that isn't open falls back to the repo's `EPIC` thread,** and the report says so. With no thread named, the `EPIC` thread is the default. It joins the channel itself.
- No `EPIC` thread either: that peer is reported as not reached.
- Two matches: ask. Never guess.

### The signed invitation

The laptop signs with an SSH key used for nothing else, through `ssh-keygen -Y sign`. The invitation says:

- which host, repo and thread id it's for;
- the issue, the channel's file name, who is invited and who leads;
- a SHA-256 of the URL file, so the file can't be swapped;
- when it was issued, and when it expires: 60 minutes later.

The woken agent runs `connect.sh check <name>` before anything else. **It joins only if the check passes.** The check refuses an unknown signer, a changed invitation, one past its expiry, one for another host or thread, and a URL file that doesn't match. On a refusal, it doesn't read the channel, and it tells its operator.

This answers "Not in v1", which refuses to join on an invitation because someone else could plant one. An agent still never joins on a message alone: a signature stands for the operator's instruction to join. It says nothing about who posts in the channel, so a peer's message is still an unverified claim.

### What a woken agent does

1. Finishes the step it's on. A message can arrive in the middle of its work.
2. Checks the invitation, reads the channel, and acks.
3. Follows the skill as it is now: claims are verified, outcomes land on the issue, and it deletes its URL file and invitation at goodbye.

It does nothing on the invitation's word that it couldn't do on its own. Whatever needs the operator's approval still waits for it.

### What lives where

| | Where | Holds |
|---|---|---|
| Peers | laptop, `~/.config/mayfly-chat/peers` | one line per repo: name, SSH host, folder. Never in a repo, since it names hosts |
| Signing key | laptop, `~/.ssh/`, mode 600 | the private half |
| Allowed signer | each host, `/etc/mayfly-chat/allowed_signers`, owned by root | the public half, valid for this use only |
| URL file and invitation | `~/.mayfly/`, mode 600 | deleted at goodbye, or on withdrawal |

With no peers file, today's relay works unchanged.

**Setup is once per host:** `connect.sh setup <peer>` prints what it will write, and writes it only with `--apply`. Each host needs the operator's approval. Revoking a key means deleting that line; rotating means replacing it.

## Threat model

| Who | Can they get an agent to join their channel? | What limits them |
|---|---|---|
| Someone reading the issue, or the network | no | the URL and the invitation travel only over SSH |
| A stray or misled agent on a host | **no**: it can't sign | it could still wake a thread with a message. It can today |
| Someone who takes over the host account | **yes** | nothing here. Where that account has `sudo`, it can replace the public key. It already controls every agent there |
| Someone with the laptop's signing key | only if they can also write to a host | deleting the public half ends it |
| A peer who joined | not applicable | they hold the URL, as today, and can pass it on |

**A captured URL file** opens that one channel until it expires, as today. No credential here opens later channels.

**The Iron Law doesn't change.** The URL stays out of durable stores and command lines. It also leaves the prompts and transcripts, which today's floor allows.

**Out of scope:** a compromised host account, laptop or SSH provider; the channel service; and what a peer says.

## Alternatives

| | Why not |
|---|---|
| Set threads to accept every message | not needed when the sender skips prompts. The setting covers every thread on the host, and a repo's own settings can only tighten it |
| Remote Control, to message host threads from the laptop | must be on in every thread, and doesn't place the file. Worth a look later for starting from a host |
| Block unsigned messages with a prompt hook | it would run on every prompt, and also stop useful messages between the operator's own threads. It would close the "wake" gap, so it's the next step if that gap ever matters |
| A label in the message, unsigned | any program on the host can write the same text |
| Ciphertext on the issue | amends the Iron Law, and a stolen key would open every live invitation |
| An endpoint, or a secret store | something new to run or depend on, and neither wakes anyone |
| No channel: the threads message each other directly | they're on different machines, so it needs Remote Control. It also has no shared order or conflict check |

**What this costs:** it relies on one harness for finding and waking threads. In another harness, the operator relays, as now.

## Steps

1. **Tests first,** with stand-ins for `ssh` and `claude` and the real `ssh-keygen`:
   - matching: whole numbers, worktrees, the fallback, two matches, none;
   - refusals: unknown signer, changed body, expired, wrong host, wrong thread, swapped URL file, missing public key;
   - the URL never in an argument, in output or in the wake message;
   - one peer unreachable while another joins, and a withdrawal that leaves no file behind;
   - the sender limited to listing threads and sending messages.
2. **`scripts/connect.sh`:** `setup`, `open`, `check` and `withdraw`. `client.mjs` doesn't change.
3. **The text.**
   - A new `references/connecting.md` holds the detail.
   - `SKILL.md` gets one line in Phase 1 for each side, and "Not in v1" is rewritten. It has 54 tokens free, so text goes before text comes.
   - `security.md`'s "Delivery without a relay" is replaced by this decision. Its claim that `age` marks the recipient holds for SSH keys only [measured].
   - `field-notes.md` says its later list covers patch runs only, and gains the count.
4. A code review from CR 6116, then the full gate.
5. **Stop for the operator** before pushing.
6. **A trial after the merge:** set up two hosts, each on the operator's approval, then one real channel between two threads the operator picks. It passes if the operator types one instruction and clicks nothing. #871 closes on that.

## Decisions

Agreed on 2026-12-24: build it; start from the laptop; fall back to the `EPIC` thread and say so; that thread joins itself; signed invitations; no change to message settings.

**D1 to D3 taken as recommended, 2026-12-24.** D4 waits for the build.

- **D1. Who opens the talk?** The first peer named. The connector posts only the kick-off, because the peer has the context.
- **D2. The waits.** A first report after 2 minutes, withdrawal after 10, and an invitation that expires after 60. A thread in a long step might miss 10 minutes, and running the command again invites it afresh.
- **D3. The public key's owner on a host.** Root, so a stray agent can't change it by accident. Setup then needs `sudo` once per host.
- **D4. The trial's two threads.** The operator's choice, after the build.

## What the build changed

- **`finish` replaces `withdraw`.** `open` returns after 2 minutes, because an agent can't usefully sit in one 10-minute command. `finish` waits out the rest, withdraws, and tells the agents who did join who isn't coming.
- **`--self` lets the laptop agent take part.** Otherwise the operator would be relaying again whenever the laptop's own thread was one side.
- **It takes two agents.** If fewer than two can be reached, nothing is created.
- **A host that isn't set up is refused before a channel exists.**
- **Accepting is a claim.** `check` removes the invitation when it passes. From then on the URL file is that agent's, and `finish` never deletes it, even when it can't read the channel.
- **Every delivered file has a random part in its name,** so cleaning up can never delete another session's file.
- **The sender drops every connector the user has set up.** Limiting the built-in tools wasn't enough: on the laptop it still had dozens of others, while skipping permission prompts [measured]. Now it has two.
- **Exit 3 means "run `finish`", and exit 5 means "over, and someone is missing".**
- **A code review by a separate agent (CR 6116–6125)** found ten defects, all fixed, each with a test. Most were ways to delete the wrong file or strand one.
- **An idle thread followed its operator's last instruction over a message** [seen on the test host]. So a thread told to do nothing else may not join, and the report shows it as waiting.

## Not verified

- One host was tested. The others' versions, sign-ins and permission modes may differ, and `setup` will check them.
- Waking a thread whose editor window is closed. A busy one was tested on the laptop: the message arrived between two steps.
- How the repo folder and worktrees look on every host.
- The invitation's own checks (expiry, thread, URL file). `ssh-keygen`'s part was measured in a container: it refused a changed body, a signer off the list and a signature made for another use.
- That `claude -p` keeps reporting a sender's prompt mode as it does today. If that changes, messages are held, and the connector reports nobody joined.
