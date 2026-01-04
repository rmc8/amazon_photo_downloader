import asyncio
import logging
import os
from logging import getLogger
from pathlib import Path

import httpx
from amazon_photos import AmazonPhotos
from dotenv import load_dotenv

load_dotenv()
session_id = os.getenv("session-id")
ubid_acbjp = os.getenv("ubid-acbjp")
at_acbjp = os.getenv("at-acbjp")

if not session_id or not ubid_acbjp or not at_acbjp:
    raise ValueError("Missing environment variables")

logging.basicConfig(level=logging.INFO)
logger = getLogger(__name__)
this_dir = Path(__file__).parent
output_dir = this_dir / "output"
output_dir.mkdir(exist_ok=True)

# Force TLD to co.jp to avoid redirects
AmazonPhotos.determine_tld = lambda self, cookies: "co.jp"
# Skip heavy initialization to avoid 401/429 errors
AmazonPhotos.get_folders = lambda self: []
AmazonPhotos.load_db = lambda self, **kwargs: None

# Truly sequential with 2s delay to avoid 429 errors
_original_backoff = AmazonPhotos.async_backoff


async def _slow_backoff(self, fn, sem, *args, **kwargs):
    async with sem:  # Only 1 task sleeps + requests at a time
        await asyncio.sleep(2.0)

        # Mock semaphore for the inner call to avoid double-locking
        class MockSem:
            async def __aenter__(self):
                return None

            async def __aexit__(self, *args):
                pass

        return await _original_backoff(self, fn, MockSem(), *args, **kwargs)


AmazonPhotos.async_backoff = _slow_backoff

ap = AmazonPhotos(
    cookies={
        "session-id": session_id,
        "ubid-acbjp": ubid_acbjp,
        "at-acbjp": at_acbjp,
    },
    tmp="tmp",
    dtype_backend="pyarrow",
    engine="pyarrow",
    # Correctly set max_connections to 1 using httpx.Limits
    limits=httpx.Limits(max_connections=1),
)

logger.info("Fetching photos...")
nodes = ap.photos()
logger.info(f"Found {len(nodes)} photos.")

if len(nodes) > 0:
    logger.info(f"Downloading photos to {output_dir} (1 parallel connection)...")
    # node_ids can be passed as a list or pandas Series
    # The library handles asyncio/httpx internally
    ap.download(node_ids=nodes.id, out=str(output_dir), max_connections=1)
    logger.info("Download completed!")
else:
    logger.info("No photos found to download.")
