"""Spotify via the session bus. Never activate a player to query its state."""
import asyncio
import logging
from app.spotify.track import IDLE_TITLES, make

log = logging.getLogger(__name__)
DEST = "org.mpris.MediaPlayer2.spotify"
PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
PROPS = "org.freedesktop.DBus.Properties"
METHODS = {"pause": "Pause", "resume": "Play", "toggle": "PlayPause", "next": "Next", "previous": "Previous"}
LOOP = ["None", "Playlist", "Track"]


def decode(props):
    meta = props.get("Metadata", {})
    title = str(meta.get("xesam:title") or "").strip()
    artist = meta.get("xesam:artist", [])
    artist = ", ".join(map(str, artist)) if isinstance(artist, list) else str(artist)
    track = None if title.lower() in IDLE_TITLES else make(
        title, artist, meta.get("xesam:album"), props.get("PlaybackStatus") == "Playing", "mpris")
    state = {"now": track.public() if track else None}
    if "Volume" in props:
        state["volume"] = round(props["Volume"]*100)
    if "Shuffle" in props:
        state["shuffle"] = props["Shuffle"]
    if props.get("LoopStatus") in LOOP:
        state["repeat"] = LOOP.index(props["LoopStatus"])
    return state


def change(action, args, state):
    if action == "volume":
        level = args["level"] if "level" in args else state["volume"] + args["delta"]
        return "Volume", "d", max(0, min(100, level))/100
    if action == "shuffle":
        value = args.get("on")
        return "Shuffle", "b", not state["shuffle"] if value is None else value
    if action == "repeat":
        mode = args.get("mode")
        return "LoopStatus", "s", LOOP[(state["repeat"]+1)%3 if mode is None else mode]
    raise ValueError("Ação de mídia inválida")


async def _request(action, args):
    from dbus_fast import Message, MessageFlag, MessageType, Variant
    from dbus_fast.aio import MessageBus
    from dbus_fast.unpack import unpack_variants
    bus = await MessageBus().connect()

    async def call(interface, member, signature="", body=None):
        msg = Message(destination=DEST, path=PATH, interface=interface, member=member,
                      signature=signature, body=body or [], flags=MessageFlag.NO_AUTOSTART)
        result = await bus.call(msg)
        if result.message_type == MessageType.ERROR:
            raise RuntimeError(result.error_name)
        return unpack_variants(result.body)

    async def read():
        return decode((await call(PROPS, "GetAll", "s", [PLAYER]))[0])

    try:
        if action in METHODS:
            await call(PLAYER, METHODS[action])
            return {"sent": True}
        state = await read()
        if action != "state":
            key, fmt, value = change(action, args, state)
            await call(PROPS, "Set", "ssv", [PLAYER, key, Variant(fmt, value)])
            return await read()
        return state
    finally:
        bus.disconnect()


async def request(action="state", args=None):
    try:
        return await asyncio.wait_for(_request(action, args or {}), timeout=2)
    except Exception as exc:
        log.debug("Spotify MPRIS indisponível: %s", exc)
        return None


def state():
    return asyncio.run(request())


def track():
    from app.spotify.track import Track
    data = (state() or {}).get("now")
    return Track(**data) if data else None
