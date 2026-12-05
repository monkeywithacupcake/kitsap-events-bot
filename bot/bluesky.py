"""Thin wrapper over the atproto SDK, with a dry-run mode that posts nothing."""
from __future__ import annotations

import io
import logging
from typing import Optional, Tuple

import requests

from bot.formatting import card_description
from bot.models import Event

log = logging.getLogger(__name__)

MAX_THUMB_BYTES = 950_000  # Bluesky's limit for link-card thumbnails is ~1 MB


class Poster:
    def __init__(self, handle: Optional[str], app_password: Optional[str], langs, dry_run: bool,
                 session: Optional[requests.Session] = None):
        self.dry_run = dry_run
        self.langs = langs
        self.session = session or requests.Session()
        self._n = 0
        self.client = None
        if not dry_run:
            if not handle or not app_password:
                raise RuntimeError("BSKY_HANDLE and BSKY_APP_PASSWORD must be set (or use --dry-run)")
            from atproto import Client
            self.client = Client()
            self.client.login(handle, app_password)
            log.info("Logged in to Bluesky as %s", handle)

    def announce(self, text: str, event: Event) -> Tuple[str, str]:
        if self.dry_run:
            return self._fake()
        from atproto import models
        external = models.AppBskyEmbedExternal.External(
            uri=event.source_url,
            title=event.title[:300],
            description=card_description(event),
            thumb=self._thumb(event.image_url),
        )
        resp = self.client.send_post(text=text, embed=models.AppBskyEmbedExternal.Main(external=external), langs=self.langs)
        return resp.uri, resp.cid

    def quote(self, text: str, uri: str, cid: str) -> Tuple[str, str]:
        if self.dry_run:
            return self._fake()
        from atproto import models
        embed = models.AppBskyEmbedRecord.Main(record=models.ComAtprotoRepoStrongRef.Main(uri=uri, cid=cid))
        resp = self.client.send_post(text=text, embed=embed, langs=self.langs)
        return resp.uri, resp.cid

    def _fake(self) -> Tuple[str, str]:
        self._n += 1
        return f"at://dry-run/app.bsky.feed.post/{self._n}", f"dry-run-cid-{self._n}"

    def _thumb(self, url: Optional[str]):
        """Upload the event image as the card thumbnail. Failures are non-fatal."""
        if not url:
            return None
        try:
            r = self.session.get(url, timeout=30)
            r.raise_for_status()
            data = r.content
            if len(data) > MAX_THUMB_BYTES or not r.headers.get("content-type", "").startswith("image/"):
                data = _shrink(data)
            if data is None:
                return None
            return self.client.upload_blob(data).blob
        except Exception as e:
            log.warning("Thumbnail skipped (%s): %s", url, e)
            return None


def _shrink(data: bytes) -> Optional[bytes]:
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img = img.convert("RGB")
    img.thumbnail((1200, 1200))
    for quality in (85, 75, 65, 50):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality, optimize=True)
        if buf.tell() <= MAX_THUMB_BYTES:
            return buf.getvalue()
    return None
