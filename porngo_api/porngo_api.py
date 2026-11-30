"""
Copyright (C) 2025-2026 Johannes Habel
Licensed under LGPLv3

If you have not received a license with this library, see: https://www.gnu.org/licenses/lgpl-3.0.en.html
"""

import asyncio
import logging
import re
from functools import cached_property
from threading import Event
from urllib.parse import urljoin, urlsplit

from base_api import BaseCore, DownloadConfigRAW, configure_app_logging
from base_api.modules import errors
from base_api.modules.logger import get_logger
from base_api.modules.provider import prepare_download_config
from bs4 import BeautifulSoup, Tag

from .modules import errors as provider_errors

try:
    import lxml  # noqa: F401
except ImportError:
    parser = "html.parser"
else:
    parser = "lxml"


async def get_html_content(core: BaseCore, url: str) -> str:
    try:
        return await core.fetch_text(url)
    except errors.HTTPStatusError as error:
        if error.status_code == 404:
            raise provider_errors.NotFound(f"Server returned 404 for: {url}") from error
        raise provider_errors.NetworkError(str(error)) from error
    except errors.NetworkRequestError as error:
        raise provider_errors.NetworkError(str(error)) from error
    except errors.InvalidProxy as error:
        raise provider_errors.ProxyError(str(error)) from error
    except errors.BotProtectionDetected as error:
        raise provider_errors.BotDetection(str(error)) from error
    except errors.UnknownError as error:
        raise provider_errors.UnknownNetworkError(str(error)) from error


class _ThreadStopEvent(asyncio.Event):
    def __init__(self, event: Event):
        super().__init__()
        self._event = event

    def is_set(self) -> bool:
        return self._event.is_set()

    async def wait(self) -> bool:
        while not self.is_set():
            await asyncio.sleep(0.1)
        return True


class Video:
    def __init__(self, url: str, core: BaseCore):
        self.url = url
        self.resolved_url = url
        self.core = core
        self.logger = get_logger(__name__, self)
        self.html_content: str | None = None
        self.metadata_containers: list[Tag] = []
        self._metadata_rows: dict[str, Tag] = {}
        self._soup: BeautifulSoup | None = None

    async def init(self):
        if self._soup is not None:
            return self

        content = self.html_content or await get_html_content(self.core, self.url)
        soup = BeautifulSoup(content, parser)
        resolved_url = getattr(content, "url", self.url)
        if not urlsplit(resolved_url).path.startswith("/videos/") or soup.select_one("h1.headline__title") is None:
            raise provider_errors.NotFound(f"Video page not found: {self.url}")

        self.metadata_containers = soup.select(".video-links .video-links__row")
        for row in self.metadata_containers:
            if label := row.select_one(".video-links__title"):
                self._metadata_rows[label.get_text(strip=True).rstrip(":").casefold()] = row
        self.html_content = content
        self.resolved_url = resolved_url
        self._soup = soup
        return self

    @property
    def soup(self) -> BeautifulSoup:
        if self._soup is None:
            raise ValueError("Call init() before reading video metadata.")
        return self._soup

    def enable_logging(self, log_file=None, level=logging.ERROR, log_ip=None, log_port=None):
        configure_app_logging(__name__, log_file, level or logging.ERROR, log_ip, log_port)

    def _links(self, row_name: str) -> list[Tag]:
        row = self._metadata_rows.get(row_name)
        return row.select("a.video-links__link[href]") if row is not None else []

    @cached_property
    def title(self) -> str:
        return self.soup.select_one("h1.headline__title").get_text(strip=True)

    @cached_property
    def views(self) -> str | None:
        node = self.soup.select_one(".video-info__text")
        return node.get_text(strip=True) if node else None

    @cached_property
    def pornstars(self) -> list[str]:
        return [link["href"] for link in self._links("pornstars")]

    @cached_property
    def categories(self) -> list[str]:
        return [link.get_text(strip=True) for link in self._links("categories")]

    @cached_property
    def author(self) -> str | None:
        row = self._metadata_rows.get("added by")
        node = row.select_one(".video-links__list") if row else None
        return node.get_text(strip=True) if node else None

    @cached_property
    def thumbnail(self) -> str | None:
        node = self.soup.select_one('meta[property="og:image"][content]')
        content = node["content"].strip() if node else ""
        return urljoin(self.resolved_url, content) if content else None

    @cached_property
    def likes(self) -> str | None:
        counts = self.soup.select(".rating__count")
        return counts[0].get_text(strip=True) if counts else None

    @cached_property
    def dislikes(self) -> str | None:
        counts = self.soup.select(".rating__count")
        return counts[1].get_text(strip=True) if len(counts) > 1 else None

    @cached_property
    def _downloads(self) -> dict[int, str]:
        downloads = {}
        for link in self._links("download"):
            quality = re.match(r"(\d+)p\b", link.get_text(strip=True), re.IGNORECASE)
            url = urljoin(self.resolved_url, link["href"])
            if quality and urlsplit(url).scheme in {"http", "https"}:
                downloads.setdefault(int(quality[1]), url)
        return downloads

    @cached_property
    def direct_download_urls(self) -> list[str]:
        return list(self._downloads.values())

    @cached_property
    def video_qualities(self) -> list[int]:
        return list(self._downloads)

    async def download(self, quality: str = "720p", path="./", callback=None, no_title=False,
                       stop_event: Event | asyncio.Event | None = None) -> bool:
        match = re.fullmatch(r"(\d+)p", quality)
        if match is None:
            self.logger.error("Invalid quality: %s", quality)
            return False

        resolution = int(match[1])
        if resolution == 720 and resolution not in self._downloads:
            resolution = 480
        url = self._downloads.get(resolution)
        if url is None:
            self.logger.error("Quality %s is unavailable for %s", quality, self.url)
            return False

        event = _ThreadStopEvent(stop_event) if isinstance(stop_event, Event) else stop_event
        config = DownloadConfigRAW(quality=resolution, path=path, callback=callback,
                                   no_title=no_title, stop_event=event)
        try:
            return await self.core.legacy_download(url, prepare_download_config(config, self.title))
        except errors.DownloadCancelled:
            return False
        except errors.DownloadFailed:
            self.logger.exception("Download failed for %s", self.url)
            return False


class Client:
    def __init__(self, core: BaseCore | None = None):
        self.core = core if core is not None else BaseCore()
        self.logger = get_logger(__name__, self)

    def enable_logging(self, log_file=None, level=logging.ERROR, log_ip=None, log_port=None):
        configure_app_logging(__name__, log_file, level or logging.ERROR, log_ip, log_port)

    async def get_video(self, url: str) -> Video:
        return await Video(url, core=self.core).init()
