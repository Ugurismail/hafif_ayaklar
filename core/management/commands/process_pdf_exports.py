"""Run as a PythonAnywhere Always-on task (not from a web process)."""

import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from core.models import PDFExportJob
from core.pdf_jobs import clean_expired_jobs, fail_job, prepare_storage, run_job


class Command(BaseCommand):
    help = 'Process private PDF exports. Keep this running as an Always-on task.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Process at most one queued job, then stop.')
        parser.add_argument('--job', help='Internal: render one already-claimed job in a child process.')

    def handle(self, *args, **options):
        if options['job']:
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
                # The lock ensures an earlier worker has exited before recovery.
                PDFExportJob.objects.filter(status='running').update(
                    status='failed', error='PDF hazırlama işlemi kesildi. Lütfen tekrar deneyin.',
                )
                self.stdout.write('PDF worker ready.', ending='\n')
                self.stdout.flush()
                last_cleanup = 0
                while True:
                    heartbeat.touch(mode=0o600)
                    close_old_connections()
                    if time.monotonic() - last_cleanup > 60:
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
                    process.wait(timeout=min(5, remaining))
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
