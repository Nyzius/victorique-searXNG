"""Load one temporary Plasma 6 script and remove it when the app closes."""
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import ClassInfo, QObject, Slot
from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage

from app.mascot.surfaces import WindowBox
from app.platforms import windows_state

log = logging.getLogger(__name__)
PLUGIN = "victorique-session-geometry"
SERVICE = "org.kde.KWin"


def parse_snapshot(payload):
    data = json.loads(payload)
    boxes = []
    for uid, x, y, w, h, full, spotify in data["rows"][:256]:
        if w <= 0 or h <= 0 or max(abs(x), abs(y), w, h) > 200000:
            continue
        key = int.from_bytes(hashlib.blake2s(uid.encode(), digest_size=8).digest())
        boxes.append(WindowBox(key, round(x), round(y), round(x+w), round(y+h),
                               bool(full), "spotify" if spotify else ""))
    fg = data.get("fg")
    if fg:
        fg = {"process": str(fg["process"])[:128], "fullscreen": bool(fg["fullscreen"]),
              "own": bool(fg["own"])}
    return windows_state.Snapshot(tuple(boxes), fg, "KWin")


@ClassInfo(**{"D-Bus Interface": "org.victorique.Geometry"})
class KWinSource(QObject):
    def __init__(self):
        super().__init__()
        self.bus = QDBusConnection.sessionBus()
        self.scripting = QDBusInterface(SERVICE, "/Scripting", "org.kde.kwin.Scripting", self.bus)
        self.loaded = False
        self.file = None
        self.registered = False

    def start(self):
        if not self.scripting.isValid():
            return False
        if not self.bus.registerService("org.victorique.Desktop"):
            return False
        self.sender = self.bus.interface().serviceOwner(SERVICE).value()
        self.registered = self.bus.registerObject("/Victorique", self, QDBusConnection.ExportAllSlots)
        if not self.registered:
            self.bus.unregisterService("org.victorique.Desktop")
            return False
        try:
            script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
            script = script.replace("__DBUS_TARGET__", self.bus.baseService())
            script = script.replace("__OWNER_PID__", str(os.getpid()))
            with tempfile.NamedTemporaryFile(mode="w", dir=Path(__file__).parent,
                    prefix=".kwin-", suffix=".js", delete=False, encoding="utf-8") as f:
                self.file = Path(f.name)
                f.write(script)
            # Clear a stale script after a previous crash.
            self.scripting.call("unloadScript", PLUGIN)
            reply = self.scripting.call("loadScript", str(self.file), PLUGIN)
            if reply.type() == QDBusMessage.ErrorMessage or reply.arguments()[0] < 0:
                raise RuntimeError(reply.errorMessage() or "KWin não carregou o script")
            self.loaded = True
            path = f"/Scripting/Script{reply.arguments()[0]}"
            iface = QDBusInterface(SERVICE, path, "org.kde.kwin.Script", self.bus)
            response = iface.call("run")
            if response.type() == QDBusMessage.ErrorMessage:
                raise RuntimeError(response.errorMessage())
            return True
        except Exception as exc:
            log.warning("Integração opcional com o KWin indisponível: %s", exc)
            self.close()
            return False

    @Slot(str, QDBusMessage)
    def snapshot(self, payload, message):
        if message.service() != self.sender or len(payload) > 65536:
            return
        try:
            windows_state.current = parse_snapshot(payload)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            log.debug("Geometria inválida recebida do KWin")

    def close(self):
        if self.loaded:
            self.scripting.call("unloadScript", PLUGIN)
            self.loaded = False
        if self.registered:
            self.bus.unregisterObject("/Victorique")
            self.bus.unregisterService("org.victorique.Desktop")
            self.registered = False
        if self.file:
            self.file.unlink(missing_ok=True)
        windows_state.current = None
