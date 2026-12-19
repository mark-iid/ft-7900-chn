#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 KB3LYB
"""Read and write the counterfeit FT-7900's channel EEPROM (FM24C512A, I2C 0x50)
through a CH341A programmer, and convert it to/from CHIRP images.
Needs Python 3 with pyusb and the CHIRP library importable.

Hardware state for `read` and `write`: radio powered on, its MCU held in reset
(RST pad jumpered to GND), clip on the EEPROM with GND/SDA/SCL wired and VCC
NOT wired, programmer jumpers on 5 V, IMSProg closed.

  read                      two full reads; must match; saves backups/eeprom-*.bin
                            and a CHIRP image ft7900-*.img
  img BIN [OUT.img]         convert an EEPROM dump to a CHIRP image (offline)
  write IMG                 preview what IMG would change on the chip (reads it)
  write IMG --against BIN   preview against a dump file instead (offline)
  write IMG --yes           write only the changed 16-byte blocks, then verify

Layout: CHIRP's TH-9800 image is a 16-byte ident followed by EEPROM
0x0100-0xFFFF. EEPROM 0x0000-0x00FF is outside the image and never written.
"""
import argparse
import datetime
import os
import sys
import time

import usb.core
import usb.util
from chirp import chirp_common, memmap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ft7900_clone import FT7900CloneRadio  # noqa: E402

EE_SIZE = 0x10000
IMG_BASE = 0x100              # EEPROM address of image byte IDENT_LEN
IDENT_LEN = 16
IMG_LEN = FT7900CloneRadio._memsize
CHAN_LEN = 32
CHUNK = 16                    # IMSProg's CH341 transfer size; divides the 128-byte page
I2C_ADDR = 0x50
MODEL_AT = 0xFF08             # TYT model tag; CHIRP's driver checks the same bytes
MODEL_TAG = b"TH9800"
BACKUPS = os.path.join(HERE, "backups")

STREAM, STA, STO, OUT, IN, END, SET, MS = 0xAA, 0x74, 0x75, 0x80, 0xC0, 0x00, 0x60, 0x50


class CH341:
    """The command sequences IMSProg's ch34x_i2c.c sends, for a 2-byte-address 24Cxx."""

    def __init__(self):
        self.dev = usb.core.find(idVendor=0x1A86, idProduct=0x5512)
        if self.dev is None:
            sys.exit("CH341A (1a86:5512) not found: plugged in, jumper on I2C/SPI?")
        if self.dev.is_kernel_driver_active(0):
            self.dev.detach_kernel_driver(0)
        try:
            usb.util.claim_interface(self.dev, 0)
        except usb.core.USBError as e:
            sys.exit(f"cannot claim the programmer ({e}); close IMSProg and retry")
        self._tx([STREAM, SET | 1, END])  # 100 kHz

    def close(self):
        usb.util.release_interface(self.dev, 0)

    def _tx(self, cmd):
        self.dev.write(0x02, bytes(cmd), timeout=3000)

    def _addr(self, a):
        return [I2C_ADDR << 1, a >> 8, a & 0xFF]

    def read_block(self, a):
        d = I2C_ADDR << 1
        self._tx([STREAM, STA, OUT | 3, *self._addr(a), STA, OUT | 1, d | 1,
                  IN | (CHUNK - 1), IN, STO, END])
        data = bytes(self.dev.read(0x82, CHUNK + 4, timeout=3000))[:CHUNK]
        if len(data) != CHUNK:
            raise IOError(f"short read at 0x{a:04x}")
        return data

    def write_block(self, a, data):
        assert len(data) == CHUNK and a % CHUNK == 0
        self._tx([STREAM, STA, OUT | 3, *self._addr(a), OUT | CHUNK, *data, STO, END])
        self._tx([STREAM, MS | 10, END])  # chip write cycle is 5 ms max
        time.sleep(0.012)

    def read_all(self, label):
        out = bytearray()
        for a in range(0, EE_SIZE, CHUNK):
            out += self.read_block(a)
            if a % 0x1000 == 0:
                print(f"\r  {label}: {a * 100 // EE_SIZE:3d}%", end="", flush=True)
        print(f"\r  {label}: done")
        return bytes(out)


def read_stable(prog):
    """Two full reads that must agree; an all-FF chip means it did not answer."""
    a = prog.read_all("read 1/2")
    b = prog.read_all("read 2/2")
    if a != b:
        sys.exit("the two reads differ: is the RST jumper still on GND? nothing written")
    if a == b"\xff" * EE_SIZE:
        sys.exit("chip returned only FF (not answering): RST jumper on, clip seated?")
    return a


def check_model(ee, fatal):
    tag = ee[MODEL_AT:MODEL_AT + len(MODEL_TAG)]
    if tag == MODEL_TAG:
        return
    msg = (f"model tag at 0x{MODEL_AT:04x} is {tag!r}, not {MODEL_TAG!r}: this radio is "
           "not running the TH-9800 firmware this tool was built for")
    if fatal:
        sys.exit(msg + ". Nothing written.")
    print("WARNING: " + msg + ". Do not write images made from it.", file=sys.stderr)


def stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def save_backup(ee, tag):
    os.makedirs(BACKUPS, exist_ok=True)
    path = os.path.join(BACKUPS, f"eeprom-{tag}-{stamp()}.bin")
    with open(path, "wb") as f:
        f.write(ee)
    os.chmod(path, 0o444)
    return path


def ee_to_img(ee, out):
    image = b"TH9800".ljust(IDENT_LEN, b"\x00") + ee[IMG_BASE:]
    assert len(image) == IMG_LEN
    FT7900CloneRadio(memmap.MemoryMapBytes(image)).save(out)


def load_img(path):
    with open(path, "rb") as f:
        data, meta = chirp_common.CloneModeRadio._strip_metadata(f.read())
    want = (FT7900CloneRadio.VENDOR, FT7900CloneRadio.MODEL)
    if (meta.get("vendor"), meta.get("model")) != want:
        sys.exit(f"{path} was not saved by the FT-7900 clone driver (metadata "
                 f"{meta.get('vendor')!r}/{meta.get('model')!r}). Open it with "
                 f"`chirp --module {os.path.join(HERE, 'ft7900_clone.py')}` and save it again.")
    if len(data) != IMG_LEN:
        sys.exit(f"{path}: {len(data)} bytes of image data, expected {IMG_LEN}")
    return data


def changed_blocks(current, target):
    return [a for a in range(0, EE_SIZE, CHUNK) if current[a:a + CHUNK] != target[a:a + CHUNK]]


def describe(blocks):
    blank = FT7900CloneRadio(memmap.MemoryMapBytes(b"\x00" * IMG_LEN))
    hi = blank.get_features().memory_bounds[1]
    chan_end = IMG_BASE + hi * CHAN_LEN
    chans = sorted({(a - IMG_BASE) // CHAN_LEN + 1 for a in blocks if IMG_BASE <= a < chan_end})
    other = [a for a in blocks if not IMG_BASE <= a < chan_end]
    print(f"  {len(blocks)} block(s) of {CHUNK} bytes differ")
    if chans:
        print("  channel records:", " ".join(map(str, chans)))
    if other:
        print("  other blocks (settings / active-channel tables):",
              " ".join(f"0x{a:04x}" for a in other))


def cmd_read(_args):
    prog = CH341()
    try:
        ee = read_stable(prog)
    finally:
        prog.close()
    bak = save_backup(ee, "read")
    check_model(ee, fatal=False)
    img = os.path.join(HERE, f"ft7900-{stamp()}.img")
    ee_to_img(ee, img)
    print(f"EEPROM dump: {bak}\nCHIRP image: {img}")


def cmd_img(args):
    with open(args.bin, "rb") as f:
        ee = f.read()
    if len(ee) != EE_SIZE:
        sys.exit(f"{args.bin}: {len(ee)} bytes, expected {EE_SIZE}")
    check_model(ee, fatal=False)
    out = args.out or os.path.splitext(args.bin)[0] + ".img"
    ee_to_img(ee, out)
    print(f"CHIRP image: {out}")


def cmd_write(args):
    image = load_img(args.img)
    prog = None
    if args.against:
        with open(args.against, "rb") as f:
            current = f.read()
        if len(current) != EE_SIZE:
            sys.exit(f"{args.against}: {len(current)} bytes, expected {EE_SIZE}")
    else:
        prog = CH341()
        current = read_stable(prog)
    try:
        check_model(current, fatal=True)
        target = current[:IMG_BASE] + image[IDENT_LEN:]
        blocks = changed_blocks(current, target)
        describe(blocks)
        if not blocks:
            print("nothing to write")
            return
        if not args.yes or prog is None:
            print("preview only; rerun with --yes (and without --against) to write")
            return
        print(f"pre-write backup: {save_backup(current, 'prewrite')}")
        for i, a in enumerate(blocks, 1):
            prog.write_block(a, target[a:a + CHUNK])
            print(f"\r  writing {i}/{len(blocks)}", end="", flush=True)
        print()
        after = read_stable(prog)
        bad = changed_blocks(after, target)
        if bad:
            sys.exit(f"VERIFY FAILED at {len(bad)} block(s): "
                     + " ".join(f"0x{a:04x}" for a in bad[:16])
                     + "\nThe pre-write backup above restores the chip.")
        print(f"verified: chip matches {os.path.basename(args.img)}. Remove the RST jumper.")
    finally:
        if prog:
            prog.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("read").set_defaults(fn=cmd_read)
    s = sub.add_parser("img")
    s.add_argument("bin")
    s.add_argument("out", nargs="?")
    s.set_defaults(fn=cmd_img)
    s = sub.add_parser("write")
    s.add_argument("img")
    s.add_argument("--against", metavar="BIN")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_write)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
