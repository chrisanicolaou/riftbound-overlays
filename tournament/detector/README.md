# Card detector

Watches the overhead camera through OBS, recognises cards as they're played, and sends each one to the tournament overlay, which fades it in over the bottom right (see "Played cards" in `../README.md`). Everything runs offline on the CPU, alongside OBS.

**Status:** in use. It starts with OBS and runs by itself during games, keeping what's needed to check any problem afterwards (see "Checking a problem later"). Tested on a short recording, a live dry run (two games) and a full game it watched by itself, all at 1080p, the resolution it's meant for. See "Test results" below.

## How it works

- **Frames:** the detector asks OBS for screenshots of the "Overhead Camera" source (`GetSourceScreenshot`) through OBS's WebSocket server, the same connection the overlay uses, with the password from `tournament/config.js`. Screenshots don't include the scene's crop, so the detector reads the crop from the scene (`GetSceneItemTransform`) and applies it itself. 2 a second by default.
- **Changes:** each frame is compared with the one before (motion) and with a reference picture of the board (changes). A change is only looked at once all of it has been still for a second, so no hand is over it. Hands moving elsewhere on the board don't hold it up.
- **Naming cards:** SIFT features are matched against every card in the reference set. A card is only named if its matches line up as one flat, card-shaped card, no card with another name has a third as much support there, and either 12 matches spread over 20% of the card or 20 matches over 12% of it (at 1080p the text box is often too blurry to match, so the matches sit in the art). It must also be the size of a card lying on the table (within about 20%), so a card held up over the board isn't named. If a card in a change nearly makes it, the spot is looked at again in the next few still frames, even when another card in the same change was named (a card laid down against one that was nudged). Anything uncertain is ignored: a missed card is fine, a wrong one isn't. See "Choosing the thresholds" below.
- **The card list:** the detector keeps a list of the cards on the board. The same name where a listed card was (turned sideways, nudged), or in place of a listed card whose spot has changed (moved), is that card, so it isn't shown again. A second copy is shown only while the first is still verifiably in its place.
- **Late cards:** a card nearly named when it lands is noted as a glimpse. If it's named within 10 seconds (where it landed, or after a nudge) it's shown as usual. If it's only named later, typically when it's moved, it was missed when it was played, and showing it then would be misleading, so it's noted, not shown.
- **Which cards are shown:** units, gear and spells, named again in a later frame (two namings, not one; the second waits until at least 90% of the card's spot is still, so a hand nearby doesn't hold it up). Never runes, tokens, battlefields or legends, never a player's chosen champion (the first copy in a game of their legend's champion, e.g. Rengar for the legend Pridestalker, which usually sits beside the legend until it's played), and never a card first seen on a trash pile (it may have been discarded, not played). Cards on the board when the detector starts are noted, not shown.
- **Trash piles:** each mat's two outer columns, along its left and right edges from the player to the middle, hold the decks, the legend, the chosen champion and the trash pile (normally beside a deck, sometimes in the legend's column). Players sit left and right of the camera picture, as in the overlay, so those columns are the strips along the top and bottom of each player's half of the picture. They're trash zone: 1.35 card lengths deep (210 px at 1080p), deeper to cover a deck or legend found near that edge, up to 2.2 card lengths. Decks are found as card-sized blocks of plain sleeve colour with a clear edge, lying at the picture's top or bottom edge (within three quarters of a card's width), where a mat's outer column is. Plain patches of playmat art don't count: most fade into the art around them, and the one that didn't (a dark patch on the dry run's right mat) wasn't at the edge. With art sleeves the strips are simply 1.35 card lengths deep.
- **Resets:** the list starts again when a game is recorded or a new match starts in the control panel (its `games` change). The last game's cards still count as known while they stay where they were, and for 3 minutes after they leave, so clearing the board doesn't show anything. Starting the first match of the day with "New match" changes nothing, which is fine: the list is new when the detector starts.

## Running it

**It starts with OBS.** Add `obs-start-detector.lua` once, in OBS: Tools > Scripts > "+" and pick the file. From then on OBS starts the detector in the background whenever it opens (and once straight away, when you add the script). It has no window, and stops by itself about a minute after OBS closes. Only one detector runs at a time: a second one (the script reloaded, or `start-detector.bat` as well) notes it in `logs\already-running.log` and stops. To stop using it, remove the script in Tools > Scripts.

