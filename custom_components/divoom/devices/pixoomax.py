"""Provides class PixooMax that encapsulates the Pixoo Max Bluetooth communication."""

import errno
from time import sleep

from .divoom import Divoom

class PixooMax(Divoom):
    """Class PixooMax encapsulates the Pixoo Max Bluetooth communication."""
    marquee = True

    def __init__(self, adapter=None, host=None, mac=None, port=1, escapePayload=False, logger=None):
        self.type = "PixooMax"
        self.screensize = 32
        self.chunksize = 200
        self.colorpalette = None
        if escapePayload == None: escapePayload = False
        Divoom.__init__(self, adapter, host, mac, port, escapePayload, logger)
    
    slots = 3
    slotchunksize = 256
    slotsenddelay = 0.02

    def store_slot(self, files, number=None, time=None):
        """Store the images, one after another, as one animation in slot number (0-2).
        The display keeps slots across power cuts and shows one with show_design(number)."""
        if number == None: number = 0
        if isinstance(number, str): number = int(number)
        if not 0 <= number < self.slots:
            raise ValueError("{0}: slot {1} is not between 0 and {2}".format(self.type, number, self.slots - 1))

        flags = [self.make_frame([0x00, 0x00, 0x05, 0x00, 0x00])[0], self.make_frame([0x00, 0x00, 0x06, 0x00, 0x00, 0x00])[0]]
        needsFlags = False
        blob = []
        for file in files:
            frames, _ = self.process_image(file, time=time)
            parts = [pair[0] for pair in frames]
            if parts[:2] == flags: # the flag frames go once at the start of the whole animation
                needsFlags = True
                parts = parts[2:]
            for part in parts: blob += part
        if needsFlags: blob = flags[0] + flags[1] + blob
        if not blob: return 0

        size = list(len(blob).to_bytes(4, byteorder='little'))
        senddelay = self.senddelay
        self.senddelay = max(senddelay, self.slotsenddelay) # the app's pace, a long transfer outruns the display otherwise
        try:
            result = self.send_command("set user gif", [0x00] + size + [number], skipRead=True)
            sleep(0.2)
            for index, part in enumerate(self.chunks(blob, self.slotchunksize)):
                result = self.send_command("set user gif", [0x01] + size + list(index.to_bytes(2, byteorder='little')) + part, skipRead=True)
                if not result:
                    raise OSError(errno.ENOTCONN, "{0}: slot transfer truncated after {1} chunks".format(self.type, index))
            result = self.send_command("set user gif", [0x02], skipRead=True)
        finally:
            self.senddelay = senddelay
        self.logger.info("{0}: stored {1} images ({2} bytes) in slot {3}".format(self.type, len(files), len(blob), number))
        return result

    def show_alarm(self, number=None, time=None, weekdays=None, alarmMode=None, triggerMode=None, frequency=None, volume=None):
        Divoom.show_alarm(self, number=number, time=time, weekdays=weekdays, alarmMode=0, triggerMode=0, frequency=0, volume=1)

    def show_equalizer(self, number, audioMode=False, backgroundMode=False, streamMode=False):
        self.unsupported("the music equalizer mode")

    def send_keyboard(self, value=None):
        self.unsupported("changing the keyboard light")

    def show_lyrics(self, effect=None, background=None):
        self.unsupported("lyrics view")

    def send_playstate(self, value=None):
        self.unsupported("sending the play/pause state")

    def show_radio(self, value=None, frequency=None):
        self.unsupported("showing the radio")

    def show_scoreboard(self, blue=None, red=None):
        """Show scoreboard on the Divoom device with specific score"""
        if blue == None: blue = 0
        if isinstance(blue, str): blue = int(blue)
        if red == None: red = 0
        if isinstance(red, str): red = int(red)

        args = [0x06, 0x00]
        args += red.to_bytes(2, byteorder='little')
        args += blue.to_bytes(2, byteorder='little')
        return self.send_command("set view", args)

    def send_volume(self, value=None):
        self.unsupported("sending the volume")
