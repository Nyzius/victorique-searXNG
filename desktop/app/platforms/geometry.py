"""Window bounds for non-KWin X11 and macOS. Never request screenshots or titles."""
import logging
import os
import sys
import threading

from app.mascot.surfaces import WindowBox
from app.platforms import windows_state

log = logging.getLogger(__name__)


class X11Source:
    def __init__(self):
        from Xlib.display import Display
        self.display = Display()
        self.root = self.display.screen().root
        self.atoms = {}

    def atom(self, name):
        if name not in self.atoms:
            self.atoms[name] = self.display.intern_atom(name)
        return self.atoms[name]

    def prop(self, window, name, fallback=()):
        result = window.get_full_property(self.atom(name), 0)
        return result.value if result is not None and len(result.value) else fallback

    def read(self):
        from Xlib import X, error
        order = self.prop(self.root, "_NET_CLIENT_LIST_STACKING")
        if not len(order):
            return None
        active = self.prop(self.root, "_NET_ACTIVE_WINDOW", (0,))[0]
        desktop = self.prop(self.root, "_NET_CURRENT_DESKTOP", (0,))[0]
        types = {self.atom("_NET_WM_WINDOW_TYPE_"+k) for k in ("NORMAL","DIALOG")}
        boxes, focus = [], None
        for wid in reversed(order[-256:]):
            try:
                w = self.display.create_resource_object("window", wid)
                if w.get_attributes().map_state != X.IsViewable:
                    continue
                if self.prop(w, "_NET_WM_DESKTOP", (desktop,))[0] not in (desktop, 0xffffffff):
                    continue
                kind = self.prop(w, "_NET_WM_WINDOW_TYPE")
                if len(kind) and not types.intersection(kind):
                    continue
                state = self.prop(w, "_NET_WM_STATE")
                if self.atom("_NET_WM_STATE_HIDDEN") in state:
                    continue
                full = self.atom("_NET_WM_STATE_FULLSCREEN") in state
                maximized = full or all(self.atom("_NET_WM_STATE_MAXIMIZED_"+d) in state
                                        for d in ("HORZ","VERT"))
                g = w.get_geometry()
                xy = self.root.translate_coords(w, 0, 0)
                left, right, top, bottom = self.prop(w, "_NET_FRAME_EXTENTS", (0,0,0,0))
                app = (w.get_wm_class() or ("", ""))[-1].lower()
                if wid == active:
                    own = self.prop(w, "_NET_WM_PID", (0,))[0] == os.getpid()
                    focus = {"process": app, "fullscreen": full, "own": own}
                boxes.append(WindowBox(int(wid), xy.x-left, xy.y-top, xy.x+g.width+right,
                                       xy.y+g.height+bottom, maximized, "spotify" if app=="spotify" else ""))
            except (error.XError, ValueError, AttributeError):
                continue  # Window closed or lost a property while enumerating.
        return windows_state.Snapshot(tuple(boxes), focus)

    def close(self):
        self.display.close()


def mac_snapshot(rows, bounds):
    boxes, focus = [], None
    for row in rows:
        if row.get("kCGWindowLayer") != 0 or not row.get("kCGWindowAlpha", 1):
            continue
        frame = row["kCGWindowBounds"]
        x, y, w, h = (round(frame[k]) for k in ("X","Y","Width","Height"))
        if w < 30 or h < 30:
            continue
        app = str(row.get("kCGWindowOwnerName", "")).lower()
        full = (x, y, w, h) in bounds
        if focus is None:
            focus = {"process": app, "fullscreen": full, "own": row.get("kCGWindowOwnerPID") == os.getpid()}
        boxes.append(WindowBox(int(row["kCGWindowNumber"]), x, y, x+w, y+h, full,
                               "spotify" if app == "spotify" else ""))
    return windows_state.Snapshot(tuple(boxes), focus)


class MacSource:
    def __init__(self):
        import Quartz
        self.q = Quartz

    def read(self):
        q = self.q
        flags = q.kCGWindowListOptionOnScreenOnly | q.kCGWindowListExcludeDesktopElements
        rows = q.CGWindowListCopyWindowInfo(flags, q.kCGNullWindowID)
        bounds = []
        for display in q.CGGetActiveDisplayList(32, None, None)[1]:
            r = q.CGDisplayBounds(display)
            bounds.append((r.origin.x,r.origin.y,r.size.width,r.size.height))
        return mac_snapshot(rows, bounds) if rows else None

    def close(self):
        pass


class PollingSource:
    def __init__(self):
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self.thread.start()

    def _loop(self):
        source = None
        try:
            source = MacSource() if sys.platform == "darwin" else X11Source()
            while not self.stop.is_set():
                snapshot = source.read()
                if self.stop.is_set():
                    break
                windows_state.current = snapshot
                self.stop.wait(.4)
        except Exception as exc:
            log.info("Geometria externa indisponível: %s", exc)
        finally:
            windows_state.current = None
            if source:
                source.close()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=1)
