# 🌦️ Finja Weather API v1.3.0

A weather microservice built for the **Finja AI Ecosystem**. It fetches normalized weather data for a place via a pluggable provider abstraction.

**Important:** This module knows **no users and stores no consent**; that lives on the Finja side. A place is personal data, though: it is rounded to about 1 km before anything else happens, only the rounded place reaches a provider, it is remembered in memory without any name and forgotten after three hours at the latest. No files, no backups.

---

## 🆕 Changes (v1.3.0)

- **Signed access:** only declared services may ask (`communication_contract.json`), instead of one shared token. Without a configured key nobody gets in; before, everybody did. The port listens on loopback.
- **Places stay private:** rounded at the door. Before, an answer from memory carried the exact place of whoever had asked first.
- **The Google key cannot leak:** it travels in a header and no longer appears in an error, a log or `/stats`.
- **OpenBao instead of `.env`**, own read-only access (`FINJA-543` when it cannot be reached).
- **Docker:** healthcheck, unprivileged user, pinned image, hash-checked dependencies. A slow provider no longer blocks the other requests.

## 🆕 Changes (v1.2.0)

- **Hardened host override:** `docker-compose.dockervm.yml` layers the hardened workload host on top of `docker-compose.yml`: settings come from a file the host renders from OpenBao into RAM (`/run/japps/<project>/.env`), the root filesystem is read-only and the LAN bind address is host configuration, never committed.

## 🆕 Changes (v1.1.0)

- **Secrets in `private/`:** real settings live in `private/.env` (folder in `.gitignore`); `docker-compose.yml` reads it.
- **Flare & Analytics (optional, off by default):** with `ANALYTICS_ENABLED=true`, errors plus CPU/RAM go to the Analytics Collector, which hands repeated errors to Flare. The container joins the private Flare network.
  - `FINJA-535` a provider (Open-Meteo/Google) failed: **logged only**, never sent to Flare (an external outage cannot be repaired in code)
  - `FINJA-108` the Google key is missing (Flare asks a person instead of repairing)
  - `FINJA-536` an unexpected request failure, `FINJA-537` the owner-only probe `GET /diagnostics/probe?token=…` (`WEATHER_PROBE_TOKEN`)

## ✨ Features

- **Provider Abstraction**: Switch easily between different weather providers.
  - **`open-meteo`** (Default): Free, no API key required, no billing. Perfect for self-hosting.
  - **`google`**: Google Maps Platform Weather API; requires a GCP billing account and API key. Pollen and Air Quality come from this provider.
- **REST API (FastAPI)**: Lightweight JSON endpoints, only for signed requests of declared services.
- **Smart Location Caching**: To minimize upstream API calls (critical for paid APIs like Google), weather is cached based on *rounded* coordinates (approx. 1.1km grid). 10 users in the same town share a single upstream API call per TTL window!
- **Consensus Cross-Check**: On `/current`, cross-checks the other provider and leans toward rain on disagreement (a missed rain is worse than a false alarm). Only fires when a second provider is usable (Google needs a key). Enabled by default via `WEATHER_CONSENSUS=1` — set it to `0` if you'd rather only ever hit one provider.
- **In-Memory Telemetry**: Self-contained counters, request durations, and cache hit-rates exposed via the `/stats` endpoint.

---

## 📁 Project Structure

| File | Description |
|------|-------------|
| `weather_api.py` | Main FastAPI application — REST endpoints and cache logic |
| `providers.py` | Provider implementations (Open-Meteo, Google) and WMO mapping |
| `core/` | Structured errors and the settings from OpenBao |
| `jcomm/` | Signed requests (vendored, do not edit) |
| `contracts/` | Error manifest and request schemas |
| `test_weather.py` | Smoke test script to verify API health and endpoints against a running instance |
| `test_weather_api.py` | Unit tests: signatures, places, caching, consensus merge, error mapping (mocked providers) |
| `test_providers.py` | Unit tests: WMO condition mapping, Open-Meteo/Google parsing (mocked HTTP) |
| `test_settings.py` | Unit tests: settings from OpenBao |
| `test_docker_config.py` | Config tests: Dockerfile/Compose sanity checks |
| `Dockerfile` | Container image: Python + Uvicorn + FastAPI |
| `docker-compose.yml` | Maps port 8095 to the container |
| `requirements.txt`, `requirements.lock` | Direct dependencies and the hash-checked versions for the image |
| `.env.example` | Names of all settings |
| `.dockerignore` | Excludes dev/test files from the Docker build context |

---

## 🚀 Setup & Installation

### 1. Prepare OpenBao

