#!/usr/bin/env python3
"""Root compatibility entrypoint for GitHub Actions daily workflow -> src/fetch_market_data.py."""

from src.fetch_market_data import main

if __name__ == "__main__":
    raise SystemExit(main())
