"""ga4-mp-check: validate GA4 Measurement Protocol payloads before sending."""
__version__ = "0.1.0"

from .checks import Issue, check_payload  # noqa: E402

__all__ = ["Issue", "check_payload", "__version__"]
