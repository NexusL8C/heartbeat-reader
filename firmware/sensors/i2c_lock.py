"""Per-bus I2C mutexes so multiple sensor threads safely share Raspberry Pi i2c-1."""

from __future__ import annotations

import threading
from typing import Dict

_global_lock = threading.Lock()
_bus_locks: Dict[int, threading.RLock] = {}


def get_i2c_bus_lock(bus_number: int) -> threading.RLock:
    with _global_lock:
        if bus_number not in _bus_locks:
            _bus_locks[bus_number] = threading.RLock()
        return _bus_locks[bus_number]
