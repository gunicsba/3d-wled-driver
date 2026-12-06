# XMasTractor handbook

How to go from bare LED strings to a mapped tractor, step by step, and what every program in this repository
does. The [README](../README.md) has the effects and settings in more detail; this guide is the order to do things
in, and the reference for the tools around it.

- [Part 1: step by step](#part-1-step-by-step)
  1. [Flash the modules](#1-flash-the-modules)
  2. [Find the modules on the network](#2-find-the-modules-on-the-network)
  3. [Rename the modules](#3-rename-the-modules)
  4. [Set the number of LEDs per module](#4-set-the-number-of-leds-per-module)
  5. [Tell the PC about the modules](#5-tell-the-pc-about-the-modules)
  6. [Map the first module, or a range, with the highlighter](#6-map-the-first-module-or-a-range-with-the-highlighter)
  7. [Fill the gaps](#7-fill-the-gaps)
  8. [Use the map](#8-use-the-map)
- [Part 2: the programs](#part-2-the-programs)
- [Troubleshooting](#troubleshooting)

---

## Part 1: step by step

### 1. Flash the modules

Every module is an ESP32-S3 brain board with its LED string on GPIO7.

```
copy src\secrets.h.example src\secrets.h      (put your WiFi networks and the access point password in it)
pio run -t upload                              (board on USB)
```

After the first USB flash, updates go over WiFi: `pio run -e xmas_ota -t upload --upload-port <IP>`, or drop the
`.bin` on the module's page at `http://<IP>/update`.

On boot every tenth LED blinks red until the module is online, then green, then it plays its own effect.

### 2. Find the modules on the network

A fresh module calls itself `xmas-<last 4 hex digits of its MAC>`, for example `xmas-3fa2`, both on your WiFi and
as the name of its own access point (password `AP_PASSWORD` from `secrets.h`).

To find them:

- **strip_length.py** scans your network when it starts and lists every module it finds, with its name and
  address: `py scripts\strip_length.py`, then open the *Module* list. *Scan* looks again.
- Or open `http://xmas-3fa2.local/` in a browser (Windows finds `.local` names on most networks).
- No WiFi around? Join the module's own access point with a phone; its page is at `http://192.168.4.1/`.

Power the modules one at a time the first time, so you know which name belongs to which string.

### 3. Rename the modules

Give every module a name that says where it is, so you never have to remember which MAC is which. On the
tractor they are named after the part they light:

| Module | Name | Where |
|---|---|---|
| 1 | `xmas-fulke-alja` | cab, lower part |
| 2 | `xmas-fulketeto` | cab roof |
| 3 | `xmas-motorhazteto` | bonnet |
| 4 | `xmas-orrsuly-eleje` | front weight |

To rename one:

1. Open its page (`http://<old name>.local/` or its IP).
2. At the bottom, type the new name in **Name** and press the save button.
3. The module reboots and comes back as `<new name>.local`; its access point takes the new name too.

Names may use `a-z`, `0-9` and `-`, up to 32 characters, and can't start or end with `-`. Capitals are made
lower case. Accents are not allowed (`fulketeto`, not `fülketető`).

### 4. Set the number of LEDs per module

Every module has to know how long its string is. A module set too long sends to LEDs that aren't there (harmless,
but every LED number after it in the chain is then wrong in the map); set too short, the end of the string stays
dark.

**Measure it with strip_length.py** (the reliable way):

```
py scripts\strip_length.py                        (or --host xmas-fulketeto.local)
```

1. Pick the module in the *Module* list. While the tool runs, the module is set to its maximum (1000) so the block
   can go past the end.
2. A block of 5 green LEDs (the first one red) walks along the string, and every 50th LED behind it glows dim
   blue as a ruler. Move it with the keys:

   | Key | Moves |
   |---|---|
   | Right / Left | 5 LEDs |
   | Shift+Right / Left | 50 LEDs |
   | Ctrl+Right / Left | 1 LED |
   | Home | back to LED 1 |

3. Move it until the block falls off the end of the string: the last LED you can still see lit is the length.
   The big number in the window is where the block is.
4. Press **S** (or *Save length*) with the block's end on the last LED. The length is stored on the module.
5. Closing the tool without saving puts the old length back.

**Or type it** on the module's page (field **LEDs**, 1-1000), or in the app: *LEDs in total* plus *Apply* sends
every module its share (see step 5).

The tractor's strings are **690, 999, 600 and 395** LEDs, 2684 in all.

### 5. Tell the PC about the modules

The PC sees all modules as one long string: the LED numbers carry on from one module to the next, in the order
you list them. Set this once in the app (`py scripts\gui.py` or `XMasTractor.bat`), in the **ESP32 module**
panel:

- **Address(es)**: the module names in the order of the string, separated by commas:
  `xmas-fulke-alja.local,xmas-fulketeto.local,xmas-motorhazteto.local,xmas-orrsuly-eleje.local`
- **LEDs per module**: one number per module in the same order: `690,999,600,395`
  (one number alone, like `1000`, means every module has that many).
- **LEDs in total**: `2684`, then **Apply**.

The app saves this (in `scripts/gui_state.json`), and the highlighter and every effect read it from there. For the
tractor the global LED numbers are:

| Module | Its LEDs | Global numbers |
|---|---|---|
| 1 `xmas-fulke-alja` | 690 | 0-689 |
| 2 `xmas-fulketeto` | 999 | 690-1688 |
| 3 `xmas-motorhazteto` | 600 | 1689-2288 |
| 4 `xmas-orrsuly-eleje` | 395 | 2289-2683 |

So LED 700 of the cab roof is global number 690 + 700 = 1390. Every map, range and report uses global numbers.

### 6. Map the first module, or a range, with the highlighter

Mapping works best one area at a time: one module, or the part of the tractor the cameras can see from where they
stand. The highlighter picks that area, shows it on the real LEDs and starts MariMapper on it.

**Before the first scan:**

- MariMapper (the [gunicsba fork](https://github.com/gunicsba/marimapper)) installed. It is installed as a uv tool
  from `C:\AgOpenGPS\marimapper-src`; after changing that source, reinstall with
  `uv tool install --force --reinstall C:\AgOpenGPS\marimapper-src`.
- The cameras plugged in, and the room as dark as you can get it.
- **Close the app's live output** (untick *Stream to the module* or close gui.py). Two programs sending to the
  modules at once make the LEDs flicker between them, and MariMapper then sees the wrong LEDs.

**Then:**

1. Start the highlighter: `py scripts\highlight.py`. The modules, the LED split and the map are read from the
   app's settings.
2. Open the **MariMapper** tab:
   - **Cameras**: every webcam Windows knows, numbered the way MariMapper numbers them. Click in the *Use* column
     to tick the ones that scan (on the tractor PC the three scan cameras; the laptop's own webcam is usually 0).
     Plugged one in later? *Look again*. Give each a **Nickname** (select it, type, *Set*), like *left tripod*: the
     name sticks to the camera even when its number changes, as long as it stays in the same USB port.
   - **Preview**: select a camera and *Show the selected camera* for a live picture. *At the scan exposure* shows
     it as dark as a scan does and circles every light spot above the threshold, so with LEDs lit on the Highlight
     tab you can see which of them this camera sees while you aim it. Selecting another camera switches the
     preview over. The preview lets go of the camera by itself when MariMapper starts.
   - **Options**: *Exposure* (`-9` on the tractor), *Threshold* (empty = MariMapper's 128), switches for the
     placement preview, the sound, background subtraction, the movement check and capture-only, the *Scan folder*
     (empty means the folder of the 3D map, `maridata\tractor`; for the very first scan, with no map yet, type it)
     and any *other options*.

   Everything here is remembered.
3. Back on the **Highlight** tab, type the area in **Ranges**, for example `0-689` for the whole first module, or `1150-1380` for a part. The
   LEDs light orange on the tractor, so you can see what will be scanned.
4. Place the cameras so each sees as much of the lit area as possible, from clearly different angles.
5. Press **Start MariMapper on these LEDs**. The highlighter stops lighting the LEDs and opens MariMapper in its
   own window, with the command filled in (shown above the button).
6. MariMapper first runs its **placement preview**: random LEDs of the range light up, and every camera window
   circles what it sees and says *sees about x% of them*. Move the cameras until the numbers are as high as you can
   get them.
7. Answer **y** in the MariMapper window. It lights the LEDs one by one; per camera it shows how many it found and
   where its gaps are, and plays a sound when the scan ends.
8. Move the cameras to a new position and press **y** again for another set of views, or **n** to stop.
9. **Wait** after the last scan until *Reconstructed N / ...* has appeared before pressing **n**. Rebuilding the 3D
   map after a scan can take from seconds to minutes. If you quit while it runs, MariMapper says so; the scans are
   saved anyway (see [step 7](#7-fill-the-gaps)).
10. The window stays open after MariMapper ends so you can read its report. Press a key to close it. The
    highlighter then reads the new 3D map and lights the LEDs again.

Every scan of every camera becomes one *view* in the scan folder (`led_map_2d_<date>-<time>.csv`). New scans are
always added to the old ones, and the 3D map is rebuilt from all of them together.

**For a good first map:** at least two camera positions per area, about 30-60 degrees apart. For a later area, let
the range overlap with what is mapped already (a few dozen LEDs), so the new scans can be joined to the map.

### 7. Fill the gaps

After the first round, a few hundred LEDs are usually still missing. The highlighter shows where they are and
helps fill them.

**Read the statistics** (right side, under the map view). They update by themselves whenever a scan is added or
the map is rewritten.

```
2423 of 2684 LEDs mapped (90.3%), 261 missing
  a  never detected in any scan     151   aim a camera at them
  b  seen in one scan only           71   scan from another angle
  c  seen in 2+ scans, not mapped    39   marimapper_reconstruct --report
298 scans in C:\AgOpenGPS\XMasTractor\maridata\tractor

  1. xmas-fulke-alja             0-689    599 mapped,  91 missing
  2. xmas-fulketeto            690-1688   848 mapped, 151 missing
  ...
```

Each kind needs something different:

| Kind | Meaning | What to do |
|---|---|---|
| **a** never detected | No camera has ever seen it | Find a camera position that sees it at all: light it in the highlighter and look |
| **b** seen in one scan only | One view can't place a point in 3D | Scan the same area from a second, clearly different angle |
| **c** seen in 2+ scans, not mapped | Either those scans weren't joined to the map, or the reconstruction dropped the LED | Run `marimapper_reconstruct --report` (below) to tell which |

**Pick the gaps:**

- The **Longest gaps** list shows every gap, longest first, with how many of each kind it has. **Double-click** a
  gap to add it to *Ranges*, with the *LEDs either side* added at both ends.
- Or tick **Missing from the 3D map**, with:
  - **LEDs either side** (default 3): mapped LEDs added around every gap. Keep this at 3 or more: a new scan is
    only joined to the map when it also sees enough LEDs that are mapped already (about 10 or more).
  - **only gaps of at least N missing LEDs in a row**: `1` picks every gap; `10` only the long ones.
  The missing LEDs light magenta, and LEDs picked in more than one way white.
- Combine: tick *Missing* and type a number range or click area centres in the map, to work on one part of the
  tractor at a time.

**Scan them:** aim the cameras at the lit gap (from a new angle for *b*), press *Start MariMapper*, check the
placement preview, scan, and repeat. After a few scans look at the statistics again.

**When a gap won't fill:**

- Run the full report while nothing is scanning (it rebuilds the map in memory, which takes a few seconds to a few
  minutes, but writes nothing):

  ```
  marimapper_reconstruct --dir C:\AgOpenGPS\XMasTractor\maridata\tractor --report --led_count 2684 --min_run 5
  ```

  It splits *c* into **c1** (seen in 2+ scans, but fewer than 2 of them were joined to the map: rescan with more
  mapped LEDs in the range) and **c2** (seen in joined scans and still dropped: usually reflections or a wrong
  detection, more scans of the same kind don't help). It also lists the scans that weren't joined at all, and gives
  every kind as `--range` text to paste.
- A gap of *a* LEDs at the very end of a module may be LEDs that aren't there: check the string's length with
  strip_length.py.
- **Rebuilding the map** from all scans (`marimapper_reconstruct` without `--report`) **overwrites
  `led_map_3d.csv`**. The rebuild doesn't come out exactly the same every time, so the report first says how many
  LEDs a rebuild would have compared with the current map; only rebuild when that is more. Back the folder up
  first (copy `maridata\tractor` to `maridata\tractor_backup_<date>`).

### 8. Use the map

Open the app, *Choose map file...* the `led_map_3d.csv`, then stand it upright, choose the viewpoint and, on the
tractor, a mirror plane: see [Looking at a 3D map](../README.md#looking-at-a-3d-map) in the README. *LEDs missing
from the map* decides what the LEDs without a position do (off, or a pattern of their own).

---

## Part 2: the programs

### Firmware (`src/main.cpp`)

Runs on every module.

- Joins the strongest known WiFi network from `secrets.h` and also runs its own access point (same name as the
  module, page at `192.168.4.1`).
- **Web page** (`http://<name>.local/`): built-in effects, colour, brightness, speed, the module's **name** and
  **LED count**, and `/update` for firmware updates.
- Receives frames from the PC with WLED's realtime protocols: DDP on UDP port 4048 and the UDP notifier on 21324.
  It goes back to its own effect 2.5 s after the last frame.
- Answers a small part of WLED's JSON API (`/json`, `/json/info`, `/json/state`), enough for MariMapper's WLED
  backend.
- `/status` reports frames received, gaps, WiFi signal and uptime (what `watch.py` shows); `/config?name=&leds=`
  stores the name and LED count; `/set` the effect settings.
- Up to 1000 LEDs per module. LED colour order and *skip the boot light show* are stored on the module.

### The app (`scripts/gui.py`, or `XMasTractor.bat`)

The light show.

- **Two decks** (A and B), each with an effect, its settings (built from the effect's own options) and a preview.
- **DJ mixer**: the crossfader blends A and B (first and last 10% are only A or only B). *Take B live* slides it
  across by itself over the crossfade time.
- **Stream to the module** on/off, **Blackout**, **Touch mode** (big +/- buttons), **Power limit** (dims bright
  frames to a share of all white, like WLED's current limiter).
- **Phone remote**: the address under Blackout (`http://<laptop IP>:8080`) opens a touch page on any phone on the
  same WiFi: effects, settings, crossfade, blackout, brightness.
- **ESP32 module** panel: addresses, LEDs per module, brightness, LED colour order, skip the boot light show,
  LEDs in total + Apply.
- **Map** panel: choose the map file, the **3D map view** (turn, zoom, upright turn, viewpoint presets, mirror
  plane with pick mode), *Mirror left-right*, what LEDs missing from the map do and how bright they are.
- **Overlay** (middle panel, *Settings...*): one more effect drawn on top of the mix, on chosen LEDs only, for example a module (*or pick a module*). Those LEDs are its whole picture, and with a mirror plane both sides of the object show it. *See-through* lets the decks show where the overlay is dark. Any effect works; the flag, the stickman, fireworks and colour waves suit the tractor's bonnet.
- Games (Tetris, Pong) take their keys from the app window while their deck is live.

### The highlighter (`scripts/highlight.py`)

Lights chosen LEDs on the real object, shows what is missing from the map, and starts MariMapper.

- **Modules, LED split, 3D map**: read from the app's settings; change them here for this session.
- **Ranges by number**: `300-500,1600-1900,42`. Lit orange.
- **Near these LEDs**: area centres; every mapped LED within the **radius** (in LED spacings) of one, plus the
  unmapped runs that lie in that area. Type the numbers or click LEDs in the map view. Lit cyan, centres red in the
  map view.
- **Missing from the 3D map**, with *LEDs either side* and *only gaps of at least N in a row*: lit magenta.
- **Brightness**, *Show all other LEDs dimly*, *Send to the LEDs* (untick to stop sending).
- The **result** as ranges, and **Copy as MariMapper --range**.
- **Map view**: drag to turn, right-drag (or Shift+drag) to shift, scroll to zoom towards the mouse, click an LED
  to add or remove it as an area centre. *View* picks the starting angle (front, side, top), *Reset view* goes back
  to it, *flip left/right* and *flip up/down* mirror it. Every 50th LED is numbered; hovering shows the LED's
  number. The view, flips, angle, zoom and shift are remembered.
- **MariMapper** (bottom of the Highlight tab): the full command and **Start MariMapper on these LEDs** (see
  [step 6](#6-map-the-first-module-or-a-range-with-the-highlighter)).
- **MariMapper tab**: the camera list (tick the scanning ones, nicknames), a live **camera preview** (at the scan
  exposure it circles the light spots it sees), exposure, threshold, the option switches, the scan folder and other
  options. Everything is remembered in `scripts/highlight_state.json`.
- **Statistics**: mapped and missing in total and per module, the kinds of missing LEDs, the scan count, and the
  **longest gaps** list (double-click to add one to the ranges). See [step 7](#7-fill-the-gaps).
- The 3D map and the scans are read again whenever they change on disk.

### strip_length.py

Measures how long each string is and saves it to the module. See [step 4](#4-set-the-number-of-leds-per-module).
`--host <address>` skips the network scan.

### watch.py

`py scripts\watch.py`: shows what the module(s) received once a second (frames, LED updates, longest gap,
uptime, WiFi drops, network, channel and signal). Sends nothing, so it can run next to an effect. Use it when the
lights stutter: a long gap only on the module points at the WiFi, a gap on the PC side too points at the PC.

### The effects

Each runs in the app or on its own (`py scripts\snow.py`); `--help` lists its options, which work as command line
flags too. The full table with what each one does is in the [README](../README.md#effects): sweep, tree, boom,
collide, marquee, swords, pacman, logo, santa, tractor, police, lightbar, strobe, disco, rainbow, flag_hu, snow,
dvd, fireworks, waves, stickman, tetris, pong and music (which listens to whatever the PC plays).

### Helpers

| File | What it is |
|---|---|
| `config.py` | Default settings; your own go in `config_local.py` (git-ignored) |
| `cameras.py` | Lists the webcams in MariMapper's numbering, with their names (`py scripts\cameras.py` prints them) |
| `common.py` | Loading maps, the shared command line flags, sending frames to the modules, module names and LED splits |
| `shapes.py` | Shapes for drawing pictures per LED |
| `stick.py` | The dancing stick figure, shared by `stickman.py` and the music visualiser |
| `audio.py` | Listens to the PC's sound output for the music effects (Windows) |
| `remote.py` | The phone remote's web server, started by gui.py |
| `make_gallery.py` | Redraws `docs/gallery.png` from every effect, without sending anything |
| `flags.py` | Flag pictures for the flag effects |

### MariMapper (the fork in `C:\AgOpenGPS\marimapper-src`)

| Command | What it does |
|---|---|
| `marimapper wled --server <IP 1>,<IP 2>,... --device 2,3,4 --dir <folder>` | Scans. Several modules (one string, numbers continue) and several cameras (each its own view) at once |
| `  --range 300-500,1600-1900` | Only these LEDs |
| `  --near 42,1700 --radius 10` | The LEDs around these mapped LEDs |
| `  --exposure -9`, `--threshold 128` | Camera exposure (lower is darker) and detection threshold |
| `  --no_preview`, `--no_sound`, `--no_background_subtraction` | Turn off the placement preview, the end-of-scan sound, the "ignore lights that are always on" |
| `  --capture_only` | Only save the 2D scans, no live 3D map (build it later with `marimapper_reconstruct`) |
| `marimapper_reconstruct --dir <folder>` | Rebuilds `led_map_3d.csv` from all scans in the folder (overwrites it) |
| `marimapper_reconstruct --dir <folder> --report --led_count 2684 [--min_run 5]` | Says why each LED is missing, writes nothing |
| `marimapper_check_camera --device 2` | Shows what a camera sees, to check exposure and threshold |

---

## Troubleshooting

| Problem | Cause and fix |
|---|---|
| LEDs flicker during a scan | Two programs are sending. Close the app's output and any other script; the highlighter stops by itself when it starts MariMapper |
| MariMapper is slow to quit, says the 3D map was still being rebuilt | A rebuild after the last scan was still running. Nothing is lost: the scans are saved. Wait for *Reconstructed N / ...* next time, or check the result with `--report` |
| A camera sees nothing | Room too bright or exposure too high: look at it in the highlighter's preview at the scan exposure, then try a lower *Exposure* (e.g. `-10`) or a lower *Threshold* |
| A camera isn't in the list | Plug it in and press *Look again*. Two cameras of the same model are told apart by a #number and their nicknames |
| The preview says the camera doesn't open | Another program has it (MariMapper, a video call, the camera app): close that first |
| A new scan doesn't add anything / "low overlap" warning | It saw too few LEDs that are mapped already. Scan a range that includes more mapped LEDs (*LEDs either side* 3 or more, or a bigger range) |
| The same gap stays after many scans | Look at its kind in the statistics: *a* needs a new camera position, *b* a new angle, *c* the `--report` |
| A module can't be found by name | `.local` names need a moment after the module boots; or use its IP (strip_length.py lists it) |
| The LED numbers in the map are off by a block | A module's LED count is wrong, so every module after it is shifted. Measure it with strip_length.py |
