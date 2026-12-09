"""Legacy notify service for divoom devices."""
import logging, os, threading
from contextlib import contextmanager
import voluptuous as vol
from PIL import Image

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.loader import DATA_CUSTOM_COMPONENTS

from homeassistant.components.notify import (
    ATTR_DATA,
    PLATFORM_SCHEMA,
    BaseNotificationService
)

from homeassistant.const import CONF_HOST, CONF_MAC, CONF_PORT
from .const import CONF_ADAPTER, CONF_DEVICE_TYPE, CONF_MEDIA_DIR, CONF_MEDIA_DIR_DEFAULT, CONF_ESCAPE_PAYLOAD, CONF_SEND_DELAY, CONF_SEND_DELAY_MAX, DOMAIN  # pylint:disable=unused-import
from .devices.divoom import DivoomUnsupportedError

_LOGGER = logging.getLogger(__package__)

PARAM_MODE = 'mode'
PARAM_DISCONNECT_AFTER = 'disconnect_after'
PARAM_TEXT = 'text'
PARAM_VALUE = 'value'

PARAM_CLOCK = 'clock'
PARAM_CLOCK_ID = 'clock_id'
PARAM_TWENTYFOUR = 'twentyfour'
PARAM_WEATHER = 'weather'
PARAM_TEMP = 'temp'
PARAM_UNIT = 'unit'
PARAM_CALENDAR = 'calendar'
PARAM_HOT = 'hot'

PARAM_ALARMMODE = 'alarmmode'
PARAM_AUDIOMODE = 'audiomode'
PARAM_BACKGROUNDMODE = 'backgroundmode'
PARAM_STREAMMODE = 'streammode'
PARAM_TRIGGERMODE = 'triggermode'
PARAM_BRIGHTNESS = 'brightness'
PARAM_BACKGROUND_COLOR = 'background_color'
PARAM_FOREGROUND_COLOR = 'foreground_color'
PARAM_COLOR = 'color'
PARAM_COUNTDOWN = 'countdown'
PARAM_EFFECT = 'effect'
PARAM_FREQUENCY = 'frequency'
PARAM_NUMBER = 'number'
PARAM_WEEKDAY = 'weekday'
PARAM_VOLUME = 'volume'
PARAM_VOLUME1 = 'volume1'
PARAM_VOLUME2 = 'volume2'
PARAM_VOLUME3 = 'volume3'
PARAM_VOLUME4 = 'volume4'
PARAM_VOLUME5 = 'volume5'
PARAM_VOLUME6 = 'volume6'
PARAM_VOLUME7 = 'volume7'
PARAM_VOLUME8 = 'volume8'
PARAM_BACKGROUND = 'background'
PARAM_SIZE = 'size'
PARAM_SPEED = 'speed'

PARAM_SLEEPMODE = 'sleepmode'
PARAM_TIME = 'time'

PARAM_PLAYER1 = 'player1'
PARAM_PLAYER2 = 'player2'

PARAM_FILE = 'file'
PARAM_FONT = 'font'

PARAM_RAW = 'raw'

VALID_MODES = [
    'alarm',
    'brightness',
    'clock',
    'connect',
    'countdown',
    'datetime',
    'design',
    'disconnect',
    'effects',
    'equalizer',
    'game',
    'gamecontrol',
    'image',
    'keyboard',
    'light',
    'lyrics',
    'memorial',
    'noise',
    'off',
    'on',
    'playstate',
    'radio',
    'raw',
    'scoreboard',
    'signal',
    'sleep',
    'store',
    'temperature',
    'text',
    'timer',
    'visualization',
    'volume',
    'weather',
]

WEATHER_MODES = {
    'clear-night': 1, 
    'cloudy': 3, 
    'exceptional': 3, 
    'fog': 9, 
    'hail': 6, 
    'lightning': 5, 
    'lightning-rainy': 5, 
    'partlycloudy': 3, 
    'pouring': 6, 
    'rainy': 6, 
    'snowy': 8, 
    'snowy-rainy': 8, 
    'sunny': 1, 
    'windy': 3, 
    'windy-variant': 3
}

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Optional(CONF_ADAPTER): cv.string,
    vol.Optional(CONF_HOST): cv.string,
    vol.Required(CONF_MAC): cv.string,
    vol.Optional(CONF_PORT, default=1): cv.port,
    vol.Required(CONF_DEVICE_TYPE): cv.string,
    vol.Required(CONF_MEDIA_DIR, default=CONF_MEDIA_DIR_DEFAULT): cv.string,
    vol.Optional(CONF_ESCAPE_PAYLOAD, default=False): cv.boolean,
    vol.Optional(CONF_SEND_DELAY): vol.All(vol.Coerce(int), vol.Range(min=0, max=CONF_SEND_DELAY_MAX))
})

