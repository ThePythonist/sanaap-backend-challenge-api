import logging

LEVELS = {"debug", "info", "warning", "error", "critical"}


def make_log(level, message, *, exc_info=False):
    """Log a message through the configured handlers at the given level."""
    if level not in LEVELS:
        raise ValueError("Invalid log level. Choose from: debug, info, warning, error, critical.")
    logging.log(logging.getLevelName(level.upper()), message, exc_info=exc_info)
