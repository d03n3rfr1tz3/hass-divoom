"""Provides class Divoom that encapsulates the Divoom Bluetooth communication."""

import datetime, errno, itertools, logging, math, os, re, select, socket, threading, time
from PIL import Image, ImageDraw, ImageFont

from .marks import SLOT_START_MARK

MARQUEE_FONT = os.path.join(os.path.dirname(os.path.dirname(__file__)), "fonts", "divoom.ttf")
TEMPERATURE_PATTERN = re.compile(r"^\s*(-?\d+(?:[.,]\d+)?)?\s*°?\s*([CF])?\s*$", re.IGNORECASE)

def _sdp_rfcomm_channel(data):
    """Returns the first RFCOMM channel found in SDP attribute lists, or None."""
    def elements(data):
        index = 0
        while index < len(data):
            kind, size = data[index] >> 3, data[index] & 7
            index += 1
            if kind == 0: size = 0
            elif size < 5: size = 1 << size
            else:
                length = 1 << (size - 5)
                if index + length > len(data): raise ValueError
                size = int.from_bytes(data[index:index + length], "big")
                index += length
            if index + size > len(data): raise ValueError
            yield kind, data[index:index + size]
            index += size

    def search(data):
        items = list(elements(data))
        for number, (kind, value) in enumerate(items):
            # the protocol descriptor RFCOMM (uuid 0x0003) is followed by its channel as uint8
            if kind == 3 and value == b"\x00\x03" and number + 1 < len(items) and items[number + 1][0] == 1 and len(items[number + 1][1]) == 1:
                return items[number + 1][1][0]
            if kind == 6 or kind == 7:
                channel = search(value)
                if channel != None: return channel
        return None

    try:
        return search(bytes(data))
    except ValueError:
        return None

class DivoomUnsupportedError(Exception):
    """Raised when a device cannot do what a mode asks of it."""

    def __init__(self, device, feature):
        self.device = device
        self.feature = feature
        Exception.__init__(self, "{0}: {1}".format(device, feature))

