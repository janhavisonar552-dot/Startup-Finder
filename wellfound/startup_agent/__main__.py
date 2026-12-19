"""Run the command-line tools with ``python -m startup_agent``."""

from __future__ import annotations

from . import configure_console
from .cli import main as cli_main


def main() -> int:
    configure_console()
    return cli_main()


if __name__ == "__main__":
    raise SystemExit(main())
