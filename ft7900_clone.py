# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 KB3LYB
# Subclasses CHIRP's TYT TH-9800 driver (GPL-2.0-or-later).
"""CHIRP driver for the counterfeit Yaesu "FT-7900" running TYT TH-9800 firmware.

Its channel EEPROM uses the TH-9800 layout, but the radio transmits from the
repeater-shift field (rptmod + offset), not from tx_freq: channel 3 stored
tx_freq == rx_freq with rptmod "+", and it transmitted on rx + 0.6 MHz.
The stock TH-9800 driver derives duplex from tx_freq and never touches rptmod,
so it shows such channels as simplex and writes channels whose shift the radio
ignores. This driver reads and writes both fields.

There is no cable path into this radio: sync_in/sync_out refuse. Images come
from and go to the EEPROM through ft7900-eeprom.py. Load in CHIRP with:
    chirp --module /path/to/ft7900_clone.py /path/to/image.img
or Help > Developer Mode, then File > Load Module.
"""
from chirp import directory, errors
from chirp.drivers import th9800

RPTMOD = {"": 0, "-": 1, "+": 2}


@directory.register
class FT7900CloneRadio(th9800.TYTTH9800Radio):
    VENDOR = "Counterfeit"
    MODEL = "FT-7900 (TH-9800 fw)"

    @classmethod
    def match_model(cls, filedata, filename):
        # Only ever opened through the metadata ft7900-eeprom.py writes.
        return False

    def sync_in(self):
        raise errors.RadioError("No cable path: read with ft7900-eeprom.py")

    def sync_out(self):
        raise errors.RadioError("No cable path: write with ft7900-eeprom.py")

    def get_memory(self, number):
        mem = super().get_memory(number)
        if mem.empty:
            return mem
        _mem = self._memobj.memory[number - 1]
        rpt = int(_mem.rptmod)
        if rpt in (1, 2):
            mem.duplex = "-" if rpt == 1 else "+"
            mem.offset = int(_mem.offset) * 10
        return mem

    def set_memory(self, mem):
        super().set_memory(mem)  # writes rx/tx_freq and offset
        if mem.empty:
            return
        # "split" and "off" carry their TX in tx_freq; the shift field is off.
        self._memobj.memory[mem.number - 1].rptmod = RPTMOD.get(mem.duplex, 0)
