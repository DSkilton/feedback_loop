"""Exercise the real scanner protocol using only a harmless local signature."""
import subprocess
import tempfile
import time
from pathlib import Path

from fastapi import HTTPException

from mvp.evidence import ClamAV

MARKER = b"FeedbackLoopSyntheticMarker42"


def expect_rejection(scanner, content, expected):
    try:
        scanner.scan(content)
    except HTTPException as error:
        if error.status_code != expected:
            raise RuntimeError(f"Expected HTTP {expected}, got {error.status_code}.") from error
    else:
        raise RuntimeError(f"Scanner accepted a sample that should return HTTP {expected}.")


def check(directory):
    socket = directory / "clamd.sock"
    database = directory / "signatures"
    database.mkdir()
    (database / "feedback.ndb").write_text(f"Feedback.Test.Marker:0:*:{MARKER.hex()}\n")
    config = directory / "clamd.conf"
    config.write_text(f"Foreground yes\nLocalSocket {socket}\nLocalSocketMode 0600\n"
                      f"DatabaseDirectory {database}\nTemporaryDirectory {directory}\nSelfCheck 0\n")
    scanner = ClamAV(str(socket))
    with subprocess.Popen(["/usr/sbin/clamd", "--config-file", str(config)]) as daemon:
        try:
            deadline = time.monotonic() + 20
            while not socket.is_socket():
                if daemon.poll() is not None:
                    raise RuntimeError(f"Local clamd exited during startup with code {daemon.returncode}.")
                if time.monotonic() >= deadline:
                    raise TimeoutError("Local clamd did not create its socket within 20 seconds.")
                time.sleep(0.1)
            scanner.scan(b"Synthetic learner submission. Boundary tests passed.")
            expect_rejection(scanner, b"Synthetic flagged sample: " + MARKER, 422)
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=10)
            except subprocess.TimeoutExpired:
                daemon.kill()
    expect_rejection(scanner, b"Synthetic sample during outage", 503)
    print("PASS. Local clamd accepted clean data, blocked the test marker and failed closed during outage.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check(Path(temp))
