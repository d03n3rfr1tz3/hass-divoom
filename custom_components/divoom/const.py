from typing import Final
from homeassistant.const import Platform

PLATFORMS = [Platform.NOTIFY]
DOMAIN: Final = "divoom"

CONF_ADAPTER: Final = 'adapter'
CONF_DEVICE: Final = 'device'
CONF_DEVICE_TYPE: Final = 'device_type'
CONF_MEDIA_DIR: Final = 'media_directory'
CONF_MEDIA_DIR_DEFAULT: Final = "pixelart"
CONF_ESCAPE_PAYLOAD: Final = 'escape_payload'
CONF_SEND_DELAY: Final = 'send_delay'
CONF_SEND_DELAY_MAX: Final = 250