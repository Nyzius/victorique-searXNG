"""Install advanced local speech components using the same checks as the app."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from run import _load_dotenv
    _load_dotenv()
    from app.voice.install import install_component

    previous = None

    def progress(message, received, total):
        nonlocal previous
        step = (message, 100 * received // total if total else None)
        if step != previous:
            print(message if not total else f"{message} · {step[1]}%", flush=True)
            previous = step

    install_component("essentials", progress)


if __name__ == "__main__":
    main()
