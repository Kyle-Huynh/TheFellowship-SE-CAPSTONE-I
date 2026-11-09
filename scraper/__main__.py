"""Entry point: ``python -m scraper`` polls or serves the local dashboard."""

from .runner import main

if __name__ == "__main__":
    raise SystemExit(main())
