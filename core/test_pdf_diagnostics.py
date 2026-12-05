import subprocess
from unittest.mock import patch

from django.test import SimpleTestCase

from .paper_pdf import PDFExportError, _worker_diagnostics, paper_docx_to_pdf


class PDFDiagnosticsTests(SimpleTestCase):
    def test_success_logs_stage_timings_without_forwarding_private_library_messages(self):
        result = subprocess.CompletedProcess([], 0, b'%PDF-test', stderr=(
            b'PDF layout pass 1 finished; pages=561; elapsed=7.33s\n'
            b'PDF note verification finished; elapsed=13.71s\n'
            b'PDF written; bytes=private content; elapsed=1.00s\n'
            b'Library message with private document content\n'
        ))
        with patch('core.paper_pdf.subprocess.run', return_value=result), \
                self.assertLogs('core.paper_pdf', level='INFO') as logs:
            self.assertEqual(paper_docx_to_pdf(b'docx'), b'%PDF-test')
        self.assertEqual(len(logs.output), 2)
        self.assertIn('pages=561', logs.output[0])
        self.assertIn('elapsed=13.71s', logs.output[1])
        self.assertNotIn('private', '\n'.join(logs.output))

    def test_native_failure_is_logged_without_exposing_it_in_the_download(self):
        error = subprocess.CalledProcessError(-6, ['pdf'], stderr=b'GLib-ERROR: failed to allocate memory')
        with patch('core.paper_pdf.subprocess.run', side_effect=error), \
                self.assertLogs('core.paper_pdf', level='ERROR') as logs:
            with self.assertRaises(PDFExportError) as failure:
                paper_docx_to_pdf(b'private document content')
        logged = '\n'.join(logs.output)
        self.assertIn('exit_code=-6', logged)
        self.assertIn('GLib-ERROR: failed to allocate memory', logged)
        self.assertNotIn('private document content', logged)
        self.assertNotIn('GLib-ERROR', str(failure.exception))
        self.assertIs(failure.exception.__cause__, error)

    def test_diagnostics_are_bounded_and_decode_invalid_utf8(self):
        diagnostic = _worker_diagnostics(b'x' * 10000 + b'\nMemoryError\xff\x00')
        self.assertLessEqual(len(diagnostic), 8192)
        self.assertIn('MemoryError', diagnostic)
        self.assertNotIn('\x00', diagnostic)
        self.assertEqual(_worker_diagnostics(None), '(no stderr)')

    def test_timeout_diagnostics_preserve_the_existing_timeout_message(self):
        error = subprocess.TimeoutExpired('pdf', 60, stderr=b'last rendering stage')
        with patch('core.paper_pdf.subprocess.run', side_effect=error), \
                self.assertLogs('core.paper_pdf', level='ERROR') as logs:
            with self.assertRaisesMessage(PDFExportError, 'süresi aşıldı'):
                paper_docx_to_pdf(b'docx')
        self.assertIn('last rendering stage', '\n'.join(logs.output))
