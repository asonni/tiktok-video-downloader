import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Union

import httpx
from rich.progress import Progress, BarColumn, DownloadColumn, TransferSpeedColumn

from .utils import (
    is_valid_tiktok_url,
    extract_video_id,
    sanitize_filename,
    get_output_path,
)


HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Cache-Control": "no-cache",
    "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"macOS"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "Referer": "https://www.tiktok.com/",
    "Connection": "keep-alive",
}


@dataclass
class VideoInfo:
    video_id: str
    author: str
    description: str
    video_url: str
    duration: int
    width: int
    height: int


class TikTokScraperError(Exception):
    pass


class TikTokScraper:
    def __init__(self, timeout: float = 30.0):
        self.client = httpx.Client(
            headers=HEADERS,
            follow_redirects=True,
            timeout=timeout,
        )

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def resolve_url(self, url: str) -> str:
        if not is_valid_tiktok_url(url):
            raise TikTokScraperError(f"Invalid TikTok URL: {url}")

        response = self.client.head(url)
        return str(response.url)

    def _fetch_via_api(self, video_id: str) -> VideoInfo:
        api_url = f"https://www.tiktok.com/api/item/detail/?itemId={video_id}"
        response = self.client.get(api_url)
        
        if response.status_code != 200:
            raise TikTokScraperError(f"API request failed: HTTP {response.status_code}")
        
        try:
            data = response.json()
            if "itemInfo" in data and "itemStruct" in data["itemInfo"]:
                return self._extract_from_item_struct(data["itemInfo"]["itemStruct"], video_id)
            raise TikTokScraperError("API response missing video data")
        except (json.JSONDecodeError, KeyError) as e:
            raise TikTokScraperError(f"Failed to parse API response: {e}")

    def _fetch_via_third_party_api(self, url: str) -> VideoInfo:
        api_url = "https://www.tikwm.com/api/"
        data = {"url": url, "hd": 1}
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://www.tikwm.com/",
            "Accept-Encoding": "gzip, deflate",
        }
        
        response = self.client.post(api_url, data=data, headers=headers)
        
        if response.status_code != 200:
            raise TikTokScraperError(f"Third-party API failed: HTTP {response.status_code}")
        
        try:
            response_text = response.text
            result = json.loads(response_text)
            if result.get("code") != 0:
                raise TikTokScraperError(f"Third-party API error: {result.get('msg', 'Unknown error')}")
            
            video_data = result.get("data", {})
            if not video_data:
                raise TikTokScraperError("Third-party API returned no data")
            
            video_url = video_data.get("hdplay") or video_data.get("play")
            if not video_url:
                raise TikTokScraperError("Third-party API missing video URL")
            
            return VideoInfo(
                video_id=video_data.get("id", "unknown"),
                author=video_data.get("author", {}).get("nickname", "unknown"),
                description=video_data.get("title", ""),
                video_url=video_url,
                duration=video_data.get("duration", 0),
                width=video_data.get("width", 0),
                height=video_data.get("height", 0),
            )
        except (json.JSONDecodeError, KeyError, AttributeError) as e:
            raise TikTokScraperError(f"Failed to parse third-party API response: {e}")

    def _extract_json_data(self, html: str) -> dict:
        patterns = [
            r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
            r'<script id="SIGI_STATE"[^>]*>(.*?)</script>',
            r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
        ]

        for pattern in patterns:
            match = re.search(pattern, html, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    continue

        raise TikTokScraperError("Could not extract video data from page")

    def _parse_video_info(self, data: dict, video_id: str) -> VideoInfo:
        try:
            if "__DEFAULT_SCOPE__" in data:
                scope = data["__DEFAULT_SCOPE__"]
                if "webapp.video-detail" in scope:
                    video_data = scope["webapp.video-detail"]["itemInfo"]["itemStruct"]
                    return self._extract_from_item_struct(video_data, video_id)

            if "ItemModule" in data:
                if video_id in data["ItemModule"]:
                    video_data = data["ItemModule"][video_id]
                    return self._extract_from_item_struct(video_data, video_id)

            if "props" in data and "pageProps" in data["props"]:
                page_props = data["props"]["pageProps"]
                if "itemInfo" in page_props:
                    video_data = page_props["itemInfo"]["itemStruct"]
                    return self._extract_from_item_struct(video_data, video_id)

            return self._deep_search_video_info(data, video_id)

        except (KeyError, TypeError) as e:
            raise TikTokScraperError(f"Failed to parse video data: {e}")

    def _deep_search_video_info(self, data: dict, video_id: str) -> VideoInfo:
        def search(obj, depth=0):
            if depth > 10:
                return None
            if isinstance(obj, dict):
                if "video" in obj and "playAddr" in obj.get("video", {}):
                    if str(obj.get("id", "")) == video_id or not video_id:
                        return obj
                for v in obj.values():
                    result = search(v, depth + 1)
                    if result:
                        return result
            elif isinstance(obj, list):
                for item in obj:
                    result = search(item, depth + 1)
                    if result:
                        return result
            return None

        result = search(data)
        if result:
            return self._extract_from_item_struct(result, video_id)
        raise TikTokScraperError("Could not find video information")

    def _extract_from_item_struct(self, item: dict, video_id: str) -> VideoInfo:
        video = item.get("video", {})

        play_addr = video.get("playAddr", "")
        if not play_addr:
            download_addr = video.get("downloadAddr", "")
            if download_addr:
                play_addr = download_addr
            else:
                bit_rate = video.get("bitrateInfo", [])
                if bit_rate and "PlayAddr" in bit_rate[0]:
                    url_list = bit_rate[0]["PlayAddr"].get("UrlList", [])
                    if url_list:
                        play_addr = url_list[0]

        if not play_addr:
            raise TikTokScraperError("Could not find video URL")

        author_info = item.get("author", {})
        author = author_info.get("nickname", "") or author_info.get("uniqueId", "unknown")

        description = item.get("desc", "") or item.get("description", "")

        return VideoInfo(
            video_id=video_id or item.get("id", "unknown"),
            author=author,
            description=description,
            video_url=play_addr,
            duration=video.get("duration", 0),
            width=video.get("width", 0),
            height=video.get("height", 0),
        )

    def get_video_info(self, url: str) -> VideoInfo:
        resolved_url = self.resolve_url(url)
        video_id = extract_video_id(resolved_url)
        
        if video_id:
            try:
                return self._fetch_via_api(video_id)
            except TikTokScraperError:
                pass

        try:
            response = self.client.get(resolved_url)
            if response.status_code == 200:
                data = self._extract_json_data(response.text)
                return self._parse_video_info(data, video_id or "")
        except TikTokScraperError:
            pass
        
        try:
            return self._fetch_via_third_party_api(url)
        except TikTokScraperError as e:
            raise TikTokScraperError(f"All extraction methods failed. Last error: {e}")

    def download(
        self,
        video_info: VideoInfo,
        output_dir: Union[str, Path] = ".",
        filename: Optional[str] = None,
        progress_callback: Optional[Callable[[int], None]] = None,
    ) -> Path:
        if filename is None:
            name = sanitize_filename(video_info.description) if video_info.description else f"tiktok_{video_info.video_id}"
            filename = f"{name}.mp4"

        output_path = get_output_path(output_dir, filename)

        with self.client.stream("GET", video_info.video_url) as response:
            if response.status_code != 200:
                raise TikTokScraperError(f"Failed to download video: HTTP {response.status_code}")

            total = int(response.headers.get("content-length", 0))

            with open(output_path, "wb") as f:
                downloaded = 0
                for chunk in response.iter_bytes(chunk_size=8192):
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback:
                        progress_callback(len(chunk))

        return output_path

    def download_with_progress(
        self,
        video_info: VideoInfo,
        output_dir: Union[str, Path] = ".",
        filename: Optional[str] = None,
    ) -> Path:
        if filename is None:
            name = sanitize_filename(video_info.description) if video_info.description else f"tiktok_{video_info.video_id}"
            filename = f"{name}.mp4"

        output_path = get_output_path(output_dir, filename)

        with self.client.stream("GET", video_info.video_url) as response:
            if response.status_code != 200:
                raise TikTokScraperError(f"Failed to download video: HTTP {response.status_code}")

            total = int(response.headers.get("content-length", 0))

            with Progress(
                "[progress.description]{task.description}",
                BarColumn(),
                "[progress.percentage]{task.percentage:>3.0f}%",
                DownloadColumn(),
                TransferSpeedColumn(),
            ) as progress:
                task = progress.add_task("Downloading", total=total)

                with open(output_path, "wb") as f:
                    for chunk in response.iter_bytes(chunk_size=8192):
                        f.write(chunk)
                        progress.update(task, advance=len(chunk))

        return output_path
