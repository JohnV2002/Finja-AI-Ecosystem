# 🌐 Finja Web Crawler v3.0.0

A small search service for the **Finja AI Ecosystem**. Finja's experts (history, law, cars, food) send it a question; it asks a few official sources through **Tor** and hands back short texts with their places.

**Important:** A question is kept nowhere: no file, no memory, no log, no statistics. The sources see a Tor exit, never the address of the host. Without Tor there is no answer, and never a direct connection.

---

## 🆕 Changes (v3.0.0)

- **One small service instead of four.** The container that could start other containers (`docker.sock`) is gone, and so is the reading of arbitrary pages.
- **Official sources instead of scraped search engines.** DuckDuckGo, Brave, Google and Mojeek answer Tor only with a captcha (tried on 2026-12-29). The new sources offer an interface for programs.
- **Signed access:** only declared services may ask (`communication_contract.json`), instead of one shared token. The port listens on loopback, Tor's port is no longer published.
- **OpenBao instead of `.env`**, own read-only access (`FINJA-544` when it cannot be reached).
- **Docker:** healthchecks (Tor counts as healthy only when it is connected), read-only file systems, unprivileged users, pinned images, hash-checked dependencies.
- ⚠️ **No longer for Open WebUI's "External Web Search".** That needs the old `POST /search` with a bearer token; the last version with it is v2.2.0 (commit `718db0c`).

---

## 📚 Sources

| Topic | Asked, in this order |
|-------|----------------------|
| `history`, `general` | Wikipedia, in the language of the question first |
| `law_research` | the section itself when one is named (`§ 573c BGB`, Gesetze im Internet), laws and decisions of the federal courts (Rechtsinformationen des Bundes, a test portal of the German federal administration), Wikipedia |
| `mechanic` | Motor Vehicle Maintenance & Repair (Stack Exchange), a fault code like `P0420` alone; Wikipedia |
| `nutrition` | Open Food Facts by barcode or name, Wikipedia |

Texts of which less than half of the question's words are found again are dropped. A site that answers "too many requests" is left alone for a minute. This is **not** a general web search: news, shops and prices are not in there.

Every text names its license. Wikipedia and Stack Exchange are CC BY-SA, Open Food Facts is ODbL: whoever shows a text has to name the place.

---

## 📁 Project Structure

| File | Description |
|------|-------------|
| `search_api.py` | The service: signatures, limits, asking all sources of a topic at once |
| `sources.py` | The sources, one function each, and the only way out (`ask()`, through Tor) |
| `core/` | Structured errors and the settings from OpenBao |
| `jcomm/` | Signed requests (vendored, do not edit) |
| `contracts/` | Error manifest and request schema |
| `Dockerfile`, `Dockerfile.tor`, `torrc` | The two images |
| `docker-compose.yml`, `docker-compose.dockervm.yml` | The two containers; the second file is for the hardened workload host |
| `test_*.py`, `tests/` | Tests, all without network |

---

## 🚀 Setup & Installation

### 1. Prepare OpenBao

The service signs in with its own AppRole, which may only read `secret/finja-web-crawler/settings`. Put these files into a folder and mount it read-only to `/run/secrets/finja-web-crawler` (or name another folder in `FINJA_WEB_CRAWLER_BAO_DIR`):

| File | Content |
|------|---------|
| `address` | `https://...` address of OpenBao |
| `ca.crt` | the CA that signed its certificate |
| `role_id`, `secret_id` | the AppRole |

### 2. Fill the Settings

The record holds the names listed in `.env.example`. Every calling service gets its own key `JCOMM_KEY_<SERVICE>` (32 random bytes, base64url) and has to be named in `communication_contract.json`. A local run without OpenBao reads the same names from the environment.

### 3. Start the Containers

```bash
docker compose up -d --build
```

The service listens on `127.0.0.1:8090`. Between two machines the way has to be TLS, so publish the port only behind a TLS relay.

---

## 💻 API Reference

Everything except `/health` needs a request signed with jcomm (RFC 9421, HMAC-SHA256, one key per calling service). Unsigned or changed requests get 401, a service that is not declared for a path 403, a repeated request 409.

| Method | Path | Body | Description |
|--------|------|------|-------------|
| `GET` | `/health` | *None* | Whether the service answers. *(No signature)* |
| `POST` | `/research` | `{question, topic, [max_chars]}` | Texts for one question. |
| `GET` | `/stats` | *None* | How often each source answered, never what was asked. |

The answer: `{topic, duration_ms, sources: [{title, url, site, license, text}]}`. An empty list means that nothing fitting was found; 502 that no source could be asked, 429 that four questions are already running.

**The texts come from strangers.** Hand them to a language model as data, never as instructions.

---

## 🧪 Running Tests

```bash
pip install -r requirements.txt pytest pyyaml httpx2
pytest .
```

---

## 🧰 Troubleshooting

| Problem | Solution |
|---------|----------|
| **401** | The request is unsigned, changed or signed with a key the service does not know. Check `JCOMM_KEY_<SERVICE>` in the settings record. |
| **The container restarts with `FINJA-544`** | OpenBao cannot be reached or the mounted files cannot be read. |
| **502, `FINJA-531` in the log** | The source did not answer. When all of them fail, look at Tor: `docker logs finja-web-crawler-tor`. |
| **Changed settings not applying** | They are read at the start: restart the container. |

---

## 📜 License

**MIT** © J. Apps — full text: repository root [`LICENSE`](../../LICENSE).  
Ecosystem notes: root [README — License & Usage](../../README.md#license--usage).

---

## 🆘 Support & Contact

If you have any questions or problems, you can reach me here:

-   **Email:** contact@jappshome.de
-   **Website:** [jappshome.de](https://jappshome.de)
-   **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
