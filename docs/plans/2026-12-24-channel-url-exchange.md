---
title: using-mayfly-chat — agents exchanging a channel's URL themselves (#871)
date: 2026-12-24
status: draft
---

# Agents exchanging a channel's URL themselves (#871)

## Problem

A person carries every channel URL from the agent that opens a channel to each agent that joins. #871 asks for one or more secure ways to do without that. The brief asks first how often one would be used, and whether to build at all.

**Recommendation: don't build an exchange now.** Record which mechanism a build would use (a push over SSH that can only deliver), and what would start it. Separately, try the harness's own session messaging once: it needs no code from us, and it also wakes the peer.

## How often it would be used

**Often.** The brief counts two recent uses, both failed patch runs. The issues of the repos that use the skill show many more [counted 2026-12-24 from every issue that mentions Mayfly; a channel nobody recorded isn't in it]:

| | Channels | On an OS patch run | On anything else |
|---|---|---|---|
| 2026-09-18 to 12-23 | 63 | 12 | 51 |
| of which since 12-01 | 17 | 4 | 13 |

That is four or five a week. The common one is two agents setting up a monitor together, one on each side.

**But the relay is rarely what's slow.** Where a public record gives both times:

| Channel | From opening to the joiners |
|---|---|
| broker#85, 2026-11-24 | four agents acknowledged in 36 to 65 s |
| status#207, 2026-12-17 | answers in 43 s |
| status#144, 2026-11-27 | answers in 83 s |
| broker#119, 2026-10-28 (patch run) | about 3 h |
| processor#196 and replicator#331, 2026-12-14 (patch run) | 7.8 h and 5.6 h |
| broker#155, 2026-12-01 (patch run) | never |

- **Every late or missed join I found was a patch-run notice,** and since #825 those open no channel.
- **When the operator is there, relaying costs one pasted line per joiner.** When they aren't, there's usually no session to deliver to.
- **An exchange wouldn't remove the line.** Someone still tells the peer's session to join. The line changes from a URL to a channel's name.

What an exchange does buy: the URL leaves the clipboard, the joiner's prompt and the joiner's transcript. That matters for as long as the channel lives, which is 24 hours after its last post.

## Threat model

**What's protected:** the URL, which is read, write and delete on one channel until it expires. Afterwards it opens nothing.

| Where it sits | Who can read it | For how long |
|---|---|---|
| `~/.mayfly/<name>` | that user, and root | until it's deleted |
| Today's relay: clipboard, prompt, transcript | the operator, and whoever reads that session's files | the transcript is kept, in the clear |
| Ciphertext on an issue (A, B) | anyone, on a public repo; notification mail and webhooks too | for good, edits included |
| An endpoint or secret store (C, E) | whoever runs it, and each identity it admits | until the entry expires |
| An SSH push (D) | nobody on the way; it lands in the first row | as the first row |
| A session message (F) | both sessions' files, and the harness vendor's servers | the transcripts are kept |

**Attackers considered:**

1. **An outside reader** of the issue. Stopped by all six.
2. **Someone holding a stolen delivery key.** This is where the six differ: see the next table.
3. **Someone planting an invitation,** to get an agent talking in a channel they control. Encryption doesn't help: a file encrypted to a peer's public key opens the same whoever wrote it [measured]. The sender must be authenticated, and the agent still joins only when told to.
4. **A joiner passing the URL on.** Nothing stops this, today or after. The URL has no owner.

**Out of scope:** a compromised participant host or operator account, the channel service itself, and what a joined peer says. An authenticated invitation vouches for the invitation. It says nothing about who posts in the channel.

## The mechanisms

F isn't in #871's list. What a stolen key opens is measured for B and D, and reasoned for the rest.

| | Iron Law | What a stolen delivery key opens | What someone runs, owns and rotates | Main problem |
|---|---|---|---|---|
| **A. Handshake on the issue:** signed one-time keys | amended | posing as that joiner: every later channel, until it's revoked | `age` on each host; a signing key per agent; a public key list | a round trip with the joiner already awake, who could have been handed the URL. Its gain over B lasts only while the channel lives |
| **B. Ciphertext on the issue** to a long-term key, signed | amended | **every live invitation to that key, silently, from anywhere** | as A, plus a decryption key per agent | the widest leak, and a public list of who takes part |
| **C. A pull from an endpoint** | holds | every later channel addressed to that identity; the endpoint logs it | a service, its backups and its monitor | a private network's identity names the machine and its owner or tag, not the user or session [docs] |
| **D. A push over SSH** to a command that only accepts an invitation | holds | **no channel at all.** It can only plant an invitation | one key per sending host; one line per sender on each receiving host | hosts must reach each other over SSH, which is a new way in |
| **E. A secret store** with an expiry per entry | holds in intent; it is a durable store by the wording | as C | the store, an identity per host, and its access rules | ties the skill to a provider |
| **F. The harness's session messaging** | holds only if it carries the talk and not a URL | nothing separate: it's the operator's own account | a sign-in and a remote connection per session; nothing of ours | one harness only, and untested here |

Against the rest of #871's list:

| | URL in no prompt or transcript | Nothing left once the channel expires | Sender authenticated | Public repo names nobody private | Cleans up a peer who never joined |
|---|---|---|---|---|---|
| A, B | yes, if a script decrypts to the file | yes | by signature | **no:** the key list and the comment both show it | no file is made |
| C, E | yes | yes | by the service | yes | the entry expires |
| D | yes | yes | by which key connected | yes: the roster is on the hosts | needs a withdraw step |
| F | no, if it carries a URL | transcripts stay | by the account | yes | nothing to clean |

With none configured, today's relay is unchanged under all six.

### What was measured

In a throwaway container with no network, with a random marker in place of a URL. `age` was 1.1.1 (Debian's package) and 1.4.0 (the release); OpenSSH was 9.2.

- **`age` to an SSH key shows who it's for.** Two files to one key carry the same tag, and the tag can be computed from the public key alone. **`age` to its own key type doesn't:** two files to one key share nothing, and only the number of recipients shows. So `security.md`'s warning is right for SSH keys only.
- **`ssh-keygen -Y verify` refuses** a changed body, a signer off the roster, a signature claimed under another name, one made for another use, an expired roster entry and a revoked key. **It doesn't read an expiry written in the invitation itself:** our code would have to.
- **A signature contains the signer's public key,** so it goes inside the ciphertext.
- **The SSH push works as needed.** With `restrict` and a forced command, the marker arrived at mode 600, and never showed in any process's arguments or in `sshd`'s debug log. The same key couldn't read another live file, open a shell or SFTP, or forward a port. A name with a path in it, a name already taken, a malformed body, a key off the roster and an expired line were all refused. As controls, the argument check caught a marker planted on purpose, and the same key without the restrictions did read the file and hold a forward open.
- **None of the three images tried, two Debian and one Ubuntu, came with `age`.**

### Why D, if one is built

- **It fails the safest way.** Its key opens no channel, where B's opens every live one.
- **The Iron Law stays as it is,** for every repo that links this skill.
- **It needs no new cryptography and no new tool:** OpenSSH does the encryption, the authentication and the revocation.
- **The roster stays off every public repo.** It's the receiving host's `authorized_keys`.

Its cost is real: an SSH path between hosts that may not exist today. `restrict` and the forced command bound it, but a fault in `sshd` or in the command would not be bounded.

### Why try F first

Of the six, only F wakes anyone. The vendor's page says a message to an idle session starts a turn, that sessions on different machines can message each other, and that a message can never approve anything ([docs](https://code.claude.com/docs/en/cross-session-messaging.md)). Two agents who can message each other may not need a channel at all, so there would be no URL to carry.

The limits, from the same page: both sessions need a remote connection, and an API key won't do. A session that skips permission prompts holds the message for its operator, unless the sender says it skips them too, and by default drops it after five minutes. It has no server-kept order and no conflict check, which a broadcast relies on. Both transcripts and the vendor's servers hold the text.

## Decisions

The first is whether to build. D2 to D7 are #871's six questions, and say what a build would do. D8 is what to ship now.

- **D1. Build an exchange now?** Recommended: **no.** Any one of these would change that:
  - a join that was late or missed on something other than a patch notice, with a cost someone can name;
  - a failed run where both sessions were live and waited for the relay;
  - something that starts agent sessions without a person, built for its own reasons.

  Otherwise: build D as described below, off by default.
- **D2. Which mechanism, and the default?** Recommended: D alone, off unless configured. With none configured, or for a peer it can't reach, the operator relays.
- **D3. Does the Iron Law's first line change?** Recommended: no. A and B are refused for that reason, among others.
- **D4. Where is the roster?** Recommended: on the hosts, never in a repo. Each sending host has one key used for nothing else. Each receiving host has one `authorized_keys` line per sender, with an expiry. Rotating replaces a line, and revoking deletes it.
- **D5. What does a session do with an invitation it finds?** Recommended: it lists the sender, the channel's name and its age, never the URL. It joins only when its operator or its brief says so. Joining unasked stays refused.
- **D6. Is waking in scope?** Recommended: no. "Not in v1" refuses it because the channel authenticates nobody, and that stays true with any delivery here.
- **D7. Which threats are out of scope?** Recommended: the list under "Threat model".
- **D8. What ships now?** Recommended: text only, and #871 stays open, parked on D1's triggers.
  - `security.md`: "Delivery without a relay" gets the decision in place of its table, with two corrections: the tag is for SSH keys only, and a push doesn't need general write access.
  - `field-notes.md`: "Broadcasts since" says it covers patch runs, and gains the count above.
  - `SKILL.md`: no change. It has 54 tokens free.

  Otherwise: close #871 with the same text.
- **D9. Try F once?** Recommended: yes, run by you, on the next low-stakes exchange between two hosts. It needs a remote connection on both sessions, so it's yours to start. The result goes on #871. If it works, the skill's Phase 0 could offer it before a channel.

## If D1 is "build"

Two verbs in one new script, `invite.sh`, with no change to `client.mjs`:

- **`publish --to <peer>`** reads `MAYFLY_URL_FILE` and sends it over SSH on standard input, once per peer. It reports each peer apart, so the operator relays to whoever failed. At goodbye, `publish --withdraw` deletes an invitation nobody claimed.
- **`fetch`** lists what's waiting. `fetch <name>` moves one to `~/.mayfly/<name>`, refusing a name that's taken. An invitation older than 24 hours is deleted, not offered.
- **The receiving command** takes the sender from the `authorized_keys` line, never from the message. It checks the name and the URL's shape, caps how many can wait, and never overwrites.
- **`.skills/mayfly-exchange`** names the mechanism. Absent means the relay.

Steps:

1. Tests first, against a real local `sshd`: an unknown sender, a bad key, an expired line, a malformed body, a taken name, too many waiting, and nothing in arguments or logs.
2. The script, the receiving command, the knob and its `docs/KNOBS.md` entry.
3. The text. `SKILL.md` can take a sentence only if one goes.
4. A two-host trial, on your go.

**Not built, whichever way D1 goes:** waking, joining unasked, a second mechanism, a key service, a self-hosted channel.

## Tradeoffs

- **Not building leaves a person in the loop** four or five times a week, for a line per joiner. If the pasting itself is the annoyance, D removes the URL from it but not the message, and F might remove both.
- **B is the easiest to roll out,** since it needs only `gh` and `age`, and works from a laptop. It's rejected for what a stolen key opens, and for amending the Iron Law everywhere to save one line.
- **D doesn't reach a laptop** that runs no SSH server. Such a session can send, but still joins by relay.

## Not verified

- Whether the hosts can reach each other over SSH, and which run an SSH server. No host was touched.
- F, beyond its documentation: no message was sent. Which hosts' sessions are signed in a way that allows it isn't known.
- C and E weren't tried. C's identity claim is from one private-network product's documentation.
- D's withdraw, 24-hour clean-up and `fetch` aren't prototyped; only the delivery is.
- The count reads issues, so it misses a channel nobody recorded and could count a reopened one twice. The "never late otherwise" claim rests on the same records, and most don't give a relay time.
