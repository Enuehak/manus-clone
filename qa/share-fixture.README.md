# Public-share replay fixture — what it is and how to use it (2026-12-07 06:45 KST)

`qa/share-fixture.json` is the **same task content the live share page shows**, taken from the site's own
API rather than copied from the DOM, and re-shaped into this clone's WebSocket v2 `event` frames. It exists
so the demo stream can render the real Reddit-sentiment task instead of the 2-step "Research task", which
is the single biggest reason the task-view SSIM cannot reach 0.98 (see `handoff/visual-qa.md`).

Nothing in `frontend/src` was edited here (slot 1 owns it) — this is data plus the mapping below.

## Where it came from

| piece | source (captured 2026-12-07 06:25 KST, en-US, 1440x900) | file |
|---|---|---|
| task event stream (56 raw events) | `GET https://api.manus.im/api/chat/getSessionView?sessionId=lR2i9COtWc3esId2bPF0B0&type=shared&layout=events` | `qa/share-fixture-raw.json` (verbatim 76 KB) |
| file list | `GET https://api.manus.im/api/chat/getSessionFilesV2?sessionId=…&type=shared` | inside the same capture |
| outline | `GET https://api.manus.im/api/chat/getSessionOutline?sessionId=…&type=shared` | same |
| report / data files | `detail.textEditor.content` of the `toolUsed` events (full text, not the truncated `contentPreview`) | `qa/share-fixture-assets/*.md` |
| chart images | attachment URLs on the final assistant message | `qa/share-fixture-assets/*.png` |

Regenerate with `python3 qa/tools/build-share-fixture.py` (needs `qa/share-fixture-raw.json`).

## Shape

```jsonc
{
  "source":  { url, session_id, title, run_duration_ms, api[], raw_event_count, raw_types[] },
  "display": { header_title, model_badge, date_stamp, user_message, replay_bar, step_total,
               file_cards[], chat_images[] },
  "plan":    [ {id, description, startedAt, endAt} x4 ],          // final plan, real order
  "assets":  { filename -> workspace path },
  "replay":  { total_ms: 451244, event_count: 74, note },
  "events":  [ { "event": "<ws v2 name>", "data": {...}, "t_ms": <real offset from first event> } ]
}
```

`events` uses only names from `frontend/API_CONTRACT.md`, in the contract's order:

| ws event | count | notes |
|---|---|---|
| `message` | 4 | user prompt + 3 assistant messages (verbatim; the last one carries the 4 attachments) |
| `title` | 1 | real task name, first event |
| `status_update` | 4 | running → waiting → running → completed (the real "waiting" comes from the My-Browser hand-off) |
| `thinking` | 7 | `liveStatus` + the site's `explanation` events, mapped to `thinking` with the step id |
| `plan` | 5 | full snapshot each time; statuses progress 1→4 |
| `step` | 8 | running/completed only (a `pending` step is never emitted) |
| `tool` | 42 | 21 calls × (calling, called); the `called` frame is 1.5 s after, as on the page |
| `model_selected`, `sandbox`, `artifact`, `done` | 1 each | |

Tool mapping (site → clone):

| site `tool` | clone `name` / `function` | `content` |
|---|---|---|
| `browser` | `browser` / `browser_navigate` | `{url, title:null, screenshot_url:null}` — the live screenshots are signed CDN URLs that were not downloaded |
| `text_editor` | `file` / `file_write` | `{content, old_content}` — full file text |
| `terminal` | `shell` / `shell_exec` | `{console:[{command, output, exit_code:0}]}` with the real ANSI output |
| `media_viewer` | `file` / `file_read` | `{path, image: <asset>}` |

Each tool frame also carries `render`: `"file_card"` (file writes the page shows as a card under the
message), `"image"` (the two verified charts), or `null` (browser scrolling — the page does not render those
rows). That is exactly the set the live chat shows: 4 file cards and 2 images.

The final assistant message has `attachments` = `sentiment_report.md` (10,445 B), `sentiment_dashboard.png`
(473 KB, 2909x3535), `theme_author_analysis.png` (141 KB, 2384x1036), `reddit_data_complete.md` (3,847 B),
each with `asset` pointing at the local file so an offline build can `<img src>` / render it.

## Wiring it into the demo (for whoever owns `frontend/src`)

`frontend/src/stores/ws.js` `demo(onEvent)` today replays a 15-entry hard-coded array at a fixed 700 ms.
The drop-in change is to import this JSON and drive the same loop from it:

```js
import fx from '../../qa/share-fixture.json'        // or copy the JSON under src/ (a build import is simpler)
const SPEED = 40                                   // 451 s / 40 ≈ 11 s of replay
fx.events.forEach(({ event, data, t_ms }) => {
  setTimeout(() => onEvent(event, { ...data, event_id: `fx-${t_ms}`, ts_ms: Date.now() }),
             Math.min(20000, t_ms / SPEED))
})
```

`event_id`/`ts_ms` still have to be filled in (the store uses `event_id` as its dedupe cursor). The first
fixture event is `title` with the real task name, so the header gets it without extra work.

## Acceptance this unblocks

Replaying this fixture makes the clone's task view show the same text, the same 4 plan rows, the same file
cards and the same two charts as `qa/live/share1_top.png`. With that, task-view SSIM ≥ 0.98 becomes a layout
question instead of a content difference — which is what HANDOFF §3.3 asks for.
