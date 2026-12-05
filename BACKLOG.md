# Backlog

## Set the WiFi network from the module itself

Today the networks a module joins are compiled in from `src/secrets.h`, so joining a new network (another
phone hotspot, a router at the show) means editing that file and reflashing every module over USB.

Wanted: set the WiFi name and password on the module, without a new build.

- A form on the module's web page (it already runs its own access point at 192.168.4.1, so a phone can always
  reach it) that stores one or more networks in NVS, next to the name and LED count.
- Keep `secrets.h` as the default list for a freshly flashed module; networks saved on the module come first.
- Possibly also Improv WiFi over USB serial (what install.wled.me uses), so a module can be set up from a browser.
- A way to forget the saved networks (button on the page, or the long press on BOOT).

## Faster MariMapper scans with a binary code

A scan lights one LED at a time, so 2684 LEDs take minutes even at ~3 LEDs a second, and every LED a camera
can't see costs a full timeout. Lighting LEDs in binary patterns (frame k lights every LED whose number has
bit k set, plus the inverse frames as a check) finds all of them in ~30 frames; LEDs too close together in the
picture would need a short one-by-one pass afterwards. Belongs in the MariMapper fork.