The service signs in with its own AppRole, which may only read `secret/finja-weather/settings`. Put these files into a folder and mount it read-only to `/run/secrets/finja-weather` (or name another folder in `FINJA_WEATHER_BAO_DIR`):

| File | Content |
|------|---------|
| `address` | `https://...` address of OpenBao |
| `ca.crt` | the CA that signed its certificate |
| `role_id`, `secret_id` | the AppRole |

### 2. Fill the Settings

The record holds the names listed in `.env.example`. Every calling service gets its own key `JCOMM_KEY_<SERVICE>` (32 random bytes, base64url) and has to be named in `communication_contract.json`. A local run without OpenBao reads the same names from the environment.

### 3. Choose a Provider (Optional)

The default is `WEATHER_PROVIDER=open-meteo`. For Google set `WEATHER_PROVIDER=google` and `GOOGLE_WEATHER_API_KEY`.

### 4. Start the Container

```bash
docker compose up -d --build
```
The service listens on `127.0.0.1:8095`. Between two machines the way has to be TLS, so publish the port only behind a TLS relay.

### 5. Run the Smoke Test

```bash
JCOMM_KEY_FINJA_NERVEN_ZENTRALE_V3=<key> python test_weather.py
```

---

## 💻 API Reference

### Authentication
Everything except `/health` needs a request signed with jcomm (RFC 9421, HMAC-SHA256, one key per calling service). Unsigned or changed requests get 401, a service that is not declared for a path 403, a repeated request 409.

| Method | Path | Body | Description |
|--------|------|------|-------------|
| `GET` | `/health` | *None* | Whether the service answers. *(No signature)* |
| `GET` | `/stats` | *None* | Telemetry snapshot (cache hits, latency, last error), never a place. |
| `POST` | `/current` | `{latitude, longitude, [provider]}` | Returns normalized current weather. |
| `POST` | `/forecast` | `{latitude, longitude, days, [provider]}` | Returns a daily forecast for X days (1-16). |
| `POST` | `/pollen` | `{latitude, longitude, days}` | Returns pollen index (GRASS/TREE/WEED). **Google provider only.** |
| `POST` | `/air-quality`| `{latitude, longitude}` | Returns AQI, category, and health recommendations. **Google provider only.** |

### Normalized Schema (Provider-Agnostic)

The API responds with standard metric units regardless of the upstream provider. `latitude` and `longitude` are always the rounded place:
- **Current**: `provider, latitude, longitude, time, is_day, temperature_c, feels_like_c, humidity_pct, precipitation_mm, wind_kmh, wind_dir_deg, weather_code, condition, duration_ms, cached, cache_age_s`
- **Forecast**: Returns an array of `days`, each containing: `date, temp_max_c, temp_min_c, precipitation_mm, precip_prob_pct, wind_max_kmh, uv_index, weather_code, condition`

---

## 🧪 Running Tests

Unit tests mock all outbound HTTP calls — no real provider API key or running
container needed.

```bash
pip install -r requirements.txt pytest pyyaml httpx2
pytest .
```

**API Tests** (signatures, places, caching, consensus merge, error mapping):
```bash
pytest test_weather_api.py -v
```

**Provider Tests** (WMO mapping, Open-Meteo/Google parsing, mocked HTTP):
```bash
pytest test_providers.py -v
```

**Docker Config Tests** (Dockerfile/Compose sanity):
```bash
pytest test_docker_config.py -v
```

`test_weather.py` is a separate **smoke test**, not a pytest suite — it hits a
*running* instance for a live end-to-end check:
```bash
docker compose up -d --build
JCOMM_KEY_FINJA_NERVEN_ZENTRALE_V3=<key> python test_weather.py
```

---

## 🧰 Troubleshooting

| Problem | Solution |
|---------|----------|
| **401** | The request is unsigned, changed or signed with a key the service does not know. Check `JCOMM_KEY_<SERVICE>` in the settings record. |
| **The container restarts with `FINJA-543`** | OpenBao cannot be reached or the mounted files cannot be read. |
| **502 Bad Gateway / Provider Error** | The upstream provider (Open-Meteo or Google) is down or rejecting the request. Check `docker logs finja_weather`. |
| **Pollen / Air Quality returning 502** | These endpoints require the `google` provider. Ensure `GOOGLE_WEATHER_API_KEY` is set and has the specific APIs enabled in GCP. |
| **Changed settings not applying** | They are read at the start: restart the container. |

---

## 📜 License

**MIT** © J. Apps — full text: repository root [`LICENSE`](../LICENSE).  


## 🆘 Support & Contact

-   **Email:** contact@jappshome.de
-   **Website:** [jappshome.de](https://jappshome.de)
-   **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
