#!/usr/bin/env python3
"""
======================================================================
          Finja's Brain & Knowledge Core - Docker Spotify
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module: finja-music-docker-spotify
  Author: J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.7.2
  Description: Core logic for Spotify integration, knowledge base
               lookups, and reaction generation.

  ✨ New in 1.7.2:
    • The usual spelling of an artist wins, too, so a typing mistake is no new song

  📜 Changelog 1.7.1:
    • MusicBrainz is asked again when it is busy, and the usual spelling of a title wins

  📜 Changelog 1.7.0:
    • POST /opinion: what Finja thinks of a song that somebody names. She learns new ones for good,
      without a name and without a date; MusicBrainz says whether there is such a song (FINJA-552)

  📜 Changelog 1.6.0:
    • The songs of earlier versions are taken over into today's memory, once, from
      memory.json and from import/*.json; the originals stay in old_songs.json
    • What Finja loves stays: feelings no longer fade, and a dislike is remembered
    • She has a feeling about every song she remembers, also outside the database
    • Loved songs get one of her "like" texts instead of "..."
    • A title only counts as known when the artist fits, too

  📜 Changelog 1.5.0:
    • Settings and the Spotify login come from OpenBao, a renewed login is stored
      there at once (FINJA-542 when it cannot be reached); no .env file any more
    • Everything except / and /health only answers signed requests (jcomm)
    • Finja's song memory is never overwritten when it could not be read
    • No pickle cache: the song index is rebuilt from JSON in milliseconds
    • Songs are only logged with "debug": true; the memory keeps days, not times

  📜 Changelog 1.3.1:
    • Module version aligned (spotify_reauth.py hidden-file fix); no change here

  ✨ Changelog 1.3.0:
    • An expired or revoked Spotify login (invalid_grant; Spotify ends refresh
      tokens 6 months after the login since July 2026) is FINJA-408: reported
      once per attempt, three quick tries, then a retry every 15 minutes
      instead of a failing refresh every 5 seconds; spotify_reauth.py renews it
    • HTTP 429 waits for Retry-After; 401 forces a fresh access token
    • /health shows the Spotify state; unexpected loop/request failures are
      FINJA-522/523; owner-only /diagnostics/probe (FINJA-524)
    • Analytics Contract sender (off unless ANALYTICS_ENABLED)

  📜 Changelog 1.2.0:
    • Version number aligned with the rest of the finja-music-docker-spotify
      module (2026-07-20) -- no functional changes in this file specifically

  📜 Changelog 1.1.0:
    • Translated all comments, logs, and documentation to English
    • Updated fallback text to "Unknown"
    • Updated copyright to 2026 and standard file header
    • Fixed SonarQube issue python:S5754 (replaced bare excepts)
    • Fixed SonarQube issue python:S1192 (defined regex constants)
    • Fixed SonarQube issue python:S3358 (refactored nested ternary)
    • Fixed SonarQube issue python:S3776 (reduced cognitive complexity)

  📜 Features:
    • Real-time connection to Spotify API for monitoring playback.
    • Dynamic & intelligent song reactions based on a local Knowledge Base (KB).
    • Context-sensitive reaction system adapting to moods (e.g., game state).
    • Long-term memory for songs with "Decay" function to handle repetitions.
    • Highly customizable scoring system with biases for artists, genres, and moods.
    • "Special Rule" engine for predefined reactions to specific songs/artists.
    • Automatic detection of song versions like "Nightcore", "Speed Up", "Remix".
    • Efficient caching of the song index for fast load times.
    • Output of reactions to text files and via integrated FastAPI Web API.
    • Fully configurable via JSON files for maximum flexibility.

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""
import json
import logging
import math
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Annotated, Optional, Tuple, Dict
from datetime import datetime, timezone

import requests
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from analytics_sender import AnalyticsConfig, AnalyticsSender
from core.exceptions import (
    AnalyticsDeliveryError,
    AppError,
    MusicDockerApiUnexpectedError,
    MusicDockerDiagnosticsProbeError,
    MusicDockerLoopError,
    MusicLookupError,
    MusicTokenStoreError,
    SpotifyReauthorizationRequiredError,
)
from core.musicbrainz import MusicBrainz
from core.openbao import MusicVault
from core.song_memory import FEELINGS, adopt, artist_feeling, normalize, overall_score, same_artist
from jcomm import Accepted, Receiver, Refusal, env_keys
from listening_stats import average_listen_seconds

VERSION = "1.7.2"

# --- Paths & Config ---
SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPT_DIR / "config_min.json"
cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

# The service reads its own OpenBao records into process memory.
vault = MusicVault(os.getenv("FINJA_MUSIC_BAO_DIR", "/run/secrets/finja-musik-api"))
settings = vault.settings()

OUTPUT_DIR = (SCRIPT_DIR / cfg.get("fixed_outputs", "Nowplaying")).resolve()
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
REACTION_TXT = OUTPUT_DIR / "spotify_reaction.txt"
GENRES_TXT   = OUTPUT_DIR / "spotify_genre.txt"

# Legacy compatibility: optional double underscore
REACTION_TXT_LEGACY = OUTPUT_DIR / "spotify__reaction.txt"

# --- Utils ---
DEBUG = bool(cfg.get("debug", False))
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", stream=sys.stdout)
LOGGER = logging.getLogger("finja_music")

# Regex patterns (SonarQube S1192)
RE_NON_ALPHANUMERIC = r"[^\w\s]"
RE_MULTI_SPACE = r"\s{2,}"

def log(msg):
    """Writes one line to the service log."""
    LOGGER.info("%s", msg)

def _report_analytics_problem(problem: dict) -> None:
    error = AnalyticsDeliveryError(str(problem.get("message") or "analytics delivery failed"),
                                   reason=problem.get("reason"), retry=problem.get("retry"))
    log(f"{error.code} {error} context={error.context}")


_analytics_config, _analytics_problem = AnalyticsConfig.from_environment(SCRIPT_DIR, settings, version=VERSION)
analytics = AnalyticsSender(_analytics_config, root=SCRIPT_DIR, on_failure=_report_analytics_problem)
_last_reported: Dict[str, float] = {}


def report_failure(error: AppError) -> None:
    """One structured log line and, when analytics is on, one error.occurrence event."""
    log(f"{error.code} {error} context={error.context}")
    analytics.record_exception(error)


def report_throttled(error: AppError, every_s: float = 60.0) -> None:
    """Same code and cause type at most once per minute, so a 5 s loop cannot flood the log or the collector."""
    cause = getattr(error, "cause", None)
    key = f"{error.code}:{type(cause).__name__ if cause else ''}"
    now = time.time()
    if now - _last_reported.get(key, 0.0) >= every_s:
        _last_reported[key] = now
        report_failure(error)


def dbg(msg):
    """Prints a debug message if debug mode is enabled."""
    if DEBUG:
        log(msg)

def atomic_write(path: Path, text: str):
    """Writes text to a file atomically (write to temp, then rename)."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")  # NOSONAR
    tmp.replace(path)

