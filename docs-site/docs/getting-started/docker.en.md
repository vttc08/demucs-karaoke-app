# Docker

### 1. Download the Compose file and `.env.example`

```bash
wget https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/compose.yml
wget https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/.env.example
```

### 2. Prepare the environment and folders

```bash
mkdir -p data
mv .env.example .env
```

- The application runs as a non-root user by default, so the `data` folder must be created beforehand.
- You can change `user: uid:gid` to match your host permissions.

### 3. Configure the environment

- Use a text editor such as `vim` or `nano` to review both the `environment` section in `compose.yml` and `.env`. The default configuration should be sufficient for most use cases.

Main application images:

- `vttc08/demucs-karaoke-app` is the default image used by `compose.yml`.
- `vttc08/demucs-karaoke-app:vocal-sync` is a larger image that includes `numpy` and `scipy`, which are required for the vocal sync workflow.

For CPU-only vocal separation, run [Spleeter](demucs-service.md#spleeter-docker) as a separate service.

!!! note

    A Musixmatch token is recommended for the best lyrics experience. Without it, lyrics will be degraded.

- Musixmatch token (desktop app required): [follow this guide](https://spicetify.app/docs/faq#sometimes-popup-lyrics-andor-lyrics-plus-seem-to-not-work)
- ~~[Last.fm token](https://www.last.fm/api/authentication)~~ Starting December 1, 2026, Last.fm API keys only work with a Last.fm Pro subscription. The app no longer needs one to find song titles and artists.
- [LRCLIB](https://lrclib.net) API key (optional): gives a much higher LRCLIB rate limit.
    - [Register an application](https://lrclib.net/developers)
    - Select "Server-side"
    - Put the app ID and API key in `.env` as `LRCLIB_APP_ID` and `LRCLIB_API_KEY`

### 4. Start the application

```bash
docker compose up -d
docker compose logs -f
```

### 5. Configure the admin user and default presets

```bash
docker compose exec -it karaoke python scripts/admin_user.py create --username admin
docker compose exec -it karaoke python scripts/default_presets.py
```

Once the application is running, open `http://<your-server-ip>:8000/login` and log in with the admin user you just created.

## Next Steps

- [Backup, restore, and upgrade](backup-and-restore.md)
- [Deploy the Demucs service (optional)](demucs-service.md)
- [Connect clients](clients.md)
- [Queue page](../features/queue-page.md)
- [Create AI Karaoke](../tasks/create-ai-karaoke.md)
