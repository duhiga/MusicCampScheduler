import traceback
from .config import *

class AppError(Exception):
    """Base class for all application errors."""
    log_level = "error"   # default

class NotFoundError(AppError):
    log_level = "info"    # or "warning"
    pass

class ValidationError(AppError):
    log_level = "warning"
    pass

#someone else changed the same thing first, so this change can't be saved. The message is shown to the user as it is
class ConflictError(AppError):
    log_level = "info"
    pass

#the change can be made, but the user has to be asked first. The message is the reason
class ConfirmError(AppError):
    log_level = "info"
    pass

class CriticalError(AppError):
    log_level = "critical"
    pass

def handle_exception(method, firstname, lastname, e: Exception):
    if isinstance(e, AppError):
        if (e.log_level == "info"):
            log(f"Failed to execute {method} for user {firstname} {lastname} with: {str(e)}.")
        else:
            log(f"Failed to execute {method} for user {firstname} {lastname} with exception: {str(e)}.")
    else:
        trace = ''.join(traceback.format_exception(type(e), e, e.__traceback__))
        log(f"Unhandled exception: failed to execute {method} for user {firstname} {lastname} with exception: {str(e)}\n{trace}")