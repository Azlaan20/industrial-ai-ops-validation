"""Domain errors. Their messages are written for users and never carry internal details."""


class DomainError(Exception):
    status = 400
    code = "bad_request"


class NotFound(DomainError):
    status, code = 404, "not_found"


class Unauthenticated(DomainError):
    status, code = 401, "unauthenticated"


class Forbidden(DomainError):
    status, code = 403, "forbidden"


class Conflict(DomainError):
    status, code = 409, "conflict"


class StaleVersion(Conflict):
    code = "stale_version"


class IdempotencyMismatch(Conflict):
    code = "idempotency_mismatch"


class TooManyRequests(DomainError):
    status, code = 429, "rate_limited"


class PayloadTooLarge(DomainError):
    status, code = 413, "payload_too_large"
