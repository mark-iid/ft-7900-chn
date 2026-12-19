# ft-7900-chn

Program the counterfeit Yaesu "FT-7900" (label says **CHN**, no FCC ID, no
**F-7 CLONE** in the MHz power-on menu) with CHIRP.

These radios run TYT TH-9800 firmware and have no working cable path. Instead,
read and write the channel EEPROM (an FM24C512A next to the main MCU) in-circuit
with a CH341A programmer and a SOIC-8 clip, while the radio's MCU is held in reset.

| File | What it does |
|---|---|
| `ft7900-eeprom.py` | Reads/writes the EEPROM through a CH341A; converts dumps to CHIRP images |
| `ft7900_clone.py` | CHIRP add-on: the TH-9800 driver, fixed to read and write the repeater-shift field this radio transmits from |

## Requirements

- CH341A module with a pin header and 3.3 V / 5 V level jumpers, SOIC-8 clip, multimeter
- Python 3 with [CHIRP](https://www.chirpmyradio.com) and `pyusb` importable
- Linux (tested); Windows and macOS untested

```sh
python3 -m venv --system-site-packages .venv && . .venv/bin/activate
pip install pyusb
```

## Use

Hardware state for every read and write: radio **on**, MCU held in reset (header
pad RST to GND through 1 kΩ; the display goes blank), clip GND/SDA/SCL wired to
EEPROM pins 4/5/6, **VCC not wired**, programmer jumpers at the EEPROM's supply
voltage (5 V on the unit this was built on).

```sh
./ft7900-eeprom.py read                          # two matching reads -> backups/*.bin + .img
chirp --module ./ft7900_clone.py ft7900-*.img    # edit, Save As new.img
./ft7900-eeprom.py write new.img                 # preview changes
./ft7900-eeprom.py write new.img --yes           # backup, write changed blocks, verify
```

Remove the reset jumper afterwards; the radio restarts with the new channels.

**Back up the first read somewhere safe.** The EEPROM likely holds the radio's
factory alignment, and that dump is the only copy. The tool refuses to write a chip
without the `TH9800` model tag, never writes EEPROM 0x0000-0x00FF, and verifies
every write.

Built and tested on one radio. Measure your own unit before connecting anything.

## License

GPL-3.0-or-later. `ft7900_clone.py` subclasses CHIRP's TYT TH-9800 driver
(GPL-2.0-or-later).
