"""Settings shared by all modules, logging, Radarr/Sonarr API, ntfy."""

import os
import sys
import threading
import time
from pathlib import Path
from typing import Dict


def env(name: str, default: str = "") -> str:
    """Read an environment variable with a default.

    Parameters
    ----------
    name : str
        Variable name.
    default : str, optional
        Value used when the variable is unset.

    Returns
    -------
    str
        The value, stripped of surrounding whitespace.
    """
    return os.environ.get(name, default).strip()


RADARR = ("Radarr", env("RADARR_URL").rstrip("/"), env("RADARR_API_KEY"))
SONARR = ("Sonarr", env("SONARR_URL").rstrip("/"), env("SONARR_API_KEY"))


def public_url(name: str) -> str:
    """The address a browser uses to open an app ("" when unset or unusable).

    ``RADARR_URL`` is often a container name; this one goes into the page's
    links, so only http(s) addresses are kept.
    """
    url = env(name).rstrip("/")
    if url and not url.lower().startswith(("http://", "https://")):
        log(f"{name}: http:// or https:// expected, ignored")
        return ""
    return url


CONFIG_DIR = Path(env("DELEST_CONFIG_DIR", "/config"))
_LOG_LOCK = threading.Lock()


def log(msg: str) -> None:
    """Print a timestamped log line (one write, so threads never interleave)."""
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n"
    with _LOG_LOCK:
        sys.stdout.write(line)
        sys.stdout.flush()


RADARR_PUBLIC_URL = public_url("RADARR_PUBLIC_URL")
SONARR_PUBLIC_URL = public_url("SONARR_PUBLIC_URL")


def arr_api(target, method: str, path: str, **kwargs):
    """Call a Sonarr/Radarr v3 API endpoint.

    Parameters
    ----------
    target : tuple
        ``RADARR`` or ``SONARR``: (name, base URL, API key).
    method : str
        HTTP method (``get``/``post``).
    path : str
        Path under the *arr base URL.
    **kwargs
        Extra arguments passed to ``requests.request``.

    Returns
    -------
    object or None
        Decoded response JSON, or None for an empty body (raises on
        HTTP error).
    """
    import requests

    _, url, key = target[:3]
    kwargs.setdefault("timeout", 60)
    resp = requests.request(
        method, f"{url.rstrip('/')}{path}",
        headers={"X-Api-Key": key}, **kwargs,
    )
    resp.raise_for_status()
    return resp.json() if resp.text else None


# ---------------------------------------------------------------------------
# Notifications ntfy (optionnelles). NTFY_TOPIC vide = aucune notification.
# ---------------------------------------------------------------------------
NTFY_URL = env("NTFY_URL", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = env("NTFY_TOPIC")
NTFY_TOKEN = env("NTFY_TOKEN")
NTFY_EVENTS = {e.strip() for e in env("NTFY_EVENTS", "slim").split(",") if e.strip()}


def _ntfy_post(payload: Dict) -> None:
    """Publish one JSON message to ntfy (UTF-8 safe, unlike header titles)."""
    import requests

    headers = {"Authorization": f"Bearer {NTFY_TOKEN}"} if NTFY_TOKEN else {}
    requests.post(NTFY_URL, json=payload, headers=headers, timeout=10).raise_for_status()


def notify(event: str, title: str, message: str, tags: tuple = (),
           priority: int = 3) -> None:
    """Send a ntfy notification for ``event`` -- never raises, never blocks long."""
    if not NTFY_TOPIC or event not in NTFY_EVENTS:
        return
    payload = {"topic": NTFY_TOPIC, "title": title, "message": message or title,
               "tags": list(tags), "priority": priority}
    try:
        _ntfy_post(payload)
    except Exception as exc:  # une notification perdue ne bloque rien
        log(f"ntfy: notification failed ({exc})")


def fmt_size(num) -> str:
    """Human size (Go/Mo) for notifications; empty when unknown."""
    try:
        num = float(num or 0)
    except (TypeError, ValueError):
        return ""
    if num <= 0:
        return ""
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if num < 1024 or unit == "To":
            return f"{num:.1f} {unit}" if unit not in ("o", "Ko") else f"{num:.0f} {unit}"
        num /= 1024
    return ""
