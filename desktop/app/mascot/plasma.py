"""Desktop Qt shared by macOS and Linux. KWin can feed window geometry on Plasma."""
import json
import os
import sys
import logging
from app.platforms import windows_state

from PySide6.QtCore import QObject, QPoint, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QCursor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QSystemTrayIcon
from PySide6.QtWebEngineWidgets import QWebEngineView

from app.mascot.desktop import DesktopMascot
from app.mascot.menu import MF_CHECKED, MF_GRAYED
from app.mascot.surfaces import WindowBox


def open_reference(request):
    """Only user gestures can leave the embedded browser."""
    import shutil
    from PySide6.QtCore import QProcess
    from PySide6.QtGui import QDesktopServices
    u=request.requestedUrl()
    if not request.isUserInitiated() or not u.isValid() or u.userInfo() or not u.host():
        return
    if u.scheme()!="https" and not (u.scheme()=="http" and u.host()=="127.0.0.1" and u.port()==8889):
        return
    exe=shutil.which("librewolf")
    if exe:
        started=QProcess.startDetached(exe,["--new-tab",bytes(u.toEncoded()).decode("ascii")])
        if isinstance(started,tuple):
            started=started[0]
        if started:
            return
    QDesktopServices.openUrl(u)


def enable_capture(view, url):
    """Always ask for one source per request. Wayland may also prompt via the portal."""
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWidgets import QInputDialog

    def choose(request):
        def trusted():
            origin = QUrl(url)
            current = view.url()
            return (origin.scheme() == current.scheme() == "http" and
                    current.host() == origin.host() == "127.0.0.1" and
                    current.port() == origin.port())

        if not trusted():
            request.cancel()
            return
        sources = {}
        for name, model, select in (("Tela", request.screensModel(), request.selectScreen),
                                    ("Janela", request.windowsModel(), request.selectWindow)):
            for row in range(model.rowCount()):
                index = model.index(row, 0)
                label = f"{name} {row + 1} · {index.data() or name}"
                sources[label] = (select, index)
        if sources:
            label, confirmed = QInputDialog.getItem(
                view, "Capturar uma imagem", "Escolha o que anexar ao chat",
                list(sources), 0, False)
            if confirmed and label in sources and trusted():
                select, index = sources[label]
                if index.isValid():
                    select(index)
                    return
        request.cancel()

    page = view.page()
    if hasattr(page, "desktopMediaRequested"):
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.ScreenCaptureEnabled, True)
        page.desktopMediaRequested.connect(choose)


class SpriteWindow:
    def __init__(self, dispatch, interval_ms):
        class Label(QLabel):
            def mousePressEvent(self, e):
                if e.button() == Qt.LeftButton:
                    dispatch("down", *e.position().toPoint().toTuple())
                elif e.button() == Qt.RightButton:
                    dispatch("rclick", *e.position().toPoint().toTuple())

            def mouseDoubleClickEvent(self, e):
                if e.button() == Qt.LeftButton:
                    dispatch("dblclick", *e.position().toPoint().toTuple())

            def mouseMoveEvent(self, e):
                dispatch("move", *e.position().toPoint().toTuple())

            def mouseReleaseEvent(self, e):
                if e.button() == Qt.LeftButton:
                    dispatch("up", *e.position().toPoint().toTuple())

            def leaveEvent(self, e):
                dispatch("leave")

        self.view = Label()
        self.view.setWindowTitle("Victorique · mascote")
        self.view.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                                 Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.view.setAttribute(Qt.WA_TranslucentBackground)
        self.view.setAttribute(Qt.WA_ShowWithoutActivating)
        self.view.setMouseTracking(True)
        self.timer = QTimer(self.view)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(lambda: dispatch("tick"))

    def start(self):
        self.timer.start()

    def close(self):
        self.timer.stop()
        self.view.close()

    @property
    def visible(self):
        return self.view.isVisible()

    def set_visible(self, value):
        self.view.setVisible(value)

    @property
    def hand_cursor(self):
        return self.view.cursor().shape() == Qt.PointingHandCursor

    @hand_cursor.setter
    def hand_cursor(self, enabled):
        self.view.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)

    def keep_on_top(self):
        if self.visible:
            self.view.raise_()

    def hide_cursor(self, hidden):
        self.view.setCursor(Qt.BlankCursor if hidden else Qt.ArrowCursor)

    def update(self, canvas, x, y):
        pixels = canvas.tobytes("raw", "RGBA")
        image = QImage(pixels, *canvas.size, QImage.Format_RGBA8888)
        pix = QPixmap.fromImage(image.copy())
        self.view.setPixmap(pix)
        self.view.setMask(pix.mask())
        self.view.setGeometry(x, y, *canvas.size)
        self.view.show()

    def popup_menu(self, items, x, y):
        menu = QMenu()
        for ident, text, flags in items:
            if not ident:
                menu.addSeparator()
                continue
            action = menu.addAction(text)
            action.setData(ident)
            action.setEnabled(not flags & MF_GRAYED)
            if flags & MF_CHECKED:
                action.setCheckable(True)
                action.setChecked(True)
        selected = menu.exec(QPoint(x, y))
        return selected.data() if selected else None


