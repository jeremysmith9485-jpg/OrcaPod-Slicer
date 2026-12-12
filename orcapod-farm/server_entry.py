"""Standalone Windows & desktop launcher entrypoint for OrcaPod."""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

if not getattr(sys, "frozen", False):
    _BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
    if str(_BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(_BACKEND_DIR))

import uvicorn  # noqa: E402

from app.main import create_app  # noqa: E402


def _resolve_exe_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _configure_logging(log_file: Path) -> None:
    handlers: list[logging.Handler] = [
        logging.FileHandler(log_file, encoding="utf-8"),
    ]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def _wait_and_open_browser(port: int, timeout_seconds: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    url = f"http://localhost:{port}"
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.25)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OrcaPod standalone server launcher.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8080, help="HTTP port (default: 8080)")
    parser.add_argument(
        "--portable",
        action="store_true",
        help="Store database, vault, and profiles inside ./data beside the executable.",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the OrcaPod web UI in the default browser on startup.",
    )
    args = parser.parse_args(argv)

    exe_dir = _resolve_exe_dir()
    if "ORCAPOD_DATA_DIR" not in os.environ:
        is_portable = args.portable or (exe_dir / "portable.flag").exists()
        if is_portable:
            data_dir = exe_dir / "data"
        elif os.name == "nt":
            local_app_data = os.environ.get("LOCALAPPDATA") or str(exe_dir)
            data_dir = Path(local_app_data) / "OrcaPod" / "data"
        else:
            xdg_data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
            data_dir = Path(xdg_data) / "OrcaPod" / "data"
        os.environ["ORCAPOD_DATA_DIR"] = str(data_dir)
    else:
        data_dir = Path(os.environ["ORCAPOD_DATA_DIR"])

    data_dir.mkdir(parents=True, exist_ok=True)
    _configure_logging(data_dir / "orcapod.log")

    logging.getLogger("orcapod.launcher").info(
        "Starting OrcaPod on http://%s:%d (data_dir=%s)",
        args.host,
        args.port,
        data_dir,
    )

    if not args.no_browser:
        threading.Thread(
            target=_wait_and_open_browser,
            args=(args.port,),
            daemon=True,
            name="orcapod-browser-opener",
        ).start()

    application = create_app()
    uvicorn.run(application, host=args.host, port=args.port, log_config=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
