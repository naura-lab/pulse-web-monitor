"""Allow `python -m pulse_monitor` and PyInstaller entrypoint execution."""

from pulse_monitor.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