def write_reaction(text: str):
    """Writes the reaction text to the output file(s)."""
    atomic_write(REACTION_TXT, text)
    try:
        if REACTION_TXT_LEGACY.exists():
            atomic_write(REACTION_TXT_LEGACY, text)
    except OSError as exc:
        report_throttled(MusicDockerLoopError("The legacy reaction file could not be written", cause=exc))

def write_genres(text: str):
    """Writes the genre text to the output file."""
    atomic_write(GENRES_TXT, text)

def read_json(path: Path, default):
    """Reads a JSON file safely, returning default on failure."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))  # NOSONAR
    except (OSError, ValueError):
        return default

def write_json(path: Path, obj):
    """Writes an object as JSON to a file atomically."""
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=2))

# Optional nowplaying.txt fallback (not used for Spotify, but kept for stability)
def read_file_stable(path: Path, settle_ms=cfg.get("sync_guard",{}).get("settle_ms",200), retries=cfg.get("sync_guard",{}).get("retries",3)):
    last = None
    for _ in range(max(1, retries)):
        data = path.read_text(encoding="utf-8") if path.exists() else ""
        if data == last: return data
        last = data
        time.sleep(settle_ms/1000.0)
    return last or ""

# --- KB / Index ---
KB_JSON  = (SCRIPT_DIR / cfg.get("songs_kb_path", "SongsDB/songs_kb.json")).resolve()

RX_PATH  = (SCRIPT_DIR / cfg.get("reactions", {}).get("path", "Memory/reactions.json")).resolve()
CTX_PATH = (SCRIPT_DIR / cfg.get("reactions", {}).get("context", {}).get("path", "Memory/contexts.json")).resolve()
MEM_PATH = (SCRIPT_DIR / cfg.get("memory", {}).get("path","Memory/memory.json")).resolve()

# Ensure directories and basic files exist
for p in [RX_PATH, CTX_PATH, MEM_PATH]:
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("{}", encoding="utf-8")

DASH_SEPS = [" — ", " – ", " - ", " —", "–", "-"," by "]

def parse_title_artist(raw: str) -> Tuple[str,str]:
    """Splits a raw string into title and artist based on common separators."""
    s = (raw or "").strip()
    for sep in DASH_SEPS:
        if sep in s:
            left, right = [x.strip() for x in s.split(sep, 1)]
            if sep.strip() == "by":
                return right, left
            return left, right
    m = re.match(r"^(.*)\s[—\-]\s(.*)$", s)  # NOSONAR
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", s

class KBIndex:
    """In-memory index for the Knowledge Base."""
    def __init__(self, entries: list):
        self.entries = entries
        self.index = {"by_title": {}, "by_title_artist": {}}
        for e in entries:
            t = self._norm(e.get("title",""))
            a = self._norm(e.get("artist",""))
            if t:
                self.index["by_title"].setdefault(t, []).append(e)
            if t and a:
                self.index["by_title_artist"][(t,a)] = e
            
            notes = self._parse_notes(e)
            for aa in notes.get("artist_aliases", []):
                aa = self._norm(aa)
                if t and aa:
                    self.index["by_title_artist"][(t,aa)] = e

    @staticmethod
    def _norm(s: str) -> str:
        """Normalizes strings for comparison (lowercase, remove parens, etc.)."""
        return normalize(s)

    @staticmethod
    def _parse_notes(e: dict) -> dict:
        """Parses the 'notes' field if it contains JSON config."""
        raw = e.get("notes","")
        if not isinstance(raw, str) or not raw.strip():
            return {}
        s = raw.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                data = json.loads(s)
                out = {}
                if isinstance(data.get("artist_aliases"), list):
                    out["artist_aliases"] = [str(x).strip() for x in data["artist_aliases"] if str(x).strip()]
                if isinstance(data.get("add_tags"), list):
                    out["add_tags"] = [str(x).strip() for x in data["add_tags"] if str(x).strip()]
                out["allow_title_only"] = bool(data.get("allow_title_only", False))
                out["max_ambiguous_candidates"] = int(data.get("max_ambiguous_candidates", 1))
                out["score_bias"] = float(data.get("score_bias", 0.0))
                return out
            except (ValueError, TypeError):
                return {}
        return {}

def load_kb_index(json_path: Path) -> KBIndex:
    """Loads the Knowledge Base; an unreadable one is reported and leaves Finja without known songs."""
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report_failure(MusicDockerLoopError("The song database could not be read", cause=exc))
        return KBIndex([])
    if isinstance(data, dict):
        data = data.get("songs", [])
    return KBIndex(data if isinstance(data, list) else [])

# --- Special-Version matcher (tolerant) ---
SPECIAL_TAGS = cfg.get("special_version_tags", {})  # e.g. {"nightcore":[...], "speed up":[...]}

def _ws_pat(s: str) -> str:
    """Creates a regex pattern for whitespace-tolerant matching."""
    parts = [p for p in re.split(r"\s+", (s or "").strip().lower()) if p]
    if not parts:
        return ""
    return r"[\s\-]*".join(re.escape(p) for p in parts)  # NOSONAR

def detect_special_version_tags(title: str) -> Optional[str]:
    """Detects tags like Nightcore or Speed Up in the title."""
    low = (title or "").lower()
    for label, variants in SPECIAL_TAGS.items():
        for v in variants or []:
            pat = _ws_pat(v)
            if pat and re.search(pat, low):
                return label
    return None

# --- Memory (simple JSON), Decay, Tails ---
MEM_CFG = cfg.get("memory", {})
# The Spotify loop and the questions of others both change the memory: one after the other, or a song gets lost.
MEMORY_LOCK = threading.RLock()


def load_mem() -> Optional[dict]:
    """Finja's song memory. None when it exists but cannot be read: then nothing may be written over it."""
    if not MEM_PATH.exists():
        return {}
    try:
        memory = json.loads(MEM_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report_throttled(MusicDockerLoopError("Finja's song memory could not be read, it stays untouched", cause=exc))
        return None
    return memory if isinstance(memory, dict) else None


def save_mem(d): write_json(MEM_PATH, d)

def apply_decay(entry: dict):
    """Applies time-based score decay to memory entries."""
    if not MEM_CFG.get("decay",{}).get("enabled", False):
        return
    now = time.time()
    hl = MEM_CFG["decay"].get("half_life_days", 90)
    floor = MEM_CFG["decay"].get("floor", 0.0)
    for ctxd in entry.get("contexts", {}).values():
        ls = ctxd.get("last_seen", 0)
        if not ls: continue
        days = (now - ls)/(24*3600)
        score = ctxd.get("score", 0.0)
        faded = abs(score) * 0.5 ** (days/hl)
        # Towards zero from both sides: a dislike fades like a love and is not wiped at once.
        ctxd["score"] = math.copysign(max(faded, min(floor, abs(score))), score)

def _resolve_cross_context_tail(contexts: dict, current_ctx: str, tier: str, t: dict, v: dict) -> str:
    """Helper to resolve cross-context tail logic (reduces complexity of memory_tail)."""
    sorted_ctx = sorted(contexts.items(), key=lambda kv: kv[1].get("score", -999), reverse=True)
    best_ctx, best_data = sorted_ctx[0]
    margin = t.get("confidence_margin", 0.75)
    current = contexts.get(current_ctx)
    # In a mood she never heard it in, the song is not worse than elsewhere: she starts at her overall feeling.
    current_score = current.get("score", -999) if current else overall_score({"contexts": contexts})

    if best_ctx != current_ctx and best_data.get("score", 0.0) > current_score + margin:
        pool = for_tier(v.get("better_other", {}), tier)
        if pool:
            return " " + secrets.choice(pool).replace("{best}", best_ctx)
    elif best_ctx == current_ctx:
        pool = for_tier(v.get("fits_here", {}), tier)
        if pool:
            return " " + secrets.choice(pool).replace("{here}", current_ctx)
    return ""

def memory_tail(entry, current_ctx, tier) -> str:
    """Generates a 'tail' reaction (e.g., 'heard this yesterday') based on memory."""
    if not MEM_CFG.get("enabled", False):
        return ""
    v = MEM_CFG.get("variants", {})
    t = MEM_CFG.get("tuning", {})
    contexts = entry.get("contexts", {})
    seen_total = sum(d.get("seen",0) for d in contexts.values())
    seen_here  = contexts.get(current_ctx, {}).get("seen",0)
    
    # Check for repeat reaction
    if seen_here > 1 and seen_total >= t.get("min_seen_for_repeat",2):
        pool = for_tier(v.get("repeat", {}), tier)
        if pool:
            return " " + secrets.choice(pool)
    
    # Check for cross-context reaction (extracted to helper for S3776)
    if seen_total >= t.get("min_seen_for_cross_context",2) and len(contexts) > 1:
        return _resolve_cross_context_tail(contexts, current_ctx, tier, t, v)
        
    return ""

# --- Reactions + Bias + Specials ---
REACTIONS = read_json(RX_PATH, {})
THRESH = REACTIONS.get("thresholds", {"love":9,"like":3,"dislike":-3,"hate":-9})

def tier_from_score(s: float) -> str:
    """Converts a numerical score to a tier (love, like, neutral, etc.)."""
    if s >= THRESH.get("love",9): return "love"
    if s >= THRESH.get("like",3): return "like"
    if s >  THRESH.get("dislike",-3): return "neutral"
    if s >  THRESH.get("hate",-9): return "dislike"
    return "hate"

# Where there are no texts of their own, loving uses the "like" texts and hating the "dislike" ones.
MILDER = {"love": "like", "hate": "dislike"}


def for_tier(texts: dict, tier: str):
    return texts.get(tier) or texts.get(MILDER.get(tier, tier))


def reaction_from_tier(tier: str) -> str:
    """Selects a random reaction string for a given tier."""
    sets = for_tier(REACTIONS.get("sets", {}), tier)
    if sets:
        return secrets.choice(sets)
    return for_tier(REACTIONS.get("fallback", {}), tier) or "..."

ARTIST_PREFS = REACTIONS.get("artist_preferences", {})  # score_bias + optional flip map per tier

def apply_artist_flip(tier: str, artists_norm: list) -> str:
    """Applies artist-specific tier flips (e.g. force dislike to neutral)."""
    for a in artists_norm:
        flip = ARTIST_PREFS.get(a, {}).get("flip", {})
        if tier in flip and secrets.SystemRandom().random() < float(flip[tier]):  # NOSONAR - CSPRNG
            return {"dislike":"neutral","neutral":"like","like":"neutral"}.get(tier, tier)
    return tier

# helper: robust normalize (for Bias & Specials)
def _norm_txt(s: str) -> str:
    s = (s or "").lower().strip()
    s = s.replace("&","and")
    s = re.sub(RE_NON_ALPHANUMERIC, " ", s)  # NOSONAR
    s = re.sub(RE_MULTI_SPACE, " ", s)  # NOSONAR
    return s.strip()

# Specials from reactions.json
SPECIAL_RULES = REACTIONS.get("special", [])

def match_special(title: str, artists_csv: str):
    """Return (forced_tier or None, custom_react or None) if any special rule matches."""
    tnorm = _norm_txt(title)
    anorm = _norm_txt(artists_csv)
    # Check individual artists
    artist_list = [a.strip() for a in re.split(r"[,&;/]+", artists_csv or "") if a.strip()]
    artist_list_norm = [_norm_txt(a) for a in artist_list]

    for rule in SPECIAL_RULES:
        titles = [_norm_txt(x) for x in rule.get("title_contains", []) if str(x).strip()]
        arts   = [_norm_txt(x) for x in rule.get("artist_contains", []) if str(x).strip()]
        
        cond_t = all((x in tnorm) for x in titles) if titles else True
        cond_a = True
        if arts:
            # Match if any artist token contains the requirement
            cond_a = any((x in anorm) or any(x in a for a in artist_list_norm) for x in arts)
            
        if cond_t and cond_a:
            forced = rule.get("force_bucket")
            react  = rule.get("react")
            return forced, react
    return None, None

# --- Context ---
CONTEXTS = read_json(CTX_PATH, {"default_profile":"neutral","profiles":{"neutral":{"bucket_bias":{},"tag_weights":{},"artist_weights":{}}}})

def active_context() -> Tuple[str, dict]:
    """Determines the current active context (e.g., from game_state.txt)."""
    source = CONTEXTS.get("source", {})
    current=""
    if source.get("type")=="file":
        p = (SCRIPT_DIR / source.get("path","Memory/game_state.txt")).resolve()
        try:
            current = p.read_text(encoding="utf-8").strip().lower() if p.exists() else ""
        except (OSError, ValueError):
            current = ""
        current = source.get("map",{}).get(current, CONTEXTS.get("default_profile","neutral"))
    else:
        current = CONTEXTS.get("default_profile","neutral")
    prof = CONTEXTS.get("profiles", {}).get(current, CONTEXTS["profiles"]["neutral"])
    return current, prof

# --- LRU + TTL Cache ---
class LRUCacheTTL:
    def __init__(self, maxsize=256, ttl=60):
        self.maxsize, self.ttl = maxsize, ttl
        self.data: Dict[tuple, tuple] = {}  # key -> (value, expire_ts)
    
    def get(self, key):
        v = self.data.get(key)
        if not v: return None
        val, exp = v
        if time.time()>exp:
            self.data.pop(key, None)
            return None
        return val
    
    def set(self, key, value):
        if len(self.data)>=self.maxsize:
            self.data.pop(next(iter(self.data)))
        self.data[key]=(value, time.time()+self.ttl)

RESULT_CACHE = LRUCacheTTL(maxsize=512, ttl=90)

# --- KB load ---
KB = load_kb_index(KB_JSON)

def get_genres_from_entry(e: dict) -> str:
    tags = list(e.get("tags", []))
    notes = KB._parse_notes(e)
    tags += notes.get("add_tags", [])
    return ", ".join(sorted(set(tags))) or "Unknown"

def find_kb_entry(title:str, artist_csv:str) -> Optional[dict]:
    t = KB._norm(title)
    a = KB._norm(artist_csv)
    if (t,a) in KB.index["by_title_artist"]: return KB.index["by_title_artist"][(t,a)]
    
    cands = KB.index["by_title"].get(t, [])
    fitting = [e for e in cands if not a or same_artist(artist_csv, e.get("artist", ""))]
    if fitting and (a or len(fitting) == 1):
        return fitting[0]
    if cands:
        notes = KB._parse_notes(cands[0])
        if notes.get("allow_title_only", False) and len(cands)<=notes.get("max_ambiguous_candidates",1):
            return cands[0]
    return None

def memory_key(title: str, artists: str, kb_entry: Optional[dict] = None) -> str:
    song = kb_entry or {"title": title, "artist": artists}
    return f"{KB._norm(song.get('title', ''))} - {KB._norm(song.get('artist', ''))}"

# --- Songs of earlier versions ---
IMPORT_DIR = SCRIPT_DIR / "import"

def identify_song(title: str, artist: str) -> Optional[Tuple[str, str, str]]:
    """Key, title and artist under which the service looks a song up; None when it is no song."""
    if not KB._norm(title) or not KB._norm(artist):
        return None
    entry = find_kb_entry(title, artist) or find_kb_entry(artist, title)  # some were stored the wrong way round
    if entry:
        title, artist = entry.get("title", ""), entry.get("artist", "")
    return memory_key(title, artist), title, artist

def adopt_old_songs() -> None:
    """Take songs over that earlier versions remembered, once; nothing old is ever thrown away."""
    archive_path = MEM_PATH.with_name("old_songs.json")
    backup_path = MEM_PATH.with_name("memory.before-1.6.0.json")
    memory = load_mem()
    if memory is None:
        return
    try:
        archive = json.loads(archive_path.read_text(encoding="utf-8")) if archive_path.exists() else {}
        imports = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(IMPORT_DIR.glob("*.json"))]
        merged, archive, counts = adopt(memory, imports, archive, identify_song)
        if not any(counts.values()):
            return
        if not backup_path.exists() and MEM_PATH.exists():
            backup_path.write_bytes(MEM_PATH.read_bytes())
        write_json(archive_path, archive)
        save_mem(merged)
    except (OSError, ValueError) as exc:
        report_failure(MusicDockerLoopError("Songs of an earlier version could not be taken over", cause=exc))
        return
    log(f"[memory] took over {counts['adopted']} old entries, {counts['new']} songs are new here, "
        f"{counts['no song']} were no songs; {len(merged)} songs remembered now")

