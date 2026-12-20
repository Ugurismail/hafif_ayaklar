"""Run as a PythonAnywhere Always-on task (not from a web process)."""

import fcntl
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections, connection

from core.models import PDFExportJob
from core.pdf_jobs import clean_expired_jobs, fail_job, prepare_storage, run_job


logger = logging.getLogger(__name__)


def _connect_worker_db():
    """Retry only a failed hostname lookup, before issuing any job SQL."""
    delays = iter((1, 2, 4, 8))
    while True:
        try:
            # Opening a cursor also runs Django's connection health check when due.
            with connection.cursor():
                return
        except OperationalError as exc:
            if exc.args[:1] != (2005,):
                raise
            delay = next(delays, None)
            if delay is None:
                raise CommandError('PDF worker: MySQL host lookup failed after 5 attempts.') from None
            logger.warning('PDF worker: MySQL host lookup failed (2005), retrying in %ds', delay)
            time.sleep(delay)


class Command(BaseCommand):
    help = 'Process private PDF exports. Keep this running as an Always-on task.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Process at most one queued job, then stop.')
        parser.add_argument('--job', help='Internal: render one already-claimed job in a child process.')

    def handle(self, *args, **options):
        if options['job']:
            _connect_worker_db()
            run_job(options['job'])
            return
        root = prepare_storage()
        def terminate(signum, frame):
            raise KeyboardInterrupt
        with (root / 'worker.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise CommandError('Another PDF worker is already running.') from exc
            previous_handler = signal.signal(signal.SIGTERM, terminate)
            heartbeat = root / 'heartbeat'
            try:
                _connect_worker_db()
                # The lock ensures an earlier worker has exited before recovery.
                PDFExportJob.objects.filter(status='running').update(
                    status='failed', error='PDF hazırlama işlemi kesildi. Lütfen tekrar deneyin.',
                )
                self.stdout.write('PDF worker ready.', ending='\n')
                self.stdout.flush()
                last_cleanup = None
                while True:
                    close_old_connections()
                    _connect_worker_db()
                    heartbeat.touch(mode=0o600)
                    if last_cleanup is None or time.monotonic() - last_cleanup > 60:
                        clean_expired_jobs()
                        last_cleanup = time.monotonic()
                    job = PDFExportJob.objects.filter(status='queued').first()
                    if job and PDFExportJob.objects.filter(pk=job.pk, status='queued').update(status='running'):
                        self.process(job, heartbeat)
                    elif not options['once']:
                        time.sleep(2)
                    if options['once']:
                        break
            except KeyboardInterrupt:
                self.stdout.write('PDF worker stopped.')
            finally:
                heartbeat.unlink(missing_ok=True)
                signal.signal(signal.SIGTERM, previous_handler)

    def process(self, job, heartbeat):
        interpreter = Path(sys.prefix) / 'bin/python'
        process = subprocess.Popen([
            str(interpreter) if interpreter.is_file() else sys.executable,
            '-u', str(settings.BASE_DIR / 'manage.py'), 'process_pdf_exports', '--job', str(job.pk),
        ], cwd=settings.BASE_DIR, start_new_session=True)
        deadline = time.monotonic() + settings.PDF_EXPORT_JOB_TIMEOUT
        try:
            while True:
                heartbeat.touch()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    fail_job(job.pk, 'PDF hazırlama süresi aşıldı. Word biçimini kullanabilir veya daha az entry seçebilirsiniz.')
                    break
                try:
                    exit_code = process.wait(timeout=min(5, remaining))
                    if exit_code:
                        logger.error('PDF worker: child exited with code %s', exit_code)
                    fail_job(job.pk, 'PDF hazırlama işlemi tamamlanamadı. Lütfen tekrar deneyin.')
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            # Kill the entire group, including a running native PDF renderer.
            # This also prevents orphan renderers when the supervisor restarts.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
