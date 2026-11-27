# Riftbound stream overlays

Overlays for Riftbound streams on Twitch and YouTube (streamed to both at once), using OBS. Overlays are built as StreamElements Custom Widgets (StreamElements hosts them). This repo (public, github.com/chrisanicolaou/riftbound-overlays, branch `main`) holds the shared stylesheet those widgets import, plus each widget's source under `widgets/`.

In the gameplay scene (`widgets/game-scene`), the game is scaled to 75% (1440×810) top right, with the webcam top left and chat below it. Its duo layout (the `layout` field, in a second overlay) stacks two 5:4 cameras with name tags, yours then a guest's from VDO.Ninja, above a smaller chat. A full-screen game scene, if one is added, would put the webcam top right, over the game's log column.

## Design system (source of truth)

- Artifact: https://claude.ai/artifact/8MKdHYx88bprTCME5r7JQm ("Riftbound Stream Overlays", a Design System artifact, private)
- Read `project/README.md` first (the brand book, with all usage rules), then `project/tokens.json` and `project/components/bundle.css`.
- Style: soft, frosted, dark only. Navy "night" surfaces that match the game board, large radii (24px boxes, 32px dialogs, pills), glows instead of hard shadows.
- Colour = the deck. The six domains are Fury (red), Body (orange), Order (yellow), Calm (green), Mind (blue) and Chaos (purple). Each has steps -100/-300/-500/-700/-glow/-wash.
  - Every overlay takes a primary and a secondary domain via `data-primary` / `data-secondary` on its root. These re-point the role tokens `primary-*` / `secondary-*`. The default is fury / mind.
  - Components only use role tokens. A domain token is used directly only when naming that domain (DomainBadge).
  - Domains are for colour only. Decks are known by champion or archetype ("Kai'Sa", "Renekton"), so overlay content shows those names, not domain names or domain badges, unless the user asks for them.
