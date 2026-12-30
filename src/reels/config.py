import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    keep_email: str
    keep_master_token: str
    keep_label: str
    claude_model: str
    github_token: str
    cookies_browser: str
    cookies_file: Path | None
    archive_processed: bool
    whisper_model: str
    frame_interval: int
    max_frames: int
    keep_media: bool
    well_known_rank: int
    data_dir: Path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "reels.db"

    def reel_dir(self, shortcode: str) -> Path:
        return self.data_dir / "reels" / shortcode


def load() -> Config:
    # .env wins over the shell: a stale exported ANTHROPIC_API_KEY otherwise silently shadows it
    load_dotenv(override=True)
    env = os.environ.get
    return Config(
        keep_email=env("KEEP_EMAIL", ""),
        keep_master_token=env("KEEP_MASTER_TOKEN", ""),
        keep_label=env("KEEP_LABEL", "IG Saves"),
        claude_model=env("CLAUDE_MODEL", "claude-haiku-5-5"),
        github_token=env("GITHUB_TOKEN", ""),
        cookies_browser=env("IG_COOKIES_BROWSER", "chrome"),
        cookies_file=Path(env("IG_COOKIES_FILE")) if env("IG_COOKIES_FILE") else None,
        archive_processed=env("ARCHIVE_PROCESSED", "false").lower() in ("1", "true", "yes"),
        whisper_model=env("WHISPER_MODEL", "small"),
        frame_interval=int(env("FRAME_INTERVAL_SECONDS", "2")),
        max_frames=int(env("MAX_FRAMES", "20")),
        keep_media=env("KEEP_MEDIA", "false").lower() in ("1", "true", "yes"),
        well_known_rank=int(env("WELL_KNOWN_RANK", "5000")),
        data_dir=Path(env("DATA_DIR", "data")),
    )
