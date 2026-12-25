"""Repo-wide test guard: no test may see the owner's credentials.

Studio mode uses none (D56/D57: no posting, no API), but a stale key left in the shell or an old ``.env`` must still
never reach a test process.
"""

import os

_REAL_KEYS = ("ANTHROPIC_API_KEY", "TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
              "IG_USER_ID", "IG_ACCESS_TOKEN", "META_APP_ID", "META_APP_SECRET", "YOUTUBE_CLIENT_SECRETS_FILE",
              "YOUTUBE_TOKEN_FILE", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_TOKEN_FILE")

for _k in _REAL_KEYS:
    os.environ.pop(_k, None)
