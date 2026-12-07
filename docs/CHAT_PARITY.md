# Chat parity checklist

What a Claude-style chat window and a typical agent UI show, and whether the task chat here has it.
"Before" was read from the code on `devin/22-integration-all`; "Now" is this branch.
Nothing is copied from Claude or Manus: the behaviours are implemented in this repo's own components and tokens.

Check script: `python3 qa/chat_polish_check.py` (needs the stack `qa/run_all.sh` starts: mock backend with `MOCK_DELAY`, vite dev, search fixture).
"Check" names what verifies the row: **auto** = an assertion in `qa/chat_polish_check.py` or `qa/e2e_test.py`, **shot** = only seen in a screenshot, **none** = not measured.

## A. Chat window

| # | Element | Before | Now | Where | Check |
|---|---|---|---|---|---|
| A1 | Markdown answers (headings, lists, links, inline code) | present | present | `lib/markdown.js` | auto |
| A2 | Markdown tables | present | present | `lib/markdown.js` | auto |
| A3 | Answer text streams in with a caret | missing | present | `components/chat/StreamText.vue` | auto |
| A4 | Code block language label | missing | present | `lib/markdown.js`, `theme.css` | auto |
| A5 | Code block copy button | missing | present | `lib/markdown.js`, `main.js` | auto |
| A6 | Copy an answer | present | present | `ChatColumn.vue` | auto (e2e) |
| A7 | Copy a user message | present | present | `ChatColumn.vue` | auto |
| A8 | Regenerate / retry the last request | missing (button did nothing) | present | `ChatColumn.vue`, `stores/session.js` | auto |
| A9 | Edit a user message and resend | missing | present | `ChatColumn.vue` | auto |
| A10 | Collapsible thought process | missing | present | `components/chat/ThoughtBlock.vue` | auto |
| A11 | Thought process is live and shows elapsed time | missing | present | `ThoughtBlock.vue`, `lib/clock.js` | auto |
| A12 | Thought process collapses when the step ends | missing | present | `ThoughtBlock.vue` | auto |
| A13 | Sources under an answer, with site icon and domain | missing | present | `components/chat/SourcesList.vue`, `GET /api/v1/favicon` | auto |
| A14 | Scroll-to-bottom button | missing | present | `ChatColumn.vue` | auto |
| A15 | Auto-scroll stops once the reader scrolls up | present | present (also fixed a race that dropped the tail on fast updates) | `ChatColumn.vue` | auto |
| A16 | Non-empty waiting state (skeleton / shimmer) | missing | present | `ChatColumn.vue` | auto |
| A17 | Stop a running answer | present | present | `TaskView.vue` | auto (e2e) |
| A18 | Attachments on messages | present | present | `ChatColumn.vue` | auto (e2e) |
| A19 | Light and dark theme | present | present | `theme.css` | shot |
| A20 | Phone layout (393px) | present | present | `ChatColumn.vue`, `TaskView.vue` | auto |
| A21 | Token-by-token streaming from the model | missing | missing | server sends whole messages; A3 reveals them client-side | none |
| A22 | Branch navigation between edited versions of a message (‹ 2/3 ›) | missing | missing | an edit starts a new turn in the same task | none |
| A23 | Thumbs up / down feedback on an answer | missing | missing | | none |
| A24 | Read aloud / voice input | missing | missing | | none |

## B. Agent UI

| # | Element | Before | Now | Where | Check |
|---|---|---|---|---|---|
| B1 | Plan with step states | present | present | `ChatColumn.vue`, `PlanSteps.vue` | auto (e2e) |
| B2 | Status line follows the actual current event | missing (server text shown raw, English only) | present | `lib/humanize.js` `liveStatus` | auto |
| B3 | Server status texts in Korean for a Korean request | missing | present | `lib/humanize.js` `statusText` | auto |
| B4 | Tool card: icon + readable title, no raw URL / JSON | missing (`brief` + raw argument) | present | `components/chat/ToolCard.vue`, `humanize.js` `toolCard` | auto |
| B5 | Tool card: running spinner, live elapsed, final duration | missing | present | `ToolCard.vue` | auto |
| B6 | Tool card: success / failure state | missing | present | `ToolCard.vue` | auto |
| B7 | Tool card: retry badge on a repeated call after a failure | missing | present | `ChatColumn.vue` `stepRows` | none (the mock model never repeats a failed call) |
| B8 | Raw command / URL / error only in an expandable detail | missing | present | `ToolCard.vue` | auto |
| B9 | Per-step elapsed time | missing | present | `stores/session.js` `stepTimes` | auto |
| B10 | Retry shown in the timeline | present | present (repeats fold into one row) | `ChatColumn.vue` | auto |
| B11 | Strategy switch (replan) shown in the timeline | present (activity row) | present (+ note from `thinking.retry`) | `ChatColumn.vue` | auto |
| B12 | Model switch shown in the timeline | missing | present | `ChatColumn.vue` timeline note, `humanize.js` | none (needs two configured models) |
| B13 | Completion card: summary, elapsed, steps, tool calls | missing | present | `components/chat/CompletionCard.vue` | auto |
| B14 | Completion card: files produced | missing | present | `CompletionCard.vue` | auto |
| B15 | Completion card: 2-3 follow-up chips | missing | present | `CompletionCard.vue` | auto |
| B16 | A run with a failed step is not reported as plain success | missing | present | `ChatColumn.vue` | auto |
| B17 | Task keeps running after leaving or reloading the page | present | present | `backend/app/events.py`, `lib/ws.js` | auto |
| B18 | Reopening restores events and live status | present | present | `stores/session.js` | auto |
| B19 | Sub-agent groups | present | present | `SubagentGroup.vue` | auto (e2e) |
| B20 | Human takeover notes | present | present | `ChatColumn.vue` | auto (e2e) |
| B21 | Live browser / computer view | present | present | `ComputerPanel.vue` | auto (e2e) |
| B22 | Steer a running task with a message | present | present | `TaskView.vue` | auto (e2e) |
| B23 | Token / cost usage per run | missing | missing | | none |
| B24 | Per-step undo / rollback | missing | missing | | none |

## Ratio

| | Rows | Present before | Present now |
|---|---|---|---|
| A. Chat window | 24 | 9 | 20 |
| B. Agent UI | 24 | 9 | 22 |
| Total | 48 | 18 (37.5%) | 42 (87.5%) |

Still missing: A21, A22, A23, A24, B23, B24.
Present but not measured by an automated check: A19 (screenshots only), B7, B12.
