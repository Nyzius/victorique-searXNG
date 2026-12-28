"""macOS Spotify transport. Only fixed commands are passed to AppleScript."""
import subprocess
from app.spotify.track import IDLE_TITLES, make

ACTIONS = {"pause":"pause", "resume":"play", "next":"next track",
           "previous":"previous track", "toggle":"playpause"}


def _script(command):
    code = ('if application "Spotify" is not running then return ""\n'
            'tell application "Spotify"\n' + command + '\nend tell')
    try:
        result = subprocess.run(["osascript", "-e", code], capture_output=True,
                                text=True, timeout=3)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def control(action):
    return _script(ACTIONS[action]+'\nreturn "ok"') == "ok"


def track():
    result = _script('return (player state as text) & linefeed & (name of current track) & '
                     'linefeed & (artist of current track) & linefeed & (album of current track)')
    values = result.splitlines()
    if len(values) < 2 or values[1].lower() in IDLE_TITLES:
        return None
    state, title, artist, album = (values + ["", ""])[:4]
    return make(title, artist, album, state == "playing", "macOS")
