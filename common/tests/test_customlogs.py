from django.test import SimpleTestCase

from common.customlogs import make_log


class MakeLogTests(SimpleTestCase):
    def test_error_logging_preserves_exception_traceback(self):
        with self.assertLogs(level="ERROR") as captured:
            try:
                raise ValueError("storage unavailable")
            except ValueError:
                make_log("error", "Document upload failed", exc_info=True)

        self.assertIn("Document upload failed", captured.output[0])
        self.assertIn("Traceback (most recent call last)", captured.output[0])
        self.assertIn("ValueError: storage unavailable", captured.output[0])
