# Navigation

The car's navigation service (`jcinavi`) and the original NNG program run. The service
looks for a USB card reader `0424:4040`, the one inside the car's hub. QEMU's drive can
carry these numbers since patch 0032 (`vendorid`, `productid`; off by default).

| Card | What the original programs do |
| --- | --- |
| Any card in an ordinary reader | A normal USB stick; navigation stays off |
| A card without maps in the car's reader | Mounted on `/mnt/sd_nav`, NNG starts, answers `NOT_NAVI`, the page shows its warning, NAV opens the Compass with the position from the GPS model |
| Your own Mazda card | Not tried: we have none |

## Check

`check-navigation.py --qemu QEMU --kernel zImage --lab LAB --out DIR` runs the first two
rows. `--content FOLDER` takes the files of your own card instead and expects the program
to accept it. The card is copied; the original is never written.

## Limits

- The firmware has no maps, and maps need a licence made for the card and the car. This
  project has neither and does not make or bypass licences. So map drawing, routes, voice
  and the navigation HUD arrows from NNG are **not** shown to work here.
- Position is NMEA from the GPS model; gyro and wheel speed are not modelled.
