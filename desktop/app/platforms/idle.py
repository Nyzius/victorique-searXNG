"""Idle transitions from Wayland. No keyboard or mouse events are captured."""
import logging
import os
import time

log = logging.getLogger(__name__)
_since = None
_connected = False


def seconds():
    since = _since
    if not _connected:
        return None
    return 0.0 if since is None else max(0., time.monotonic() - since)


class IdleMonitor:
    def __init__(self, threshold=15):
        self.threshold = threshold
        self.display = None
        self.notifier = None
        self.globals = {}

    def start(self):
        global _connected
        if not os.environ.get("WAYLAND_DISPLAY"):
            return False
        try:
            from PySide6.QtCore import QSocketNotifier
            from pywayland.client import Display
            from pywayland.protocol.wayland import WlSeat
            from pywayland.protocol.ext_idle_notify_v1 import ExtIdleNotifierV1
            self.display = Display()
            self.display.connect()
            self.registry = self.display.get_registry()

            def bind(registry, idx, name, version):
                for interface in (WlSeat, ExtIdleNotifierV1):
                    if name == interface.name and name not in self.globals:
                        v = min(version, 2) if interface == ExtIdleNotifierV1 else 1
                        if interface == ExtIdleNotifierV1:
                            self.version = v
                        self.globals[name] = registry.bind(idx, interface, v)

            self.registry.dispatcher["global"] = bind
            self.display.roundtrip()
            manager = self.globals[ExtIdleNotifierV1.name]
            notify = manager.get_input_idle_notification if self.version >= 2 else manager.get_idle_notification
            self.idle = notify(int(self.threshold*1000), self.globals[WlSeat.name])
            self.idle.dispatcher["idled"] = self._idle
            self.idle.dispatcher["resumed"] = self._resume
            self.display.flush()
            self.notifier = QSocketNotifier(self.display.get_fd(), QSocketNotifier.Read)
            self.notifier.activated.connect(self._dispatch)
            _connected = True
            return True
        except Exception as exc:
            log.debug("Tempo ocioso não disponível: %s", exc)
            self.close()
            return False

    def _dispatch(self, *_):
        try:
            self.display.dispatch(block=True)
        except Exception:
            self.close()

    def _idle(self, *_):
        global _since
        _since = time.monotonic() - self.threshold

    def _resume(self, *_):
        global _since
        _since = None

    def close(self):
        global _connected, _since
        _connected, _since = False, None
        if self.notifier:
            self.notifier.setEnabled(False)
        if self.display:
            self.display.disconnect()
            self.display = None