**When it watches.** Only while OBS is recording or streaming with the tournament scene ("Live Tournaments", or `scene` in `settings.json`) on program. Otherwise it waits, taking no screenshots. While watching it takes 2 screenshots a second. After a minute with nothing moving on the board (between games, a break) it goes quiet: one look every 2 seconds and no frames saved, until something moves. When it starts watching again after waiting, it notes what's on the board without showing any of it, as at the start, so nothing played meanwhile is shown late.

**In the control panel**, under "Card detector":
- A status line, updated every 10 seconds: "Watching · 3 cards shown this game, last Pit Rookie", "Quiet (board still)", "Waiting: OBS is not recording or streaming", "No picture from the overhead camera", or "Not running" (no word from it for 30 seconds).
- **Flag**: press it, with a short note if you like ("showed Pit Rookie, was Pakaa Cub", "missed First Mate"), whenever it shows a wrong card, shows one late, or misses one. The moment is noted in the log and in the recording, and that recording is kept when old ones are cleaned up. A flag in the 10 minutes after recording stops goes to the recording that just ended.

**What it keeps** (all git-ignored):

| Where | What | Kept |
|---|---|---|
| `logs\<started>.log` | Everything it decided, in words, one line each: cards shown, named but not shown (and why), the mode (waiting, watching, quiet), resets, flags, a status line every 30 s with its speed and OBS's load, and any error with its traceback | always |
| `logs\<started>.jsonl` | The same as data, one JSON object a line, with each card's evidence (matches, coverage, runner-up) and outline | always |
| `logs\<started>\` | A picture of each card it named, shown or not | always |
| `logs\<started>-code.zip` | The detector's code as it was running | always |
| `captures\<started>_live\` | One folder per stretch of recording or streaming: the frames (`frames\`, `frames.csv`), the control panel's states (`events.jsonl`), `flags.csv`, `shown.csv`, OBS's load every 30 s (`stats.csv`), and `session.json` (camera, crop, thresholds, settings, code version, OBS version, which log) | newest 30 GB, plus flagged ones |

Recordings take about 2 GB per hour of play at 1080p (847 MB for a 25-minute game), so 30 GB holds about 15 hours. When they pass 30 GB (`recordings_gb` in `settings.json`), the oldest are deleted, except flagged ones (they have a `KEEP` file; delete it to let one go) and anything made by `capture.bat`.

**By hand:** `start-detector.bat` runs the same detector in a window, printing what it decides. It also waits for recording or streaming, unless you add `--always`. Other options: `--no-send` (log cards, don't send them to the overlay), `--no-save-frames`, `--fps 2`, `--quality 85` (screenshot JPEG), `--scene "…"`, `--source "…"`. In the window, pressing Enter as a card lands notes the moment, for comparing in `replay.bat`.

It runs at below-normal priority and keeps OpenCV to two threads, so OBS always comes first.

**`replay.bat`**: drag a folder from `captures\` onto it (a detector recording or a capture). It runs the detector over the recording as it would have run live and prints what it would have shown, then each flag with what it decided in the minute before. With notes (Enter presses), it lists each with what was shown after it, and anything shown with no note before it. `--save-cards` saves a picture of each card it named into the folder's `replay\`; `--quiet` prints only what was shown.

## Checking a problem later

Everything needed is on this computer, in `logs\` and `captures\`. In a later session (with Claude, say), start from:

1. **The flag**: the log for that day (`logs\<started>.log`, the newest from before the problem) has a `FLAG` line with the time, your note and the recording it went to. Without a flag, the time of the game and what went wrong is enough: the log has every decision with its time.
2. **What it decided**: the lines just before the flag, or `replay.bat` on the recording, which lists the decisions around each flag. The card pictures in `logs\<started>\` show what the camera saw when it named a card.
3. **Why**: the `.jsonl` log has the evidence for each decision. `replay.bat` reruns the tracker over the same frames, so a fix can be tried on the very moment that went wrong and checked against the other recordings (and the unit tests) before it goes live. If the code has changed since, `session.json` and `logs\<started>-code.zip` say what was running.
4. **OBS**: `stats.csv` in the recording and the status lines in the log show OBS's CPU, render time and skipped frames during the game.

## Setup (once per computer, online)

1. **Python 3.10 or newer.** If `py --version` doesn't work in a terminal, install it with `winget install Python.Python.3.12`.
2. **Run `setup.bat`.** It makes a Python environment in `detector\.venv` and installs OpenCV, NumPy and websocket-client. Run it on each computer: the environment can't be copied between computers.
3. **Run `build-references.bat`** (one computer is enough). It downloads every card's details and image into `tournament/cards/`, then builds the matching index. The card list comes from the [Wysme/riftbound-cards](https://huggingface.co/datasets/Wysme/riftbound-cards) dataset on Hugging Face (one file, kept up to date from Riot's card gallery). If that fails, it uses the [Riftcodex](https://riftcodex.com) API instead. Either way the images are Riot's own, at 744×1039. At the end it prints how many cards it found of each type and set, how many alternate arts, and a sample of image sizes. If some images fail to download, run it again: it only fetches what's missing. Copy the whole `tournament/cards/` folder to the other computer. It's git-ignored, as it's Riot's art. Run it again when a new set comes out. To force one source, add `--source huggingface` or `--source riftcodex`.

OBS's WebSocket server must be on and `tournament/config.js` must hold its password, as for the overlay itself.

## Capture mode (for tests)

`capture.bat` records exactly what the detector will see, plus how hard OBS is working, into a new folder under `detector\captures\` (git-ignored):

| File | What it holds |
|---|---|
| `frames\*.jpg` | the camera's screenshots, uncropped, as OBS returns them |
| `frames.csv` | when each frame was taken, and how long OBS took to answer |
| `stats.csv` | OBS's stats every 5 seconds: CPU, frame render time, skipped frames |
| `notes.csv` | a timestamp each time you press Enter in the capture window (type a card name first if you like) |
| `events.jsonl` | the control panel's state each time it changes (game results, legends) |
| `session.json` | the camera's resolution and its crop in the scene |

For the first 20 seconds it only records OBS's stats, so there's something to compare with. Then it takes 2 screenshots a second. The window prints a status line every 5 seconds. Watch "skipped +N": if it keeps going up, capturing is slowing OBS down. Ctrl+C stops.

Options (add them after `capture.bat` in a terminal): `--fps 2`, `--quality 85` (JPEG), `--minutes 10` (stop by itself), `--baseline 20`, `--scene "…"`, `--source "…"`.

Size: at 4K a frame is roughly 1–2 MB, so about 1.5–2.5 GB per 10 minutes at 2 frames a second. At 1080p it's about a quarter of that.

## Synthetic test

`python -m rbdetect synth --refs <folder of card images> --widths 95 190` (run from `detector\` with `.venv\Scripts\python.exe`) renders cards the way the camera might see them (small, rotated, in sleeves with glare, tinted light, blur, noise, other cards around them), with some cards left out of the index to stand for unknown cards. It reports how often cards are named correctly and how often a picture gets a wrong name, for the defaults and a range of single thresholds. Names come from `cards.json` when the folder has one, so `--refs ..\cards` uses the real reference set, with reprints and alt arts sharing their name. With all 1,407 cards (281 left out as unknown), 600 pictures each at 100, 112 and 125 px, the defaults named 47%, 66% and 74% of cards, and no picture got a wrong name with any thresholds tried (`--widths 100 112 125 --trials 600 --seed 7`). On the real camera a card is about 112 px wide at 1080p. Synthetic pictures flatter the matcher, so real footage is the real test.

## Choosing the thresholds

Every still frame of both recordings was scanned in overlapping windows, keeping every card-shaped, table-sized candidate with at least 4 lined-up matches: 8,000 candidates. Each card and spot was checked by eye against the official image. **None had a wrong name, at any number of matches.** In the synthetic test, the matcher's best guess was a different name in about 130 pictures per size, often with many matches, but every one of them failed the shape, size or position checks (mostly a neighbouring card that doesn't cover the target). So the geometry (one flat card of the right size, in the right spot) and the runner-up rule are what keep names right. The match and coverage thresholds are a margin on top, and the dry run was missing cards because of them, not because of wrong names.

The defaults went from "15 matches over 25%" to "12 over 20%, or 20 over 12%": 66% of synthetic cards named at 112 px instead of 52%, every card played in both recordings named, and still no wrong names. Even "8 matches over 12%" gave no wrong names anywhere (80% named at 112 px), but it's further from what's been tested. To try it on one computer, set `{ "thresholds": { "min_inliers": 8, "min_coverage": 0.12 } }` in `settings.json` and run `replay.bat` over recordings first.

## Test results (1080p)

### Short recording (23 Nov 2026)

One player's simulated turn on the real table, about 90 seconds: two runes channelled, then Bilgewater Tracker, Falling Star, Noxus Hopeful and Temporal Breach played, with cards moved around and Falling Star moved to the trash.

- **Card size:** 111–117 px on the short side (median 112), 155–162 px on the long side, anywhere on the board. Steady enough for the 20% size check.
- **Matcher:** named reliably: Bilgewater Tracker (54–72 matches), Noxus Hopeful (39–54), battlefields, Pridestalker in a top loader, Kai'Sa. Harder: Temporal Breach (14–25 matches), Falling Star (11–18; its art is a soft gradient with few corners, and on the trash it sat under sleeve glare), a foil Rengar (foil glare).
- **Playmats match cards:** the art of both mats matches real cards ("Sett, Brawler", "Akali, Brash", 50–70 lined-up matches). They're rejected because they come out about 4 times the size of a card, so the size check matters.
- **Detector (`replay.bat`):** shows all four cards played (Bilgewater Tracker, Falling Star, Noxus Hopeful, Temporal Breach), between 1.3 s before and 0.8 s after Enter was pressed, and nothing else. About 15–20 ms per frame when nothing changes, 0.2–0.4 s for a frame with a change, 4–6 s for the look at the whole board when it starts (one CPU core).
- **OBS load at 2 screenshots a second:** frame render time 0.93 ms before capturing, 1.14 ms on average while capturing (slowest 1.49 ms; a frame at 30 fps has 33 ms). No skipped frames, OBS's CPU 2.95% → 3.10%, screenshots answered in 78 ms (95th percentile 94 ms).

### Live dry run (23 Nov 2026)

Two players, two games of about 6 and 4 minutes, recorded with `--save-frames`, then replayed with every fix since.

- **Shown (replay): 19 cards, all correct, none late, none twice.** Pit Rookie, Lecturing Yordle (once each game), a second Kai'Sa, Survivor (the chosen one stayed in its zone, and the second was played in the other player's half), Smoke Screen, Bilgewater Tracker, Kinkou Initiate, Ferrous Forerunner, two copies of The Empyrean, Thousand-Tailed Watcher, Pakaa Cub, First Mate, Hextech Ray, Consult the Past, Time Warp, Punch First, Grim Apothecary, Thrill of the Hunt. That's every card played in the middle of the board that could be found in the recording.
- **Not shown, correctly:** every rune, both legends, the battlefields, both chosen champions, Stupefy (put straight onto the trash beside the main deck), and the last game's cards while the board was cleared. Both "Won game" presses reset the list.
- **Trash piles:** the left player's trash was beside their main deck; the right player's was in the far corner of their legend's column, away from both decks (which is why the trash zones are whole outer columns).
- **Live, before the fixes:** 14 of those 19 were shown, all correct. The rest were missed because of the old thresholds (First Mate, Punch First and Hextech Ray had 25–35 matches but only 16–25% coverage), a confirmation that waited for every pixel of the card's spot to be still (Smoke Screen), and too few matches (Thousand-Tailed Watcher).
- **OBS load (no recording or streaming):** render time 0.83–1.37 ms a frame, OBS's CPU 3.0–3.6%, no skipped frames, screenshots answered in 79–94 ms.

### First game watched unattended (24 Nov 2026)

One game of about 25 minutes (Kai'Sa against Rengar). OBS started the detector, and it watched while OBS recorded (`captures\2026-11-24_182919_live`, log `logs\2026-11-24_175158.log`).

- **Shown live: 13 cards, all correct.** Pit Rookie, Bilgewater Tracker, First Mate, Noxus Hopeful (twice), Consult the Past, Singularity, Inferna, Bellows Breath, Thrill of the Hunt, Sabotage, Time Warp, The Empyrean, each about half a second after it was first named. All 25 card pictures it saved were checked by eye: no wrong names.
- **Not shown, correctly:** the runes, both legends and chosen champions, the battlefields, and cards that went to the trash after being played.
- **Missed:** Nidalee, Cat Form, a champion played from the hand, was taken for the right player's chosen champion because it was the first champion seen on that side (their Rengar hadn't been named yet). That's fixed: the chosen champion now has to be the legend's champion. Grim Apothecary, laid on a battlefield among other cards, was only nearly named while it went down, and nothing changed at its spot once it was clear. A near miss beside a card named in the same change is now looked at again (in the dry run this showed Grim Apothecary 6 seconds sooner), but that doesn't recover this one. Hextech Ray was on the table for about 1.5 seconds, named once (20 matches) and picked up before the second naming. Rampage and Smoke Screen were put straight onto the trash, so by the rules they're never shown.
- **Replay with the fixes:** Nidalee shown 0.5 s after it landed; nothing else changes. A replay starts fresh, while live the detector had kept its card list from a 10-second test recording a few minutes before, so a borderline card can go either way: Inferna (14 matches when first named) was shown live but not in the replay.
- **Load (recording):** OBS's CPU 2.9–4.2%, render time 0.95–1.57 ms a frame, no skipped frames, screenshots answered in 63–94 ms. The detector used about a quarter of one CPU core.

## Settings

Defaults are in the code. To change them on one computer, create `detector\settings.json` (git-ignored), e.g. if your scene or camera source is named differently:

```json
{ "scene": "Live Tournaments", "source": "Overhead Camera" }
```

The detector's own settings go under `"tracker"`, e.g. `{ "tracker": { "settle_s": 1.5 } }`. They're `Settings` in `rbdetect/board.py`: how long a change must be still, how much of the board changing counts as the camera moving, the card size (measured from named cards; `card_px` fixes it), how long a new card has to be named again, how long the last game's cards stay known, and the depth of the trash zones (`trash_column`, `trash_column_max`). The matching thresholds go under `"thresholds"` (`min_inliers`, `min_coverage`, `many_inliers`, `many_coverage`, `min_ratio`); they're `Thresholds` in `rbdetect/match.py`.

## Files

| File | What it is |
|---|---|
| `setup.bat`, `build-references.bat`, `start-detector.bat`, `capture.bat`, `replay.bat` | Double-click these |
| `obs-start-detector.lua` | OBS script (Tools > Scripts) that starts the detector in the background whenever OBS opens |
| `requirements.txt` | Python packages, installed by `setup.bat` |
| `rbdetect/obs.py` | obs-websocket v5 client: authentication, requests, events, the overlay's messages |
| `rbdetect/camera.py` | Screenshots of the camera source, and its crop |
| `rbdetect/cards.py` | The reference set: download (Hugging Face, or Riftcodex as a fallback), card types, matching index |
| `rbdetect/match.py` | Naming the cards in a picture, and the thresholds |
| `rbdetect/board.py` | Board tracking: motion, changes, the card list, decks and trash zones, what's shown |
| `rbdetect/detect.py` | The live detector: when to watch, quiet mode, OBS, the control panel (resets, flags, status), logs, recordings and their cleanup |
| `rbdetect/replay.py` | Running the detector over a recording (`replay.bat`) |
| `rbdetect/capture.py` | Capture mode |
| `rbdetect/synth.py` | Synthetic matching test |
| `rbdetect/config.py` | Paths; reads `tournament/config.js` and `settings.json` |
| `tests/` | Unit tests: `.venv\Scripts\python.exe -m unittest discover -s tests` (from `detector\`). `test_board.py` plays out scenarios on made-up boards (a card moved or turned, trash piles beside a deck or in the legend's column, chosen champions with and without known legends, second copies, a held card, a card missed when played, a near miss beside a named card, resets), and checks the default trash zones against real positions from both recordings. `test_detect.py`: when to watch, quiet mode, which recordings are cleaned up, one detector at a time. |