async def async_get_service(
    hass: HomeAssistant,
    config: ConfigType,
    discovery_info: DiscoveryInfoType | None = None,
):
    """Get the Divoom notification service."""
    
    adapter = None
    host = None
    mac = None
    port = 1
    device_type = "pixoo"
    media_directory = "pixelart"
    escape_payload = None
    send_delay = None

    if discovery_info is not None:
        if CONF_ADAPTER in discovery_info: adapter = discovery_info[CONF_ADAPTER]
        if CONF_HOST in discovery_info: host = discovery_info[CONF_HOST]
        if CONF_MAC in discovery_info: mac = discovery_info[CONF_MAC]
        if CONF_PORT in discovery_info: port = discovery_info[CONF_PORT]
        if CONF_DEVICE_TYPE in discovery_info: device_type = discovery_info[CONF_DEVICE_TYPE]
        if CONF_MEDIA_DIR in discovery_info: media_directory = hass.config.path(discovery_info[CONF_MEDIA_DIR])
        if CONF_ESCAPE_PAYLOAD in discovery_info: escape_payload = discovery_info[CONF_ESCAPE_PAYLOAD]
        if CONF_SEND_DELAY in discovery_info: send_delay = discovery_info[CONF_SEND_DELAY]
    else:
        ir.async_create_issue(
            hass,
            DOMAIN,
            "deprecated_yaml",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="deprecated_yaml",
            learn_more_url="https://github.com/d03n3rfr1tz3/hass-divoom#easy-configuration",
        )

    if config is not None:
        if CONF_ADAPTER in config: adapter = config[CONF_ADAPTER]
        if CONF_HOST in config: host = config[CONF_HOST]
        if CONF_MAC in config: mac = config[CONF_MAC]
        if CONF_PORT in config: port = config[CONF_PORT]
        if CONF_DEVICE_TYPE in config: device_type = config[CONF_DEVICE_TYPE]
        if CONF_MEDIA_DIR in config: media_directory = hass.config.path(config[CONF_MEDIA_DIR])
        if CONF_ESCAPE_PAYLOAD in config: escape_payload = config[CONF_ESCAPE_PAYLOAD]
        if CONF_SEND_DELAY in config: send_delay = config[CONF_SEND_DELAY]

    font_directory = hass.config.path(f"{DATA_CUSTOM_COMPONENTS}/{DOMAIN}/fonts/")
    notificationService = DivoomNotificationService(adapter, host, mac, port, device_type, media_directory, font_directory, escape_payload, send_delay)

    hass.data.setdefault(DOMAIN, {})
    domainConfig = hass.data.get(DOMAIN)
    domainConfig.setdefault('loaded', {})

    loadedServices = domainConfig.get('loaded')
    previous = loadedServices.get(mac)
    loadedServices[mac] = notificationService

    def _reconnect() -> None:
        with notificationService._lock:
            if previous is not None and previous is not notificationService:
                previous.disconnect()
            notificationService.connect()

    async def _connect() -> None:
        await hass.async_add_executor_job(_reconnect)

    hass.async_create_background_task(_connect(), f"divoom connect {mac}")

    return notificationService

