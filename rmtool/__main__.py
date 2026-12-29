"""Allow ``python3 -m rmtool``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
