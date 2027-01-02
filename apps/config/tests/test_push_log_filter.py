import logging

from apps.config.sentry import PushTracebackFilter


def test_a_failed_push_is_logged_without_its_traceback() -> None:
    error = ConnectionError("https://push.example/secret")
    record = logging.LogRecord(
        "pwa_courier.notifications", logging.ERROR, __file__, 1, "push %s failed", (7,), (type(error), error, None)
    )

    assert PushTracebackFilter().filter(record)

    assert record.exc_info is None
    assert record.levelno == logging.WARNING
    assert record.getMessage() == "push 7 failed: ConnectionError"
