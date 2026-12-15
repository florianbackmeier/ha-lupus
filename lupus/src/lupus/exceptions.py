"""Exceptions raised by the lupus library."""


class LupusError(Exception):
    """Base class of every error raised by this library."""


class LupusConnectionError(LupusError):
    """The panel could not be reached (DNS, refused, reset, TLS failure)."""


class LupusTimeoutError(LupusConnectionError):
    """The panel did not answer in time."""


class LupusAuthenticationError(LupusError):
    """The panel rejected the credentials (HTTP 401 on a request that sent them)."""


class LupusResponseError(LupusError):
    """The panel answered, but not with a usable response.

    Raised for redirects, unexpected HTTP status codes and bodies that are not JSON.
    """


class LupusCommandError(LupusError):
    """The panel rejected a write command (Phase 2)."""