- Fonts: Bebas Neue for titles, scores, eyebrows and badges (capitals only, weight 400, never below 20px). Figtree for body text, captions and timestamps. Both come from Google Fonts.
- Components (plain CSS classes, prefix `rb-`; the React versions are only for previews):
  - Frame (borders around sources): `rb-frame--hairline | --duo | --glow | --bracket`, radius `--r-md|lg|xl`. Duo is the webcam frame.
  - Panel (boxes that stay up): `rb-panel--glass | --solid | --tinted`, header with `rb-eyebrow`, `rb-panel__title`, `rb-pips`.
  - Dialog (pop-ups for alerts and events): `rb-dialog--duo | --primary | --secondary`, plus `rb-dialog--enter` for the rise-in. One at a time, held 4–8 seconds.
  - Backdrop (full scenes): `rb-backdrop--night | --blueprint | --aurora | --veil | --shatter`. Shatter (game-scene's) is the deck's colours as grainy shards drifting endlessly down-right over a graphite fade (`graphite-800` → `graphite-950`), the system's only loop. Its shards live in an `rb-backdrop__shards` child, which a widget masks to keep them out from behind its panels. Their shapes are fixed (layout #7, 3 shapes) and baked into bundle.css as two SVG masks, made with `tools/shatter.html`.
  - DomainBadge: `rb-badge--soft | --solid` with `rb-domain-<domain>` or `rb-tone-primary|secondary|neutral`
  - Deck pips (`rb-pips`): long primary pill plus short secondary pill, the deck's signature.
- Canvas: 1920×1080, 48px safe margin, 24px gaps. Keep clear of the game UI: the hand (bottom centre), the point tracks (yours bottom-left, the opponent's top-right beside the log column) and the log column (right). The least useful part of the board to cover is the opponent's face-down hand, top centre. `preview/game-sample.webp` is a real game screenshot (personal, git-ignored) for judging placement.

## StreamElements setup

- One StreamElements overlay per scene = one OBS Browser Source. Each piece inside it is a Custom Widget, except that a scene's fixed layout (backdrop, frames, panels) is one widget. Its pieces have to line up to the pixel, and one widget means one pair of deck fields per scene.
- Every widget's CSS tab starts with:
  `@import url("https://cdn.jsdelivr.net/gh/chrisanicolaou/riftbound-overlays@main/riftbound-overlays.css");`
- Every widget's Fields tab has dropdowns `primary` and `secondary` (options: fury/body/order/calm/mind/chaos). The widget's root uses `data-primary="{{primary}}" data-secondary="{{secondary}}"`.
- Events arrive in the JS tab via `onEventReceived`, with `obj.detail.listener` set to follower-latest / subscriber-latest / tip-latest / cheer-latest / raid-latest. Chat messages (Twitch only) arrive as `message`, with the message in `obj.detail.event.data`.
- Live controls are chat commands from the broadcaster or mods (e.g. `!win`, `!vs Renekton` in game-scene), not fields, because changing a field means opening the StreamElements editor mid-stream. State that must survive a reload goes in `SE_API.store`.
- No React. Widget backgrounds stay transparent except for full-scene Backdrops.
- Blur limit: `backdrop-filter` can't blur OBS sources beneath the Browser Source. Over the game or camera, glass only dims. Real frosted glass needs an OBS blur filter plugin on the game source.
- The webcam and game stay OBS sources. In a scene with a Backdrop, put them *under* the overlay's Browser Source, and give the Backdrop see-through holes where they sit (the holes also round the sources' corners). Put a Frame over each hole. Without a Backdrop, place a Frame widget over the source.
- Chat: StreamElements only gets chat from the primary platform when you multistream (confirmed by StreamElements staff), so chat comes from ProChat (prochat.gg), which merges Twitch and YouTube. Its overlay link is its own OBS Browser Source, sitting over a chat Panel. The link carries an access token, so never commit it. ProChat's Content-Security-Policy blocks OBS Custom CSS, so it can only be styled through ProChat's own overlay settings (see `widgets/game-scene/README.md`).

## Widgets in this repo

- `widgets/<name>/`: `html.html`, `css.css`, `js.js` and `fields.json` (StreamElements' four tabs, pasted in by hand), `obs-sources.json` (the OBS sources the widget expects, with their positions; `"when": { "layout": "duo" }` limits one to those field values) and a short `README.md` with paste-in and OBS steps.
- Preview: `python tools/serve.py` (or the `preview` entry in `.claude/launch.json`; it serves the repo on port 8765 and tells the browser not to cache, so an edit shows on the next reload), then open `/preview/?w=<name>&primary=calm&secondary=order&<field>=<value>`. It fills in `{{fields}}`, fires `onWidgetLoad`, uses the local stylesheet instead of jsDelivr, and puts stand-ins for the OBS sources above and below the widget. `SE_API.store` is faked with localStorage. In the console, `sendEvent(listener, event)` fires `onEventReceived`, and `sendChat(text, role)` sends a chat message (role: broadcaster, moderator or viewer).
  Add `&gameshot=game-sample.webp` to show the game screenshot in the game capture stand-in.
- Check every widget with at least two deck pairs before handing it over.
- Unit tests: `node --test tests/*.test.js` (Node's built-in runner, no install). `tests/load-widget.js` runs a widget's `js.js` in a sandbox and exposes its top-level functions, so keep each `js.js`'s decisions as plain top-level function declarations and keep DOM access out of its top level.
- `widgets/game-scene`: the gameplay layout (solo or duo), plus the sub train, which takes the bar's ticker slot during a run of subs (levels every 5 subs, "full steam" effects up to level 5, saved in `SE_API.store` as `rbSubTrain`).
- Deck colours and the bar title change live by chat command: `!colors red blue` (both widgets, colour names mapped to domains, saved as `rbColours`) `!title …` (game-scene, saved as `rbTitle`) and `!guest …` (the duo layout's guest name tag, saved as `rbGuest`). They stay until the next command and override the widgets' fields; the command on its own goes back to the fields. The colours code is duplicated in both widgets, since each is pasted in separately.
- `widgets/alerts`: one strip at a time over the opponent's face-down hand for follows (Rune burst), subs and gift subs (Poro party), cheers (Card pull) and raids (Rift), with the stream's picture in a badge and a sound. It goes inside game-scene's overlay. Waiting follows merge into one strip; a gift bomb is one alert. The alerts and the sub train deliberately depart from the design system (Lilita One, sticker borders, gold foil, emoji, loops while up). The stream's picture and sounds are uploaded in StreamElements, never committed.
- `tools/shatter.html` (served the same way) previews the shatter Backdrop with any layout number and number of shapes, and prints the "Shard shapes" CSS to paste into the design system's bundle.css.
- `tools/boost-sound.html` turns a quiet alert sound into an MP3 peaking at -1 dBFS, for uploading (StreamElements doesn't take WAVs).

## riftbound-overlays.css (repo root)

Generated, never hand-edited. When the design system changes, rebuild it from the artifact's `project/tokens.json` and `project/components/bundle.css`:

1. bundle.css's Google Fonts `@import` hoisted to the very top.
2. tokens.json compiled to tokens.css: colours and shadows under `:root, [data-theme="night"]`, with aliases `{x}` → `var(--x)`; spacing, radius, stroke and blur tokens plus `--font-display` / `--font-text` under `:root`; one class per type style.
3. The rest of bundle.css.
4. Make the file ASCII only.

Then commit, push, and purge the URL at purge.jsdelivr.net. jsDelivr still tells browsers to cache the file for 7 days, so OBS keeps the old one (even across restarts) until you press "Refresh cache of current page" in each overlay Browser Source's properties.

## Open items

- Chat names keep each viewer's platform colour, and ProChat's activity rows (follows and so on) use ProChat's own colours, which is why Activity is hidden. Full control would mean collecting chat another way, e.g. Social Stream Ninja's WebSocket API, and rendering it in a widget.
- No Riftbound rune icons or logo. Don't redraw them; add the official files if wanted.

## Tournament overlay (`tournament/`)

For recording and streaming local tournament matches. It is not a StreamElements widget: it's local files, so it works offline at card shops. The design source is the "Riftbound Tournament Overlay" design canvas (https://claude.ai/artifact/59o4Y7KMwgoDR9c68CLhUQ, artboard `Main.dc.html`). Its gold accents (`#c8aa6e`, `#e6cf9a`, `#f3e2b8`) aren't in the design system yet.

- `overlay.html` is a Local file Browser Source. `control.html` is an OBS custom browser dock. They talk through OBS's built-in WebSocket server (obs-websocket v5 `BroadcastCustomEvent` / `CustomEvent`, tagged `rb: 'tournament'`), so nothing else runs. Message types: `state` (control → overlay, the whole state), `spotlight` (a card just played, from the card detector: the overlay fades it in over the bottom right for 5 seconds, then out; not stored), `hello` (overlay asks for the state), `wheel` (the panel's "Spin wheel" coin flip: `{ pocket }`, 1–36, never 0, picked red/black 50/50 by the panel; `wheel.js` draws and animates it from `wheelPlan`/`wheelPose` in `shared.js`; not stored).
- `shared.js` holds the logic (state clean-up, score segments, badges, timer, SHA-256 and obs-websocket auth) as top-level function declarations, tested by `tests/tournament.test.js`. The control panel owns the state (in localStorage) and the overlay keeps a copy.
- Bottom right: a chat box toggled from the control panel (`state.chat`). Prochat and a navy Color Source sit under the overlay, which cuts a rounded hole there while chat is on. Played cards (292×403, 30px corners) fade in over that spot whether chat is on or off.
- Fonts are bundled in `tournament/fonts/` (no Google Fonts import). `config.js` holds the WebSocket password and is git-ignored; `config.example.js` is the template.
- `legends.js` lists the legends for the dropdowns (49, up to Vendetta). Add new sets' legends there.
- Card effects (`effects/`): an animation and sound over the board when a significant card is played, alongside the bottom-right card. `effects/index.js` lists them by card name (any printing), `effects/player.js` plays them, and each lives in `effects/<id>/` (`effect.js` calling `defineCardEffect`, plus its sound, which is committed despite the repo-wide `*.mp3`/`*.wav` ignore). No card effect lasts longer than 2 seconds from start to finish (`CARD_EFFECT_MAX_MS`, enforced by the tests and the player). The first is Falling Star (a meteor shower, in three looks; Card art is in use). `state.effects` turns them off. To test without the detector: the control panel's Test button (sends a `spotlight` through OBS, with a look picked in the panel), or `overlay.html?preview` (a test box, `&board=<camera frame>`, `testCard()` / `playEffect()` in the console). Tested by `tests/tournament-effects.test.js`.
- `detector/` is the card detector (Python, offline, CPU only; see its README): it takes screenshots of the overhead camera through OBS's WebSocket, tracks the cards on the board, and sends `spotlight` messages. OBS starts it in the background (`obs-start-detector.lua`); it watches only while OBS records or streams the tournament scene, goes quiet when the board is still, and reports its status to the control panel, whose Flag button marks problems. To debug a problem, start from `detector/logs/` (a `.log` and `.jsonl` per run, with card pictures and a code snapshot) and the recording in `detector/captures/<started>_live/` (frames, flags, states), and rerun it with `replay.bat`; the README's "Checking a problem later" has the steps. It only shows units, gear and spells, and a wrong card is the failure that matters (a missed one is fine), so its matching thresholds only change on evidence: `replay.bat` over the recordings in `detector/captures/` (from `capture.bat` or `start-detector.bat --save-frames`) and the synthetic test, both with no wrong names (see "Choosing the thresholds" in its README). The camera shoots at 1080p (cards about 112 px wide). Trash piles go in each mat's two outer columns, the strips along the top and bottom of each player's half of the picture. A player's chosen champion (not shown) is the first copy of their legend's champion; the legends come from the control panel's state and the legend cards on the board. `tests/test_board.py` plays out board scenarios on made-up cards.
