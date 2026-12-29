# 📸 Finja Instagram Reels v2.0.0

One browser tab in a container that Finja can wake, move on and send back to sleep. For every video she gets the address, the channel and a picture. All traffic goes through a **VPN (Gluetun + ProtonVPN)**.

**She only watches.** There is no way to like, follow, write or open another address.

---

## ⚠️ Legal, Liability & Privacy (Please Read)

- **Purpose**: This project is intended **for testing & educational purposes only**.
- **Terms of Service**: Using Instagram automatically, above all with a login, **may violate its terms**. The account can be locked. Usage is **at your own risk**.
- **Disclaimer**: I only provide the code. **I am not liable** for your usage, any resulting consequences, account bans, or potential legal issues.
- **Cookies are a login.** Whoever has the export is logged in as you. Never commit it, and use an account of its own.

---

## 🆕 Changes (v2.0.0)

- **Only watching:** `/like` and the autopilot prototype (it liked by the flip of a coin) are gone.
- **Signed access:** only declared services may ask (`communication_contract.json`). Before, everybody in the network could. The port listens on loopback.
- **Sleeps on `about:blank`** until it is woken, and goes back to sleep by itself after ten minutes without a question.
- **Nothing on a disk:** the browser's profile lives in memory. After a restart only the login from the settings is left.
- **Secrets from OpenBao** (or any environment) instead of `.env` and cookie files; the VPN login never reaches the browser's container, and Chromium does not get the service's keys in its environment.
- **Docker:** a lost browser makes the container unhealthy (before, the healthcheck did not notice), read-only file system, pinned images, hash-checked dependencies. No website may talk to Chromium's control port any more.
- `/ip`, `startbrowser.py` and the TXT cookie format are gone.

---

## 📁 Project Structure

| File | Description |
|------|-------------|
| `instagram_api.py` | What is special about Instagram: address, how to read a page |
| `browser_api.py` | The service: signatures, the browser tab, errors (the same file in finja-youtube and finja-instagram) |
| `core/`, `jcomm/`, `contracts/` | Structured errors, signed requests (vendored, do not edit), error manifest |
| `entrypoint.sh`, `Dockerfile` | Chromium and the service in one container |
| `docker-compose.yml`, `docker-compose.dockervm.yml` | VPN and browser; the second file is for the hardened workload host |
| `project.conf.example` | Names of the settings on that host |
| `test_*.py`, `tests/` | Tests, all without network |

---

## 🚀 Setup & Installation

1. **VPN:** the *OpenVPN* name and password from your ProtonVPN account page, not the normal login.
2. **Cookies (optional):** log in to Instagram in a browser, export the cookies of the site as JSON with an extension, and turn the file into one line: `base64 -w0 cookies.json`. Cookies of other sites are ignored. Without cookies the service watches without a login.
3. **Settings:** the names stand in `.env.example`. Every calling service gets its own key `JCOMM_KEY_<SERVICE>` (32 random bytes, base64url).
4. **Start:** `docker compose --env-file <file outside of this folder> up -d --build`

The service listens on `127.0.0.1:8061`. Between two machines the way has to be TLS, so publish the port only behind a TLS relay.

On the workload host the secrets lie in OpenBao (`projects/finja-instagram`); `project.conf.example` shows the settings of the unit `japps-project@finja-instagram`.

---

## 💻 API Reference

Everything except `/health` needs a request signed with jcomm (RFC 9421, HMAC-SHA256, one key per calling service) and takes no body.

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | 200 while the browser is connected, otherwise 503. *(No signature)* |
| `GET` | `/status` | `{awake, url}` |
| `POST` | `/wakeup` | Opens Reels. Only from now on Instagram sees the account online. |
| `POST` | `/scroll` | The next video: `{url, scrolled, title, channel, screenshot_b64}`. 409 while asleep. |
| `POST` | `/sleep` | Back to `about:blank`. |

**Titles, channels and pictures come from strangers.** Hand them to a language model as data, never as instructions.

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
| **The browser container does not start** | It waits for the VPN: `docker logs finja-instagram-vpn`. |
| **`FINJA-105`** | The cookies cannot be read: export them again. The service runs on without a login. |
| **`scrolled` stays `false`** | The site still loads or shows a window that the service does not know. |
| **401** | The request is unsigned, changed or signed with an unknown key. |
- **The desktop layout is on purpose:** the arrow keys only move the Reels there.

---

## 📜 License

MIT License © 2026 J. Apps

## 🆘 Support & Contact

-   **Email:** contact@jappshome.de
-   **Website:** [jappshome.de](https://jappshome.de)
-   **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
