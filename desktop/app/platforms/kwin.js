// Read-only geometry for this session. Never send window titles or document names.
(function () {
    const target = "__DBUS_TARGET__";
    const owner = __OWNER_PID__;
    let previous = "";
    function visible(w) {
        if (!w || w.deleted || w.minimized || w.hidden || (!w.normalWindow && !w.dialog)) return false;
        const desk = workspace.currentDesktopForScreen ?
            workspace.currentDesktopForScreen(w.output) : workspace.currentDesktop;
        if (w.desktops && w.desktops.length && !w.desktops.includes(desk)) return false;
        if (w.activities && w.activities.length && !w.activities.includes(workspace.currentActivity)) return false;
        return true;
    }
    function app(w) {
        return String(w.resourceClass || "").toLowerCase().slice(0, 128);
    }
    function publish() {
        const focus = workspace.activeWindow;
        const fg = focus && visible(focus) ? {
            own: focus.pid === owner || app(focus) === "victorique", fullscreen: !!focus.fullScreen, process: app(focus)
        } : null;
        const rows = [];
        const stack = workspace.stackingOrder;
        for (let i = stack.length - 1; i >= 0 && rows.length < 256; --i) {
            const w = stack[i];
            if (!visible(w) || w.specialWindow || w.skipSwitcher && w.skipTaskbar) continue;
            const g = w.frameGeometry;
            const o = w.output && w.output.geometry;
            const maximized = !!w.fullScreen || !!(o && g.width >= o.width - 4 && g.height >= o.height - 100);
            rows.push([String(w.internalId), g.x, g.y, g.width, g.height, maximized,
                       /^(com\.spotify\.client|spotify)$/.test(app(w))]);
        }
        const data = JSON.stringify({rows, fg});
        if (previous === data) return;
        previous = data;
        callDBus(target, "/Victorique", "org.victorique.Geometry", "snapshot", data);
    }
    function connect(obj, names) {
        for (const name of names) {
            if (obj[name] && obj[name].connect) obj[name].connect(publish);
        }
    }
    function track(w) {
        if (!w || (!w.normalWindow && !w.dialog)) return;
        connect(w, ["frameGeometryChanged", "minimizedChanged", "fullScreenChanged",
                    "desktopsChanged", "activitiesChanged", "hiddenChanged"]);
    }
    for (const w of workspace.stackingOrder) track(w);
    workspace.windowAdded.connect(function(w) { track(w); publish(); });
    connect(workspace, ["windowRemoved", "windowActivated", "stackingOrderChanged",
                        "currentDesktopChanged", "currentActivityChanged", "screensChanged"]);
    publish();
})();
