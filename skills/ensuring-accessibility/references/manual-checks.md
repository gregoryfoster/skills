# Manual checks: what no tool sees

Read by `audit`, to print a scoped checklist, and by `design-review`, to name
the checks an issue's change will need. Most keyboard checks can be held by the
`interaction` guard ([guard.md](guard.md)), and then nobody owes them by hand.
What's left needs a person: an agent lists it, scopes it to what changed, and
asks the operator for the result. A check that was never done is **not done**,
never passed.

## When a manual pass is owed

A guard settles a check only for what it lists: a dialog missing from
`a11y_interactions` is still owed in full.

| The change adds or restructures | Settled by a guard that covers it | Still a person's |
|---|---|---|
| a form, a field, a validation message | render: names and references | keyboard and screen reader, on that form |
| a table, a row action, sorting | lint, render: each action has a name | screen reader on the table; the action names its row |
| a modal | interaction `modals`: focus in, no Tab behind it, Escape, focus return, axe while open | screen reader on open and close |
| a menu, a disclosure, an off-canvas panel | interaction `disclosures`: opens, Escape, focus return, never covers focus, axe while open | screen reader: expanded or collapsed is spoken; Tab skips a panel slid off screen |
| a badge, a status, an icon carrying meaning | nothing | screen reader: the state word is spoken |
| a live region, a swap, a toast | interaction `swaps`, or announce: the region is given one sentence, on failure too; focus kept | screen reader: it is spoken, once, and helps |
| scripted navigation, a pushed address | interaction `back`: the page still works after Back | Back in a real browser, which may restore the page from memory |
| sticky chrome (a header, a footer, a banner) | interaction `sticky`: focus is never wholly under it (2.4.11) | nothing |
| an error page, a signed-out view, a state no page loads in | interaction `states`: axe | the message says what to do next |
| a layout | interaction: no sideways scroll at 320 px (1.4.10) | nothing is clipped |
| a drag interaction | nothing | a single-pointer alternative exists (2.5.7) |
| a login or sign-up flow | nothing | paste and password managers work, with no puzzle (3.3.8) |
| a multi-step form | nothing | nothing asked twice (3.3.7) |
| CLI output a person reads | other: no colour when piped | VoiceOver plus Terminal on the long or tabular output ([stack-cli.md](stack-cli.md)) |

A change to copy or style alone, with no structural change, owes none.

## The checklist

The name in brackets is the one a descoped row uses.

**Keyboard only** (`keyboard`). Unplug the mouse.
- Tab order follows the visual order (2.4.3).
- Focus is always visible (2.4.7), and never hidden under sticky chrome
  (2.4.11).
- Every control works with Enter or Space; nothing is mouse-only (2.1.1).
- No trap: you can always Tab or Escape out, except inside a modal, where
  that's the point (2.1.2).
- The first Tab reveals the skip link, and it lands on the main content
  (2.4.1).

