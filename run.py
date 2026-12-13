import socket
import sys
import threading
import time
import webbrowser

import uvicorn

HOST, PORT = "127.0.0.1", 8000
URL = f"http://{HOST}:{PORT}"


def answers() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=0.3):
            return True
    except OSError:
        return False


def open_when_ready(timeout: float = 60) -> None:
    """Open the browser once the server answers (the first import of pandas and matplotlib takes seconds)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if answers():
            webbrowser.open(URL)
            return
        time.sleep(0.2)


if __name__ == "__main__":
    if answers():
        print(f"Something already answers on {URL}. Close it (or the other AutoSignal window) and run this again.")
        sys.exit(1)
    if "--no-browser" not in sys.argv:
        threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("autosignal.api:app", host=HOST, port=PORT)
