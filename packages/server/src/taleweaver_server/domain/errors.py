"""Domain errors: expected failures, with messages fit for a player or an admin."""


class DomainError(Exception):
    """Something the caller asked for can't be done; the message says why."""


class NotFoundError(DomainError):
    def __init__(self, what: str, id: object) -> None:
        super().__init__(f"unknown {what}: {id}")
        self.what = what
        self.id = id


class UnauthorizedError(DomainError):
    """Not logged in, or the credentials are wrong."""


class ForbiddenError(DomainError):
    """Logged in, but not allowed to do this."""


class TooManyAttemptsError(DomainError):
    """Too many failed tries; wait and try again."""


class ImagesUnavailableError(Exception):
    """The image generator can't be reached (it's off, asleep or unreachable): try later."""


class ImageFailedError(Exception):
    """The image generator answered, but with an error or nothing in time."""
