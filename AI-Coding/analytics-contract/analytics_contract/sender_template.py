"""
======================================================================
                         Analytics Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  analytics_contract / sender_template.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.4.0
  Description: Canonical Python sender that `analytics-contract sender --lang python`
               copies into a project (standard library only).

  New in v1.3.0:
    - Requests are signed with jcomm (RFC 9421, HMAC-SHA256); key id = project id
    - https:// off-host (custom CA via ANALYTICS_CA_FILE); http only to loopback/container names
    - Worker thread survives every delivery error; one validator for engine, sender, collector

  New in v1.1.0:
    - First version, generalised from Finja's and Mistress Raccoon's senders

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""
# --- sender body (everything below is copied into the project) ---
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import math
import os
import re
import secrets
import ssl
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from types import TracebackType
from typing import Any

# What this module promises (Analytics Contract 1.0):
# * Off unless ANALYTICS_ENABLED is set: no thread, no queue, no network.
# * Events are validated before they are queued; the queue is bounded and drops the oldest;
#   a retried batch keeps its event ids, a new occurrence gets a new id.
# * Only code, fingerprint, project-relative file and line of an error leave the process:
#   no message, traceback, source, prompt, user data or absolute path.
# * Expired credentials and missing settings get an `env-` fingerprint, so Flare's signal
#   gateway tells a person instead of trying to repair code.
# * Delivery problems are handed to `on_failure` once per distinct reason; the host project
#   turns them into its own Error Contract code (keep that callback a plain logger).
# * Every batch is signed with jcomm-v1 (Communication Contract): the key id is the project id,
#   the key is this project's own key for the collector. The collector stores events only for
#   the project that signed them. Off-host endpoints must use https://.

CONTRACT_FILE = "analytics_contract.json"
SCHEMA_VERSION = "1.0"
EVENT_ERROR = "error.occurrence"
EVENT_CPU = "system.cpu.usage"
EVENT_MEMORY = "system.memory.usage"
EVENT_LIFECYCLE = "app.lifecycle"

KINDS = {"counter", "gauge", "timing", "event", "error"}
OUTCOMES = {"success", "failure", "cancelled", "unknown"}
SAFE_TAGS = frozenset({"environment", "version", "component", "operation", "outcome"})
TOP_LEVEL_FIELDS = {
    "schema_version", "event_id", "timestamp", "project_id", "module", "event_name", "kind",
    "outcome", "value", "unit", "duration_ms", "error", "tags", "extensions",
}
ERROR_FIELDS = {"code", "fingerprint", "affected_file", "line"}
ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]*-\d+$")
FINGERPRINT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
EVENT_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
PROJECT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
JCOMM_KEY_ID = re.compile(r"^[a-z][a-z0-9-]{1,62}$")
EXTENSION_KEY = re.compile(r"^x_[a-z][a-z0-9_]{0,62}$")
SENSITIVE_KEY_PARTS = frozenset({
    "email", "ip", "path", "prompt", "query", "request_id", "secret", "source", "stack", "token", "url",
    "user", "username",
})
MAX_TAGS = 16
MAX_EXTENSIONS = 8
MIN_KEY_BYTES = 32
MAX_AFFECTED_FILE = 512
_FRAME = re.compile(r'File "([^"]+)", line ([1-9][0-9]*), in ([A-Za-z_<][A-Za-z0-9_<>.]{0,127})')
_SLUG = re.compile(r"[^a-z0-9._-]+")
_SKIPPED_PARTS = {".venv", "venv", "tests", "node_modules", "site-packages", "dist-packages"}

# A programming mistake is never reclassified, whatever its message says.
_PROGRAMMING_KINDS = frozenset({
    "TypeError", "ValueError", "KeyError", "AttributeError", "NameError", "IndexError", "UnboundLocalError",
    "ZeroDivisionError", "AssertionError", "NotImplementedError", "RecursionError", "ImportError",
    "ModuleNotFoundError", "SyntaxError", "IndentationError", "TabError",
})
_AUTH_TEXT = re.compile(
    r"(?i)\bHTTP\s*(?:401|403)\b|unauthori[sz]ed|forbidden|invalid[_ ]?(?:grant|token|client|credentials)|"
    r"token[- ]?refresh\s+fehlgeschlagen|refresh[_ ]token|expired|abgelaufen|authenticat|zugangsdaten")
_CONFIG_TEXT = re.compile(
    r"(?i)nicht\s+(?:gesetzt|konfiguriert)|fehlen?\s+in\s+(?:der\s+)?\.env|not\s+configured|"
    r"missing\s+\S{0,40}\s*(?:\.env|env(?:ironment)?\s+var|setting|config)|\(\.env\)")
_ENV_PREFIX = {"AuthenticationError": "env-auth", "ConfigurationError": "env-config"}
_COUNTED = "_analytics_contract_counted"

MAX_BATCH_EVENTS = 100
FLUSH_INTERVAL_SECONDS = 5.0
SAMPLE_INTERVAL_SECONDS = 60.0
MAX_BACKOFF_SECONDS = 300.0
RETRYABLE_STATUSES = {408, 425, 429}


def _slug(text: str) -> str:
    return _SLUG.sub("-", str(text).strip().casefold()).strip("-.")[:128]


# --------------------------------------------------------------------------- config

def load_contract(root: Path) -> dict[str, Any]:
    """The project's committed analytics contract; a missing or broken file means safe defaults."""
    try:
        document = json.loads((Path(root) / CONTRACT_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


@dataclass(frozen=True)
class AnalyticsConfig:
    enabled: bool
    project_id: str = "unknown-project"
    endpoint: str | None = None
    key: bytes | None = field(default=None, repr=False)
    ca_file: str | None = None
    environment: str = "production"
    version: str = "0.0.0"
    timeout_seconds: float = 0.75
    max_events: int = 1000
    batch_size: int = MAX_BATCH_EVENTS
    allowed_tags: frozenset[str] = SAFE_TAGS

    @property
    def events_url(self) -> str | None:
        if not self.endpoint:
            return None
        base = self.endpoint.rstrip("/")
        return base if base.endswith("/v1/events") else f"{base}/v1/events"

    @classmethod
    def from_environment(cls, root: Path, environ: Mapping[str, str] | None = None,
                         *, version: str = "0.0.0") -> tuple["AnalyticsConfig", str | None]:
        """The config and, when analytics was asked for but cannot run, why it stays off."""
        env = os.environ if environ is None else environ
        contract = load_contract(root)
        project = contract.get("project") if isinstance(contract.get("project"), dict) else {}
        analytics = contract.get("analytics") if isinstance(contract.get("analytics"), dict) else {}
        queue = analytics.get("queue") if isinstance(analytics.get("queue"), dict) else {}
        privacy = contract.get("privacy") if isinstance(contract.get("privacy"), dict) else {}
        project_id = str(project.get("id") or "")
        if not PROJECT_ID_PATTERN.fullmatch(project_id):
            return cls(enabled=False), f"{CONTRACT_FILE} has no valid project.id"
        tags = privacy.get("allowed_tags")
        allowed = frozenset(str(tag) for tag in tags) & SAFE_TAGS if isinstance(tags, list) else SAFE_TAGS
        base = cls(enabled=False, project_id=project_id, allowed_tags=allowed or SAFE_TAGS)
        wanted = str(env.get("ANALYTICS_ENABLED") or "").strip().casefold() in {"1", "true", "yes", "on"}
        if not wanted:
            return base, None
        endpoint = str(env.get(str(analytics.get("endpoint_env") or "ANALYTICS_ENDPOINT")) or "").strip()
        problem = endpoint_problem(endpoint)
        if problem:
            return base, problem
        if not JCOMM_KEY_ID.fullmatch(project_id):
            return base, "project.id is not a valid jcomm key id"
        key = decode_key(str(env.get(str(analytics.get("auth_key_env") or "ANALYTICS_KEY")) or ""))
        if key is None:
            return base, f"the analytics jcomm key is missing or shorter than {MIN_KEY_BYTES} bytes"
        ca_file = str(env.get(str(analytics.get("ca_file_env") or "ANALYTICS_CA_FILE")) or "").strip() or None
        if ca_file and not Path(ca_file).is_file():
            return base, "ANALYTICS_CA_FILE does not point to a file"
        timeout_ms = analytics.get("timeout_ms", 750)
        return cls(
            enabled=True, project_id=project_id, endpoint=endpoint, key=key, ca_file=ca_file,
            environment=_slug(str(env.get("ANALYTICS_ENVIRONMENT") or "production")) or "production",
            version=_slug(version) or "0.0.0",
            timeout_seconds=max(0.1, float(timeout_ms) / 1000) if isinstance(timeout_ms, int) else 0.75,
            max_events=max(1, int(queue.get("max_events", 1000))),
            batch_size=min(MAX_BATCH_EVENTS, max(1, int(queue.get("batch_size", MAX_BATCH_EVENTS)))),
            allowed_tags=base.allowed_tags,
        ), None


def decode_key(text: str) -> bytes | None:
    """A base64url jcomm key (padding optional); None when it is missing or too short."""
    text = text.strip()
    if not text:
        return None
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        return None
    return raw if len(raw) >= MIN_KEY_BYTES else None


def _local_host(host: str) -> bool:
    """Loopback, or a single-label name (a container on the same Docker network)."""
    if host == "localhost" or ("." not in host and ":" not in host):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def endpoint_problem(endpoint: str) -> str | None:
    """Why an endpoint may not be used; None when it is fine (Communication Contract C7)."""
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return "the analytics endpoint must be an http(s) URL without credentials"
    if parsed.scheme == "http" and not _local_host(parsed.hostname):
        return "off-host analytics endpoints must use https:// (plain http only to loopback or a container name)"
    return None


# --------------------------------------------------------------------------- jcomm signing
# Byte-for-byte the jcomm-v1 profile of the Communication Contract (RFC 9421, hmac-sha256).

def jcomm_headers(method: str, url: str, body: bytes, *, key_id: str, key: bytes,
                  now: float | None = None, nonce: str | None = None) -> dict[str, str]:
    """Content-Digest, Signature-Input and Signature for one request; send exactly ``body``."""
    parts = urllib.parse.urlsplit(url)
    path, query = parts.path or "/", "?" + parts.query
    digest = "sha-256=:" + base64.b64encode(hashlib.sha256(body).digest()).decode("ascii") + ":"
    created = int(time.time() if now is None else now)
    nonce = secrets.token_urlsafe(16) if nonce is None else nonce
    params = (f'("@method" "@path" "@query" "content-digest");created={created};nonce="{nonce}";'
              f'keyid="{key_id}";alg="hmac-sha256";tag="jcomm-v1"')
    base = "\n".join((f'"@method": {method.upper()}', f'"@path": {path}', f'"@query": {query}',
                      f'"content-digest": {digest}', f'"@signature-params": {params}')).encode("ascii")
    tag = hmac.new(key, base, hashlib.sha256).digest()
    return {"Content-Digest": digest, "Signature-Input": f"jcomm={params}",
            "Signature": f"jcomm=:{base64.b64encode(tag).decode('ascii')}:"}


# --------------------------------------------------------------------------- validation

def _scalar_problem(value: Any, label: str) -> str | None:
    if isinstance(value, bool) or isinstance(value, (int, str)):
        if isinstance(value, str) and (len(value) > 128 or "\n" in value or "\r" in value):
            return f"{label} string must be one line and at most 128 characters"
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else f"{label} must be finite"
    return f"{label} must be a string, number, or boolean"


def validate_event(event: Mapping[str, Any], *, allowed_tags: Iterable[str] = SAFE_TAGS) -> list[str]:
    """Mirror the Analytics Contract validator and the collector's strict model."""
    if not isinstance(event, Mapping):
        return ["event must be an object"]
    problems: list[str] = []
    unknown = set(event) - TOP_LEVEL_FIELDS
    if unknown:
        problems.append(f"unknown fields: {', '.join(sorted(unknown))}")
    for key in ("schema_version", "event_id", "timestamp", "project_id", "event_name", "kind"):
        if not event.get(key):
            problems.append(f"missing {key}")
    if not isinstance(event.get("event_id", ""), str) or len(str(event.get("event_id") or "")) > 128:
        problems.append("event_id must be a string of at most 128 characters")
    if event.get("schema_version") != SCHEMA_VERSION:
        problems.append("schema_version must be 1.0")
    if event.get("kind") not in KINDS:
        problems.append("kind is invalid")
    if event.get("outcome") is not None and event.get("outcome") not in OUTCOMES:
        problems.append("outcome is invalid")
    if not PROJECT_ID_PATTERN.fullmatch(str(event.get("project_id") or "")):
        problems.append("project_id is invalid")
    if not EVENT_NAME.fullmatch(str(event.get("event_name") or "")):
        problems.append("event_name is invalid")
    module = event.get("module")
    if module is not None and (not isinstance(module, str) or len(module) > 128):
        problems.append("module must be a short string")
    stamp = str(event.get("timestamp") or "")
    stamp = stamp[:-1] + "+00:00" if stamp.endswith(("Z", "z")) else stamp  # Python 3.10 has no "Z"
    try:
        if datetime.fromisoformat(stamp[:65]).tzinfo is None or len(stamp) > 64:
            problems.append("timestamp must be a timezone-aware ISO time of at most 64 characters")
    except ValueError:
        problems.append("timestamp is invalid")
    unit = event.get("unit")
    if unit is not None and (not isinstance(unit, str) or len(unit) > 32):
        problems.append("unit must be a string of at most 32 characters")
    for label in ("value", "duration_ms"):
        number = event.get(label)
        if number is not None and (isinstance(number, bool) or not isinstance(number, (int, float))
                                   or not math.isfinite(number)):
            problems.append(f"{label} must be a finite number")
        elif label == "duration_ms" and number is not None and number < 0:
            problems.append("duration_ms must not be negative")
    tags = event.get("tags")
    if tags is not None and not isinstance(tags, Mapping):
        problems.append("tags must be an object")
    elif isinstance(tags, Mapping):
        if len(tags) > MAX_TAGS:
            problems.append(f"tags may contain at most {MAX_TAGS} entries")
        disallowed = set(tags) - set(allowed_tags)
        if disallowed:
            problems.append(f"tags are not allowlisted: {', '.join(sorted(disallowed))}")
        for key, item in tags.items():
            problem = _scalar_problem(item, f"tags.{key}")
            if problem:
                problems.append(problem)
    problems.extend(_extension_problems(event.get("extensions")))
    error = event.get("error")
    if event.get("kind") == "error" and not isinstance(error, Mapping):
        problems.append("error events require an error object")
    if isinstance(error, Mapping):
        if set(error) - ERROR_FIELDS:
            problems.append("error has unknown fields")
        if not ERROR_CODE.fullmatch(str(error.get("code") or "")):
            problems.append("error.code must be PREFIX-number")
        if not FINGERPRINT.fullmatch(str(error.get("fingerprint") or "")):
            problems.append("error.fingerprint is invalid")
        affected = str(error.get("affected_file") or "").replace("\\", "/")
        pure = PurePosixPath(affected)
        if not affected:
            problems.append("error.affected_file is required")
        elif len(affected) > MAX_AFFECTED_FILE:
            problems.append(f"error.affected_file must be at most {MAX_AFFECTED_FILE} characters")
        elif pure.is_absolute() or ":" in affected or ".." in pure.parts:
            problems.append("error.affected_file must be project-relative")
        line = error.get("line")
        if line is not None and (isinstance(line, bool) or not isinstance(line, int) or line < 1):
            problems.append("error.line must be a positive integer")
    return problems


def _extension_problems(extensions: Any) -> list[str]:
    if extensions is None:
        return []
    if not isinstance(extensions, Mapping):
        return ["extensions must be an object"]
    problems = [f"extensions may contain at most {MAX_EXTENSIONS} entries"] if len(extensions) > MAX_EXTENSIONS else []
    for key, item in extensions.items():
        parts = {part for part in re.split(r"[^a-z0-9]+", str(key).lower()) if part}
        if not EXTENSION_KEY.fullmatch(str(key)) or parts & SENSITIVE_KEY_PARTS:
            problems.append(f"unsafe extension key: {key}")
        problem = _scalar_problem(item, f"extensions.{key}")
        if problem:
            problems.append(problem)
    return problems


def validate_batch(events: Any, *, allowed_tags: Iterable[str] = SAFE_TAGS) -> list[str]:
    """The same batch rules at producer and collector boundaries."""
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_BATCH_EVENTS:
        return [f"event batch must contain between 1 and {MAX_BATCH_EVENTS} events"]
    problems: list[str] = []
    seen: set[str] = set()
    for index, event in enumerate(events):
        problems.extend(f"events[{index}]: {problem}" for problem in validate_event(event, allowed_tags=allowed_tags))
        event_id = str(event.get("event_id") or "") if isinstance(event, Mapping) else ""
        if event_id and event_id in seen:
            problems.append(f"events[{index}]: duplicate event_id in batch")
        seen.add(event_id)
    return problems


# --------------------------------------------------------------------------- errors

def environment_kind(kind: str, cause_text: str) -> str:
    """TypeError stays TypeError; an expired token or a missing setting is named for what it is."""
    if kind in _PROGRAMMING_KINDS:
        return kind
    if _CONFIG_TEXT.search(cause_text or ""):
        return "ConfigurationError"
    if _AUTH_TEXT.search(cause_text or ""):
        return "AuthenticationError"
    return kind


def stable_fingerprint(code: str, module: str, affected_file: str, function: str, kind: str) -> str:
    """Group occurrences by code location; credentials/settings problems carry an `env-` prefix."""
    digest = hashlib.sha256(f"{code}|{module}|{affected_file}|{function}|{kind}".encode()).hexdigest()[:40]
    prefix = _ENV_PREFIX.get(kind)
    return f"{prefix}-{digest}" if prefix else digest


def _project_relative(filename: str, root: Path) -> str | None:
    candidate = Path(filename)
    if not candidate.is_absolute():
        return None
    try:
        relative = candidate.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    if not relative.parts or _SKIPPED_PARTS & set(relative.parts):
        return None
    return relative.as_posix()


def frame_from_text(traceback_text: str, root: Path) -> tuple[str, int, str] | None:
    """(project-relative file, line, function) of the deepest project frame in a formatted traceback."""
    found: tuple[str, int, str] | None = None
    for match in _FRAME.finditer(traceback_text or ""):
        relative = _project_relative(match.group(1), root)
        if relative is not None:
            found = (relative, int(match.group(2)), match.group(3))
    return found


def _chain(exception: BaseException | None) -> list[BaseException]:
    chain: list[BaseException] = []
    current, seen = exception, set()
    while current is not None and id(current) not in seen and len(chain) < 8:
        chain.append(current)
        seen.add(id(current))
        following = current.__cause__ or getattr(current, "cause", None)
        if following is None and not current.__suppress_context__:
            following = current.__context__
        current = following if isinstance(following, BaseException) else None
    return chain


def frame_from_exception(exception: BaseException | None, root: Path,
                         traceback_obj: TracebackType | None = None) -> tuple[str, int, str] | None:
    """(project-relative file, line, function) of the deepest project frame in the cause chain."""
    found: tuple[str, int, str] | None = None
    for index, item in enumerate(_chain(exception)):
        tb = traceback_obj if index == 0 and traceback_obj is not None else item.__traceback__
        for frame in traceback.extract_tb(tb) if tb is not None else ():
            relative = _project_relative(frame.filename, root)
            if relative is not None and frame.lineno:
                found = (relative, int(frame.lineno), frame.name)
    return found


# --------------------------------------------------------------------------- resources

class ProcSampler:
    """CPU time and RSS of this process from /proc (Linux only, no dependency)."""

    def __init__(self, proc_self: Path = Path("/proc/self")) -> None:
        self.proc_self = proc_self
        self._ticks = float(os.sysconf("SC_CLK_TCK")) if hasattr(os, "sysconf") else 100.0
        self._page = int(os.sysconf("SC_PAGE_SIZE")) if hasattr(os, "sysconf") else 4096
        self._last: tuple[float, float] | None = None

    @staticmethod
    def supported(proc_self: Path = Path("/proc/self")) -> bool:
        return sys.platform.startswith("linux") and (proc_self / "stat").is_file()

    def cpu_percent(self, now: float | None = None) -> float | None:
        raw = (self.proc_self / "stat").read_text(encoding="ascii")
        fields = raw[raw.rindex(")") + 2:].split()
        cpu = (int(fields[11]) + int(fields[12])) / self._ticks
        wall = time.monotonic() if now is None else now
        previous, self._last = self._last, (wall, cpu)
        if previous is None or wall <= previous[0]:
            return None
        return max(0.0, (cpu - previous[1]) / (wall - previous[0]) * 100.0)

    def rss_bytes(self) -> int:
        return int((self.proc_self / "statm").read_text(encoding="ascii").split()[1]) * self._page


# --------------------------------------------------------------------------- sender

Transport = Callable[[str, bytes, dict[str, str], float], int]


def http_transport(ca_file: str | None = None) -> Transport:
    """POST with certificate checks (system store, or the J. Apps CA in ``ca_file``)."""
    context = ssl.create_default_context(cafile=ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2

    def post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
                return int(response.status)
        except urllib.error.HTTPError as exc:
            return int(exc.code)
    return post


class AnalyticsSender:
    def __init__(self, config: AnalyticsConfig, *, root: Path, transport: Transport | None = None,
                 sampler: ProcSampler | None = None,
                 on_failure: Callable[[dict[str, Any]], None] = lambda problem: None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.config, self.root = config, Path(root)
        if transport is None and config.enabled:
            transport = http_transport(config.ca_file)
        self.transport = transport
        self.on_failure, self.clock = on_failure, clock
        self.sampler = sampler if sampler is not None else (ProcSampler() if ProcSampler.supported() else None)
        self._queue: deque[dict[str, Any]] = deque()
        self._lock = threading.Lock()
        self._retry: list[dict[str, Any]] | None = None
        self._retry_at = 0.0
        self._backoff = FLUSH_INTERVAL_SECONDS
        self._last_problem = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.dropped = 0

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    # -- building ---------------------------------------------------------------
    def build_event(self, event_name: str, kind: str, *, module: str | None = None, value: float | None = None,
                    unit: str | None = None, outcome: str | None = None, component: str = "runtime",
                    error: Mapping[str, Any] | None = None) -> dict[str, Any]:
        tags = {"environment": self.config.environment, "version": self.config.version, "component": component}
        event: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "event_id": str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "project_id": self.config.project_id,
            "event_name": event_name,
            "kind": kind,
            "tags": {key: item for key, item in tags.items() if key in self.config.allowed_tags},
        }
        for key, item in (("module", module), ("value", value), ("unit", unit), ("outcome", outcome)):
            if item is not None:
                event[key] = item
        if error is not None:
            event["error"] = dict(error)
        return event

    def enqueue(self, event: Mapping[str, Any]) -> bool:
        if not self.enabled or validate_event(event, allowed_tags=self.config.allowed_tags):
            return False
        with self._lock:
            if len(self._queue) >= self.config.max_events:
                self._queue.popleft()
                self.dropped += 1
            self._queue.append(dict(event))
        return True

    def queued(self) -> int:
        with self._lock:
            return len(self._queue) + len(self._retry or [])

    def _error_event(self, code: str, module: str, frame: tuple[str, int, str], kind: str) -> dict | None:
        affected_file, line, function = frame
        event = self.build_event(
            EVENT_ERROR, "error", module=_slug(module) or "app", value=1, unit="count", outcome="failure",
            component="error_contract",
            error={"code": code, "fingerprint": stable_fingerprint(code, _slug(module) or "app", affected_file,
                                                                   function, kind),
                   "affected_file": affected_file, "line": line},
        )
        return event if self.enqueue(event) else None

    # -- the three error shapes ---------------------------------------------------
    def record_dashboard_error(self, error: Mapping[str, Any]) -> dict[str, Any] | None:
        """An Error Contract `for_dashboard()` dict (code, module, cause, traceback text)."""
        code = str(error.get("code") or "")
        if not self.enabled or not ERROR_CODE.fullmatch(code) or not error.get("to_inbox", True):
            return None
        frame = frame_from_text(str(error.get("traceback") or ""), self.root)
        if frame is None:
            return None  # without a project code location there is nothing to group or repair
        cause_text = str(error.get("cause") or "")
        cause = cause_text.split(":", 1)[0].strip()
        kind = environment_kind(cause if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", cause) else "RuntimeError",
                                cause_text)
        return self._error_event(code, str(error.get("module") or ""), frame, kind)

    def record_exception(self, exception: BaseException, *, code: str | None = None, module: str | None = None,
                         traceback_obj: TracebackType | None = None) -> dict[str, Any] | None:
        """A live exception; its own `.code` is used when no code is given. One event per cause chain."""
        code = code or str(getattr(exception, "code", "") or "")
        if not self.enabled or not ERROR_CODE.fullmatch(code) or getattr(exception, "to_inbox", True) is False:
            return None
        chain = _chain(exception)
        if any(getattr(item, _COUNTED, False) for item in chain):
            return None  # a wrapper and its cause are one occurrence
        for item in chain:
            # Marked on the object itself: ids are reused after garbage collection, a mark is not.
            try:
                setattr(item, _COUNTED, True)
            except (AttributeError, TypeError):
                pass  # an exception without __dict__ can only be counted, not marked
        frame = frame_from_exception(exception, self.root, traceback_obj)
        if frame is None:
            return None
        cause = chain[-1]
        kind = environment_kind(type(cause).__name__, f"{type(cause).__name__}: {cause}")
        return self._error_event(code, module or str(getattr(exception, "module", "") or ""), frame, kind)

    def fan_out(self, sink: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], Any]:
        """An existing error sink plus this sender; disabled analytics hands the sink back untouched."""
        if not self.enabled:
            return sink

        def both(error: dict[str, Any]) -> Any:
            result = sink(error)
            try:
                self.record_dashboard_error(error)
            except (TypeError, ValueError, KeyError, AttributeError, OSError) as exc:
                # A malformed error record must never break the project's own error reporting.
                self._fail({"reason": type(exc).__name__, "retry": False,
                            "message": "an error could not be turned into an analytics event"})
            return result

        return both

    def lifecycle(self, phase: str) -> None:
        self.enqueue(self.build_event(EVENT_LIFECYCLE, "event", value=1, unit="event", component=_slug(phase)))

    def sample_resources(self, now: float | None = None) -> int:
        if not self.enabled or self.sampler is None:
            return 0
        try:
            cpu = self.sampler.cpu_percent(now)
            rss = self.sampler.rss_bytes()
        except (OSError, ValueError, IndexError):
            return 0
        queued = 0
        if cpu is not None:
            queued += self.enqueue(self.build_event(EVENT_CPU, "gauge", value=round(cpu, 3), unit="percent",
                                                    component="process"))
        queued += self.enqueue(self.build_event(EVENT_MEMORY, "gauge", value=float(rss), unit="bytes",
                                                component="process"))
        return queued

    # -- delivery ---------------------------------------------------------------------
    def _fail(self, problem: dict[str, Any]) -> None:
        reason = str(problem.get("reason", ""))
        if reason != self._last_problem:  # once per distinct problem, not once per batch
            self._last_problem = reason
            self.on_failure(problem)  # the host logs it with its own Error Contract code

    def flush_once(self) -> int:
        """Send queued events in batches; returns how many were delivered."""
        if not self.enabled:
            return 0
        delivered = 0
        for _ in range(10):
            if self._retry is not None:
                if self.clock() < self._retry_at:
                    return delivered
                batch = self._retry
            else:
                with self._lock:
                    batch = [self._queue.popleft() for _ in range(min(self.config.batch_size, len(self._queue)))]
                if not batch:
                    return delivered
            status = self._send(batch)
            if status is not None and 200 <= status < 300:
                delivered += len(batch)
                self._retry, self._backoff, self._last_problem = None, FLUSH_INTERVAL_SECONDS, ""
                continue
            if status is None or status >= 500 or status in RETRYABLE_STATUSES:
                # Same events, same ids: the collector deduplicates a retry.
                self._retry, self._retry_at = batch, self.clock() + self._backoff
                self._backoff = min(MAX_BACKOFF_SECONDS, self._backoff * 2)
                self._fail({"reason": f"status_{status}" if status else "unreachable", "retry": True,
                            "message": "analytics batch was not delivered"})
                return delivered
            self._retry = None  # a refused batch will not become valid by retrying
            self._fail({"reason": f"status_{status}", "retry": False,
                        "message": "the collector refused an analytics batch"})
        return delivered

    def _send(self, batch: list[dict[str, Any]]) -> int | None:
        url = self.config.events_url
        if url is None:
            return None
        if self.transport is None or self.config.key is None:
            return None
        body = json.dumps({"events": batch}, separators=(",", ":")).encode("utf-8")
        headers = {"Content-Type": "application/json",
                   **jcomm_headers("POST", url, body, key_id=self.config.project_id, key=self.config.key)}
        try:
            return self.transport(url, body, headers, self.config.timeout_seconds)
        except (OSError, ValueError, http.client.HTTPException):  # URLError is an OSError
            return None

    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self.lifecycle("start")

        def run() -> None:
            next_sample = 0.0
            while not self._stop.wait(FLUSH_INTERVAL_SECONDS):
                try:
                    if self.clock() >= next_sample:
                        self.sample_resources()
                        next_sample = self.clock() + SAMPLE_INTERVAL_SECONDS
                    self.flush_once()
                # The worker must outlive any surprise; the host logs it once with its own code.
                # error-contract: allow broad_except_unstructured worker thread must survive; on_failure reports it
                except Exception as exc:  # noqa: BLE001
                    self._fail({"reason": f"worker_{type(exc).__name__}", "retry": True,
                                "message": "the analytics worker hit an unexpected error"})

        self._thread = threading.Thread(target=run, name="analytics-sender", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread is None:
            return
        self.lifecycle("stop")
        self._stop.set()
        self.flush_once()


class AnalyticsLogHandler(logging.Handler):
    """Turns ERROR log records that carry an exception with an Error Contract code into events."""

    def __init__(self, sender: AnalyticsSender, level: int = logging.ERROR) -> None:
        super().__init__(level)
        self.sender = sender

    def emit(self, record: logging.LogRecord) -> None:
        if not self.sender.enabled or not record.exc_info or record.exc_info[1] is None:
            return
        try:
            self.sender.record_exception(record.exc_info[1], code=getattr(record, "error_code", None),
                                         traceback_obj=record.exc_info[2])
        except (TypeError, ValueError, AttributeError, OSError):
            self.handleError(record)  # logging's own path for a handler that could not emit
