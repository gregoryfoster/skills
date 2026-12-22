# Manual checks: what no tool sees

Read by `audit`, to print a scoped checklist, and by `design-review`, to name
the checks an issue's change will need. An agent can't run these: it can list
them, scope them to what changed, and ask the operator for the result. A
manual check that was never done is reported as **not done**, never as
passed.

## When a manual pass is owed

| The change adds or restructures | Owed |
|---|---|
| a form, a field, a validation message | keyboard and screen reader, on that form |
| a table, a row action, sorting | screen reader on the table; keyboard on the actions |
| a modal, a menu, a disclosure, an off-canvas panel | keyboard (trap, Escape, focus return); screen reader on open and close |
| a badge, a status, an icon carrying meaning | screen reader: the state word is spoken |
| a live region, a swap, a toast | screen reader: one sentence, no stolen focus |
| sticky chrome (a header, a footer, a banner) | keyboard: focus never lands under it (2.4.11) |
| a drag interaction | a single-pointer alternative exists (2.5.7) |
| a login or sign-up flow | paste and password managers work, with no puzzle (3.3.8) |
| a multi-step form | nothing asked twice (3.3.7) |
| CLI output a person reads | VoiceOver plus Terminal on the long or tabular output ([stack-cli.md](stack-cli.md)) |

A change to copy or style alone, with no structural change, owes none.

## The checklist

**Keyboard only.** Unplug the mouse.
- Tab order follows the visual order (2.4.3).
- Focus is always visible (2.4.7), and never hidden under sticky chrome
  (2.4.11).
- Every control works with Enter or Space; nothing is mouse-only (2.1.1).
- No trap: you can always Tab or Escape out, except inside a modal, where
  that's the point (2.1.2).
- The first Tab reveals the skip link, and it lands on the main content
  (2.4.1).

**Screen reader.** At least one pairing; both on a high-traffic flow.
- Each field announces its name, role, state, hint and error.
- Each repeated button says which row it acts on.
- A status is spoken as a word.
- A swap announces one sentence, not the table.
- A modal announces its name on open, and focus returns on close.
- Headings give a usable outline. Survey #11 says 67.8% of screen-reader
  users navigate by headings first
  ([WebAIM](https://webaim.org/projects/screenreadersurvey11/)).

**Zoom and text.**
- At 400% zoom (320 CSS px wide), no horizontal scroll and nothing clipped
  (1.4.10).
- With text spacing raised (line height 1.5, paragraph spacing 2×, letter
  spacing 0.12em, word spacing 0.16em), nothing is cut off (1.4.12).
- Content that appears on hover or focus can be dismissed, hovered and stays
  put (1.4.13).

**Motion.** With reduced motion turned on in the OS, nothing animates beyond
a fade.

**Meaning.** Tools see that text is missing, never that it's wrong.
- Alt text says what the image is for.
- Link text makes sense out of context, or in its row.
- Error messages say what went wrong and how to fix it (3.3.1, 3.3.3).

**The 2.2 criteria no tool tests:**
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
| Linux | Orca | Firefox | free |
| iOS | VoiceOver | Safari | free |

NVDA and VoiceOver are the free pair. A flow that matters gets both.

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

## Reporting a manual check

`audit` prints the owed checks as a list. When the operator reports a
result, it becomes a finding like any other, with the criterion and the
element. A check that wasn't done stays in the report as **not done**.