class Divoom:
    """Class Divoom encapsulates the Divoom Bluetooth communication."""

    COMMANDS = {
        "set json": 0x01,
        "set radio": 0x05,
        "set volume": 0x08,
        "set playstate": 0x0a,
        "set playtrack": 0x12,
        "set game keydown": 0x17,
        "set date time": 0x18,
        "set game keyup": 0x21,
        "set keyboard": 0x23,
        "set hot": 0x26,
        "set temp type": 0x2b,
        "set time type": 0x2d,
        "set lightness": 0x32,
        "set sleeptime": 0x40,
        "set alarm": 0x43,
        "set image": 0x44,
        "set view": 0x45,
        "get view": 0x46,
        "set light color": 0x47,
        "set animation frame": 0x49,
        "set temp unit": 0x4c,
        "set memorial": 0x54,
        "set temp": 0x5f,
        "set radio frequency": 0x61,
        "set marquee frame": 0x6c,
        "set marquee": 0x6e,
        "set tool": 0x72,
        "set brightness": 0x74,
        "set marquee font": 0x7c,
        "set marquee text": 0x86,
        "set game keypress": 0x88,
        "set gif": 0x8b,
        "set game": 0xa0,
        "set design": 0xbd,
        "set user gif": 0x8c,
    }

    SOURCES = {
        "bluetooth": 0x00,
        "fm": 0x01,
        "linein": 0x02,
        "sdcard": 0x03,
        "usb": 0x07,
    }

    escapePayload = False
    marquee = False
    slots = 3 # design slots, Custom 1-3 in the app, the minis have none
    slotchunksize = 256
    background = None
    senddelay = 0
    lastsend = 0
    maxframes = 60
    adapter = None
    host = None
    mac = None
    port = 1
    autoport = None
    fallbackport = 1

    def __init__(self, adapter=None, host=None, mac=None, port=1, escapePayload=False, logger=None):
        self.socket = None
        self.socket_errno = 0
        self.message_buf = []
        self._proxy_tail = b""
        self.lock = threading.RLock()

        self.adapter = adapter if adapter else None
        self.host = host if host else None
        self.mac = mac
        self.port = port
        self.escapePayload = escapePayload

        if logger is None:
            logger = logging.getLogger(self.type)
        self.logger = logger

    # --- internals -------------------------------------------------------

    def unsupported(self, feature):
        """Refuse a feature this device does not have"""
        self.logger.warning("{0}: this device does not support {1}.".format(self.type, feature))
        raise DivoomUnsupportedError(self.type, feature)

    def unimplemented(self):
        """Refuse a feature that is not implemented for this device yet"""
        self.logger.warning("{0}: the implementation is missing.".format(self.type))
        raise DivoomUnsupportedError(self.type, "the implementation is missing")

    def __del__(self):
        self.disconnect()

    def __exit__(self, type, value, traceback):
        self.disconnect()

    def _parse_frequency(self, frequency):
        if frequency is not None:
            if isinstance(frequency, str):
                frequency = float(frequency)

            frequency = frequency * 10
            if frequency > 1000:
                return [int(frequency - 1000), int(frequency / 100)]
            else:
                return [int(frequency % 100), int(frequency / 100)]

        return [0x00, 0x00]

    def _parse_temperature(self, value):
        """Split "25°C" into the number 25.0 and the unit flag 1 (0 = °C, 1 = °F).
        Both parts are optional, an unparsable value gives (None, None)."""
        if value == None: return None, None
        if isinstance(value, bool): return float(value), None
        if isinstance(value, (int, float)): return float(value), None

        match = TEMPERATURE_PATTERN.match(str(value))
        if match == None: return None, None

        number, unit = match.groups()
        if number != None: number = float(number.replace(',', '.'))
        if unit != None: unit = 1 if unit.upper() == "F" else 0
        return number, unit

    # --- connection ------------------------------------------------------

    def connect(self, timeout=10):
        """Open a connection to the Divoom device."""
        if (self.socket == None):
            try:
                if (self.host == None):
                    sdp = None
                    port = self.port or self.autoport
                    if not port: sdp, port = self.discover_port(timeout)
                    try:
                        self.socket = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
                        self.socket.settimeout(timeout)
                        if (self.adapter != None): self.socket.bind((self.adapter, 0))
                        self.socket.connect((self.mac, port or self.fallbackport))
                        time.sleep(0.5)
                    finally:
                        if (sdp != None): sdp.close()
                else:
                    self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
                    self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
                    self.socket.settimeout(timeout)
                    self.socket.connect((self.host, 7777))

                self.socket.settimeout(3)
                self.socket_errno = 0
            except socket.error as error:
                self.socket_errno = error.errno or errno.ETIMEDOUT
                self.socket = None

        if (self.socket != None and self.host != None):
            time.sleep(0.5)
            conn = [0x69]
            conn += bytearray.fromhex(self.mac.replace(':', ''))
            port = self.port or self.autoport
            conn += [port] if port else [0x00, self.fallbackport]
            try:
                self.socket.sendall(bytes(conn))
            except socket.error as error:
                self.socket_errno = error.errno or errno.ETIMEDOUT
                self.socket = None

    def discover_port(self, timeout=10):
        """Looks up the RFCOMM channel of the serial port service via SDP. Returns the still open SDP socket and the channel."""
        sdp = None
        channel = None
        try:
            sdp = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
            sdp.settimeout(timeout)
            if (self.adapter != None): sdp.bind((self.adapter, 0))
            sdp.connect((self.mac, 1))

            # service search attribute request:
            # serial port uuid 0x1101
            # attribute 0x0004
            # continuation state
            data = b""
            continuation = b"\x00"
            for transaction in range(1, 17):
                params = bytes([0x35, 0x03, 0x19, 0x11, 0x01, 0xff, 0xff, 0x35, 0x03, 0x09, 0x00, 0x04]) + continuation
                sdp.sendall(bytes([0x06]) + transaction.to_bytes(2, "big") + len(params).to_bytes(2, "big") + params)

                response = sdp.recv(65535)
                if len(response) < 7 or response[0] != 0x07: break
                count = int.from_bytes(response[5:7], "big")
                data += response[7:7 + count]
                continuation = response[7 + count:]
                if not continuation or continuation[0] == 0: break

            channel = _sdp_rfcomm_channel(data)
        except socket.error as error:
            if (sdp != None): sdp.close()
            self.logger.warning("{0}: could not look up the port via SDP ({1}), using port {2}.".format(self.type, error, self.fallbackport))
            return None, None

        if channel == None:
            sdp.close()
            self.logger.warning("{0}: no port found via SDP, using port {1}.".format(self.type, self.fallbackport))
            return None, None

        self.logger.debug("{0}: found port {1} via SDP.".format(self.type, channel))
        return sdp, channel

    def disconnect(self):
        """Closes the connection to the Divoom device."""
        self.stop_background()
        if (self.socket == None): return

        try:
            if (self.host != None):
                conn = [0x96]
                conn += bytearray.fromhex(self.mac.replace(':', ''))
                self.socket.sendall(bytes(conn))

                while (response := self.socket.recv(1024)) and not response.endswith(b"\x96"): pass

            self.socket.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        finally:
            self.socket.close()
            self.socket = None
            self._proxy_tail = b""

    def reconnect(self, skipPing=None):
        """Reconnects the connection to the Divoom device, if needed. Returns False after giving up."""

        retries = 0
        while True:
            fresh = self.socket == None
            self.socket_errno = 0
            try:
                if fresh:
                    self.connect(10 if retries == 0 else 3)
                    if (self.host != None): time.sleep(0.5)

                if skipPing != True and not self.socket_errno:
                    if self.host == None:
                        self.send_ping(0.2)
                    else:
                        self._await_proxy_link(10 if fresh else 2)
            except socket.error as error:
                self.socket_errno = error.errno or errno.ETIMEDOUT

            if self.socket_errno == None or self.socket_errno <= 0:
                return True
            if retries >= 3:
                self.logger.error("{0}: giving up after {2} attempts (errno = {1}).".format(self.type, self.socket_errno, retries))
                return False

            retries += 1
            self.logger.warning("{0}: connection lost (errno = {1}). Trying to reconnect for the {2} time.".format(self.type, self.socket_errno, retries))

            self.disconnect()
            time.sleep(1 * retries)

    # --- sending ---------------------------------------------------------

    def send_raw(self, data, skipRead=None, timeout=0.2):
        """Send a raw command to the Divoom device, data[0] being the command and the rest its arguments."""
        if not data: return 0
        return self.send_command(command=data[0], args=list(data[1:]), skipRead=skipRead, timeout=timeout)

    def send_command(self, command, args=None, skipRead=None, timeout=0.2):
        """Send command with optional arguments"""
        if (self.socket == None): return 0

        if args is None:
            args = []
        if isinstance(command, str):
            command = self.COMMANDS[command]
        length = len(args)+3
        payload = []
        payload += length.to_bytes(2, byteorder='little')
        payload += [command]
        payload += args
        return self.send_payload(payload, skipRead=skipRead, timeout=timeout)

    def send_payload(self, payload, skipRead=None, timeout=0.2):
        """Send raw payload to the Divoom device. (Will be escaped, checksummed and messaged between 0x01 and 0x02.)"""
        if (self.socket == None): return 0

        result = 0
        request = self.make_message(payload)
        if self.senddelay > 0:
            wait = self.senddelay - (time.monotonic() - self.lastsend)
            if wait > 0: time.sleep(wait)
        ready = select.select([], [self.socket], [], 3)
        if ready[1]:
            try:
                if self.logger.isEnabledFor(logging.DEBUG):
                    self.logger.debug("{0} PAYLOAD OUT: {1}".format(self.type, ' '.join([hex(b) for b in request])))
                self.socket.sendall(bytes(request))
                self.lastsend = time.monotonic()
                result = len(request)
            except socket.error as error:
                self.socket_errno = error.errno
                raise
        else:
            self.socket_errno = 98
            self.logger.error("{0}: socket not writable, aborting".format(self.type))
            raise TimeoutError("{0}: socket not writable".format(self.type))

        if skipRead == False or (skipRead == None and self.logger.isEnabledFor(logging.DEBUG)):
            ready = select.select([self.socket], [], [], timeout)
            if ready[0]:
                try:
                    response = self._recv(1024)
                except socket.error as error:
                    self.socket_errno = error.errno
                    raise
                self.logger.debug("{0} PAYLOAD IN: {1}".format(self.type, ' '.join([hex(b) for b in response])))
                return response or result
    
        return result

    # --- receiving -------------------------------------------------------

    def _recv(self, size):
        data = self.socket.recv(size)
        if self.host:
            # A normal command (including a debug read) can consume half a
            # record. Remember only that prefix for the next pre-ping drain.
            try:
                _, self._proxy_tail = self._proxy_records(self._proxy_tail + data)
            except OSError:
                self._proxy_tail = b""
        return data

    def receive(self, num_bytes=1024, timeout=0.2):
        """Receive n bytes of data from the Divoom device and put it in the input buffer. Returns the number of bytes received."""
        if (self.socket == None): return 0

        ready = select.select([self.socket], [], [], timeout)
        if ready[0]:
            try:
                data = self._recv(num_bytes)
                self.message_buf += data
                return len(data)
            except socket.error as error:
                self.socket_errno = error.errno
        return 0

    def drop_message_buffer(self):
        """Drop all data currently in the message buffer."""
        self.message_buf = []

    def clear_input_buffer(self, timeout=0.2):
        """Read all input from Divoom device and remove from buffer. """
        while self.receive(timeout=timeout) > 0:
            self.drop_message_buffer()

    def clear_input_buffer_quick(self):
        """Quickly read most input from Divoom device and remove from buffer. """
        while self.receive(512) == 512:
            self.drop_message_buffer()

    def _await_mark(self, mark, timeout):
        """Wait for mark in the device's answers and drop the buffer up to it."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            buf = bytes(self.message_buf)
            at = buf.find(mark)
            if at >= 0:
                self.message_buf = list(buf[at + len(mark):])
                return True
            self.receive(timeout=0.1)
        return False

    def _proxy_ping_record(self, data):
        """Return (wire size, link status); size zero means the record is incomplete."""
        kind = data[0]
        if kind in (0x69, 0x96):
            return 1, kind
        if kind == 0x00:  # discovery: MAC, name length, name
            if len(data) < 8 or len(data) < 8 + data[7]:
                return 0, None
            return 8 + data[7], None
        if kind != 0x01:
            raise OSError(errno.EPROTO, "Unknown proxy record")

        if self.escapePayload:
            end = data.find(b"\x02", 1)
            if end < 0:
                # Even fully escaped, the 16-bit body plus checksum is bounded.
                if len(data) > 1 + 2 * (0xffff + 2):
                    raise OSError(errno.EPROTO, "Oversized Divoom reply frame")
                return 0, None
            body = re.sub(rb"\x03([\x04-\x06])", lambda m: bytes([m[1][0] - 3]), data[1:end])
            size = end + 1
        else:
            if len(data) < 3:
                return 0, None
            size = int.from_bytes(data[1:3], "little") + 4
            if len(data) < size:
                return 0, None
            body = data[1:size - 1]

        payload = body[:-2]
        if (len(payload) < 3 or int.from_bytes(payload[:2], "little") != len(payload)
                or data[size - 1] != 0x02):
            raise OSError(errno.EPROTO, "Invalid Divoom reply frame")
        if (sum(payload) & 0xffff) != int.from_bytes(body[-2:], "little"):
            return size, None
        return size, 0x01 if payload.startswith(self.ping_reply, 2) else None

    def _proxy_records(self, data):
        """Return the last link status and any unfinished wire record."""
        status = None
        while data:
            size, record_status = self._proxy_ping_record(data)
            if not size:
                break
            if record_status is not None:
                status = record_status
            data = data[size:]
        return status, data

    def _proxy_ping_status(self, reply, deadline, *, drain=False):
        status = None
        while True:
            last, reply = self._proxy_records(reply)
            self._proxy_tail = reply
            if last is not None:
                status = last
            remaining = 0 if deadline is None else deadline - time.monotonic()
            # At a record boundary, consume any already queued status (e.g. a
            # disconnect) before returning. Only block if we need more bytes.
            wait = 0 if not reply and (drain or status is not None) else remaining
            if remaining < 0 or not select.select([self.socket], [], [], wait)[0]:
                if drain and reply:
                    raise TimeoutError(errno.ETIMEDOUT, "Incomplete stale proxy record")
                return None if reply else status
            chunk = self.socket.recv(1024)
            if not chunk:
                raise ConnectionResetError(errno.ECONNRESET, "Proxy closed the connection")
            reply += chunk

    def _await_proxy_link(self, timeout):
        """A gateway can accept writes before it has a Bluetooth connection."""
        deadline = time.monotonic() + timeout
        while timeout > 0:
            reply = self.send_ping(timeout)
            if self.socket_errno:
                return
            if not isinstance(reply, bytes):
                break  # no reply, only the local write count
            status = self._proxy_ping_status(reply, deadline)
            if status == 0x96:
                self.socket_errno = 696  # the proxy has no Bluetooth link
                return
            if status == 0x01:
                return
            if status != 0x69:
                break
            time.sleep(min(0.5, max(0, deadline - time.monotonic())))
            timeout = deadline - time.monotonic()
        self.socket_errno = errno.ETIMEDOUT
    
    # --- encoding --------------------------------------------------------

    def animation_fits(self, frames):
        """Whether the frames fit the size and chunk index fields of make_framepart."""
        size = sum(pair[1] for pair in frames)
        wide = self.screensize == 32 # Pixoo-Max expects more
        return size < (1 << (32 if wide else 16)) and -(-size // self.chunksize) <= (1 << (16 if wide else 8))

    def checksum(self, payload):
        """Compute the payload checksum. Returned as list with LSB, MSB"""
        length = sum(payload)
        csum = []
        csum += length.to_bytes(4 if length >= 65535 else 2, byteorder='little') # Pixoo-Max expects more sometimes
        return csum

    def chunks(self, lst, n):
        """Yield successive n-sized chunks from lst."""
        for i in range(0, len(lst), n):
            yield lst[i:i + n]

    def convert_color(self, color):
        result = []
        result += color[0].to_bytes(1, byteorder='big')
        result += color[1].to_bytes(1, byteorder='big')
        result += color[2].to_bytes(1, byteorder='big')
        return result

    def encode_frames(self, decoded, needsFlags):
        """Encode (pixels, colors, colorCount, time) frames, thinned out evenly beyond maxframes
        or animation_fits. Kept frames last as long as the frames they replace."""
        count = len(decoded)
        result = []
        if needsFlags: # Pixoo-Max expects two empty frames with flags 0x05 and 0x06 at the start
            result.append(self.make_frame([0x00, 0x00, 0x05, 0x00, 0x00]))
            result.append(self.make_frame([0x00, 0x00, 0x06, 0x00, 0x00, 0x00]))

        frames = [self.make_frame(self.process_frame(pixels, colors, colorCount, count, time, needsFlags))
            for pixels, colors, colorCount, time in decoded]
        keep = min(count, self.maxframes)
        while keep > 1 and not self.animation_fits(result + [frames[i] for i in self.pick_frames(count, keep)]):
            keep -= 1 # the frame time does not affect the size, so the encoded frames can be checked as they are
        if keep == count: return [result + frames, count]

        self.logger.warning("{0}: animation has {1} frames, keeping {2}".format(self.type, count, keep))
        picks = self.pick_frames(count, keep) + [count]
        for start, end in zip(picks, picks[1:]):
            pixels, colors, colorCount, _ = decoded[start]
            time = min(0xffff, sum(frame[3] for frame in decoded[start:end]))
            result.append(self.make_frame(self.process_frame(pixels, colors, colorCount, keep, time, needsFlags)))
        return [result, keep]

    def send_frames(self, frames, framesCount):
        """Send encoded frames as image or animation"""
        result = None
        if framesCount > 1:
            """Sending as Animation"""
            frameParts = []
            framePartsSize = 0

            for pair in frames:
                frameParts += pair[0]
                framePartsSize += pair[1]

            index = 0
            for framePart in self.chunks(frameParts, self.chunksize):
                frame = self.make_framepart(framePartsSize, index, framePart)
                result = self.send_command("set animation frame", frame, skipRead=True)
                if not result:
                    raise OSError(errno.ENOTCONN, "{0}: transfer truncated after {1} chunks".format(self.type, index))
                index += 1

        elif framesCount == 1:
            """Sending as Image"""
            pair = frames[-1]
            frame = self.make_framepart(pair[1], -1, pair[0])
            result = self.send_command("set image", frame, skipRead=True)
            if not result:
                raise OSError(errno.ENOTCONN, "{0}: frame not sent".format(self.type))
        return result

    def escape_payload(self, payload):
        """Escaping is not needed anymore as some smarter guys found out"""
        if self.escapePayload == None or self.escapePayload == False:
            return payload
        
        """Escape the payload. It is not allowed to have occurrences of the codes
        0x01, 0x02 and 0x03. They must be escaped by a leading 0x03 followed by 0x04,
        0x05 or 0x06 respectively"""
        escpayload = []
        for payload_data in payload:
            escpayload += \
                [0x03, payload_data + 0x03] if payload_data in range(0x01, 0x04) else [payload_data]
        return escpayload

    def make_message(self, payload):
        """Make a complete message from the payload data. Add leading 0x01 and
        trailing check sum and 0x02 and escape the payload"""
        cs_payload = payload + self.checksum(payload)
        escaped_payload = self.escape_payload(cs_payload)
        return [0x01] + escaped_payload + [0x02]

    def make_frame(self, frame):
        length = len(frame) + 3
        header = [0xAA]
        header += length.to_bytes(2, byteorder='little')
        return [header + frame, length]

    def make_framepart(self, lsum, index, framePart):
        header = []
        if index >= 0:
            header += lsum.to_bytes(4 if self.screensize == 32 else 2, byteorder='little')  # Pixoo-Max expects more
            header += index.to_bytes(2 if self.screensize == 32 else 1, byteorder='little') # Pixoo-Max expects more
        else:
            header += [0x00, 0x0A, 0x0A, 0x04] # Fixed header on single frames
        return header + framePart

    def pick_frames(self, count, keep):
        """Indices of keep frames spread evenly over count frames."""
        return [i * count // keep for i in range(keep)]

    def process_image(self, image, time=None):
        with Image.open(image) as img:
            needsFlags = False
            frameSize = (self.screensize, self.screensize)
            if self.screensize == 32:
                if img.size[0] <= 16 and img.size[1] <= 16: # Pixoo-Max can handle 16x16 itself
                    frameSize = (16, 16)
                else: needsFlags = True
            decoded = self.decode_image(img, frameSize, time, needsFlags)

        return self.encode_frames(decoded, needsFlags)

    def decode_image(self, img, frameSize, time=None, needsFlags=False):
        """Decode each frame of img into (pixels, colors, colorCount, time), resized to frameSize"""
        decoded = []
        picture_frames = []
        needsResize = img.size[0] != frameSize[0] or img.size[1] != frameSize[1]

        try:
            while True:
                new_frame = Image.new('RGBA', img.size)
                new_frame.paste(img, (0, 0), img.convert('RGBA'))

                if needsResize:
                    new_frame = new_frame.resize(frameSize, Image.Resampling.NEAREST)

                duration = img.info['duration'] if 'duration' in img.info else None
                picture_frames.append([new_frame, duration])
                img.seek(img.tell() + 1)
        except EOFError:
            pass

        for pair in picture_frames:
            picture_frame = pair[0]
            picture_time = pair[1]

            colors = []
            palette_index = {}
            pixels = [None] * frameSize[0] * frameSize[1]
            pix = picture_frame.load()

            for pos in itertools.product(range(frameSize[1]), range(frameSize[0])):
                y, x = pos
                r, g, b, a = pix[x, y]
                color = [r, g, b] if a > 32 else [0, 0, 0]
                color_t = (r, g, b) if a > 32 else (0, 0, 0)
                color_index = palette_index.get(color_t)
                if color_index is None:
                    color_index = len(colors)
                    palette_index[color_t] = color_index
                    colors.append(color)
                pixels[x + frameSize[0] * y] = color_index

            if picture_time is None: picture_time = 0

            colorCount = len(colors)
            if not needsFlags and colorCount >= 256: colorCount = 0

            decoded.append((pixels, colors, colorCount, picture_time if time is None else time))

        return decoded
    
    def process_text(self, text, font, size=None, time=None, color1=None, color2=None, speed=None):
        if color1 is None or len(color1) < 3: color1 = self.invert_color(color2)
        if color2 is None or len(color2) < 3: color2 = [0x01, 0x01, 0x01]

        decoded = []
        picture_time = 50 if speed is None else int(1000 / speed)
        text_margin = 0 if size is None else int((self.screensize - size) / 2)
        text_speed_fast = int(math.ceil(self.screensize / 4))
        text_speed_medium = int(math.ceil(self.screensize / 8))
        text_speed_slow = int(math.ceil(self.screensize / 16))
        needsFlags = True if self.screensize == 32 else False
        frameSize = (self.screensize, self.screensize)
        fontSize = self.screensize - (text_margin * 2) if size is None else size

        if font is not None and 'divoom.ttf' in font: # font calculation is a bit off for divoom.ttf
            fontSize = int(math.ceil(fontSize * 1.2))
            text_margin = int((self.screensize - fontSize) / 2)

        self.logger.info("{0}: FONT: {1}".format(self.type, font))
        fnt = ImageFont.load_default(fontSize)
        try:
            if font is not None: fnt = ImageFont.truetype(font, fontSize)
        except OSError:
            pass
        
        font_width = 60
        with Image.new('RGBA', (self.screensize * 100, self.screensize)) as img_draw:
            drw = ImageDraw.Draw(img_draw)
            drw.fontmode = "1"
            txt = drw.textbbox((0, 0), text, font=fnt)
            font_width = txt[2]
        if font is not None and 'divoom.ttf' in font: # font calculation is a bit off for divoom.ttf
            font_width = int(math.ceil(font_width * 1.2))

        img_width = self.screensize + font_width + self.screensize + text_margin
        with Image.new('RGBA', (img_width, self.screensize), tuple(color2 + [0x00])) as img:
            drw = ImageDraw.Draw(img)
            drw.fontmode = "1"
            drw.text((self.screensize, text_margin), text, font=fnt, fill=tuple(color1 + [0xff]))

            text_speed = text_speed_slow
            framesCount = int(math.floor((img_width - self.screensize) / text_speed))
            if framesCount > self.maxframes: # frames are limited, therefore we need to do bigger jumps
                text_speed = text_speed_medium
                picture_time = int(picture_time * (text_speed_medium / text_speed_slow))
                framesCount = int(math.floor((img_width - self.screensize) / text_speed))
                if framesCount > self.maxframes: # frames are limited, therefore we need to do even bigger jumps
                    text_speed = text_speed_fast
                    picture_time = int(picture_time * (text_speed_fast / text_speed_medium))
                    framesCount = int(math.floor((img_width - self.screensize) / text_speed))

            pix = img.load()
            for offset in range(framesCount):
                colors = []
                palette_index = {}
                pixels = [None] * frameSize[0] * frameSize[1]

                for pos in itertools.product(range(frameSize[1]), range(frameSize[0])):
                    y, x = pos
                    r, g, b, a = pix[x + (offset * text_speed), y]
                    color = [r, g, b] if a > 32 else [0, 0, 0]
                    color_t = (r, g, b) if a > 32 else (0, 0, 0)
                    color_index = palette_index.get(color_t)
                    if color_index is None:
                        color_index = len(colors)
                        palette_index[color_t] = color_index
                        colors.append(color)
                    pixels[x + frameSize[0] * y] = color_index

                colorCount = len(colors)
                if not needsFlags and colorCount >= 256: colorCount = 0

                decoded.append((pixels, colors, colorCount, picture_time if time is None else time))
        
        return self.encode_frames(decoded, needsFlags)
    
    def process_frame(self, pixels, colors, colorCount, framesCount, time, needsFlags):
        timeCode = [0x00, 0x00]
        if framesCount > 1:
            timeCode = time.to_bytes(2, byteorder='little')
        
        paletteFlag = 0x00 # default palette flag.
        if needsFlags: paletteFlag = 0x03 # Pixoo-Max expects 0x03 flag. might indicate bigger palette size.

        result = []
        result += timeCode
        result += [paletteFlag]
        result += colorCount.to_bytes(2 if needsFlags else 1, byteorder='little')
        for color in colors:
            result += self.convert_color(color)
        result += self.process_pixels(pixels, colors)
        return result

    def process_pixels(self, pixels, colors):
        """Correctly transform each pixel information based on https://github.com/RomRider/node-divoom-timebox-evo/blob/master/PROTOCOL.md#pixel-string-pixel_data """
        bitsPerPixel = math.ceil(math.log(len(colors)) / math.log(2))
        if bitsPerPixel == 0:
            bitsPerPixel = 1

        mask = (1 << bitsPerPixel) - 1
        acc = 0
        nbits = 0
        result = bytearray()
        for pixel in pixels:
            acc |= (pixel & mask) << nbits
            nbits += bitsPerPixel
            while nbits >= 8:
                result.append(acc & 0xff)
                acc >>= 8
                nbits -= 8
        if nbits > 0:
            result.append(acc & 0xff)

        return list(result)

    # --- features --------------------------------------------------------

    ping_request = (0x46,)  # get view
    ping_reply = b"\x04\x46"

    def send_ping(self, timeout=0.2):
        """Send a query the device family answers to check connectivity."""
        if self.host and self.socket and (self._proxy_tail or select.select([self.socket], [], [], 0)[0]):
            # Drain whole records: discarding half a discovery announcement
            # would leave the next read starting in the middle of its name.
            deadline = time.monotonic() + timeout
            self._proxy_ping_status(self._proxy_tail, deadline if timeout else None, drain=True)
            timeout = max(0, deadline - time.monotonic())
        return self.send_command(self.ping_request[0], self.ping_request[1:], skipRead=False, timeout=timeout)
    
    def send_on(self):
        """Sets the display on of the Divoom device"""
        self.show_light(color=[0x01, 0x01, 0x01], brightness=100, power=True)
    
    def send_off(self):
        """Sets the display off of the Divoom device"""
        self.show_light(color=[0x01, 0x01, 0x01], brightness=0, power=False)

    def show_alarm(self, number=None, time=None, weekdays=None, alarmMode=None, triggerMode=None, frequency=None, volume=None):
        """Show alarm tool on the Divoom device"""
        if number == None: number = 0
        if volume == None: volume = 100
        if alarmMode == None: alarmMode = 0
        if triggerMode == None: triggerMode = 0
        if isinstance(number, str): number = int(number)
        if isinstance(volume, str): volume = int(volume)
        if isinstance(alarmMode, str): alarmMode = int(alarmMode)
        if isinstance(triggerMode, str): triggerMode = int(triggerMode)

        args = []
        args += number.to_bytes(1, byteorder='big')
        args += (0x01 if time != None else 0x00).to_bytes(1, byteorder='big')

        if time != None:
            args += int(time[0:2]).to_bytes(1, byteorder='big')
            args += int(time[3:5]).to_bytes(1, byteorder='big')
        else:
            args += [0x00, 0x00]
        if weekdays != None:
            weekbits = 0
            if 'sun' in weekdays: weekbits += 1
            if 'mon' in weekdays: weekbits += 2
            if 'tue' in weekdays: weekbits += 4
            if 'wed' in weekdays: weekbits += 8
            if 'thu' in weekdays: weekbits += 16
            if 'fri' in weekdays: weekbits += 32
            if 'sat' in weekdays: weekbits += 64
            args += weekbits.to_bytes(1, byteorder='big')
        else:
            args += [0x00]

        args += alarmMode.to_bytes(1, byteorder='big')
        args += triggerMode.to_bytes(1, byteorder='big')
        args += self._parse_frequency(frequency)
        args += volume.to_bytes(1, byteorder='big')
        return self.send_command("set alarm", args)

    def send_brightness(self, value=None):
        """Send brightness to the Divoom device"""
        if value == None: return
        if isinstance(value, str): value = int(value)
        
        args = []
        args += value.to_bytes(1, byteorder='big')
        return self.send_command("set brightness", args, skipRead=True)

    def show_clock(self, clock=None, clock_id=None, twentyfour=None, weather=None, temp=None, calendar=None, color=None, hot=None):
        """Show clock on the Divoom device in the color"""
        if clock == None: clock = 0
        if weather == None: weather = False
        if temp == None: temp = False
        if calendar == None: calendar = False
        if isinstance(clock, str): clock = int(clock)

        if twentyfour != None:
            args = [0x01 if twentyfour == True or twentyfour == 1 else 0x00]
            self.send_command("set time type", args, skipRead=True)

        args = [0x00]
        args += [0x01 if twentyfour == True or twentyfour == 1 else 0x00]
        if clock >= 0 and clock <= 15:
            args += clock.to_bytes(1, byteorder='big') # clock mode/style
            args += [0x01] # clock activated
        else:
            args += [0x00, 0x00] # clock mode/style = 0 and clock deactivated
        args += [0x01 if weather == True or weather == 1 else 0x00]
        args += [0x01 if temp == True or temp == 1 else 0x00]
        args += [0x01 if calendar == True or calendar == 1 else 0x00]
        if color is not None and len(color) == 3:
            args += self.convert_color(color)
        result = self.send_command("set view", args)

        if hot != None:
            args = [0x01 if hot == True or hot == 1 else 0x00]
            self.send_command("set hot", args, skipRead=True)
        return result

    def show_countdown(self, value=None, countdown=None):
        """Show countdown tool on the Divoom device"""
        if value == None: value = 1
        if isinstance(value, str): value = int(value)

        args = [0x03]
        args += (0x01 if value == True or value == 1 else 0x00).to_bytes(1, byteorder='big')
        if countdown != None:
            countdown = countdown[-5:] # the optional leading "hh:" is not used
            args += int(countdown[0:2]).to_bytes(1, byteorder='big')
            args += int(countdown[3:5]).to_bytes(1, byteorder='big')
        else:
            args += [0x00, 0x00]
        return self.send_command("set tool", args)

    def send_datetime(self, value=None):
        """Send date and time information to the Divoom device"""
        if value == None:
            clock = datetime.datetime.now()
        else:
            clock = datetime.datetime.fromisoformat(value)

        args = []
        args += int(clock.year % 100).to_bytes(1, byteorder='big')
        args += int(clock.year / 100).to_bytes(1, byteorder='big')
        args += clock.month.to_bytes(1, byteorder='big')
        args += clock.day.to_bytes(1, byteorder='big')
        args += clock.hour.to_bytes(1, byteorder='big')
        args += clock.minute.to_bytes(1, byteorder='big')
        args += clock.second.to_bytes(1, byteorder='big')
        args += (clock.isoweekday() % 7).to_bytes(1, byteorder='big')
        return self.send_command("set date time", args)

    def show_design(self, number=None):
        """Show design on the Divoom device"""
        args = [0x05]
        result = self.send_command("set view", args)

        if number != None: # additionally change design tab
            if isinstance(number, str): number = int(number)

            args = [0x17]
            args += number.to_bytes(1, byteorder='big')
            result = self.send_command("set design", args)
        return result

    def show_effects(self, number):
        """Show effects on the Divoom device"""
        if number == None: return
        if isinstance(number, str): number = int(number)

        args = [0x03]
        args += number.to_bytes(1, byteorder='big')
        return self.send_command("set view", args)

    def show_equalizer(self, number, audioMode=False, backgroundMode=False, streamMode=False):
        self.unimplemented()

    def show_game(self, value=None):
        """Show game on the Divoom device"""
        if isinstance(value, str): value = int(value)

        args = [0x00 if value == None else 0x01]
        args += (0 if value == None else value).to_bytes(1, byteorder='big')
        return self.send_command("set game", args)

    def send_gamecontrol(self, value=None):
        """Send game control to the Divoom device"""
        if value == None: value = 0
        if isinstance(value, str):
            if value == "go": value = 0
            elif value == "ok": value = 5
            elif value == "left": value = 1
            elif value == "right": value = 2
            elif value == "up": value = 3
            elif value == "down": value = 4
            else: return None

        result = None
        args = []
        if value == 0:
            result = self.send_command("set game keypress", args, skipRead=True)
        elif value > 0:
            args += value.to_bytes(1, byteorder='big')
            result = self.send_command("set game keydown", args, skipRead=True)
            time.sleep(0.1)
            result = self.send_command("set game keyup", args, skipRead=True)
        return result

    def show_image(self, file, time=None):
        """Show image or animation on the Divoom device"""
        frames, framesCount = self.process_image(file, time=time)
        return self.send_frames(frames, framesCount)

    def store_slot(self, files, number=None, time=None):
        """Store the images, one after another, as one animation in slot number (0-2).
        The display keeps slots across power cuts and shows one with show_design(number)."""
        if not self.slots:
            self.unsupported("storing animations in a slot")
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
        self.drop_message_buffer()
        result = self.send_command("set user gif", [0x00] + size + [number], skipRead=True)
        if not self._await_mark(SLOT_START_MARK, 1):
            self.logger.warning("{0}: no answer to the slot transfer, sending anyway".format(self.type))
        for index, part in enumerate(self.chunks(blob, self.slotchunksize)):
            result = self.send_command("set user gif", [0x01] + size + list(index.to_bytes(2, byteorder='little')) + part, skipRead=True)
            if not result:
                raise OSError(errno.ENOTCONN, "{0}: slot transfer truncated after {1} chunks".format(self.type, index))
        result = self.send_command("set user gif", [0x02], skipRead=True)
        self.logger.info("{0}: stored {1} images ({2} bytes) in slot {3}".format(self.type, len(files), len(blob), number))
        return result

    def send_keyboard(self, value=None):
        self.unimplemented()

    def show_light(self, color, brightness=None, power=None, effect=None):
        """Show light on the Divoom device in the color"""
        if power == None: power = True
        if brightness == None: brightness = 100
        if isinstance(brightness, str): brightness = int(brightness)
        if isinstance(effect, str): effect = int(effect)

        hasColor = color is not None and len(color) >= 3
        if effect == None: effect = 0 if hasColor else 1

        args = [0x01]
        if not hasColor:
            args += [0xFF, 0xFF, 0xFF]
        else:
            args += self.convert_color(color)
        args += brightness.to_bytes(1, byteorder='big')
        args += effect.to_bytes(1, byteorder='big')
        args += [0x01 if power == True or power == 1 else 0x00, 0x00, 0x00, 0x00]
        return self.send_command("set view", args)

    def show_lyrics(self, effect=None, background=None):
        self.unimplemented()

    def show_memorial(self, number=None, value=None, text=None, animate=True):
        """Show memorial tool on the Divoom device"""
        if number == None: number = 0
        if text == None: text = "Home Assistant"
        if isinstance(number, str): number = int(number)
        if not isinstance(text, str): text = str(text)

        args = []
        args += number.to_bytes(1, byteorder='big')
        args += (0x01 if value != None else 0x00).to_bytes(1, byteorder='big')

        if value != None:
            clock = datetime.datetime.fromisoformat(value)
            args += clock.month.to_bytes(1, byteorder='big')
            args += clock.day.to_bytes(1, byteorder='big')
            args += clock.hour.to_bytes(1, byteorder='big')
            args += clock.minute.to_bytes(1, byteorder='big')
        else:
            args += [0x00, 0x00, 0x00, 0x00]
        
        args += (0x01 if animate == True else 0x00).to_bytes(1, byteorder='big')
        for char in text[0:15].ljust(16, '\n').encode('utf-8'):
            args += (0x00 if char == 0x0a else char).to_bytes(2, byteorder='big')
        
        return self.send_command("set memorial", args)

    def show_noise(self, value=None):
        """Show noise tool on the Divoom device"""
        if value == None: value = 0
        if isinstance(value, str): value = int(value)

        args = [0x02]
        args += (0x01 if value == True or value == 1 else 0x02).to_bytes(1, byteorder='big')
        return self.send_command("set tool", args)

    def send_playstate(self, value=None):
        """Send play/pause state or a track change to the Divoom device"""
        if isinstance(value, str):
            if value == "previous": return self.send_playtrack(0)
            elif value == "next": return self.send_playtrack(1)
            elif value == "pause": value = False
            elif value == "play": value = True

        args = []
        args += (0x01 if value == True or value == 1 else 0x00).to_bytes(1, byteorder='big')
        return self.send_command("set playstate", args)

    def send_playtrack(self, value=None):
        """Send the previous or next track to the Divoom device"""
        args = []
        args += (0x01 if value == True or value == 1 else 0x00).to_bytes(1, byteorder='big')
        return self.send_command("set playtrack", args)

    def show_radio(self, value=None, frequency=None):
        """Show radio on the Divoom device, or switch to another audio source, and optionally changes to the given frequency"""
        if isinstance(value, str) and value in self.SOURCES:
            source = self.SOURCES[value]
        else:
            source = 0x01 if value == True or value == 1 else 0x00

        args = []
        args += source.to_bytes(1, byteorder='big')
        result = self.send_command("set radio", args)

        if source == self.SOURCES["fm"] and frequency != None:
            if isinstance(frequency, str): frequency = float(frequency)

            args = []
            args += self._parse_frequency(frequency)
            self.send_command("set radio frequency", args)
        return result

    def show_scoreboard(self, blue=None, red=None):
        self.unimplemented() # needs a decision, in which way the scoreboard can be accessed (set view or set tool)

    def show_sleep(self, value=None, sleeptime=None, sleepmode=None, volume=None, color=None, brightness=None, frequency=None, volumes=None):
        """Show sleep mode on the Divoom device and optionally sets mode, volume, time, color, frequency and brightness"""
        if sleeptime == None: sleeptime = 120
        if sleepmode == None: sleepmode = 0
        if volume == None: volume = 100
        if brightness == None: brightness = 100
        if isinstance(sleeptime, str): sleeptime = int(sleeptime)
        if isinstance(sleepmode, str): sleepmode = int(sleepmode)
        if isinstance(volume, str): volume = int(volume)
        if isinstance(brightness, str): brightness = int(brightness)

        args = []
        args += sleeptime.to_bytes(1, byteorder='big')
        args += sleepmode.to_bytes(1, byteorder='big')
        args += (0x01 if value == True or value == 1 else 0x00).to_bytes(1, byteorder='big')

        args += self._parse_frequency(frequency)
        args += volume.to_bytes(1, byteorder='big')

        if color is None or len(color) < 3:
            args += [0x00, 0x00, 0x00]
        else:
            args += self.convert_color(color)
        args += brightness.to_bytes(1, byteorder='big')

        return self.send_command("set sleeptime", args)

    def show_temperature(self, value=None, color=None):
        self.unsupported("the temperature mode")

    def show_text(self, text, font, size=None, time=None, color1=None, color2=None, speed=None, file=None):
        """Show scrolling text on the Divoom device. Without font and size,
        devices with marquee show it as their marquee."""
        if len(text) > 255:
            self.logger.warning("{0}: text has {1} characters, keeping 255".format(self.type, len(text)))
            text = text[:255]
        if speed is not None: speed = min(30, max(1, int(speed))) # notify skips the schema
        if self.marquee and font is None and size is None:
            return self.show_marquee(text, color1=color1, color2=color2, speed=speed, file=file, time=time)
        if file is not None:
            self.logger.warning("{0}: the classic text has no background file, ignoring it".format(self.type))
        frames, framesCount = self.process_text(text, font, size=size, time=time, color1=color1, color2=color2, speed=speed)
        return self.send_frames(frames, framesCount)

    def show_marquee(self, text, color1=None, color2=None, speed=None, file=None, time=None):
        """Show text as the marquee of the LED editor. The device draws and scrolls
        the text itself in color1, or inverted without it, over a background of color2
        or the frames of file, which keep streaming until stop_background."""
        self.stop_background()

        if color1 is not None and len(color1) < 3: color1 = None
        if color2 is None or len(color2) < 3: color2 = [0x00, 0x00, 0x00]
        if speed is None: speed = 15

        text = "".join(char if ord(char) <= 0xffff else " " for char in text) # one UTF-16 unit per char
        units = list(text.encode("utf-16-le"))
        fnt = ImageFont.truetype(MARQUEE_FONT, 16)
        count = len(text)

        decoded = [([0] * 256, [color2], 1, 0)]
        if file is not None:
            with Image.open(file) as img:
                decoded = self.decode_image(img, (16, 16), time)
        pixels, palette = self.marquee_palette([(framePixels, colors) for framePixels, colors, _, _ in decoded], color1)
        first = self.make_frame(self.process_frame(pixels[0], palette, 0, 2, 0x43, False))[0] # 0 colors means 256, framesCount 2 keeps the time
        frames = [(self.make_frame([0x43, 0x00, 0x01, 0x00] + framePixels)[0], max(60, frameTime) / 1000)
            for framePixels, (_, _, _, frameTime) in zip(pixels, decoded)] # flag 1 keeps the colors, only it shows the text

        self.send_command("set marquee", [0x01], skipRead=True)
        self.send_command("set marquee text", [0x00, speed], skipRead=True)

        result = self.send_background_frame(0, first)
        for offset in range(0, count + 1, 5): # a count divisible by 5 ends with an empty packet
            chars = range(offset, min(offset + 5, count))
            args = [count, offset, len(chars)]
            for index in chars:
                args += units[index * 2:index * 2 + 2] + self.process_glyph(text[index], fnt)
            self.send_command("set marquee font", args, skipRead=True)
        self.send_command("set marquee text", [0x01, count] + units, skipRead=True)

        if len(frames) == 1:
            self.send_background_frame(1, frames[0][0]) # the device shows the text from frame 1 on
        else:
            self.background = threading.Event()
            threading.Thread(target=self.stream_background, args=(self.background, frames), name="divoom background {0}".format(self.mac), daemon=True).start()
        return result

    def send_background_frame(self, index, frame):
        """Send one background frame of the marquee, the index counting up"""
        args = list(index.to_bytes(2, byteorder='little')) + list(len(frame).to_bytes(2, byteorder='little')) + frame
        result = self.send_command("set marquee frame", args, skipRead=True)
        if not result:
            raise OSError(errno.ENOTCONN, "{0}: frame not sent".format(self.type))
        return result

    def stream_background(self, stop, frames):
        """Send the frames in turn, each after the time of the one before, until stop is set.
        The first frame is already shown."""
        index = 0
        while not stop.wait(frames[index % len(frames)][1]):
            index += 1
            with self.lock:
                if stop.is_set(): return
                try:
                    self.send_background_frame(index & 0xffff, frames[index % len(frames)][0])
                except OSError as error:
                    self.logger.warning("{0}: background stopped: {1}".format(self.type, error))
                    return

    def stop_background(self):
        """Stop streaming the background of the marquee"""
        if self.background is not None:
            self.background.set()
            self.background = None

    def marquee_palette(self, frames, text=None):
        """Pixels of each (pixels, colors) frame over 256 colors that all frames share. The device
        draws the text over index i in the color at i + 127, which is text or the inverted color at i.
        So the background keeps 127 colors, quantized over all frames if there are more."""
        rgb = [tuple(frameColors[pixel][:3]) for framePixels, frameColors in frames for pixel in framePixels]
        colors = list(dict.fromkeys(rgb))
        if len(colors) > 127:
            with Image.new("RGB", (len(rgb), 1)) as img:
                img.putdata(rgb)
                with img.quantize(127, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) as quantized:
                    indices = list(quantized.tobytes())
                    palette = quantized.getpalette()[:3 * 127]
            colors = [tuple(palette[start:start + 3]) for start in range(0, len(palette), 3)]
        else:
            position = {color: index for index, color in enumerate(colors)}
            indices = [position[color] for color in rgb]
        rest = iter(indices)
        pixels = [[next(rest) for _ in framePixels] for framePixels, _ in frames]

        background = [list(color) for color in colors[:127]] + [[0x00, 0x00, 0x00]] * (127 - min(127, len(colors)))
        over = [list(text[:3]) if text is not None else self.invert_color(color) for color in background]
        return pixels, background + over + over[-1:] * 2

    def invert_color(self, color):
        """The inverse of color, white for none"""
        if color is None or len(color) < 3: return [0xff, 0xff, 0xff]
        return [0xff - value for value in color[:3]]

    def process_glyph(self, char, font):
        """Render char into a 16x16 cell, packed as 16 columns of LE16 with bit 0 at the top"""
        with Image.new("1", (16, 16)) as img:
            drw = ImageDraw.Draw(img)
            drw.fontmode = "1"
            drw.text((0, -1), char, font=font, fill=1)

            result = []
            pix = img.load()
            for x in range(16):
                column = sum(1 << y for y in range(16) if pix[x, y])
                result += column.to_bytes(2, byteorder='little')
        return result

    def show_timer(self, value=None):
        """Show timer tool on the Divoom device"""
        if value == None: value = 2
        if isinstance(value, str): value = int(value)

        args = [0x00]
        args += value.to_bytes(1, byteorder='big')
        return self.send_command("set tool", args)

    def show_signal(self, number, color1=None, color2=None):
        self.unsupported("the signal mode")

    def show_visualization(self, number, color1, color2):
        """Show visualization on the Divoom device"""
        if number == None: return
        if isinstance(number, str): number = int(number)

        args = [0x04]
        args += number.to_bytes(1, byteorder='big')
        return self.send_command("set view", args)

    def send_volume(self, value=None):
        """Send volume to the Divoom device"""
        if value == None: value = 0
        if isinstance(value, str): value = int(value)

        args = []
        args += int(value * 15 / 100).to_bytes(1, byteorder='big')
        return self.send_command("set volume", args, skipRead=True)

    def send_weather(self, value=None, weather=None, unit=None):
        """Send weather to the Divoom device"""
        number, parsedUnit = self._parse_temperature(value)
        if number == None: return
        if weather == None: weather = 0
        if isinstance(weather, str): weather = int(weather)
        
        if unit == None: unit = parsedUnit
        elif isinstance(unit, str): unit = self._parse_temperature(unit)[1]

        if unit == 1:
            number = (number - 32) * 5 / 9

        args = []
        args += int(round(number)).to_bytes(1, byteorder='big', signed=True)
        args += weather.to_bytes(1, byteorder='big')
        result = self.send_command("set temp", args)

        if unit != None:
            self.send_command("set temp type", [0x01 if unit == 1 else 0x00])
        return result