# --- Spotify client (settings and login from OpenBao) ---
SPOTIFY_CLIENT_ID     = settings.get("SPOTIFY_CLIENT_ID", "")
SPOTIFY_CLIENT_SECRET = settings.get("SPOTIFY_CLIENT_SECRET", "")
ACCESS_TOKEN = ""
ACCESS_TOKEN_TS = 0
TOKEN_REFRESH_INTERVAL_S = int(cfg.get("token_refresh_interval_s", 25*60))
REAUTH_QUICK_TRIES = 3          # three tries a minute apart: Flare's 3-in-15-minutes rule sees the problem
REAUTH_RETRY_S = int(cfg.get("reauth_retry_s", 15 * 60))
MAX_RETRY_AFTER_S = 600
SPOTIFY_STATE = {"status": "starting", "since": datetime.now(timezone.utc).isoformat()}
_reauth_failures = 0


def _set_spotify_state(status: str) -> None:
    if SPOTIFY_STATE.get("status") != status:
        SPOTIFY_STATE.update(status=status, since=datetime.now(timezone.utc).isoformat())


def _oauth_error(response) -> str:
    """Classify external OAuth errors into developer-owned, safe-to-log literals."""
    try:
        body = response.json()
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, str):
        return ""
    match error:
        case "invalid_grant":
            return "invalid_grant"
        case "invalid_client":
            return "invalid_client"
        case "invalid_request":
            return "invalid_request"
        case "invalid_scope":
            return "invalid_scope"
        case "unauthorized_client":
            return "unauthorized_client"
        case "unsupported_grant_type":
            return "unsupported_grant_type"
        case "server_error":
            return "server_error"
        case "temporarily_unavailable":
            return "temporarily_unavailable"
        case _:
            return "unrecognized_oauth_error"


