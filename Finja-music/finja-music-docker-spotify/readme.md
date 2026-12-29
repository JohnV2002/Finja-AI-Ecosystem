# 🎵 Finja Music System (Docker) v1.7.2
*Intelligent Spotify tracking, reaction generation & knowledge base for streamers. 💙*

[![Version](https://img.shields.io/badge/version-1.7.2-blue.svg)](https://github.com/JohnV2002/finja-music-docker-spotify)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](../../LICENSE)
[![Python](https://img.shields.io/badge/python-3.14-yellow.svg)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/docker-ready-blue.svg)](https://www.docker.com/)

> **✨ New in v1.7.2:**
> - **A typing mistake is no new song:** the spelling of title and artist that most entries of MusicBrainz have wins, so "The Weekend" is The Weeknd.
>
> **Changelog v1.7.1:**
> - **MusicBrainz is often busy** and then sends requests away by chance. The service asks again after the pause it is told, for at most a few seconds, and still never more than once per second. One search replaces two, and the usual spelling of a title wins over entries with typing mistakes.
>
> **Changelog v1.7.0:**
> - **What does Finja think of this song?** `POST /opinion` takes a title and an artist that somebody names. A song she remembers gets the feeling she has. A new one is looked up in MusicBrainz (its core data is CC0), she decides once, like the other songs of this artist or by chance, and keeps it forever. Stored are the song and her feeling, not who asked and not when.
> - **Nobody can talk her into a song:** asking again never changes her mind.
> - **Setting:** `MUSICBRAINZ_CONTACT` (an e-mail address or a web page). MusicBrainz wants to know whom to write to; without it new songs cannot be looked up, `/health` shows `no contact`, and everything else works as before.
>
> **Changelog v1.6.0:**
> - **Finja's old songs are back:** the memory of earlier versions is taken over into today's format, once and completely. Put further `memory.json` files into `import/` to add theirs. The originals stay in `Memory/old_songs.json`.
> - **Feelings stay:** what she loves no longer fades (`memory.decay` in `config_min.json` switches it back on), dislikes are remembered, and she has a feeling about every song she remembers, also outside the database.
> - **Fixes:** loved songs get one of her "like" texts instead of `...`; a song counts as known only when the artist fits, too.
>
> **Changelog v1.5.0:**
> - **OpenBao instead of `.env`:** settings and the Spotify login live in OpenBao; when Spotify renews the login, the new one is stored there at once. `authorize_spotify.py` links an account, everybody uses their own.
> - **Signed access:** only declared services may ask what is playing (`communication_contract.json`); the port listens on loopback.
> - **Finja's song memory is safe:** an unreadable `memory.json` is reported and never overwritten. It keeps songs, scores and the day, nothing about a person; songs no longer appear in the log.
> - **Image:** digest-pinned Python 3.14, hash-checked dependencies, no pickle cache.
>
> **Changelog v1.4.0:**
> - **Hardened host override:** `docker-compose.dockervm.yml` layers the hardened workload host on top of `docker-compose.yml`: settings come from a file the host renders from OpenBao into RAM (`/run/japps/<project>/.env`), the root filesystem is read-only and the LAN bind address is host configuration, never committed. The container runs as an unprivileged user.
>
> **Changelog v1.3.1:**
> - **Fix:** `spotify_reauth.py` can write a hidden `private/.env` on Windows (it stopped with `PermissionError` before) and keeps a granted token in a fallback file if a target cannot be written.
>
> **Changelog v1.3.0:**
> - **Spotify login expiry:** Since July 2026 Spotify ends refresh tokens 6 months after the login. An expired or revoked login is now `FINJA-408`: three quick tries, then a retry every 15 minutes (instead of a failing refresh every 5 seconds). `spotify_reauth.py` renews the token.
> - **Rate limits:** HTTP 429 waits for `Retry-After`; `/health` shows the Spotify state.
> - **Flare & Analytics (optional, off by default):** errors to the Analytics Collector; unexpected failures are `FINJA-522/523`; owner-only `/diagnostics/probe` (`FINJA-524`).
> - **Docker:** hardened compose (bind address, private network, limits, healthcheck).
>
> **Changelog v1.2.0:**
> - **Fix:** The example `.env` shipped with the repo used `CLIENT_ID`/`CLIENT_SECRET`
>   (no `SPOTIFY_` prefix, no refresh token) — `app.py` never reads those names, so
>   filling it in did nothing. Replaced with a correct `.env.example`.
> - **Change:** Real credentials now live in `private/.env` (never synced/committed)
>   instead of a plain `.env` at the repo root
> - Production and the public repo brought to a shared baseline
>
> **Changelog v1.1.0:**
> - **Song Features API:** New `/get/songs` and `/get/song_features` endpoints for BPM, Key, Energy, Danceability queries
> - **BPM Enrichment Pipeline:** `jank_scraper.js` (Spicetify extension) + `merge_bpm.py` for automated BPM/Key data collection
> - **Landing Page:** Root endpoint with API provider attribution
> - **Security:** `random` replaced with `secrets` module (SonarCloud compliance)

---

## 📋 Table of Contents

- [Quick Start](#-quick-start)
- [Components](#-components)
- [Installation](#-installation)
- [Configuration](#-configuration)
- [API Endpoints](#-api-endpoints)
- [Knowledge Base](#-knowledge-base)
- [Development](#-development)
- [Troubleshooting](#-troubleshooting)
- [Security](#-security)
- [Contributing](#-contributing)
- [License](#-license)

---

## 🚀 Quick Start

**TL;DR - Get Running in 2 Minutes:**

1. **Clone the repository:**
   ```bash
   git clone https://github.com/JohnV2002/finja-music-docker-spotify.git
   cd finja-music-docker-spotify
   ```

2. **Prepare OpenBao** as described in [Installation](#-installation).

3. **Launch with Docker:**
   ```bash
   docker compose up -d --build
   ```

4. **Link your Spotify account:**
   ```bash
   docker exec -it finja-musik-api python authorize_spotify.py
   ```

5. **Verify it's working:**
   Open `http://localhost:8022/health` in your browser: `spotify.status` turns to `ok` within a minute.

---

## 🤖 Components

### Core Logic (`app.py`)

The brain of the operation. It handles the entire loop:
- **Monitoring:** Polls Spotify API (every ~5s) to detect changes.
- **Identification:** Matches songs against the local Knowledge Base (`SongsDB`).
- **Reaction:** Calculates a "Tier" (Love/Like/Neutral/Dislike) based on scoring.
- **Memory:** `Memory/memory.json` holds every song she remembers, per mood how often she heard it, what she feels (-10 to +10) and the last day.

### Knowledge Base (`SongsDB`)

A local database that allows Finja to "know" music.
- **Normalization:** Intelligently handles "feat.", brackets, and case sensitivity.
- **Tagging:** Supports genres, moods, and custom tags per song.
- **Version Detection:** Automatically detects "Nightcore", "Speed Up", "Slowed" from titles.

### API Server (FastAPI)

Exposes the state to the outside world (e.g., for OBS overlays).
- **Port:** 8022
- **Format:** JSON
- **Access:** Signed requests only, see [API Endpoints](#-api-endpoints).

---

## 📦 Installation

### Prerequisites

- **Docker & Docker Compose**
- **Spotify Developer Account** (to get Client ID/Secret)
- **OpenBao** (or HashiCorp Vault) with a KV v2 engine named `secret`

### Step 1: Clone Repository

```bash
git clone https://github.com/JohnV2002/finja-music-docker-spotify.git
cd finja-music-docker-spotify
```

### Step 2: OpenBao

The service signs in with its own AppRole. It may read `secret/finja-musik-api/settings` and read, create and update `secret/finja-musik-api/spotify`, nothing else. Put these files into a folder and mount it read-only to `/run/secrets/finja-musik-api` (or name another folder in `FINJA_MUSIC_BAO_DIR`):

| File | Content |
|------|---------|
| `address` | `https://...` address of OpenBao |
| `ca.crt` | the CA that signed its certificate |
| `role_id`, `secret_id` | the AppRole |

The settings record holds `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` and `SPOTIFY_REDIRECT_URI` of your Spotify app, one `JCOMM_KEY_<CALLER>` per service that may ask, `MUSICBRAINZ_CONTACT` (how MusicBrainz can reach you, needed for new songs in `/opinion`) and the optional `ANALYTICS_*` values. The Spotify record is written by the service itself.

### Step 3: Start Container

```bash
docker compose up -d --build
```

The service listens on `127.0.0.1:8022`.

### Step 4: Link a Spotify Account

```bash
docker exec -it finja-musik-api python authorize_spotify.py
```

Open the printed address, check that it shows **your** account, allow access and paste the complete address of the page you land on. That page does not load, which is expected. The paste stays invisible and the login goes straight into OpenBao. Run it again to link another account.

---

## ⚙️ Configuration

All logic is configurable via JSON files mapped into the container.

| File | Path | Description |
|------|------|-------------|
| **Main Config** | `config_min.json` | Paths, intervals, sync guard settings. |
| **Reactions** | `Memory/reactions.json` | Reaction texts, sentiment thresholds, special rules. |
| **Contexts** | `Memory/contexts.json` | Profiles (e.g. "Gaming", "Chatting") to adjust scoring. |
| **Knowledge Base** | `SongsDB/songs_kb.json` | Database of known songs and metadata. |

### Example `config_min.json`

```json
{
  "interval_s": 5,
  "token_refresh_interval_s": 1500,
  "special_version_prefix": " (",
  "debug": false
}
```

---

## 📡 API Endpoints

The service exposes a FastAPI interface on Port **8022**. Everything except `/` and `/health` needs a request signed with jcomm (RFC 9421, see `communication_contract.json`); unsigned requests get 401. Between two machines the way has to be TLS, so publish the port only behind a TLS relay.

| Method | Endpoint | Description | Response Example |
|--------|----------|-------------|------------------|
| `GET` | `/` | Landing page with attribution | HTML |
| `GET` | `/health` | Service health check | `{"ok": true, "time": "..."}` |
| `GET` | `/get/Finja` | Current song & reaction | `{"reaction": "Banger!", ...}` |
| `POST` | `/opinion` | What Finja thinks of a song | `{"found": true, "feeling": "like", "new": false}` |
| `GET` | `/get/songs` | Browse KB with filters | `{"songs": [...], "total": N}` |
| `GET` | `/get/song_features` | Get BPM/Key/Energy for a song | `{"bpm": 128, "key": "C"}` |

#### Body of `/opinion`

`{"title": "...", "artist": "..."}`. The answer is `{"found": false}` when MusicBrainz knows no such song, otherwise `title`, `artist`, `id` (of MusicBrainz, empty for a song she already knew), `feeling` (`love`, `like`, `neutral`, `dislike`, `hate`), `new`, and `saying`, her own line for a few special songs. 502 with `FINJA-552` means that MusicBrainz could not be asked. The service sends at most one request per second, as MusicBrainz demands.

#### Query Parameters

**`/get/songs`** — Browse the Knowledge Base:
- `artist` — Filter by artist name (fuzzy, case-insensitive)
- `genre` — Filter by genre/tag
- `limit` — Max results, 0 to 9999 (default: 500)

**`/get/song_features`** — Look up a specific song:
- `title` — Song title
- `artist` — Artist name

### Response Structure (`/get/Finja`)

```json
{
  "reaction": "Still a banger.",
  "genres": "2020s, tekno, speed up",
  "title": "About You",
  "artist": "Rütekker",
  "context": "offline",
  "updated_at": "2026-01-07T16:20:00+00:00"
}
```

---

## 🛠️ Development

### File Structure

```
finja-music-docker-spotify/
├── app.py                  # Main application logic
├── authorize_spotify.py    # Links a Spotify account, login goes into OpenBao
├── core/                   # Errors, OpenBao access, song memory and MusicBrainz
├── jcomm/                  # Signed requests (vendored, do not edit)
├── contracts/              # Error manifest and request schemas
├── config_min.json         # Core settings
├── docker-compose.yml      # Service definition
├── Dockerfile              # Image build instructions
├── requirements.txt        # Direct dependencies
├── requirements.lock       # Hash-checked versions for the image
├── test_music_app.py       # Unit & Integration tests
├── test_openbao_login.py   # OpenBao and account linking tests
├── test_song_memory.py     # Song memory tests
├── test_opinion.py         # Tests for songs that somebody names
├── import/                 # memory.json files of earlier versions to take over
├── jank_scraper.js         # Spicetify BPM/Key scraper extension
├── merge_bpm.py            # Migration tool: merge scraped BPM data into KB
├── .env.example            # Host settings for compose, no secrets
├── .gitignore
├── .dockerignore
├── Memory/                 # Data folder
│   ├── memory.json         # Every song she remembers
│   ├── old_songs.json      # Songs of earlier versions as they were
│   ├── reactions.json      # Config for text output
│   └── contexts.json       # Config for scoring context
└── SongsDB/                # Knowledge Base
    └── songs_kb.json       # Song database
```

### Running Tests

This project includes a comprehensive test suite.

```bash
pip install -r requirements.txt pytest httpx2
pytest .
```

---

## 🎵 BPM Enrichment Pipeline

The system can enrich songs with BPM, Key, and audio features using two tools:

### `jank_scraper.js` — Spicetify Extension

A Spicetify custom app that scrapes BPM and Key data directly from Spotify's DJ mode UI. Install it as a Spicetify extension and it will automatically POST data to `http://127.0.0.1:8080/submit` whenever a new song plays.

**Features:**
- Auto-detects song changes (polls every 2s)
- Reads BPM/Key from Spotify's `dj-info` UI elements
- Uses `127.0.0.1` instead of `localhost` (IPv6/IPv4 routing fix)

### `merge_bpm.py` — Migration Tool

Merges scraped BPM/Key data from `SongsDB/fertige_bpm_keys.json` into the main `songs_kb.json`. Run it after collecting data with the scraper.

```bash
python merge_bpm.py
```

- Creates automatic backups before merging
- Skips songs that already have BPM data
- Reports detailed statistics

---

## 🔧 Troubleshooting

### Spotify Issues

**Problem:** `FINJA-408 Spotify login expired or was revoked (invalid_grant)` / `/health` shows `reauthorization_needed`
- **Cause:** Spotify ends refresh tokens 6 months after the login (since July 2026), or access was removed in your Spotify account.
- **Fix:** Link the account again: `docker exec -it finja-musik-api python authorize_spotify.py`. The service notices the new login within a minute, no restart needed.
- **All-in-One edition:** `python spotify_reauth.py --all-in-one-config <path>/config/config_spotify.json` renews its token on the PC.
- **Note:** Development-mode Spotify apps need the app owner to have Spotify Premium (since February 2026).

**Problem:** "Unknown" genre/reaction
- **Cause:** The song is not in `SongsDB/songs_kb.json`.
- **Fix:** Add the song to the KB or check `reactions.json` for fallback policies.

### Flare & Analytics (optional)

`ANALYTICS_ENABLED`, `ANALYTICS_ENDPOINT` (https), `ANALYTICS_KEY` and `ANALYTICS_CA_FILE` in the settings record switch it on; without them there is no thread and no network traffic. Batches are signed with the project's own key. The probe answers only Flare's signature.

Errors: `FINJA-408` Spotify login expired/revoked or not configured (Flare asks a person), `FINJA-522` the polling loop, `FINJA-523` an unexpected request failure, `FINJA-524` the diagnostics probe, `FINJA-542` OpenBao cannot be reached.

### Docker Issues

**Problem:** Port 8022 already in use
- **Solution:** Change the port mapping in `docker-compose.yml`.
  ```yaml
  ports:
    - "8023:8022"
  ```

**Problem:** Permissions error in `Memory/`
- **Solution:** Ensure the host user owns the mapped directories.
  ```bash
  sudo chown -R $USER:$USER Memory Nowplaying SongsDB
  ```

---

## 🔒 Security

### Best Practices

- ⚠️ **Keep** Spotify credentials and keys in OpenBao, never in a file of this folder
- ⚠️ **Never share Spotify Tokens** publicly
- ⚠️ **Never publish the port without TLS**; the signature protects who may ask, TLS what is answered

`.gitignore` already covers `private/`, `.env`, caches, and the real (vs. seed/example)
`Memory/`/`SongsDB/` data files — see the repo's own `.gitignore` for the full list.

---

## 🤝 Contributing

We welcome contributions! Here's how:

1. **Fork the repository**
2. **Create a feature branch** (`git checkout -b feature/amazing-logic`)
3. **Make your changes**
4. **Run tests** (`pytest .`)
5. **Commit your changes** (`git commit -m 'Add amazing logic'`)
6. **Push to branch** (`git push origin feature/amazing-logic`)
7. **Open a Pull Request**

---

## 💖 Acknowledgments

- **FastAPI** — Modern high-performance web framework
- **Requests** — Reliable HTTP client
- **Docker** — Containerization magic

---

*Finja says: "Music is the answer. 🎧"*

---

## 📄 License

**MIT** © J. Apps (JohnV2002 / Sodakiller1) — full text: repository root [`LICENSE`](../../LICENSE).

Keep copyright notices in source (MIT). Extra UI/log credits are appreciated, not required beyond MIT.

Ecosystem exceptions (assets, Apache modules): root [README — License & Usage](../../README.md#license--usage).

---

## 🆘 Support & Contact

- **Email:** contact@jappshome.de
- **Website:** [jappshome.de](https://jappshome.de)
- **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
