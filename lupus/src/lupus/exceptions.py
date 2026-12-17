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
    ``status`` is the HTTP status code when the problem was one.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        """Keep the HTTP status next to the message."""
        super().__init__(message)
        self.status = status


class LupusOverloadError(LupusResponseError):
    """The panel is overloaded (HTTP 429 or 503); ``retry_after`` is the hint in seconds.

    ⚠ VERIFY: the status the real panel uses when overloaded is unconfirmed.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        """Keep the retry hint next to the message."""
        super().__init__(message, status=status)
        self.retry_after = retry_after


class LupusCommandError(LupusError):
    """The panel rejected a write command (Phase 2)."""


class LupusCameraError(LupusError):
    """A camera slot is unknown, busy or gave no usable image."""