def refresh_token():
    """Refreshes the Spotify OAuth access token; an expired or revoked login raises FINJA-408."""
    global ACCESS_TOKEN, ACCESS_TOKEN_TS
    login = vault.load_login() if SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET else ""
    if not login:
        raise SpotifyReauthorizationRequiredError(
            "No Spotify account is linked: run authorize_spotify.py", reason="not_configured")
    r = requests.post(
        'https://accounts.spotify.com/api/token',
        data={'grant_type': 'refresh_token', 'refresh_token': login},
        auth=(SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET),
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        timeout=10
    )
    if r.status_code != 200:
        oauth_error = _oauth_error(r)
        if oauth_error in ("invalid_grant", "invalid_client"):
            raise SpotifyReauthorizationRequiredError(
                f"Spotify login expired or was revoked ({oauth_error}); run authorize_spotify.py",
                reason="reauthorization_needed", oauth_error=oauth_error, status_code=r.status_code)
        log(f"[spotify] refresh error {r.status_code}: response details omitted")
        r.raise_for_status()
    payload = r.json()
    ACCESS_TOKEN = payload['access_token']
    ACCESS_TOKEN_TS = time.time()
    renewed = str(payload.get("refresh_token") or "")
    if renewed and not secrets.compare_digest(renewed.encode(), login.encode()):
        vault.save_login(renewed)
        log("[spotify] Spotify renewed the login, stored in OpenBao")
    log("[spotify] token refreshed")


