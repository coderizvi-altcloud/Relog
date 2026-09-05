"""Agent exceptions, split so callers can handle auth vs network failures."""


class RelogError(Exception):
    """Base class for relog-agent errors."""


class AuthenticationError(RelogError):
    """The API key/token was rejected by the Relog backend (401/403)."""


class ShippingError(RelogError):
    """A batch could not be delivered after retries."""