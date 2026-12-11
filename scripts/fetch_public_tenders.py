#!/usr/bin/env python
"""Read new public tender notices from the PPRA portal and ingest them.

    cd backend && uv run python ../scripts/fetch_public_tenders.py                 # latest notices
    cd backend && uv run python ../scripts/fetch_public_tenders.py --keyword "IT equipment" --limit 10

The same sync runs inside the application on a schedule when PPRA_SYNC_INTERVAL_MINUTES is set.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app.services import discovery_service  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keyword", action="append", help="listing keyword; repeat for several")
    parser.add_argument("--limit", type=int, help="maximum new notices to ingest")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    result = discovery_service.sync(keywords=args.keyword, limit=args.limit, force=True)
    print(f"added {result['added']} of {result['checked']} new notices; errors: {result['errors'] or 'none'}")