**Screen reader** (`screen-reader`). At least one pairing; both on a high-traffic flow.
- Each field announces its name, role, state, hint and error.
- Each repeated button says which row it acts on.
- A status is spoken as a word.
- A swap announces one sentence, not the table.
- A modal announces its name on open, and focus returns on close.
- Headings give a usable outline. Survey #11 says 67.8% of screen-reader
  users navigate by headings first
  ([WebAIM](https://webaim.org/projects/screenreadersurvey11/)).

**Zoom and text** (`zoom`).
- At 400% zoom (320 CSS px wide), no horizontal scroll and nothing clipped
  (1.4.10).
- With text spacing raised (line height 1.5, paragraph spacing 2×, letter
  spacing 0.12em, word spacing 0.16em), nothing is cut off (1.4.12).
- Content that appears on hover or focus can be dismissed, hovered and stays
  put (1.4.13).

**Motion** (`motion`). With reduced motion turned on in the OS, nothing animates beyond
a fade.

**Contrast** (`contrast`). Whatever the contrast and browser guards don't
measure: [baseline.md](baseline.md), *What a contrast pass looks at*.

**Meaning** (`meaning`). Tools see that text is missing, never that it's wrong.
- Alt text says what the image is for.
- Link text makes sense out of context, or in its row.
- Error messages say what went wrong and how to fix it (3.3.1, 3.3.3).

**The 2.2 criteria no tool tests** (`other`):
- 2.5.7 a drag alternative;
- 3.2.6 help in the same place on every page;
- 3.3.7 no redundant entry;
- 3.3.8 accessible authentication.

## Screen readers and browsers

WebAIM's survey #11 (2026, n=1,780) puts the primary desktop screen reader at
JAWS 55.0%, NVDA 32.9% and VoiceOver 6.5%. 91.8% of respondents also use one
on mobile, where VoiceOver leads at 72.2%
([WebAIM](https://webaim.org/projects/screenreadersurvey11/)).

| Platform | Screen reader | Browser | Cost |
|---|---|---|---|
| macOS | VoiceOver (⌘F5) | Safari first, then Chrome | free |
| Windows | NVDA | Firefox or Chrome | free |
| Windows | JAWS | Chrome or Edge | paid; the most used |
| Linux | Orca | Firefox | free; can be scripted, below |
| iOS | VoiceOver | Safari | free |

NVDA and VoiceOver are the free pair. A flow that matters gets both.

### Orca, scripted, on demand

An agent can run Orca with Firefox in CI and read back what it said. It was
trialled and declined as a guard ([#888](https://github.com/gregoryfoster/skills/issues/888#issuecomment-8125610240)), so
never gate on it, and `audit` never starts it. Offer it when a check needs
speech and nobody is free to listen, and get the operator's word first: it
installs packages with `sudo` and downloads a prebuilt Orca.

- **Start from the trial:**
  [`trial/orca/`](https://github.com/gregoryfoster/skills/tree/b7762f18/trial/orca)
  and [its workflow](https://github.com/gregoryfoster/skills/blob/b7762f18/.github/workflows/orca-trial.yml),
  on a topic branch that is never merged. Give it no secrets, and keep the
  pins and the checksum. Write each check in `scenarios.mjs`: address, keys,
  words.
- **Run it many times.** A job that can't start Orca heard nothing: that's
  infrastructure, never a result. A real fault can also come and go. Paging lost
  words, nearly always the name of the region focus had moved to, in 2 of 84
  runs of the trial. Later it was 12 of 30 presses in one job and none in others
  ([#927](https://github.com/gregoryfoster/skills/issues/927)), so three clean
  tries prove nothing.
  - Press 25 times or more a job, over several jobs.
  - To compare two versions of a page, let them take turns inside the same jobs.
- **Silence isn't always the page's fault.** This pair never speaks a
  `role="alert"` ([baseline.md](baseline.md)).
- **Report it as "Orca with Firefox",** with both versions. It says nothing
  about NVDA, JAWS or VoiceOver, so a check that names one stays **not done**.

## Inspection aids

These are for the operator, not for CI:
- **ANDI**, from the US Social Security Administration, is a bookmarklet. It
  shows, element by element, the accessible name and description a screen
  reader would announce. Use it to check a name without running a screen
  reader. A strict Content Security Policy blocks it
  ([install](https://www.ssa.gov/accessibility/andi/help/install.html)).
- **Browser devtools' accessibility tree** (Chrome, Firefox, Safari) shows
  the computed role, name and state.
- **The WAVE extension** overlays errors on the page. It's free; its API is
  billed, and no skill run uses it.

## Writing a check down

Write each one as an address, the keys to press and the words to expect. A
person can then run it without asking, and a guard can assert the same words
later:

| Where | Do | Expect |
|---|---|---|
| `/people`, a row | press Delete, then Escape | "Delete person, dialog"; then "Delete Ann, button" |

## Descoping a check

An operator can put a check off until an issue ships. Record it in the contract,
one row per check, naming what in the repo it covers:

```
- manual: screen-reader | descoped until gregoryfoster/skills#888 | the delete dialog
```

`audit` reports it as **descoped until** that issue, neither passed nor not
done. Once the issue is closed the row has lapsed: the check is **not done**
again, and the row is a finding to remove. Never write one without the
operator's word, and never one row for a whole repo's checks.

## Reporting a manual check

`audit` prints the owed checks as a list, each one **not done** or **descoped
until** its issue, then what could settle them:

> **Not done:** screen reader on the delete dialog; keyboard on the row menu.
> **On offer:** `guard` can install the `interaction` tier, which would hold
> the menu. Orca with Firefox can speak the dialog in CI, on your word.

With no offer to make, it says so. When the operator reports a result, it becomes a finding like
any other, with the criterion and the element.

Report a pass by the name of what ran: "interaction guard", "announcement guard
(jsdom)", "VoiceOver with Safari". A guard's pass is reported never as "screen reader tested": no guard
here listens to one.