class DivoomNotificationService(BaseNotificationService):
    """Implement the notification service for Divoom."""

    _deprecation_logged = False

    def __init__(self, adapter, host, mac, port, device_type, media_directory, font_directory, escape_payload, send_delay=None):
        assert mac is not None
        assert port is not None
        assert device_type is not None
        assert media_directory is not None
        assert font_directory is not None

        self._device = None
        self._media_directory = media_directory
        self._font_directory = font_directory
        self._lock = threading.RLock()

        if device_type == 'aurabox':
            from .devices.aurabox import Aurabox
            self._device = Aurabox(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'backpack':
            from .devices.backpack import Backpack
            self._device = Backpack(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'ditoo':
            from .devices.ditoo import Ditoo
            self._device = Ditoo(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'ditoomic':
            from .devices.ditoomic import DitooMic
            self._device = DitooMic(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'flowtoo':
            from .devices.flowtoo import FlowToo
            self._device = FlowToo(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'minitoo':
            from .devices.minitoo import MiniToo
            self._device = MiniToo(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'pixoo':
            from .devices.pixoo import Pixoo
            self._device = Pixoo(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'pixoomax':
            from .devices.pixoomax import PixooMax
            self._device = PixooMax(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'tiivoo2':
            from .devices.tiivoo2 import Tiivoo2
            self._device = Tiivoo2(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'timebox':
            from .devices.timebox import Timebox
            self._device = Timebox(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'timeboxmini':
            from .devices.timeboxmini import TimeboxMini
            self._device = TimeboxMini(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'timoo':
            from .devices.timoo import Timoo
            self._device = Timoo(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if device_type == 'tivoo':
            from .devices.tivoo import Tivoo
            self._device = Tivoo(adapter=adapter, host=host, mac=mac, port=port, escapePayload=escape_payload, logger=_LOGGER)
        
        if self._device is not None:
            self._device.lock = self._lock
        if self._device is not None and send_delay is not None:
            self._device.senddelay = send_delay / 1000

        if self._device is None:
            _LOGGER.error("device_type {0} does not exist, divoom will not work".format(device_type))
        elif not os.path.isdir(media_directory):
            _LOGGER.error("media_directory {0} does not exist, divoom may not work properly".format(media_directory))

    def __del__(self):
        if self._device is not None:
            self._device.disconnect()

    def __exit__(self, type, value, traceback):
        if self._device is not None:
            self._device.disconnect()

    def connect(self):
        with self._lock:
            if self._device is not None:
                self._device.connect()

    def disconnect(self):
        with self._lock:
            if self._device is not None:
                self._device.disconnect()

    def _resolve_colors(self, data):
        """Foreground and background color from the color list, overridden by
        the separate foreground and background params."""
        color = data.get(PARAM_COLOR)
        color1 = color[0] if color is not None and len(color) > 0 else None
        color2 = color[1] if color is not None and len(color) > 1 else None

        foreground = data.get(PARAM_FOREGROUND_COLOR)
        background = data.get(PARAM_BACKGROUND_COLOR)
        if foreground is not None: color1 = foreground
        if background is not None: color2 = background

        return color1, color2

    def _resolve_path(self, base_directory, filename):
        joined = os.path.join(base_directory, filename)
        real_base = os.path.realpath(base_directory)
        real_joined = os.path.realpath(joined)
        if os.path.commonpath([real_joined, real_base]) != real_base:
            return None
        return joined

    def send_message(self, message="", **kwargs):
        if not self._deprecation_logged:
            self._deprecation_logged = True
            _LOGGER.warning("notify.divoom_* is deprecated, use the divoom.* actions instead")

        if message == "" and kwargs.get(ATTR_DATA) is None:
            _LOGGER.error("Service call needs more information")
            return False

        data = kwargs.get(ATTR_DATA) or {}
        return self.call_mode(data.get(PARAM_MODE) or message, data, continue_on_error=True)

    def call_mode(self, mode, data, continue_on_error=False):
        """Execute a single mode. Shared by send_message() and the divoom.* services."""
        try:
            return self._call_mode(mode, data)
        except DivoomUnsupportedError:
            if not continue_on_error: raise
            return True # the device already logged the warning, the legacy path stays quiet

    @contextmanager
    def _mode_connection(self, mode, disconnect_after):
        # Keep cleanup inside the command's lock, even if HA cancels its caller.
        with self._lock:
            if disconnect_after and mode == "brightness" and self._device.background is not None:
                raise ValueError("disconnect_after would stop the animated text background")
            try:
                yield
            except OSError:
                disconnect_after = True
                raise
            finally:
                if disconnect_after:
                    self._device.disconnect()

    def _call_mode(self, mode, data):
        disconnect_after = data.get(PARAM_DISCONNECT_AFTER) is True and mode not in ("connect", "disconnect")
        with self._mode_connection(mode, disconnect_after):
            if mode != "brightness": self._device.stop_background()
            if mode != "connect" and mode != "disconnect":
                skipPing = True if mode == "gamecontrol" or mode == "raw" else False
                if not self._device.reconnect(skipPing=skipPing): return False

            if mode == "connect":
                self._device.connect()

            elif mode == "disconnect":
                self._device.disconnect()

            elif mode == 'on':
                self._device.send_on()

            elif mode == 'off':
                self._device.send_off()
        
            elif mode == "alarm":
                number = data.get(PARAM_NUMBER)
                time = data.get(PARAM_VALUE)
                weekdays = data.get(PARAM_WEEKDAY)
                alarm_mode = data.get(PARAM_ALARMMODE)
                trigger_mode = data.get(PARAM_TRIGGERMODE)
                frequency = data.get(PARAM_FREQUENCY)
                volume = data.get(PARAM_VOLUME)
                self._device.show_alarm(number=number, time=time, weekdays=weekdays, alarmMode=alarm_mode, triggerMode=trigger_mode, frequency=frequency, volume=volume)

            elif mode == "brightness":
                value = data.get(PARAM_BRIGHTNESS)
                if value is None: value = data.get(PARAM_NUMBER)
                if value is None: value = data.get(PARAM_VALUE)
                self._device.send_brightness(value=value)

            elif mode == "clock":
                clock = data.get(PARAM_CLOCK)
                clock_id = data.get(PARAM_CLOCK_ID)
                twentyfour = data.get(PARAM_TWENTYFOUR)
                weather = data.get(PARAM_WEATHER)
                temp = data.get(PARAM_TEMP)
                calendar = data.get(PARAM_CALENDAR)
                color = data.get(PARAM_COLOR)
                hot = data.get(PARAM_HOT)
                self._device.show_clock(clock=clock, clock_id=clock_id, twentyfour=twentyfour, weather=weather, temp=temp, calendar=calendar, color=color, hot=hot)

            elif mode == "countdown":
                value = data.get(PARAM_VALUE)
                countdown = data.get(PARAM_COUNTDOWN)
                self._device.show_countdown(value=value, countdown=countdown)

            elif mode == "datetime":
                value = data.get(PARAM_VALUE)
                self._device.send_datetime(value=value)

            elif mode == "design":
                number = data.get(PARAM_NUMBER)
                self._device.show_design(number=number)

            elif mode == "effects":
                number = data.get(PARAM_NUMBER)
                self._device.show_effects(number=number)

            elif mode == "equalizer":
                number = data.get(PARAM_NUMBER)
                audioMode = data.get(PARAM_AUDIOMODE)
                backgroundMode = data.get(PARAM_BACKGROUNDMODE)
                streamMode = data.get(PARAM_STREAMMODE)
                self._device.show_equalizer(number=number, audioMode=audioMode, backgroundMode=backgroundMode, streamMode=streamMode)

            elif mode == "game":
                value = data.get(PARAM_VALUE)
                self._device.show_game(value=value)

            elif mode == "gamecontrol":
                value = data.get(PARAM_VALUE)
                self._device.send_gamecontrol(value=value)

            elif mode == "image":
                image_file = data.get(PARAM_FILE)
                if image_file is None:
                    _LOGGER.error("Service call needs a file")
                    return False
                image_path = self._resolve_path(self._media_directory, image_file)
                if image_path is None:
                    _LOGGER.error("file '{0}' is outside of the configured media directory".format(image_file))
                    return False
                if not os.path.isfile(image_path):
                    _LOGGER.error("file '{0}' not found".format(image_file))
                    return False
                time = data.get(PARAM_TIME)
                self._device.show_image(image_path, time=time)

            elif mode == "keyboard":
                value = data.get(PARAM_VALUE)
                self._device.send_keyboard(value=value)

            elif mode == "light":
                brightness = data.get(PARAM_BRIGHTNESS)
                color = data.get(PARAM_COLOR)
                effect = data.get(PARAM_EFFECT)
                self._device.show_light(color=color, brightness=brightness, power=True, effect=effect)

            elif mode == "lyrics":
                effect = data.get(PARAM_EFFECT)
                background = data.get(PARAM_BACKGROUND)
                self._device.show_lyrics(effect=effect, background=background)

            elif mode == "memorial":
                number = data.get(PARAM_NUMBER)
                value = data.get(PARAM_VALUE)
                text = data.get(PARAM_TEXT)
                self._device.show_memorial(number=number, value=value, text=text, animate=True)

            elif mode == "noise":
                value = data.get(PARAM_VALUE)
                self._device.show_noise(value=value)

            elif mode == "playstate":
                value = data.get(PARAM_VALUE)
                self._device.send_playstate(value=value)

            elif mode == "radio":
                value = data.get(PARAM_VALUE)
                frequency = data.get(PARAM_FREQUENCY)
                self._device.show_radio(value=value, frequency=frequency)

            elif mode == "store":
                files = data.get(PARAM_FILE)
                if not files:
                    _LOGGER.error("Service call needs a file")
                    return False
                if isinstance(files, str): files = [files]
                paths = []
                for image_file in files:
                    image_path = self._resolve_path(self._media_directory, image_file)
                    if image_path is None:
                        _LOGGER.error("file '{0}' is outside of the configured media directory".format(image_file))
                        return False
                    if not os.path.isfile(image_path):
                        _LOGGER.error("file '{0}' not found".format(image_file))
                        return False
                    paths.append(image_path)
                number = data.get(PARAM_NUMBER)
                time = data.get(PARAM_TIME)
                self._device.store_slot(paths, number=number, time=time)

            elif mode == "raw":
                raw = data.get(PARAM_RAW)
                if not raw:
                    _LOGGER.error("Service call needs a raw command")
                    return False
                self._device.send_raw(raw)

            elif mode == "scoreboard":
                player1 = data.get(PARAM_PLAYER1)
                player2 = data.get(PARAM_PLAYER2)
                self._device.show_scoreboard(blue=player1, red=player2)

            elif mode == "signal":
                number = data.get(PARAM_NUMBER)
                color1, color2 = self._resolve_colors(data)
                self._device.show_signal(number=number, color1=color1, color2=color2)

            elif mode == "sleep":
                sleepvalue = data.get(PARAM_VALUE)
                sleeptime = data.get(PARAM_TIME)
                sleepmode = data.get(PARAM_SLEEPMODE)
                volume = data.get(PARAM_VOLUME)
                color = data.get(PARAM_COLOR)
                brightness = data.get(PARAM_BRIGHTNESS)
                frequency = data.get(PARAM_FREQUENCY)
                volumes = [data.get(param) for param in (PARAM_VOLUME1, PARAM_VOLUME2, PARAM_VOLUME3, PARAM_VOLUME4, PARAM_VOLUME5, PARAM_VOLUME6, PARAM_VOLUME7, PARAM_VOLUME8)]
                self._device.show_sleep(sleepvalue, sleeptime, sleepmode, volume, color, brightness, frequency, volumes)

            elif mode == "temperature":
                value = data.get(PARAM_TEMP) or data.get(PARAM_VALUE)
                color = data.get(PARAM_COLOR)
                self._device.show_temperature(value=value, color=color)

            elif mode == "text":
                text = data.get(PARAM_TEXT) or data.get(PARAM_VALUE)
                font_file = data.get(PARAM_FONT)
                font_path = None
                if font_file is not None:
                    font_path = self._resolve_path(self._font_directory, font_file)
                    if font_path is None:
                        _LOGGER.error("font '{0}' is outside of the configured font directory".format(font_file))
                        return False
                image_file = data.get(PARAM_FILE)
                image_path = None
                if image_file is not None:
                    image_path = self._resolve_path(self._media_directory, image_file)
                    if image_path is None:
                        _LOGGER.error("file '{0}' is outside of the configured media directory".format(image_file))
                        return False
                    if not os.path.isfile(image_path):
                        _LOGGER.error("file '{0}' not found".format(image_file))
                        return False
                size = data.get(PARAM_SIZE)
                if disconnect_after and image_path and self._device.marquee and font_path is None and size is None:
                    with Image.open(image_path) as background:
                        if getattr(background, "n_frames", 1) > 1:
                            raise ValueError("An animated text background needs an open connection; omit disconnect_after")
                time = data.get(PARAM_TIME)
                speed = data.get(PARAM_SPEED)
                color1, color2 = self._resolve_colors(data)
                self._device.show_text(text, font_path, size=size, time=time, color1=color1, color2=color2, speed=speed, file=image_path)

            elif mode == "timer":
                value = data.get(PARAM_VALUE)
                self._device.show_timer(value=value)

            elif mode == "visualization":
                number = data.get(PARAM_NUMBER)
                color1, color2 = self._resolve_colors(data)
                self._device.show_visualization(number=number, color1=color1, color2=color2)

            elif mode == "volume":
                value = data.get(PARAM_VOLUME) or data.get(PARAM_NUMBER) or data.get(PARAM_VALUE)
                self._device.send_volume(value=value)

            elif mode == "weather":
                value = data.get(PARAM_VALUE)
                unit = data.get(PARAM_UNIT)
                weather = data.get(PARAM_WEATHER)

                weathernum = None
                if isinstance(weather, int):
                    weathernum = weather
                elif isinstance(weather, float):
                    weathernum = round(weather)
                elif isinstance(weather, str):
                    weathernum = WEATHER_MODES.get(weather) or None

                self._device.send_weather(value=value, weather=weathernum, unit=unit)

            else:
                validModes = ""
                for validMode in VALID_MODES:
                    if len(validModes) > 0: validModes += ", "
                    validModes += "'{0}'".format(validMode)

                _LOGGER.error("Invalid mode '{0}'. Must be one of: {1}".format(mode, validModes))
                return False
        
            return True
