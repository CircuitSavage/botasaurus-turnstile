"""botasaurus-turnstile: solve Cloudflare Turnstile in Botasaurus via Peak.

Public API::

    from botasaurus_turnstile import solve_turnstile
    token = solve_turnstile(driver, api_key="pk_...")
"""

from __future__ import annotations

from .peak import (
    DEFAULT_API_URL,
    TASK_CLOUDFLARE_5S,
    TASK_TURNSTILE,
    TASK_TURNSTILE_PROXYLESS,
    PeakClient,
    PeakError,
    build_solve_payload,
    pick_task_type,
)
from .solver import inject_token, read_sitekey, solve_turnstile

__version__ = "0.1.1"

__all__ = [
    "solve_turnstile",
    "read_sitekey",
    "inject_token",
    "PeakClient",
    "PeakError",
    "build_solve_payload",
    "DEFAULT_API_URL",
    "TASK_TURNSTILE",
    "TASK_TURNSTILE_PROXYLESS",
    "pick_task_type",
    "TASK_CLOUDFLARE_5S",
    "__version__",
]
