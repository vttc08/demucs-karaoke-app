"""Resolve stage lobby playback media."""
import logging

from config import settings
from services.queue_service import QueueService

logger = logging.getLogger(__name__)


class StageLobbyService:
    """Provide a playable lobby media URL for stage idle playback."""

    def resolve_lobby_media_url(self) -> str:
        """Prefer the configured local file over the bundled instrumental loop."""
        configured_url = (settings.stage_lobby_media_path or "").strip()
        if configured_url:
            configured_file = QueueService._media_url_to_file(configured_url)
            if configured_file and configured_file.is_file():
                return configured_url
            logger.warning("Configured stage lobby media missing path=%s", configured_url)

        return "/static/stage-lobby.mp4"