def area_at(x, y):
    screen = QApplication.screenAt(QPoint(x, y)) or QApplication.primaryScreen()
    g = screen.availableGeometry()
    return (g.x(), g.y(), g.x()+g.width(), g.y()+g.height()), 1.0


class Bridge(QObject):
    request = Signal(str, str)

    def __init__(self, main, url):
        super().__init__()
        self.main = main
        self.mini = QWebEngineView()
        self.mini.setWindowTitle("Victorique · conversa rápida")
        self.mini.resize(380, 540)
        self.mini.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.url = url
        self.request.connect(self.navigate)

    def open_chat(self):
        self.request.emit("", "")

    def open_conversation(self, value):
        self.request.emit("openConversation", json.dumps(value))

    def open_library(self):
        self.request.emit("openLibrary", "")

    def accept_case(self, event=None):
        self.request.emit("acceptCase", json.dumps(event or {}))

    @Slot(str, str)
    def navigate(self, method, arg):
        if self.main.isMinimized():
            self.main.showNormal()
        self.main.show()
        self.main.raise_()
        self.main.activateWindow()
        if method:
            self.main.page().runJavaScript(f"window.victoriqueDesktop?.{method}({arg})")
        self.mini.hide()

    def hide_mini_chat(self):
        self.mini.hide()

    def toggle_mini_chat(self, x, y):
        if self.mini.isVisible():
            self.mini.hide()
        else:
            if self.mini.url().isEmpty():
                self.mini.load(QUrl(self.url + "/ui/mini.html"))
            self.mini.move(x, y)
            self.mini.show()

    def quit(self):
        QApplication.quit()

    def windows(self, **kwargs):
        snap = windows_state.current
        if snap is not None:
            return list(snap.boxes)
        boxes = []
        for i, w in enumerate((self.mini, self.main), 1):
            if w.isVisible() and not w.isMinimized():
                g = w.frameGeometry()
                boxes.append(WindowBox(i, g.x(), g.y(), g.right()+1, g.bottom()+1,
                                       w.isMaximized() or w.isFullScreen()))
        return boxes


def run(url):
    from app.core.avatar_photo import window_icon
    qt = QApplication(["Victorique"])
    if sys.platform.startswith("linux") and os.getenv("ASSISTANT_IDLE", "1") != "0":
        from app.platforms.idle import IdleMonitor
        idle = IdleMonitor()
        if idle.start():
            qt.aboutToQuit.connect(idle.close)
    icon = window_icon()
    if icon:
        qt.setWindowIcon(QIcon(str(icon)))
    class Chat(QWebEngineView):
        def closeEvent(self, event):
            if (tray and tray.isVisible() and mascot and mascot.enabled
                    and mascot.prefs_loader().get("mascot_keep_on_close", True)):
                event.ignore()
                self.hide()
                return
            event.accept()
            qt.quit()

    tray = mascot = source = None
    main = Chat()
    main.setWindowTitle("Victorique")
    main.resize(1200, 820)
    if sys.platform.startswith("linux"):
        enable_capture(main, url)
    main.page().newWindowRequested.connect(open_reference)
    main.load(QUrl(url))
    main.show()
    bridge = Bridge(main, url)
    if qt.platformName() in ("xcb", "cocoa") and os.getenv("ASSISTANT_MASCOT", "1") != "0":
        if (sys.platform.startswith("linux") and os.getenv("ASSISTANT_KWIN", "1") != "0"
                and os.getenv("ASSISTANT_EXTERNAL_WINDOWS", "1") != "0"
                and "KDE" in os.getenv("XDG_CURRENT_DESKTOP", "").upper()):
            try:
                from app.platforms.kwin import KWinSource
                source = KWinSource()
                if source.start():
                    qt.aboutToQuit.connect(source.close)
                else:
                    source = None
            except Exception:
                logging.exception("KWin indisponível. Usando janelas da Victorique.")
        if (source is None and os.getenv("ASSISTANT_EXTERNAL_WINDOWS", "1") != "0"
                and (sys.platform == "darwin" or not os.getenv("WAYLAND_DISPLAY"))):
            from app.platforms.geometry import PollingSource
            source = PollingSource()
            source.start()
            qt.aboutToQuit.connect(source.close)
        if QSystemTrayIcon.isSystemTrayAvailable() and icon:
            tray = QSystemTrayIcon(qt.windowIcon(), qt)
            tray.setToolTip("Victorique")
            menu = QMenu()
            menu.addAction("Abrir conversa", bridge.open_chat)
            menu.addAction("Biblioteca", bridge.open_library)
            menu.addSeparator()
            menu.addAction("Encerrar Victorique", bridge.quit)
            tray.setContextMenu(menu)
            tray.activated.connect(lambda why: bridge.open_chat() if why == QSystemTrayIcon.Trigger else None)
            tray.show()
        mascot = DesktopMascot(bridge, window_factory=SpriteWindow, area_fn=area_at,
            cursor_fn=lambda: QCursor.pos().toTuple(), windows_fn=bridge.windows,
            window_box_fn=lambda hwnd: next((w for w in bridge.windows() if w.hwnd == hwnd), None),
            click_wait=qt.doubleClickInterval()/1000)
        mascot.start()
        qt.aboutToQuit.connect(mascot.stop)
    qt.exec()
