# 🖼️ Finja Photos v1.1.0

A small service for the **Finja AI Ecosystem** that lets Finja find and show photos from the owner's own [Immich](https://immich.app) and sort them into albums. It is the only way from Finja to the photo library.

**Important:** Finja runs on a public website, the photos are private. So Finja gets neither the key for Immich nor a way to it. This service holds the key, answers only signed requests, and keeps nothing on a disk: no photo, no word of a search, no name of an album, not even in its log.

---

## 🆕 Changes (v1.1.0)

- **Albums:** list, make, fill and rename them, and take photos out again. No album and no photo can be deleted.
- **Trips:** finds days in a row far away from home among the photos that are in no album yet. It only counts days and places, no AI sees a photo.
- **The key for Immich** may now have five more permissions (see below). With the old key everything else goes on as before.

**v1.0.1:**

- **Small copies are really small:** at most 400 pixels, even when Immich is set to larger ones. Before, twelve of them were twelve megabytes.
- **The first search after a break** may take up to 50 seconds: Immich then loads its model from the disk first.

**v1.0.0:**

- **First version**, for Immich 4: search by looks, day, place, person and text in the picture; small copies of single photos.

---

## 🔒 What it can and cannot do

| Can | Cannot |
|-----|--------|
| Search the timeline of the account the key belongs to | See anything that was archived, hidden, locked or put into the trash |
| Say number, day, place and kind of a photo | Tell file names, exact coordinates or the camera |
| Pass on the small copies that Immich has made itself | Fetch an original |
| Make, fill and rename albums of this account, take photos out of them | Delete an album, touch an album of somebody else, share one |
| Find trips among photos without an album | Change, move or delete a photo |

The key for Immich gets **exactly** these permissions:

- to look: `asset.read`, `asset.view`, `person.read`
- for albums, all five or none: `album.read`, `album.create`, `album.update`, `albumAsset.create`, `albumAsset.delete`

`albumAsset.delete` only takes a photo out of an album, the photo stays in the library. Immich itself refuses everything else, even if this service were taken over. The service looks this up itself: a key that may do more or less is not used at all.

---

## 📁 Project Structure

| File | Description |
|------|-------------|
| `photos_api.py` | The service: signatures, limits, answers |
| `immich.py` | Everything that is ever asked of Immich |
| `trips.py` | How trips are found |
| `core/` | Structured errors and the settings from OpenBao |
| `jcomm/` | Signed requests (vendored, do not edit) |
| `contracts/` | Error manifest and request schemas |
| `Dockerfile`, `docker-compose.yml`, `docker-compose.dockervm.yml` | The container; the last file is for the hardened workload host |
| `test_*.py`, `conftest.py` | Tests against an invented Immich, without network |

---

## 🚀 Setup & Installation

### 1. Create the Key in Immich

Log in as the person whose photos Finja may show, open **Account Settings → API Keys → New API Key**, and tick only the permissions named above.

### 2. Prepare OpenBao

The service signs in with its own AppRole, which may only read `secret/finja-photos/settings`. Put these files into a folder and mount it read-only to `/run/secrets/finja-photos` (or name another folder in `FINJA_PHOTOS_BAO_DIR`):

| File | Content |
|------|---------|
| `address` | `https://...` address of OpenBao |
| `ca.crt` | the CA that signed its certificate |
| `role_id`, `secret_id` | the AppRole |

The record holds the names listed in `.env.example`. Every calling service gets its own key `JCOMM_KEY_<SERVICE>` (32 random bytes, base64url) and has to be named in `communication_contract.json`. A local run without OpenBao reads the same names from the environment.

### 3. Start the Container

```bash
docker compose up -d --build
```

It joins the Docker network of Immich (`immich_default`, or the one named in `IMMICH_NETWORK`), so the key never leaves the machine. `IMMICH_URL` therefore names the container, for example `http://immich-server:2283`; everything else has to be `https`. The service listens on `127.0.0.1:8092`. Between two machines the way has to be TLS, so publish the port only behind a TLS relay.

---

## 💻 API Reference

Everything except `/health` needs a request signed with jcomm (RFC 9421, HMAC-SHA256, one key per calling service). Unsigned or changed requests get 401, a service that is not declared 403, a repeated request 409.

| Method | Path | Body | Description |
|--------|------|------|-------------|
| `GET` | `/health` | *None* | Whether the service answers. *(No signature)* |
| `POST` | `/search` | `{[words], [text], [people], [places], [album], [since], [until], [kind], [limit]}` | Photos that fit. Without any wish: the newest ones. |
| `GET` | `/albums` | *None* | The account's own albums: `{id, name, count, since, until, shared}`. |
| `GET` | `/albums/{id}` | *None* | One of them with its `photos`, at most 2000. |
| `POST` | `/albums` | `{name, photos}` | A new album. `added` says which photos Immich has really taken. |
| `POST` | `/albums/{id}` | `{[name], [add], [remove]}` | Another name, photos into it or out of it. The answer holds `added` and `removed`, so that a change can be taken back. |
| `GET` | `/trips` | *None* | At most twelve trips, the newest first: `{since, until, place, kind, count, photos}`. |
| `GET` | `/trips/{since}/{until}` | *None* | All photos of one of these trips that are in no album. |
| `GET` | `/photos/{id}/{size}` | *None* | A small copy, `small` (at most 400 pixels) or `large` (the preview of Immich, about 1440 pixels or more). JPEG or WebP. |

The answer of a search: `{photos: [{id, day, place, kind}], people, place, unknown}`.

- `words` are compared with the looks of the photos. Immich always has a "most similar" photo, so the last ones may not fit any more.
- `people` are names of faces in Immich; all of them have to be in the picture. An unknown name gives no photos and `unknown: ["person"]`.
- `places` are names of the same place, for example in two languages. An unknown one is looked for by its looks, and stands in `unknown`.
- `album` is the name of an album, or how it begins. An unknown one gives no photos and `unknown: ["album"]`.
- A trip is at least twelve photos more than 50 kilometres away from home, with at most two days without a photo in between. Home is where somebody has taken photos on the most different days of a year. The trips found last are kept in memory until the next time.
- `since` and `until` are days (`2024-07-03`), as they were where the photo was taken.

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
| **`FINJA-547` in the log** | OpenBao cannot be reached, `IMMICH_URL` or `IMMICH_KEY` is missing, Immich refuses the key, or the key has more or fewer permissions than agreed (the log says which). |
| **502, `FINJA-545` in the log** | Immich is off or does not answer in time. |
| **The container does not start: network not found** | Start Immich first, or name its network in `IMMICH_NETWORK`. |
| **Changed settings not applying** | They are read at the start: restart the container. |

---

## 📜 License

**MIT** © J. Apps — full text: repository root [`LICENSE`](../LICENSE).  
Ecosystem notes: root [README — License & Usage](../README.md#license--usage).

---

## 🆘 Support & Contact

If you have any questions or problems, you can reach me here:

-   **Email:** contact@jappshome.de
-   **Website:** [jappshome.de](https://jappshome.de)
-   **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
