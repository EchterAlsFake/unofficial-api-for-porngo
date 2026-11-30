from threading import Event
from urllib.parse import urljoin

import pytest
from base_api import BaseCore
from porngo_api import Client
from porngo_api.modules.errors import NotFound


SPARSE_URL = (
    "https://www.porngo.com/videos/2033325/"
    "exclusive-filipino-amateur-gwen-tall-girl-on-sofa-and-bathroom-cum-on-pussy-twice-full-short-scene-1/"
)
RICH_URL = (
    "https://www.porngo.com/videos/2033391/"
    "married-lena-paul-cheats-on-husband-with-manuel-in-intense-affair/"
)


@pytest.mark.parametrize(("url", "performer_count"), [(SPARSE_URL, 0), (RICH_URL, 2)])
@pytest.mark.asyncio
async def test_video_metadata(url, performer_count):
    async with BaseCore() as core:
        video = await Client(core).get_video(url)
        labels = [label.get_text(strip=True) for label in video.soup.select(".video-links__title")]
        links = video.soup.select(".video-links__list_tags")

        assert ("Pornstars:" in labels) == bool(performer_count)
        assert len(video.pornstars) == performer_count
        assert video.categories == [a.get_text(strip=True) for a in links[0].select("a")]
        assert video.categories
        assert video.author == "Fucker123"
        assert video.direct_download_urls == [urljoin(url, a["href"]) for a in links[-1].select("a")]
        assert video.video_qualities == [480]
        assert video.title and video.views
        assert video.likes and video.dislikes
        thumbnail = video.soup.select_one('meta[property="og:image"]')["content"]
        assert video.thumbnail == urljoin(url, thumbnail)


@pytest.mark.asyncio
async def test_missing_video_is_rejected():
    async with BaseCore() as core:
        with pytest.raises(NotFound):
            await Client(core).get_video("https://www.porngo.com/videos/999999999/missing/")


@pytest.mark.asyncio
async def test_download_sd_and_720p_fallback(tmp_path):
    async with BaseCore() as core:
        client = Client(core)
        for url, quality in [(SPARSE_URL, "480p"), (RICH_URL, "720p")]:
            video = await client.get_video(url)
            output = tmp_path / f"{quality}.mp4"
            cancelled = Event()
            cancelled.set()
            assert not await video.download(quality, output, no_title=True, stop_event=cancelled)
            assert not output.exists()

            cancelled.clear()
            assert await video.download(quality, output, no_title=True, stop_event=cancelled)
            with output.open("rb") as file:
                assert b"ftyp" in file.read(32)
            assert output.stat().st_size > 1_000_000