def _wait_for_new_login(seconds: int) -> None:
    """Wait, but notice within a minute when somebody linked an account in the meantime."""
    before = vault.version
    for _ in range(seconds // 60):
        time.sleep(60)
        try:
            vault.load_login()
        except MusicTokenStoreError as error:
            report_throttled(error, every_s=REAUTH_RETRY_S)
            continue
        if vault.version != before:
            return


def _on_reauthorization_needed(error: SpotifyReauthorizationRequiredError) -> None:
    """Report and wait: a few quick tries, then quietly every 15 minutes until an account is linked again."""
    global _reauth_failures
    _reauth_failures += 1
    _set_spotify_state(str(error.context.get("reason") or "reauthorization_needed"))
    report_failure(error)
    _wait_for_new_login(60 if _reauth_failures < REAUTH_QUICK_TRIES else REAUTH_RETRY_S)


def _on_spotify_http_error(exc: requests.HTTPError) -> None:
    """429: wait as long as Spotify asks; 401: fetch a fresh access token next time; else report."""
    global ACCESS_TOKEN
    status = exc.response.status_code if exc.response is not None else 0
    if status == 429:
        try:
            wait = int(exc.response.headers.get("Retry-After", "30"))
        except ValueError:
            wait = 30
        _set_spotify_state("rate_limited")
        log(f"[spotify] rate limited, waiting {min(wait, MAX_RETRY_AFTER_S)} s")
        time.sleep(min(max(wait, 1), MAX_RETRY_AFTER_S))
        return
    if status == 401:
        ACCESS_TOKEN = ""
        return
    report_throttled(MusicDockerLoopError(f"Spotify answered HTTP {status}", cause=exc, status_code=status))

def spotify_nowplaying() -> Tuple[str,str]:
    """Fetches the currently playing song from Spotify."""
    if not ACCESS_TOKEN or time.time()-ACCESS_TOKEN_TS>TOKEN_REFRESH_INTERVAL_S:
        refresh_token()
    r = requests.get('https://api.spotify.com/v1/me/player/currently-playing',
                     # communication-contract: allow CM-SIG-001 Spotify is a foreign API with its own login.
                     headers={'Authorization': f'Bearer {ACCESS_TOKEN}'}, timeout=10)
    if r.status_code==204: return "",""
    r.raise_for_status()
    data = r.json()
    item = data.get("item") or {}
    title = item.get("name","")
    artists = ", ".join([a.get("name","") for a in item.get("artists",[])])
    return title, artists

# --- Listening Phase State ---
INTERVAL_S = int(cfg.get("interval_s", 5))
DEFAULT_LISTENING_TEXT = "Listening…"  # S1192: Defined constant
LISTEN_CFG = cfg.get("reactions", {}).get("listening", {
    "enabled": True,
    "text": DEFAULT_LISTENING_TEXT,
    "random_delay": {"min_s": 40, "max_s": 60},
    "mid_texts": [DEFAULT_LISTENING_TEXT],
    "mid_switch_after_s": 50
})
pending_until = 0.0
mid_from = 0.0
cooldown_until = 0.0
last_key = None
last_song_log_ts = 0.0
last_written = None  # Mini-Patch: Write/Log only on change
current_output = {"reaction":"","genres":"","title":"","artist":"","context":"","updated_at":""}

def _handle_unknown_policy(rx_cfg: dict, special_version: Optional[str], config: dict) -> Tuple[str, str]:
    """Helper: Handles logic when no KB entry is found (Unknown Policy)."""
    pol = rx_cfg.get("unknown_policy", {"enabled": True, "like": 0.35, "neutral": 0.40, "dislike": 0.25})
    if pol.get("enabled", True):
        bucket = secrets.SystemRandom().choices(["like", "neutral", "dislike"],  # NOSONAR - CSPRNG
                              weights=[pol["like"], pol["neutral"], pol["dislike"]], k=1)[0]
    else:
        bucket = "neutral"
        
    reaction = reaction_from_tier(bucket)
    genres = "Unknown"
    
    # Append special-version tag if any
    if special_version and config.get("show_special_version_in_genres", True):
        pref = config.get("special_version_prefix", "")
        # Fixed S5797: Genres is always 'Unknown' here, so it's always true. Removed conditional.
        genres = f"{genres}, {pref}{special_version}"
        
    return reaction, genres

def _calculate_dynamic_tier(ctx: str, ment: dict, profile: dict, kb_entry: Optional[dict], artists: str) -> str:
    """Helper: Calculates the score and determines the tier (Love, Like, etc.)."""
    ctx_data = ment.get("contexts", {}).get(ctx)
    base = ctx_data.get("score", 0.0) if ctx_data else overall_score(ment)

    all_artists = [a.strip() for a in artists.split(",") if a.strip()]
    
    # 1. Artist Bias
    artist_weights = profile.get("artist_weights", {})
    artist_biases = []
    for a in all_artists:
        na = KB._norm(a)
        bias_ctx  = artist_weights.get(na, 0.0)
        bias_pref = ARTIST_PREFS.get(na, {}).get("score_bias", 0.0)
        artist_biases.append(bias_ctx + bias_pref)
    artist_bias = max(artist_biases) if artist_biases else 0.0

    # 2. Tag Bias
    tags = set(kb_entry.get("tags", [])) if kb_entry else set()
    tag_bias = sum(profile.get("tag_weights", {}).get(t, 0.0) for t in tags)

    # 3. Global Bias Config (Like/Dislike lists)
    bias_cfg = REACTIONS.get("bias", {})
    def _norm(s):
        s = s.lower().strip()
        s = s.replace("&","and")
        s = re.sub(RE_NON_ALPHANUMERIC, " ", s)  # NOSONAR
        s = re.sub(RE_MULTI_SPACE, " ", s)  # NOSONAR
        return s.strip()

    like_tags      = { _norm(x) for x in bias_cfg.get("like_tags", []) }
    dislike_tags   = { _norm(x) for x in bias_cfg.get("dislike_tags", []) }
    like_artists   = { _norm(x) for x in bias_cfg.get("like_artists", []) }
    dislike_artists= { _norm(x) for x in bias_cfg.get("dislike_artists", []) }

    bias_bonus_tags = 0.0
    if tags:
        lowtags = { _norm(t) for t in tags }
        if lowtags & like_tags:    bias_bonus_tags += 0.5
        if lowtags & dislike_tags: bias_bonus_tags -= 0.5

    arts_norm = [ _norm(a) for a in all_artists ]
    bias_bonus_art = 0.0
    if any(a in like_artists for a in arts_norm):     bias_bonus_art += 1.0
    if any(a in dislike_artists for a in arts_norm):  bias_bonus_art -= 1.0

    extra_bias = bias_bonus_tags + bias_bonus_art

    # 4. Final Calculation
    prelim = base + artist_bias + tag_bias + extra_bias
    prelim_tier = tier_from_score(prelim)
    bucket_bias = profile.get("bucket_bias", {}).get(prelim_tier, 0.0)
    final_score = prelim + bucket_bias
    tier = tier_from_score(final_score)

    # 5. Explore Policy
    expl = REACTIONS.get("explore", {"enabled": False})
    tier_before_explore = tier
    if expl.get("enabled", False):
        chance = float(expl.get("chance", 0.0))
        if secrets.SystemRandom().random() < chance:  # NOSONAR - CSPRNG
            w = expl.get("weights", {"like":0.45, "neutral":0.35, "dislike":0.20})
            tier = secrets.SystemRandom().choices(["like","neutral","dislike"],  # NOSONAR - CSPRNG
                                  weights=[w.get("like",0), w.get("neutral",0), w.get("dislike",0)], k=1)[0]

    # 6. Probabilistic Flip
    tier_before_flip = tier
    tier = apply_artist_flip(tier, [KB._norm(a) for a in all_artists])

    # Debug / Sanity
    dbg(
        f"[score] base={base:+.2f} | artist_bias={artist_bias:+.2f} | tag_bias={tag_bias:+.2f} "
        f"| extra_bias={extra_bias:+.2f} | prelim={prelim:+.2f} ({prelim_tier}) "
        f"| bucket_bias={bucket_bias:+.2f} | final={final_score:+.2f} -> tier={tier_before_explore}"
    )
    if expl.get("enabled", False):
        dbg(f"[explore] chance={expl.get('chance')} -> tier_after_explore={tier_before_flip}")
    dbg(f"[flip] tier_before_flip={tier_before_flip} -> tier_final={tier}")
    
    return tier

def _construct_genres_string(kb_entry: Optional[dict], special_version: Optional[str]) -> str:
    """Helper: Constructs the genre string."""
    genres = "Unknown"
    if kb_entry:
        genres = get_genres_from_entry(kb_entry)
        
    if special_version and cfg.get("show_special_version_in_genres", True):
        pref = cfg.get("special_version_prefix","")
        sep = ", " if genres else ""
        genres = f"{genres}{sep}{pref}{special_version}"
    return genres

def _update_memory_score(ment: dict, ctx: str, tier: str):
    """Helper: Updates the memory score for a song based on the reaction tier."""
    now = time.time()
    c = ment.setdefault("contexts", {}).setdefault(ctx, {"seen": 0, "score": overall_score(ment), "last_seen": 0})
    c["seen"] += 1
    c["last_seen"] = now - now % 86400  # the day is enough for the decay; the time would only be a listening log

    # Fixed S3358: Replaced nested ternary with explicit if/elif/else
    score_delta = 0.1
    if tier in ["love", "like"]:
        score_delta = 1.0
    elif tier in ["dislike", "hate"]:
        score_delta = -1.0
        
    c["score"] = max(-10.0, min(10.0, c.get("score", 0.0) + score_delta))

def compute_reaction(title:str, artists:str) -> Tuple[str,str]:
    with MEMORY_LOCK:
        return _compute_reaction(title, artists)

def _compute_reaction(title:str, artists:str) -> Tuple[str,str]:
    """Core logic to determine reaction and genre for a song."""
    # Refactored for S3776: Reduced complexity by extracting sub-logic
    ctx, profile = active_context()
    key = (title, artists, ctx)
    cached = RESULT_CACHE.get(key)
    if cached: return cached

    # --- Specials (meme rules) ---
    forced_bucket, special_react = match_special(title, artists)
    special_version = detect_special_version_tags(title)
    kb_entry = find_kb_entry(title, artists)

    mem = load_mem()
    known = mem or {}
    ekey = memory_key(title, artists, kb_entry)

    # Case A: Unknown policy (neither in the KB nor in her memory and no forced special rule)
    if not kb_entry and not forced_bucket and ekey not in known:
        rx_cfg = read_json(RX_PATH, {})
        reaction, genres = _handle_unknown_policy(rx_cfg, special_version, cfg)
        
        # Apply special react override if it exists (though forced_bucket is False here)
        if forced_bucket and special_react: # Should technically not be reached due to condition above, but kept safe
             reaction = special_react

        reaction = reaction.replace("{title}", title).replace("{artist}", artists).replace("{genres}", genres)
        RESULT_CACHE.set(key, (reaction, genres))
        return reaction, genres

    # Case B: Known Song or Forced Bucket
    ment = known.get(ekey, {"contexts":{}})
    apply_decay(ment)

    # Determine Tier
    if not forced_bucket:
        tier = _calculate_dynamic_tier(ctx, ment, profile, kb_entry, artists)
    else:
        tier = forced_bucket

    # Determine Reaction & Genres
    genres = _construct_genres_string(kb_entry, special_version)

    if special_react:
        reaction = special_react
    else:
        reaction = reaction_from_tier(tier)

    # Add Memory Tail
    tail = memory_tail(ment, ctx, tier)
    reaction = reaction.replace("{title}", title).replace("{artist}", artists).replace("{genres}", genres) + tail

    # Persist Memory
    if mem is not None:
        _update_memory_score(ment, ctx, tier)
        mem[ekey]=ment
        save_mem(mem)

    RESULT_CACHE.set(key, (reaction, genres))
    return reaction, genres

# --- What she thinks of a song that somebody names ---
musicbrainz = MusicBrainz(settings.get("MUSICBRAINZ_CONTACT", ""), VERSION)


def known_opinion(title: str, artist: str) -> Optional[dict]:
    """What she has decided before. Asking again never changes it, so nobody can talk her into a song by repeating it."""
    memory = load_mem()
    if memory is None:
        raise MusicDockerApiUnexpectedError("Finja's song memory could not be read, so she has no opinion")
    forced, saying = match_special(title, artist)
    entry = memory.get(memory_key(title, artist, find_kb_entry(title, artist)))
    if not forced and not entry:
        return None
    return {"feeling": forced or tier_from_score(overall_score(entry)), "saying": saying or "", "new": False}


def first_opinion(title: str, artist: str) -> dict:
    """She hears of it for the first time and decides once: like the other songs of this artist, or by chance as always.

    Kept are the song and her feeling, forever, but not who has named it and not when.
    """
    with MEMORY_LOCK:
        if known := known_opinion(title, artist):  # somebody else was faster
            return known
        memory = load_mem() or {}
        average = artist_feeling(memory, artist)
        feeling = tier_from_score(average) if average is not None else "neutral"
        if feeling == "neutral":
            policy = REACTIONS.get("unknown_policy", {})
            feeling = secrets.SystemRandom().choices(FEELINGS, weights=[policy.get("like", 0.35), policy.get("neutral", 0.4), policy.get("dislike", 0.25)])[0]
        score = {"love": THRESH.get("love", 9), "like": THRESH.get("like", 3), "neutral": 0.1, "dislike": THRESH.get("dislike", -3), "hate": THRESH.get("hate", -9)}[feeling]
        memory[memory_key(title, artist, find_kb_entry(title, artist))] = {
            "contexts": {CONTEXTS.get("default_profile", "neutral"): {"seen": 1, "score": score, "last_seen": 0}}, "title": title, "artist": artist}
        save_mem(memory)
    return {"feeling": feeling, "saying": "", "new": True}


# --- Helpers for tick_loop (Refactored for S3776) ---
def _init_new_song_state(title: str, artists: str, ctx: str, now: float) -> Tuple[float, float, float, dict]:
    """Helper: Initializes state when a new song is detected."""
    # Timings
    p_until = now + secrets.SystemRandom().uniform(LISTEN_CFG.get("random_delay", {}).get("min_s", 40),
                                   LISTEN_CFG.get("random_delay", {}).get("max_s", 60))
    m_from = now + float(LISTEN_CFG.get("mid_switch_after_s", 50))
    c_until = now + 4.0

    # Write Listening
    listen_text = LISTEN_CFG.get("text", DEFAULT_LISTENING_TEXT)
    write_reaction(listen_text)

    # Write Genres
    special = detect_special_version_tags(title)
    kb_entry = find_kb_entry(title, artists)
    genres_now = _construct_genres_string(kb_entry, special)
    write_genres(genres_now)

    # Output Dict
    curr_out = {
        "reaction": listen_text,
        "genres": genres_now,
        "title": title, "artist": artists, "context": ctx,
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    dbg(f"[song] > {title} - {artists} | ctx={ctx} | genres='{genres_now}' (reaction pending)")
    return p_until, m_from, c_until, curr_out

def _process_pending_mode(now: float, mid_from: float, cooldown_until: float, current_output: dict) -> Tuple[float, dict]:
    """Helper: Handles updates during the listening/pending phase."""
    if now > mid_from and secrets.SystemRandom().random() < 0.25:  # NOSONAR - CSPRNG
        mids = LISTEN_CFG.get("mid_texts", [DEFAULT_LISTENING_TEXT])
        mid = secrets.choice(mids)
        if time.time() > cooldown_until:
            write_reaction(mid)
            cooldown_until = time.time() + 1.5
            current_output["reaction"] = mid
    return cooldown_until, current_output

def _process_final_result(title: str, artists: str, ctx: str, last_written: Optional[Tuple], cooldown_until: float, current_output: dict) -> Tuple[Optional[Tuple], float, dict]:
    """Helper: Computes and writes the final reaction."""
    reaction, genres = compute_reaction(title, artists)
    state_tuple = (reaction, genres, title, artists, ctx)

    if state_tuple != last_written:
        if time.time() > cooldown_until:
            write_reaction(reaction)
            write_genres(genres)
            cooldown_until = time.time() + 1.5
            dbg(f"[final] {title} - {artists} | ctx={ctx} | reaction='{reaction}' | genres='{genres}'")

        current_output = {
            "reaction": reaction,
            "genres": genres,
            "title": title, "artist": artists, "context": ctx,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        last_written = state_tuple
        
    return last_written, cooldown_until, current_output

def _tick() -> None:
    """One look at Spotify: a new song, the listening phase or the final reaction."""
    global pending_until, mid_from, cooldown_until, last_key, last_song_log_ts, last_written, current_output
    global _reauth_failures
    title, artists = spotify_nowplaying()
    _reauth_failures = 0
    _set_spotify_state("ok")
    if not title and not artists:
        time.sleep(INTERVAL_S)
        return

    ctx, _ = active_context()
    key = (title, artists, ctx)
    now = time.time()

    # New song? -> Listening & Genres immediately + log once
    if key != last_key:
        last_key = key
        pending_until, mid_from, cooldown_until, current_output = _init_new_song_state(title, artists, ctx, now)
        last_song_log_ts = now
    elif now - last_song_log_ts > 20:  # keep-alive: at most every 20s
        dbg(f"[song-keepalive] > {title} - {artists} | ctx={ctx} (still pending)")
        last_song_log_ts = now

    # still pending?
    if now < pending_until:
        cooldown_until, current_output = _process_pending_mode(now, mid_from, cooldown_until, current_output)
        time.sleep(INTERVAL_S)
        return

    # final compute
    last_written, cooldown_until, current_output = _process_final_result(
        title, artists, ctx, last_written, cooldown_until, current_output)


def tick_loop():
    """Main background loop to monitor Spotify and trigger updates."""
    while True:
        try:
            _tick()
        except SpotifyReauthorizationRequiredError as error:
            _on_reauthorization_needed(error)
        except MusicTokenStoreError as error:
            report_throttled(error)
        except requests.HTTPError as exc:
            _on_spotify_http_error(exc)
        except Exception as exc:  # loop boundary: keep polling, one structured report per minute
            report_throttled(MusicDockerLoopError("The Spotify polling loop failed unexpectedly", cause=exc))
        finally:
            time.sleep(INTERVAL_S)

# --- FastAPI ---
@asynccontextmanager
async def _lifespan(_app: FastAPI):
    if _analytics_problem:
        _report_analytics_problem({"message": "analytics stays off", "reason": _analytics_problem})
    analytics.start()
    try:
        yield
    finally:
        analytics.stop()


# No public API description: only declared services call this one (communication_contract.json).
app = FastAPI(lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
receiver = Receiver.from_contract(SCRIPT_DIR, env_keys(environ=settings),
                                  observer=analytics.enqueue if analytics.enabled else None,
                                  project_id="finja-music-docker-spotify")


def signed_call(request: Request) -> Accepted:
    """Who calls and with which checked parameters; anything unsigned is refused before it is read."""
    if request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers:
        raise Refusal("too-large")
    query = request.url.query
    return receiver.check("GET", request.url.path + (f"?{query}" if query else ""), request.headers, b"")


SignedCall = Annotated[Accepted, Depends(signed_call)]
MAX_BODY_BYTES = 2048


async def signed_body(request: Request) -> Accepted:
    """The same for a question with a body; its values are checked against the schema before anybody uses them."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise Refusal("too-large")
    query = request.url.query
    return receiver.check(request.method, request.url.path + (f"?{query}" if query else ""), request.headers, body)


SignedBody = Annotated[Accepted, Depends(signed_body)]


@app.exception_handler(Refusal)
async def refused(_request: Request, exc: Refusal) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content=exc.to_dict())


@app.exception_handler(AppError)
async def structured_error(_request: Request, exc: AppError) -> JSONResponse:
    report_failure(exc)
    return JSONResponse(status_code=500, content={"error": {"code": exc.code}})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Anything an endpoint did not expect is reported once with its cause, then answered with 500."""
    error = MusicDockerApiUnexpectedError(f"{request.method} {request.url.path} failed unexpectedly", cause=exc,
                                          endpoint=request.url.path)
    report_failure(error)
    return JSONResponse(status_code=500, content={"error": {"code": error.code}})


@app.get("/diagnostics/probe")
def diagnostics_probe(_call: SignedCall):
    """Flare only: averages listening time before any song finished (the onboarding pilot's real bug)."""
    try:
        value = average_listen_seconds([])
    except ZeroDivisionError as exc:
        raise MusicDockerDiagnosticsProbeError("Diagnostics probe hit a real bug",
                                               probe="average_listen_seconds") from exc
    return {"probe": "average_listen_seconds", "value": value}

@app.get("/")
def root():
    """Landing page with required backlinks for API providers."""
    from fastapi.responses import HTMLResponse
    return HTMLResponse("""
    <html><head><title>Finja Music Brain</title></head>
    <body style="font-family:sans-serif;background:#1a1a2e;color:#eee;padding:2em;">
        <h1>Finja Music Brain</h1>
        <p>Powered by <a href="https://getsongbpm.com">GetSongBPM</a></p>
    </body></html>
    """)


@app.get("/health")
def health():
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat(), "spotify": dict(SPOTIFY_STATE),
            "musicbrainz": "ready" if musicbrainz.ready else "no contact"}

@app.get("/get/Finja")
def get_finja(_call: SignedCall):
    return JSONResponse(current_output)


@app.post("/opinion")
def opinion(call: SignedBody):
    """What Finja thinks of a song that somebody has named.

    Body: title and artist. Returns {"found": false}, or the song, her feeling (love, like, neutral, dislike, hate),
    whether she has just heard of it for the first time, and her own line for a few special songs.
    502 when MusicBrainz cannot be asked about a song that she does not know.
    """
    title, artist = call.data["title"].strip(), call.data["artist"].strip()
    if known := known_opinion(title, artist):
        return {"found": True, "title": title, "artist": artist, "id": "", **known}
    try:
        song = musicbrainz.find(title, artist)
    except MusicLookupError as exc:
        report_throttled(exc)
        return JSONResponse(status_code=502, content={"error": {"code": exc.code}})
    if song is None:
        return {"found": False}
    return {"found": True, "title": song.title, "artist": song.artist, "id": song.id, **first_opinion(song.title, song.artist)}


@app.get("/get/songs")
def get_songs(call: SignedCall):
    """
    Returns enriched songs from the KB with BPM, Energy, Key etc.

    Query params:
        artist: Filter by artist name (fuzzy, case-insensitive)
        genre:  Filter by genre/tag (case-insensitive)
        limit:  Max results (default 500)

    Returns: {"songs": [...], "total": N, "filtered": N}
    """
    artist, genre = call.params.get("artist", ""), call.params.get("genre", "")
    limit = int(call.params.get("limit", "500"))
    songs = []
    for e in KB.entries:
        song = {
            "title": e.get("title", ""),
            "artist": e.get("artist", ""),
            "album": e.get("album", ""),
            "tags": e.get("tags", []),
            "spotify_id": e.get("spotify_id", ""),
            "bpm": e.get("bpm"),
            "key": e.get("key"),
            "energy": e.get("energy"),
            "danceability": e.get("danceability"),
            "valence": e.get("valence"),
            "acousticness": e.get("acousticness"),
        }

        if artist and artist.lower() not in song["artist"].lower():
            continue

        if genre:
            genre_lower = genre.lower()
            if not any(genre_lower in t.lower() for t in song["tags"]):
                continue

        songs.append(song)

    total = len(KB.entries)
    filtered = songs[:limit]

    return JSONResponse({
        "songs": filtered,
        "total": total,
        "filtered": len(filtered),
        "has_enrichment": any(s.get("bpm") is not None for s in filtered[:10]),
    })


@app.get("/get/song_features")
def get_song_features(call: SignedCall):
    """
    Returns enriched features for a specific song.

    Query params:
        title:  Song title
        artist: Artist name

    Returns: Song entry with BPM, Key, Energy etc. or 404
    """
    title, artist = call.params.get("title", ""), call.params.get("artist", "")
    if not title and not artist:
        return JSONResponse({"error": "title or artist required"}, status_code=400)

    entry = find_kb_entry(title, artist)
    if not entry:
        return JSONResponse({"error": "Song not found in KB"}, status_code=404)

    return JSONResponse({
        "title": entry.get("title", ""),
        "artist": entry.get("artist", ""),
        "album": entry.get("album", ""),
        "tags": entry.get("tags", []),
        "spotify_id": entry.get("spotify_id", ""),
        "bpm": entry.get("bpm"),
        "key": entry.get("key"),
        "energy": entry.get("energy"),
        "danceability": entry.get("danceability"),
        "valence": entry.get("valence"),
        "acousticness": entry.get("acousticness"),
    })


adopt_old_songs()

# --- Background worker ---
t = threading.Thread(target=tick_loop, daemon=True)
t.start()
