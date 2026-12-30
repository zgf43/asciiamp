"""Asks Windows which sound output is the default right now.

PortAudio reads the device list once, at start-up, so it cannot tell us when
the user plugs in headphones. This takes about a millisecond.
"""

from __future__ import annotations

import ctypes
import sys

from . import com

_ENUMERATOR = "BCDE0395-E52F-467C-8E3D-C4579291692E"  # CLSID_MMDeviceEnumerator
_IENUMERATOR = "A95664D2-9614-4F35-A746-DE8DB63617E6"  # IID_IMMDeviceEnumerator


def default_output() -> ctypes.c_void_p | None:
    """The default output (an IMMDevice, to be released), or None if there is none."""
    if sys.platform != "win32":
        return None
    try:
        enumerator = com.create(_ENUMERATOR, _IENUMERATOR)
    except OSError:
        return None
    device = ctypes.c_void_p()
    try:
        # GetDefaultAudioEndpoint(eRender, eMultimedia, &device)
        types = (ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
        failed = com.call(enumerator, 4, types, 0, 1, ctypes.addressof(device)) != 0
        return None if failed else device
    finally:
        com.release(enumerator)


def default_output_id() -> str | None:
    """An identifier for the default output, or None if there is none (or no Windows)."""
    device = default_output()
    if device is None:
        return None
    try:
        return com.take_string(device, 5)  # IMMDevice::GetId
    finally:
        com.release(device)
