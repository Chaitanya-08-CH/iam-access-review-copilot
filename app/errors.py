"""Typed errors raised by services. app/error_pages.py turns them into pages."""


class AppError(Exception):
    status = 500
    title = "Something went wrong"
    message = "The problem is on our side. Try again in a moment."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)
        self.message = message or self.message


class NotFound(AppError):
    status = 404
    title = "Page not found"
    message = "Check the address, or go back to the start page."


class Forbidden(AppError):
    status = 403
    title = "You don't have access to this page"
    message = "If you need it, ask an admin to change your role."


class Conflict(AppError):
    status = 409
    title = "This can't be done right now"
    message = "Something changed since you opened the page. Reload it and try again."


class Invalid(AppError):
    status = 422
    title = "Some of the information isn't valid"
    message = "Go back, check what you entered and try again."

    def __init__(self, message: str | None = None, fields: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.fields = fields or {}


class BadRequest(AppError):
    status = 400
    title = "This form has expired"
    message = "Go back, reload the page and send it again."


class SignInRequired(Exception):
    """The request has no valid session. The browser is sent to the sign-in page."""
