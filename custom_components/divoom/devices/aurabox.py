"""Provides class Aurabox that encapsulates the Aurabox Bluetooth communication."""

import errno

from .divoom import Divoom, split_time

class Aurabox(Divoom):
    """Class Aurabox encapsulates the Aurabox Bluetooth communication."""
    maxframes = 12
    slots = 0
    autoport = 4

    def __init__(self, adapter=None, host=None, mac=None, port=1, escapePayload=True, logger=None):
        self.type = "Aurabox"
        self.screensize = 10
        self.chunksize = 182
        self.colorpalette = [
            [  0,   0,   0],
            [255,   0,   0],
            [  0, 255,   0],
            [255, 255,   0],
            [  0,   0, 255],
            [255,   0, 255],
            [  0, 255, 255],
            [255, 255, 255]
        ]
        if escapePayload == None: escapePayload = True
        Divoom.__init__(self, adapter, host, mac, port, escapePayload, logger)

    def send_ping(self, timeout=0.2):
        """Send a ping (actually it's requesting the alarm) to check connectivity"""
        if self.host != None: self.clear_input_buffer(0)
        return self.send_command(0x42, [], skipRead=False, timeout=timeout)

    def get_color(self, color):
        if color[0] <= 127: color[0] =   0
        if color[1] <= 127: color[1] =   0
        if color[2] <= 127: color[2] =   0
        if color[0] >= 128: color[0] = 255
        if color[1] >= 128: color[1] = 255
        if color[2] >= 128: color[2] = 255

        if color in self.colorpalette:
            return self.colorpalette.index(color)
        return -1

    def make_frame(self, frame):
        length = len(frame)
        return [frame, length]

    def make_framepart(self, lsum, index, framePart):
        header = []
        header += [0x00, 0x0A, 0x0A, 0x04] # Fixed header
        if index >= 0:
            header += index.to_bytes(1, byteorder='little')
        return header + framePart

    def process_frame(self, pixels, colors, colorCount, framesCount, time, needsFlags):
        result = []
        if framesCount > 1:
            delay = int(time / 100)
            if delay > 255: delay = 255
            result += delay.to_bytes(1, byteorder='little')
        for pixelset in self.chunks(pixels, 2):
            color1 = self.get_color(colors[pixelset[0]])
            color2 = self.get_color(colors[pixelset[1]])
            result += [((color2 if color2 >= 0 else 0) << 4) | (color1 if color1 >= 0 else 0)]
        return result

    def send_frames(self, frames, framesCount):
        result = None
        if framesCount > 1:
            """Sending as Animation"""
            index = 0
            for pair in frames:
                frame = self.make_framepart(pair[1], index, pair[0])
                result = self.send_command("set animation frame", frame, skipRead=True)
                if not result:
                    raise OSError(errno.ENOTCONN, "{0}: transfer truncated after {1} frames".format(self.type, index))
                index += 1

        elif framesCount == 1:
            """Sending as Image"""
            pair = frames[-1]
            frame = self.make_framepart(pair[1], -1, pair[0])
            result = self.send_command("set image", frame, skipRead=True)
            if not result:
                raise OSError(errno.ENOTCONN, "{0}: frame not sent".format(self.type))
        return result

    def show_alarm(self, number=None, time=None, weekdays=None, alarmMode=None, triggerMode=None, frequency=None, volume=None):
        """Show alarm tool on the Divoom device"""
        if alarmMode == None: alarmMode = 1
        if isinstance(alarmMode, str): alarmMode = int(alarmMode)

        args = []
        if time != None:
            args += bytes(split_time(time, 24 * 60)[:2])
        else:
            args += [0x00, 0x00]
        args += alarmMode.to_bytes(1, byteorder='big')
        args += (0xff if time != None else 0x00).to_bytes(1, byteorder='big')

        return self.send_command("set alarm", args)

    def send_brightness(self, value=None):
        """Send brightness to the Divoom device"""
        if value == None: return
        if isinstance(value, str): value = int(value)
        
        args = []
        if value >= 75:
            args += (210).to_bytes(1, byteorder='big')
        elif value >= 25:
            args += (63).to_bytes(1, byteorder='big')
        else:
            args += (0).to_bytes(1, byteorder='big')
        return self.send_command("set lightness", args, skipRead=True)

    def show_clock(self, clock=None, clock_id=None, twentyfour=None, weather=None, temp=None, calendar=None, color=None, hot=None):
        """Show clock on the Divoom device in the color"""
        if twentyfour == None: twentyfour = True

        args = [0x00]
        args += [0x01 if twentyfour == True or twentyfour == 1 else 0x00]
        if not color is None:
            args += self.convert_color(color)
        return self.send_command("set view", args)

    def show_countdown(self, value=None, countdown=None):
        self.unsupported("the countdown mode")

    def show_effects(self, number):
        """Show effects on the Divoom device"""
        if number == None: return
        if isinstance(number, str): number = int(number)

        args = []
        args += (4 + number).to_bytes(1, byteorder='big')
        return self.send_command("set view", args)

    def show_equalizer(self, number, audioMode=False, backgroundMode=False, streamMode=False):
        self.unsupported("the music equalizer mode")

    def send_keyboard(self, value=None):
        self.unsupported("changing the keyboard light")

    def show_light(self, color, brightness=None, power=None, effect=None):
        """Show light on the Divoom device in the color"""
        if isinstance(brightness, str): brightness = int(brightness)

        if brightness is not None:
            self.send_brightness(brightness)
        
        args = [0x02]
        result = self.send_command("set view", args)

        if color is not None:
            colorIndex = self.get_color(color)
            if colorIndex >= 0:
                self.send_command("set light color", colorIndex.to_bytes(1, byteorder='big'))
            else: self.logger.warning("{0}: this device does not support RGB values. please chose from one of the following colors: {1}".format(self.type, ', '.join(str(x) for x in self.colorpalette)))
        
        return result

    def show_lyrics(self, effect=None, background=None):
        self.unsupported("lyrics view")

    def show_noise(self, value=None):
        self.unsupported("the noise mode")

    def show_scoreboard(self, blue=None, red=None):
        self.unsupported("scoreboard view")

    def show_sleep(self, value=None, sleeptime=None, sleepmode=None, volume=None, color=None, brightness=None, frequency=None, volumes=None):
        """Show sleep mode on the Divoom device and optionally sets mode, time"""
        if sleeptime == None: sleeptime = 90
        if sleepmode == None: sleepmode = 0
        if isinstance(sleeptime, str): sleeptime = int(sleeptime)
        if isinstance(sleepmode, str): sleepmode = int(sleepmode)

        args = []
        args += sleeptime.to_bytes(1, byteorder='big')
        args += sleepmode.to_bytes(1, byteorder='big')
        args += (0xff if value == True or value == 1 else 0x00).to_bytes(1, byteorder='big')

        return self.send_command("set sleeptime", args)

    def show_temperature(self, value=None, color=None):
        """Show temperature on the Divoom device in the color"""
        number, unit = self._parse_temperature(value)
        if unit == None and number != None: unit = 1 if number == 1 else 0

        args = [0x01]
        result = self.send_command("set view", args)

        if unit is not None:
            self.send_command("set temp unit", [0x01 if unit == 1 else 0x00])

        return result

    def show_timer(self, value=None):
        self.unsupported("timer view")

    def show_visualization(self, number, color1=None, color2=None):
        """Show visualization on the Divoom device"""

        args = [0x03]
        args += number.to_bytes(1, byteorder='big')
        return self.send_command("set view", args)

    def send_weather(self, value=None, weather=None, unit=None):
        self.unsupported("weather info")
