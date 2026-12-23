"""Provides class PixooMax that encapsulates the Pixoo Max Bluetooth communication."""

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

    def show_alarm(self, number=None, time=None, weekdays=None, alarmMode=None, triggerMode=None, frequency=None, volume=None):
        Divoom.show_alarm(self, number=number, time=time, weekdays=weekdays, alarmMode=0, triggerMode=0, frequency=0, volume=0 if volume in (0, "0") else 1)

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
