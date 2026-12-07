# Manus.im logged-in UI reference (captured 2026-12-07, signed-in account focalsossa@gmail.com / "Ra Minj", Free plan)

URLs visited: https://manus.im/ (signed-out landing) → Google OAuth (Continue with Google) → https://manus.im/onboarding-consumer?from=google&newUser=1 → https://manus.im/app (home) → https://manus.im/app/library → Settings dialog (https://manus.im/app/library#settings).
Nothing was started, ordered, upgraded or changed. All popovers were dismissed only.

## Account state notes
- Sign-in reached Google's "Verify it's you" push prompt (number 38, Gmail app on Apple iPhone 15 Pro); user approved it.
- First saved password was rejected ("Your password was changed 5 months ago"), then Google showed "Couldn't sign you in / Google couldn't verify this account belongs to you"; a second attempt after the user updated the secret succeeded.
- Manus treated the account as NEW: onboarding URL had `newUser=1`, and a card said "Can't find your previous tasks? Your previous account may have been deleted, and you may now be signed in to a new account. Restore your previous account to continue where you left off, or keep using this account." It was closed with its × (neither button pressed).
- Because the account has NO past tasks, no task/conversation screen and no computer/preview panel could be opened. Library shows "Nothing in Library"; Tasks flyout shows "No tasks yet".

## 1. Home page (https://manus.im/app) — light theme, off-white background (~#F8F8F7)
Layout: single narrow icon rail at far left (collapsed sidebar, no text labels, no search field, no task list); everything else is one wide content column.

Left icon rail (approx 52 px wide at a 1440x900 window; ≈3.6% of window width; icons ≈20 px, centered ~1.9% from left, vertical pitch ≈24-27 px; 1 px light-grey right border):
1. Manus logo (black squiggle/hand mark) — top, ~2% from top
2. New task — square with pencil (compose) icon
3. Library — two leaning books
4. Plugins & Skills — 2x2 rounded squares (one offset)
5. Automations — three connected nodes
6. My Browser — monitor/display icon
7. Websites — browser window with `</>`
8. Slides — presentation deck/case icon
9. Video — rounded square with play triangle
   - 1 px horizontal divider
10. Projects — folder icon
11. Tasks — list-with-checkmarks icon
Bottom of rail (pinned): a small "use Manus anywhere"/cast icon, a bell (Notifications) with a red unread dot, and a round green avatar with initials "Ra".
Hovering a rail icon shows a dark, rounded, small tooltip to its right (e.g. "Plugins & Skills", "Automations", "Websites", "Library") with white text.

Top bar of content column:
- Left: pill button "Manus 2.0 Lite" with chevron (model selector; opens a menu showing "Free plan" + Upgrade).
- Right: pill "Free plan | Upgrade" (Upgrade in blue), pill "Restore account ×" with account-switch icon, pill "✦ 1,300" (credits, sparkle icon).

Center content (chat-home-view-container):
- Greeting: H1 "What can I do for you?" in a serif face (Libre Baskerville-like), ~4% of viewport height tall, horizontally centered, sitting at ~38% of viewport height (upper-middle, above the composer).
- Suggestion chip row directly under the greeting, centered: 5 white rounded cards (~7.3% of width each, ~1% gap, ~68 px tall), each with a small colored line icon top-left and label bottom-left:
  "Build a website" (blue browser/`</>` icon), "Create slides" (red deck icon), "Research a topic" (green telescope), "Make a video" (amber play square), "Explore more" (grey •••).
- Composer at bottom of column (centered, same 40% width, ~110 px tall, white card, ~16-22 px corner radius, thin border):
  - Header strip inside the card: cloud icon + "Cloud", and inbox icon + "Choose project".
  - Placeholder text: "Assign a task or type / for more" (grey, ~15px).
  - Bottom-left buttons: "+" (add attachment/attachment menu) and a blue Manus connector chip (Connector popup).
  - Bottom-right buttons: chat-bubble-with-soundwave (voice chat), microphone, and a circular up-arrow send button (grey/disabled until text is typed).

## 2. Task/conversation screen — NOT AVAILABLE
No existing tasks exist on this account. The Tasks flyout (from the rail's list icon) reads "Tasks" with `···`, filter and new-task icons, then "No tasks yet". Library page reads "Nothing in Library / Files and creations from your tasks will appear here." with a dark "New task" button, plus a "Search files" field, sort and layout buttons, and chips: All, Text & PDF, Websites, Slides, Games, Spreadsheets, Images, Videos, Audio, Mobile apps, Others.
No chat column, agent message styling, plan/step rows, or computer/preview panel could be captured without starting a new task, which the task forbade.

## 3. Profile / settings menu (opened from the rail avatar)
White rounded popover above the avatar, ~21% of window width:
- Header: green "Ra" avatar, name "Ra Minj", sub-label "Personal", up/down switch chevron.
- Grey block: "Free" (serif) + black "Upgrade" button; row "✦ Credits ⓘ ..... 1,300 ›".
- Rows: person icon "Account"; sliders icon "Settings" (shortcut Ctrl+⇧+,).
- Divider; link rows with ↗: "Homepage", "Get help", "Docs".
- Divider; red "Sign out" with exit icon.

Settings dialog (opened by clicking Settings; closed without changing anything): large centered modal (~75% width, ~90% height), left rail with avatar block, "Search" field and grouped nav: Account (Account, Sign-in & security, Usage & Billing), Settings (General, Shortcuts), Capabilities (Personalization, Connectors, Skills, Mail Manus, Computers, Computer Use), Assets (Email, Phone, Wallet), Data & Integrations (Data controls, Integrations, Developers), then "Create a team" and "Get help ↗". Right pane "General": Appearance (Language dropdown "English"; Theme cards Light / Dark / Auto with icons, Auto selected), Links ("Open task links in — Only for this browser on this computer", dropdown "Ask every time"), Chat preferences ("Default action while a task is running" → "Send without interrupting"; "Video generation approval" → "Manual"; "Voice input dictionary ›"), Communication preferences (switches: Browser notifications off, Sound alert off, Receive product updates on, Ads about Manus on). Close × top-right.
