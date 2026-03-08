"""
YouTube Subscription Manager
=============================
Checks subscribed YouTube channels for new videos via RSS feeds,
filters out Shorts and short-duration content, and downloads the
remaining videos to a local OneDrive folder using yt-dlp.

Usage:
    python youtube_sub_manager.py
    python youtube_sub_manager.py --config path/to/config.yaml
"""

import argparse
import csv
import json
import logging
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import yaml

# ─── Constants ───────────────────────────────────────────────────────────────

RSS_URL_TEMPLATE = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
YOUTUBE_WATCH_URL = "https://www.youtube.com/watch?v="

# XML namespaces used in YouTube RSS feeds
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}

DEFAULT_CONFIG = {
    "onedrive_path": "C:/Users/YourUsername/OneDrive",
    "subscriptions_csv": "subscriptions.csv",
    "days_back": 1,
    "max_resolution": 1080,
    "download_history": "download_history.json",
    "log_directory": "logs",
    "skip_channels": [],
    "extra_ytdlp_args": [],
}


# ─── Configuration ───────────────────────────────────────────────────────────


def load_config(config_path: str) -> dict:
    """Load configuration from a YAML file, falling back to defaults."""
    config = dict(DEFAULT_CONFIG)
    path = Path(config_path)

    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            user_config = yaml.safe_load(f) or {}
        config.update(user_config)
    else:
        print(f"[WARN] Config file '{config_path}' not found — using defaults.")

    # Normalise skip_channels to a list (could be None in YAML)
    if config["skip_channels"] is None:
        config["skip_channels"] = []

    return config


# ─── Logging Setup ───────────────────────────────────────────────────────────


def setup_logging(log_directory: str) -> logging.Logger:
    """Configure logging to both console and a timestamped log file."""
    log_dir = Path(log_directory)
    log_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    log_file = log_dir / f"run_{timestamp}.log"

    logger = logging.getLogger("yt_sub_manager")
    logger.setLevel(logging.DEBUG)

    # Console handler — INFO level
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    console.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(console)

    # File handler — DEBUG level (captures everything)
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s")
    )
    logger.addHandler(file_handler)

    logger.info(f"Log file: {log_file}")
    return logger


# ─── Download History ────────────────────────────────────────────────────────


def load_history(history_path: str) -> dict:
    """Load the JSON file that tracks previously downloaded video IDs."""
    path = Path(history_path)
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_history(history: dict, history_path: str) -> None:
    """Persist the download history back to disk."""
    with open(history_path, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)


# ─── Subscription CSV Parsing ───────────────────────────────────────────────


def read_subscriptions(csv_path: str) -> list[dict]:
    """
    Read the Google Takeout subscriptions CSV.
    Expected columns: Channel Id, Channel Url, Channel Title
    The first row may be a header or a comment row — we skip it if so.
    """
    subs = []
    path = Path(csv_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Subscriptions file not found: {csv_path}\n"
            "Export it from Google Takeout and place it next to this script."
        )

    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            channel_id = row.get("Channel Id", "").strip()
            channel_title = row.get("Channel Title", "").strip()
            if channel_id:
                subs.append(
                    {"channel_id": channel_id, "channel_title": channel_title}
                )

    return subs


# ─── RSS Feed Fetching & Parsing ────────────────────────────────────────────


def fetch_feed(channel_id: str) -> ET.Element | None:
    """Download and parse a channel's RSS feed. Returns the XML root or None."""
    url = RSS_URL_TEMPLATE.format(channel_id)
    try:
        with urlopen(url, timeout=30) as response:
            return ET.fromstring(response.read())
    except (URLError, ET.ParseError, OSError) as exc:
        # Caller handles the error — we just return None
        raise exc


def parse_entries(root: ET.Element, cutoff: datetime) -> list[dict]:
    """
    Extract video entries published after `cutoff` from the parsed RSS XML.
    Returns a list of dicts with keys: video_id, title, url, published.
    """
    entries = []
    for entry in root.findall("atom:entry", NS):
        published_str = entry.findtext("atom:published", default="", namespaces=NS)
        if not published_str:
            continue

        # YouTube RSS dates look like: 2024-06-15T14:30:00+00:00
        published = datetime.fromisoformat(published_str)
        if published < cutoff:
            continue

        video_id = entry.findtext("yt:videoId", default="", namespaces=NS)
        title = entry.findtext("atom:title", default="Untitled", namespaces=NS)
        link_el = entry.find("atom:link", NS)
        url = link_el.get("href", "") if link_el is not None else ""

        if video_id:
            entries.append(
                {
                    "video_id": video_id,
                    "title": title,
                    "url": url or f"{YOUTUBE_WATCH_URL}{video_id}",
                    "published": published.isoformat(),
                }
            )

    return entries


# ─── Filtering ───────────────────────────────────────────────────────────────


def is_short(url: str) -> bool:
    """Check whether the video URL looks like a YouTube Short."""
    return "/shorts/" in url


def get_duration_seconds(video_url: str) -> int | None:
    """
    Use yt-dlp to query the video duration without downloading.
    Returns duration in seconds, or None if unavailable.
    """
    try:
        result = subprocess.run(
            ["yt-dlp", "--print", "duration", "--no-download", video_url],
            capture_output=True,
            text=True,
            timeout=30,
        )
        raw = result.stdout.strip()
        if raw and raw.isdigit():
            return int(raw)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return None


# ─── Downloading ─────────────────────────────────────────────────────────────


