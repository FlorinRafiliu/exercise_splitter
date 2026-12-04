"""Start the app:  python -m app  [--port 8765] [--no-browser]"""

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

from .library import Library
from .server import serve
from .students import Students

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(description="Bac exam exercise splitter")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--data", type=Path, default=ROOT / "data", help="where the database is kept")
    args = ap.parse_args()

    lib = Library(args.data, default_library=ROOT / "samples")
    students = Students(lib)
    try:
        httpd = serve(lib, students, args.port)
    except OSError:
        url = f"http://127.0.0.1:{args.port}/"
        print(f"The app already seems to be running. Opening {url}")
        if not args.no_browser:
            webbrowser.open(url)
        sys.exit(0)

    url = f"http://127.0.0.1:{args.port}/"
    print(f"Bac Exercise Splitter is running at {url}")
    print("Keep this window open while you use the app. Close it to stop.")
    if not args.no_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
