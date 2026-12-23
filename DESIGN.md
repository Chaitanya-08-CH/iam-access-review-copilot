# IAM Access Review Copilot: Design

Source of truth for visual design and UX. Product rules live in PRD.md.

## 1. Direction

The interface should feel like a well-kept case file: evidence first, quiet colours, no decoration. A reviewer should be able to defend a decision from what is on screen.

Principles:

1. **Evidence sits beside the decision.** Never make someone open another page to learn why an item is flagged.
2. **Keep and revoke look equal.** Neither is preselected or styled as the easy option.
3. **Colour means severity.** It is not used for anything else except focus and links.
4. **Words over icons.** Every status has a text label.

## 2. Colour tokens

| Token | Light | Use |
|---|---|---|
| `paper` | #FBFAF7 | Page background |
| `surface` | #FFFFFF | Tables, panels |
| `ink` | #1F2328 | Main text |
| `ink-muted` | #57606A | Secondary text |
| `rule` | #D5D2C8 | Borders, dividers |
| `accent` | #1F4E5F | Links, primary button, focus ring |
| `critical` | #A4161A | Critical label |
| `high` | #9A4A00 | High label |
| `medium` | #6B5A00 | Medium label |
| `ok` | #2B6438 | Completed, verified |

There is a light theme only. Text must reach 4.5:1 contrast on both `paper` and `surface`.

## 3. Typography

- Interface: system sans-serif stack. No web fonts to download.
- Identifiers, entitlements and hashes: system monospace stack.
- Scale: 13, 15 (body), 18, 24 px. Line height 1.5 for text and 1.3 for headings.
- Weights: 400 and 600 only. Numbers in tables use tabular figures.

## 4. Spacing and layout

- Spacing steps: 4, 8, 12, 16, 24, 40 px.
- Content width: up to 1200 px. Reading text: up to 70 characters.
- Corners: 4 px. Shadows: none; use `rule` borders.

## 5. Navigation

A left sidebar lists only the areas the role can open. The top bar shows the page title, the organisation, the signed-in user, Change password and Sign out. Detail pages have a breadcrumb.

## 6. Components

| Component | Rules |
|---|---|
| Button | Primary (filled accent), secondary (outlined), danger (outlined critical). One primary per view |
| Severity label | Text plus a small coloured square. Never colour alone |
| Data table | Sticky header, sortable where useful, row height at least 44 px |
| Evidence list | Label and value pairs, in the order the rule used them |
| Finding panel | Rule name, one-sentence explanation, evidence list |
| Progress bar | Always shows "34 of 120 decided" as text |
| Notice | Info, success, error. Appears at the top of the content area |
| Confirm dialog | For closing a campaign, confirming removals and turning on Automatic mode. States the effect in one sentence |
| AI advice label | The words "AI advice" beside every score or draft. Neutral colour, never a severity colour |
| Score | Number out of 100 with its reasons. Sits below the evidence, never above it |
| Connection status | "Connected", "Not tested" or "Failed", with the time of the last test |
| Job progress | Text count that updates every few seconds, such as "Reading 340 accounts" |

## 7. Forms

- The confirm button for removals names the count: "Remove 12 grants". Never "OK".
- Automatic mode is never preselected.

- Labels sit above fields. Help text sits below the label.
- Errors appear beside the field and in a summary at the top that links to each field.
- Never clear what someone typed after an error.
- The keep or revoke choice is a radio group. The reason box shows a live character count.

## 8. States

- **Loading:** pages are server-rendered. Slow actions disable their button and change its text.
- **Empty:** one sentence on what belongs here and one action if there is one.
- **Error:** what happened, what to do next, and a reference ID. No technical details.

## 9. Interaction and motion

Only 120 ms colour changes on hover and focus. Honour reduced-motion settings. After a decision is saved, the next undecided item opens and focus moves to its heading.

## 10. Responsive behaviour

- 1024 px and wider: sidebar, with evidence and decision side by side.
- 640 to 1023 px: sidebar becomes a menu button, and the decision sits under the evidence.
- Below 640 px: table rows become stacked cards that keep every label.

## 11. Accessibility

WCAG 2.2 AA. Everything works by keyboard. Focus is a 2 px accent ring with a 2 px offset. Pages have one main heading and landmarks. Notices use a polite live region. Targets are at least 24 px. A notice appears 5 minutes before an idle session ends, with a button to stay signed in. One deliberate exception: the 8-hour limit of a session can't be extended, because it limits the harm of a stolen session.

## 12. Page guidance

| Page | Layout |
|---|---|
| Snapshot detail | Counts by severity, then findings grouped by rule |
| Launch campaign | One form: snapshot, applications, scope, due date, fallback reviewer |
| Campaign | Progress, then reviewers by items left, then the Close button |
| My reviews | Queue table, riskiest first, with decided items in a second tab |
| Review item | Person and access on top, evidence left, decision right |
| Delegate | One form: colleague and end date, with a note on items that will stay |
| Removals | Count and mode on top, then the exact list: person, system, entitlement. Protected items sit in their own group |
| Connectors | One row per system with status and removal mode. Secrets show only "Saved" and a Replace button |
| Settings | Three separate forms: company sign-in, email test, removal limit |
| Audit log | Verification result on top, then filterable events |

## 13. Emails

Plain text with a simple HTML version. Subject: "You have 14 access reviews due Jan 15". Body: campaign name, open count, due date, one link. No names, systems or entitlements.
