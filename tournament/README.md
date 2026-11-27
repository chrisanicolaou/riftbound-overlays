# Tournament overlay

The overlay for recording and streaming local Riftbound tournament matches. It follows the "Riftbound Tournament Overlay" design canvas (`Main.dc.html`, 1920×1080):

- The overhead camera fills the centre (1240×1080), with navy side columns on either side.
- A score bar at the top shows each player's points out of 8.
- Each side has a player card: legend and title, then a facecam, then the player's name and Game 1/2/3 badges.
- Bottom left shows the event and round, with the round timer.
- Bottom right has a chat box you can turn on or off. With chat off, a navy and gold card back sits there instead. When a card is played, it fades in over that spot for a few seconds, then fades out.

Unlike the widgets in `widgets/`, this isn't a StreamElements widget. It's a set of local files, so it works with no internet (card shop wifi can't be trusted). It has two parts:

- **`overlay.html`**: a Local file Browser Source in OBS. The cameras and the Prochat chat are separate OBS sources, and the overlay leaves their areas transparent.
- **`control.html`**: the control panel. It runs as a custom browser dock inside OBS, and it's where you set names, legends, points, games, the event, the round and the timer, and turn the chat box on or off.

They talk through **OBS's built-in WebSocket server**. The control panel broadcasts the match state, and the overlay picks it up straight away. Nothing else needs to be running.

The control panel saves the state, and the overlay keeps a copy of the last state it got. Reloading either one, or restarting OBS, doesn't lose the match.

## Setup (once per computer)

1. **Turn on OBS's WebSocket server.** Go to Tools > WebSocket Server Settings and tick "Enable WebSocket server". Keep the port at 4455 and keep "Enable Authentication" ticked. Click "Show Connect Info" and copy the password.
2. **Add the password.** Copy `config.example.js` to `config.js` in this folder and paste the password into `obsPassword`. `config.js` is git-ignored, so the password never reaches GitHub.
3. **Add the control panel as a dock.** Go to Docks > Custom Browser Docks, give it a name (e.g. "Tournament") and use this URL, with the path to your copy of the repo:
   `file:///C:/path/to/riftbound-overlays/tournament/control.html`
   Dock it wherever suits you. A dot at the top turns green once it's connected to OBS. If OBS won't accept a file URL as a dock, open `control.html` in Chrome or Edge on the same computer instead. It works the same way.
4. **Build the scene** (see below).

## OBS scene, top to bottom

For each camera:

1. **Set its resolution.** In the source's Properties, set Resolution/FPS Type to Custom and pick a resolution, e.g. 1920x1080 for the C920s. Don't leave it on "Device default": the camera may then send a lower resolution, and the crop below will be wrong.
2. **Reset it.** Open Edit Transform (Ctrl+E) and click Reset.
3. **Crop it to the slot's shape.** With resolution W×H and a slot of width w and height h, crop (W − H × w ÷ h) ÷ 2 from the left and the same from the right, and nothing from the top or bottom.
4. **Size it as if it weren't cropped.** The Size in Edit Transform is the size of the *whole, uncropped* picture. So enter the whole camera picture scaled to the slot's height: width W × h ÷ H, height h. The crop then trims it to the slot. Leave Bounds unchanged.
5. **Position it** with the values below.

Browser Sources only need their position: give them their width and height in the source's properties.

| Source | Type | Position | Size (in Edit Transform) |
|---|---|---|---|
| Tournament overlay | Browser Source, **Local file** `tournament/overlay.html`, width 1920, height 1080 | 0, 0 | 1920×1080 |
| Prochat overlay | Browser Source, width 240, height 351 | 1628, 661 | 240×351 |
| Chat background | Color Source, colour `#0c1a33`, width 280, height 391 | 1608, 641 | 280×391 |
| Facecam left | Logitech C920 at 1920x1080, crop 420 left and 420 right (at 1280x720, 280 and 280). Shows as 288×288. | 28, 162 | 512×288 |
| Facecam right | Logitech C920 at 1920x1080, crop 420 left and 420 right (at 1280x720, 280 and 280). Shows as 288×288. | 1604, 162 | 512×288 |
| Overhead camera | iPhone. At 3840×2160 (4K), crop 680 left and 680 right; at 1920×1080, crop 340 left and 340 right. Shows as 1240×1080. | 340, 0 | 1920×1080 |

`obs-sources.json` has the same list in machine-readable form.

In the overlay's Browser Source properties, untick "Shutdown source when not visible" and "Refresh browser when scene becomes active", so it stays connected.

Prochat and its navy background sit **under** the overlay, so that played cards can fade in over the chat. While chat is on, the overlay cuts a rounded hole there and draws the gold border around it. While chat is off, the overlay covers that area completely, so you don't need to hide the two sources in OBS: Chat on/off in the control panel is the only switch.

Prochat's link contains an access token. Keep it in OBS only and never commit it. Style Prochat the same way as for the game scene (`widgets/game-scene/README.md`), with a transparent background so the navy Color Source shows through.

## During a match

- **Points:** − and + for each player. When someone reaches 8, the 8 in the score bar lights up gold.
- **Won game:** records the game in progress for that player and sets both players' points back to 0. The gold outline moves to the next game, and disappears once someone has won two games.
- **Games:** if you need to fix a result by hand, set each game to Not played, Left or Right.
- **Round timer:** Start, Pause and Reset. It defaults to 50 minutes. If you change the minutes while the timer is running, the new length applies at the next Reset. At 0:00 it counts up in red (+01:23), for the extra turns.
- **Round:** type anything, or pick a preset (Round 1–6, Top 8, Quarter-finals, Semi-finals, Final).
- **Chat:** On or Off. With chat off, the bottom right shows the card back (`cardback.png`, the official card back recoloured to black `#000000` and the overlay's gold `#e6cf9a`; if the file is missing, a drawn card back shows instead). Played cards fade in over the bottom right either way.
- **New match:** sets points and games back to 0 and resets the timer. Names, legends and the event stay as they are.
- **Spin wheel:** a coin flip. A navy and gold roulette wheel appears in the middle of the stream, the ball lands on red or black (50/50, never on 0), the pocket lights up and RED or BLACK rises in below the wheel. It fades out 5 seconds after the ball settles. The panel picks the result with the browser's secure random numbers. To try it in a browser, open `overlay.html?preview` and click anywhere, or run `spinWheel()` in the console.

Text you type in the panel reaches the overlay a moment after you stop typing. Buttons update it straight away.

## Legends

The Legend dropdowns come from `legends.js`, which lists every legend up to Vendetta with its title. When a new set comes out, add its legends there. "Custom…" in the dropdown lets you type a name and title for anything that's missing.

The card detector uses the legends too. A player's chosen champion (the first copy of their legend's champion, such as Rengar for Pridestalker) isn't shown when it's played, but any other champion is. So set each player's legend before the game starts. The detector also reads the legend cards on the table, so a wrong or missing legend in the panel doesn't break this, but the panel is the most reliable source.

## Played cards (hook for automatic card detection)

When a card is played, the card detector (in `detector/`, started by OBS: see `detector/README.md`) sends it to the overlay. The control panel's "Card detector" box shows whether it's watching, and its Flag button marks a moment when it gets a card wrong, so it can be checked later. The overlay fades it in over the bottom right, slightly bigger than the chat box so it covers the box and its border. It holds for 5 seconds and then fades out. If another card arrives while one is showing, the new one cross-fades over it and the 5 seconds start again. An image that fails to load is ignored. To change the hold time, set `cardHoldMs` in `config.js`.

Anything that can connect to OBS's WebSocket can send a card. Send a `BroadcastCustomEvent` request with this `eventData`:

```json
{ "rb": "tournament", "type": "spotlight", "from": "detector",
  "spotlight": { "image": "cards/OGN-066.png", "name": "Seal of Discord" } }
```

`image` can be a path relative to this folder (e.g. a `cards/` folder next to `overlay.html`, which is git-ignored) or a `data:image/...` URL. The card shows at 292×403, so about 600×830 keeps it sharp. Every image gets the same rounded corners, so card scans with square or rounded corners both work.

From Python, using `obsws-python`:

```python
import obsws_python as obs
cl = obs.ReqClient(host="127.0.0.1", port=4455, password="…")
cl.broadcast_custom_event({"rb": "tournament", "type": "spotlight", "from": "detector",
                           "spotlight": {"image": "cards/OGN-066.png", "name": "Seal of Discord"}})
```

To try it without a detector, open the browser source's Interact window, or the overlay in a browser, and run `setCard('cards/OGN-066.png')` in the console.

## Card effects

Some cards play an animation, with a sound, over the board when they're played. So far there's one: **Falling Star**, a meteor shower. Shooting stars streak across the board, and two big falling stars (one for each "deal 3") strike it with a flash, a glint and a shockwave. The card still fades in bottom right as usual. **Card effects: On / Off** in the control panel turns them all on or off. They're on by default.

**No effect lasts longer than 2 seconds from start to finish.** It should land like a punch, not hold up the match. `CARD_EFFECT_MAX_MS` in `effects/index.js` sets the limit, the tests fail an effect that's longer, and the overlay cuts one off there anyway.

Effects go by card name, so every printing of a card (alternate arts, reprints) plays it. The detector needs nothing new: it already sends the name of every card it shows. It only shows units, gear and spells, so only those can have effects. If it shows a wrong card, a wrong effect plays too, so Flag it as usual.

### Sound

Each effect plays a sound file from its own folder as it starts, e.g. `effects/falling-star/falling-star.mp3`. Until the file is there, the effect plays without sound, and the overlay's console names the file it's missing. These sounds are committed, unlike the repo's other sounds (`.gitignore` makes an exception for `tournament/effects/`). The repo is public, so only use sounds you're allowed to share.

For matching a sound to Falling Star: shooting stars start straight away, the strikes land 0.6 s and 0.95 s in (each big star is visible for 0.32 s before it lands), and the whole effect is over at 2 s. The sound plays to its end, so keep it about as short.

In the overlay Browser Source's properties, tick **Control audio via OBS**. The sound then goes through OBS, with its own slider in the Audio Mixer, and into the stream and recording. Without it, the sound plays straight to your speakers. Use `volume` in `effects/index.js` to balance effects against each other.

### Trying one out

- **In OBS:** in the control panel's Card effects box, pick one and a look, and press **Test**. It sends the card to the overlay just as the detector would, so you get the effect, in that look, and the card bottom right. It goes out on stream if you're live. With effects off, only the card shows. The look marked "in use" is the one matches get.
- **In a browser:** run `python tools/serve.py` in the repo and open `http://localhost:8765/tournament/overlay.html?preview`. A Card effects box in the left column plays any effect, in any of its looks, at full, half or quarter speed (the sound slows down too). Add `&board=detector/captures/<run>/frames/000400.jpg` (any 1920×1080 frame from the overhead camera) to see it over a real board. `&look=fire` and `&speed=0.25` preset the box.
- **In the console** (of a browser; OBS's Browser Source has none): `testCard('Falling Star')` plays the card as if the detector had seen it, and `testCard('Falling Star', 'gold')` in a given look. `playEffect('falling-star', 'fire', 0.25)` plays only the effect, in any look and speed, even with effects off.

### Looks

An effect can come in several looks. Falling Star has **Card art** (in use: pink, cyan and white, like the card's artwork), **Fiery** (Fury red and orange, with smoke trails) and **Overlay gold** (the overlay's gold on navy, with diamond shockwaves and gem sparkles). `look` in `effects/index.js` picks the one that plays in matches. The panel's Test button can play any of them.

### Adding an effect

1. Make a folder `effects/<id>/` with an `effect.js`. It calls `defineCardEffect('<id>', { looks, durationMs, play(stage) })`, with `durationMs` at most 2000. `play` sets the effect up in `stage.el`, a box over the whole board, and can return `draw(t)`, which then runs on every frame with the time since the start. `effects/player.js` describes the rest, and `falling-star/effect.js` is a full example. Keep the random choices in a plain function (like Falling Star's `plan`), so the tests can check them.
2. Put its sound in the same folder.
3. Add it to `CARD_EFFECTS` in `effects/index.js`: the card names, a sample picture for the Test button, the sound file, the volume and the look.

The overlay loads every effect in the list when it starts, and the control panel's Test list and the preview's box pick it up. `node --test tests/tournament-effects.test.js` checks that each listed effect has its folder and registers itself, and that its card names are real cards (when `cards/cards.json` is there).

## Messages

Every message is the `eventData` of an obs-websocket `CustomEvent`, tagged `"rb": "tournament"`, with `from` set to the sender. Senders ignore their own messages.

| `type` | Sent by | Carries |
|---|---|---|
| `state` | control panel, on every change and whenever it connects | the whole match state (see `defaultState()` in `shared.js`) |
| `spotlight` | the card detector, or the control panel's effect Test button | `{ image, name }` of a card just played; the overlay shows it once and doesn't keep it, and plays its card effect if it has one. The Test button adds `look`, the effect's look to play |
| `hello` | overlay or card detector, when it connects | nothing; the control panel replies with `state` |
| `detector` | the card detector, every 10 s | its status for the control panel: `{ mode, why, shown, last, flags, recording, sending }` (mode: watching, quiet, waiting, starting, no camera, no OBS, stopped) |
| `flag` | control panel (Flag button) | `{ note }`: the detector notes the moment and keeps that game's recording |

## Preview without OBS

Run `python tools/serve.py` in the repo and open `http://localhost:8765/tournament/overlay.html?preview` in Chrome. That server tells the browser not to cache, so after an edit a reload always gets the new files; with plain `python -m http.server`, a browser can keep old copies of some files for minutes and the page can break silently. The preview shows camera stand-ins and sample data, and in the console `setOverlayState({...})` and `setCard(...)` change what it shows. To test the full link, run OBS with the WebSocket server on and open both pages.

Unit tests for the shared logic (score track, badges, timer, WebSocket authentication): `node --test tests/tournament.test.js`. For the card effects: `node --test tests/tournament-effects.test.js`.

## Files

| File | What it is |
|---|---|
| `overlay.html`, `overlay.css`, `overlay.js` | The overlay |
| `control.html`, `control.css`, `control.js` | The control panel |
| `shared.js` | State, score, badges, timer and the obs-websocket client, used by both pages |
| `effects/index.js` | The list of card effects and which cards set them off, used by both pages |
| `effects/player.js` | Loads and plays the card effects on the overlay |
| `effects/<id>/` | One card effect: its `effect.js` and its sound |
| `legends.js` | Legend names and titles for the dropdowns |
| `config.example.js` → `config.js` | WebSocket host, port and password (`config.js` is git-ignored) |
| `cardback.png` | The card back shown bottom right while chat is off |
| `fonts/` | Bebas Neue and Figtree, bundled for offline use (SIL Open Font License) |
| `obs-sources.json` | The OBS sources the overlay expects, with their positions |
