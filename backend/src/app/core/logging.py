"""Structured JSON logging, shared by the API and the worker.

Two kinds of log lines exist: ours (structlog) and those of libraries such as
Uvicorn and arq (standard library `logging`). Both end in the same JSON format.
"""

import logging.config
from typing import Any

import structlog
from structlog.typing import Processor

# Steps that every log line passes through, in order. Each step receives the line
# as a dictionary and adds to it.
_SHARED_PROCESSORS: list[Processor] = [
    structlog.contextvars.merge_contextvars,  # request_id or job_id
    structlog.stdlib.add_logger_name,
    structlog.stdlib.add_log_level,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    # Tracebacks become one text field. The variant that also records local
    # variables is avoided on purpose: they can hold passwords.
    structlog.processors.format_exc_info,
]


def build_log_config(level: str) -> dict[str, Any]:
    """Describe the logging setup in the standard library's dictConfig format."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "json": {
                "()": structlog.stdlib.ProcessorFormatter,
                # Applied to library lines. Our own lines have already had these.
                "foreign_pre_chain": _SHARED_PROCESSORS,
                "processors": [
                    structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.JSONRenderer(),
                ],
            }
        },
        "handlers": {
            "stdout": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
                "formatter": "json",
            }
        },
        "root": {"handlers": ["stdout"], "level": level},
        "loggers": {
            # Remove Uvicorn's own plain-text output, so its lines reach the root.
            "uvicorn": {"handlers": [], "propagate": True},
            # Silenced: RequestContextMiddleware logs each request, with its ID.
            "uvicorn.access": {"handlers": [], "propagate": False},
        },
    }


def configure_logging(level: str) -> None:
    """Switch the whole process to JSON logs. Call once, at startup."""
    logging.config.dictConfig(build_log_config(level))
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            *_SHARED_PROCESSORS,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a logger. Use: `logger.info("event_name", some_field=value)`."""
    logger: structlog.stdlib.BoundLogger = structlog.stdlib.get_logger(name)
    return logger