def sanitize_filename(name: str) -> str:
    """Remove or replace characters that are invalid in Windows filenames."""
    # Replace problematic characters with underscores
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    # Collapse multiple underscores / spaces
    name = re.sub(r"_+", "_", name).strip(" _.")
    # Windows doesn't allow filenames longer than ~255 chars
    return name[:200] if len(name) > 200 else name


def download_video(
    video_url: str,
    output_dir: Path,
    video_title: str,
    max_resolution: int,
    extra_args: list[str],
    logger: logging.Logger,
) -> bool:
    """
    Download a single video with yt-dlp.
    Returns True on success, False on failure.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_title = sanitize_filename(video_title)
    output_template = str(output_dir / f"{safe_title}.%(ext)s")

    cmd = [
        "yt-dlp",
        "-f",
        f"bestvideo[height<={max_resolution}]+bestaudio/best[height<={max_resolution}]",
        "--merge-output-format",
        "mp4",
        "-o",
        output_template,
        "--no-overwrites",
    ] + extra_args + [video_url]

    logger.debug(f"Running: {' '.join(cmd)}")

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=600
        )
        if result.returncode == 0:
            return True
        else:
            logger.error(f"  yt-dlp error: {result.stderr.strip()}")
            return False
    except subprocess.TimeoutExpired:
        logger.error("  yt-dlp timed out after 10 minutes.")
        return False
    except FileNotFoundError:
        logger.error(
            "  yt-dlp not found. Make sure it is installed and on your PATH."
        )
        return False


# ─── Main Logic ──────────────────────────────────────────────────────────────


def run(config: dict) -> None:
    logger = setup_logging(config["log_directory"])

    logger.info("=" * 60)
    logger.info("  YouTube Subscription Manager")
    logger.info(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info("=" * 60)

    # Load state
    history = load_history(config["download_history"])
    subscriptions = read_subscriptions(config["subscriptions_csv"])
    logger.info(f"Loaded {len(subscriptions)} subscriptions.")

    # Determine the cutoff time
    days_back = max(1, int(config["days_back"]))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    logger.info(f"Looking for videos published after {cutoff.isoformat()}")

    # Build skip list (normalise titles to lowercase for comparison)
    skip_ids = set()
    skip_titles = set()
    for item in config.get("skip_channels", []):
        item_str = str(item).strip()
        if item_str.startswith("UC") and len(item_str) == 24:
            skip_ids.add(item_str)
        else:
            skip_titles.add(item_str.lower())

    # Counters for the summary
    total_downloaded = 0
    total_skipped_shorts = 0
    total_skipped_duration = 0
    total_skipped_already = 0
    total_failed = 0
    total_skipped_channel = 0

    base_output = Path(config["onedrive_path"]) / "YouTubeSubscriptions"

    for sub in subscriptions:
        channel_id = sub["channel_id"]
        channel_title = sub["channel_title"] or channel_id

        # Check if channel is in the skip list
        if channel_id in skip_ids or channel_title.lower() in skip_titles:
            logger.info(f"\n[SKIP CHANNEL] {channel_title}")
            total_skipped_channel += 1
            continue

        logger.info(f"\n[CHECKING] {channel_title}")

        # Fetch RSS feed
        try:
            root = fetch_feed(channel_id)
        except Exception as exc:
            logger.error(f"  Failed to fetch feed: {exc}")
            continue

        if root is None:
            logger.warning("  Empty feed response — skipping.")
            continue

        # Parse entries within our time window
        entries = parse_entries(root, cutoff)
        if not entries:
            logger.info("  No new videos.")
            continue

        logger.info(f"  Found {len(entries)} new video(s).")

        channel_dir = base_output / sanitize_filename(channel_title)

        for video in entries:
            vid = video["video_id"]
            title = video["title"]
            url = video["url"]

            # Already downloaded?
            if vid in history:
                logger.info(f"  [ALREADY] {title}")
                total_skipped_already += 1
                continue

            # Shorts check (URL-based)
            if is_short(url):
                logger.info(f"  [SKIP SHORT] {title}")
                total_skipped_shorts += 1
                continue

            # Duration check (secondary Shorts filter)
            duration = get_duration_seconds(url)
            if duration is not None and duration < 180:
                logger.info(
                    f"  [SKIP DURATION] {title} ({duration}s < 3 min)"
                )
                total_skipped_duration += 1
                continue

            # Download
            logger.info(f"  [DOWNLOADING] {title}")
            success = download_video(
                url,
                channel_dir,
                title,
                config["max_resolution"],
                config.get("extra_ytdlp_args", []),
                logger,
            )

            if success:
                total_downloaded += 1
                history[vid] = {
                    "title": title,
                    "channel": channel_title,
                    "downloaded_at": datetime.now(timezone.utc).isoformat(),
                }
                save_history(history, config["download_history"])
                logger.info(f"  [DONE] {title}")
            else:
                total_failed += 1
                logger.error(f"  [FAILED] {title}")

    # ─── Summary ─────────────────────────────────────────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("  Run Summary")
    logger.info("=" * 60)
    logger.info(f"  Downloaded:              {total_downloaded}")
    logger.info(f"  Skipped (Shorts URL):    {total_skipped_shorts}")
    logger.info(f"  Skipped (< 3 min):       {total_skipped_duration}")
    logger.info(f"  Skipped (already had):   {total_skipped_already}")
    logger.info(f"  Skipped (channel off):   {total_skipped_channel}")
    logger.info(f"  Failed downloads:        {total_failed}")
    logger.info("=" * 60)


# ─── Entry Point ─────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="Download new videos from your YouTube subscriptions."
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to the YAML configuration file (default: config.yaml)",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    run(config)


if __name__ == "__main__":
    main()
