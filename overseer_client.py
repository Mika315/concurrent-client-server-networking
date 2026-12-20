"""HTTP adapter for the lab's Overseer API; standard library only."""

import errno
import json
import math
import time
import urllib.error
import urllib.request
from datetime import timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException

OVERSEER_BASE_URL = "http://172.30.0.1:8000"
ADJUDICATE_PATH = "/adjudicate"
HEALTH_PATH = "/health"
REQUEST_TIMEOUT_SECONDS = 45
MAX_ATTEMPTS = 3
DEFAULT_RETRY_DELAY = 2.0
MAX_RETRY_DELAY = 20.0
MAX_ERROR_BODY_BYTES = 8192
RETRYABLE_HTTP_STATUSES = {429, 503}
CONNECT_ERRNOS = {errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH}


class OverseerUnavailableError(Exception):
    """No valid decision could be obtained."""


def check_health(base_url=OVERSEER_BASE_URL, timeout=5):
    """Check service health without making startup depend on its availability."""
    try:
        with urllib.request.urlopen(base_url + HEALTH_PATH, timeout=timeout) as response:
            body = json.load(response)
            return isinstance(body, dict) and body.get("status") == "online"
    except urllib.error.HTTPError as error:
        error.close()
        return False
    except (OSError, ValueError, HTTPException):
        return False


def _retry_delay_from_headers(headers):
    """Parse Retry-After delta seconds or an HTTP date; ignore malformed values."""
    value = headers.get("Retry-After") if headers else None
    if value is None:
        return None
    try:
        delay = float(value)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            delay = parsed.timestamp() - time.time()
        except (ValueError, TypeError, OverflowError):
            return None
    if not math.isfinite(delay):
        return None
    return max(0.0, delay)


def _read_error_body(error):
    """Read and close the bounded error body, retaining useful JSON or text."""
    try:
        raw = error.read(MAX_ERROR_BODY_BYTES)
        decoded = raw.decode("utf-8", errors="replace")
        try:
            data = json.loads(decoded)
            if isinstance(data, dict):
                decoded = str(data.get("error", decoded))
        except ValueError:
            pass
        return " ".join(decoded.split())[:500]
    except (OSError, HTTPException):
        return ""
    finally:
        error.close()


def adjudicate(citizen0, text0, citizen1, text1, base_url=OVERSEER_BASE_URL, log=print):
    """POST one pair; retry explicit rate-limit/unavailable or connection-refused errors.

    A timeout after submitting a non-idempotent POST may mean it succeeded;
    do not blindly replay it. The Depot can return the unavailable result.
    """
    body = json.dumps({"petitions": [
        {"citizen": citizen0, "text": text0},
        {"citizen": citizen1, "text": text1},
    ]}).encode("utf-8")
    last_error = "unknown error"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        retry_delay = None
        request = urllib.request.Request(base_url + ADJUDICATE_PATH, data=body,
                                         headers={"Content-Type": "application/json"},
                                         method="POST")
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                verdict = json.load(response)
            if not isinstance(verdict, dict):
                raise ValueError("expected a JSON object")
            winner, rationale = verdict.get("winner"), verdict.get("rationale")
            if type(winner) is not int or winner not in (0, 1) or not isinstance(rationale, str):
                raise ValueError("invalid winner or rationale")
            # Check that the response can actually be sent in the UTF-8 protocol.
            rationale.encode("utf-8")
            return winner, rationale

        except urllib.error.HTTPError as error:
            status = error.code
            header = error.headers.get("Retry-After") if error.headers else None
            suggested = _retry_delay_from_headers(error.headers)
            detail = _read_error_body(error)
            last_error = f"HTTP {status}" + (f": {detail}" if detail else "")
            if header is not None:
                last_error += f" (Retry-After: {header})"
            if status in RETRYABLE_HTTP_STATUSES:
                retry_delay = DEFAULT_RETRY_DELAY if suggested is None else suggested

        except (OSError, HTTPException) as error:
            last_error = f"network error: {error}"
            reason = error.reason if isinstance(error, urllib.error.URLError) else error
            if getattr(reason, "errno", None) in CONNECT_ERRNOS:
                retry_delay = DEFAULT_RETRY_DELAY

        except ValueError as error:
            last_error = f"bad response: {error}"

        log(f"Overseer attempt {attempt}/{MAX_ATTEMPTS}: {last_error}")
        if attempt == MAX_ATTEMPTS or retry_delay is None:
            break
        # Never retry earlier than requested; if the service requests too long
        # a wait, fail this round instead of holding a slot indefinitely.
        if retry_delay > MAX_RETRY_DELAY:
            break
        time.sleep(retry_delay)

    raise OverseerUnavailableError(last_error)
