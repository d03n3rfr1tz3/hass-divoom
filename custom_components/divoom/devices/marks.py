"""Prefixes of the device answers a transfer waits for."""

REQUEST_MARK = b"\x04\x8b\x55" # device asks for the animation or one of its chunks
SLOT_START_MARK = b"\x04\xb1\x55" # device is ready for the slot's chunks
FILE_REQUEST_MARK = b"\x04\xbd\x55\x30" # device asks for the item's file
FILE_START_MARK = b"\x04\xbe\x55\x00" # device takes the file transfer
FILE_RESEND_MARK = b"\x04\xbe\x55" # device asks for a file chunk again
