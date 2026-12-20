from datetime import timedelta
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, call, patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Answer, PDFExportJob, Question
from .pdf_jobs import (clean_expired_jobs, enqueue_pdf, output_path, PDFQueueError,
                       prepare_storage, run_job, worker_available)


class PDFJobTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username='pdf-owner')
        cls.other = User.objects.create_user(username='pdf-other')
        question = Question.objects.create(user=cls.user, question_text='Kitap')
        cls.first = Answer.objects.create(user=cls.user, question=question, answer_text='Birinci yazı.')
        cls.second = Answer.objects.create(user=cls.user, question=question, answer_text='İkinci yazı.')
        cls.foreign = Answer.objects.create(user=cls.other, question=question, answer_text='Başka hesap.')

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.settings_override = override_settings(PDF_EXPORT_ROOT=Path(self.directory.name), PDF_EXPORT_JOB_TIMEOUT=900)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        prepare_storage().joinpath('heartbeat').touch()
        self.client.force_login(self.user)

    def request_job(self, **overrides):
        return self.client.post(reverse('download_entries_pdf', args=[self.user.username]), {
            'background': '1', 'entry_ids': f'{self.second.pk},{self.first.pk},{self.foreign.pk}',
            'order': 'custom', **overrides,
        })

    def create_job(self):
        return enqueue_pdf(self.user, self.user, [self.second.pk, self.first.pk], None)

    def test_web_request_only_enqueues_and_preserves_selection_order_and_privacy(self):
        with patch('core.paper_export.build_paper_docx') as build:
            response = self.request_job()
        build.assert_not_called()
        self.assertEqual(response.status_code, 202)
        job = PDFExportJob.objects.get()
        self.assertEqual(job.answer_ids, [self.second.pk, self.first.pk])
        self.assertEqual(response.json()['status_url'], reverse('pdf_export_status', args=[job.pk]))
        self.assertIn('no-store', response['Cache-Control'])

    def test_duplicate_requests_share_active_job_and_other_selection_waits(self):
        self.assertEqual(self.request_job().status_code, 202)
        self.assertEqual(self.request_job().status_code, 202)
        self.assertEqual(PDFExportJob.objects.count(), 1)
        self.assertEqual(self.request_job(entry_ids=str(self.first.pk)).status_code, 503)

    def test_offline_worker_does_not_leave_an_unprocessable_job(self):
        heartbeat = prepare_storage() / 'heartbeat'
        os.utime(heartbeat, (0, 0))
        self.assertFalse(worker_available())
        self.assertContains(self.request_job(), 'hizmeti şu anda çalışmıyor', status_code=503)
        self.assertFalse(PDFExportJob.objects.exists())

    def test_other_accounts_and_anonymous_cannot_read_status_or_file(self):
        job = self.create_job()
        job.status = 'ready'
        job.save()
        output_path(job).write_bytes(b'%PDF-private')
        self.client.force_login(self.other)
        for name in ('pdf_export_status', 'pdf_export_file'):
            self.assertEqual(self.client.get(reverse(name, args=[job.pk])).status_code, 404)
        self.assertEqual(self.request_job().status_code, 403)
        self.client.logout()
        for name in ('pdf_export_status', 'pdf_export_file'):
            self.assertEqual(self.client.get(reverse(name, args=[job.pk])).status_code, 302)

    def test_worker_builds_in_original_order_with_long_budget_and_private_output(self):
        job = self.create_job()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running')
        with patch('core.paper_export.build_paper_docx', return_value=b'docx') as build, \
                patch('core.paper_pdf.paper_docx_to_pdf', return_value=b'%PDF-test') as render:
            run_job(job.pk)
        self.assertEqual([a.pk for a in build.call_args.args[0]], [self.second.pk, self.first.pk])
        render.assert_called_once_with(b'docx', timeout=900)
        job.refresh_from_db()
        self.assertEqual(job.status, 'ready')
        self.assertEqual(output_path(job).stat().st_mode & 0o777, 0o600)
        response = self.client.get(reverse('pdf_export_file', args=[job.pk]))
        self.assertEqual(b''.join(response.streaming_content), b'%PDF-test')
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertIn('no-store', response['Cache-Control'])

    def test_removed_entries_fail_without_silently_producing_an_incomplete_book(self):
        job = self.create_job()
        self.first.delete()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running')
        with patch('core.paper_export.build_paper_docx') as build:
            run_job(job.pk)
        build.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')

    def test_expiration_removes_files_and_records_and_denies_download(self):
        job = self.create_job()
        output_path(job).write_bytes(b'%PDF-test')
        PDFExportJob.objects.filter(pk=job.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(reverse('pdf_export_file', args=[job.pk])).status_code, 404)
        clean_expired_jobs()
        self.assertFalse(output_path(job).exists())
        self.assertFalse(PDFExportJob.objects.exists())

    def test_status_shows_stage_and_worker_failure_without_exposing_a_path(self):
        job = self.create_job()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running', stage='pdf')
        data = self.client.get(reverse('pdf_export_status', args=[job.pk])).json()
        self.assertEqual(data['status'], 'running')
        self.assertIn('sayfaları', data['message'])
        self.assertNotIn(str(prepare_storage()), str(data))
        (prepare_storage() / 'heartbeat').unlink()
        self.assertEqual(self.client.get(reverse('pdf_export_status', args=[job.pk])).json()['status'], 'failed')

    def test_restarting_worker_recovers_interrupted_jobs(self):
        job = self.create_job()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running')
        call_command('process_pdf_exports', once=True)
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertFalse(worker_available())

    def test_supervisor_bounds_the_entire_job_and_kills_the_process_group(self):
        from .management.commands.process_pdf_exports import Command
        job = self.create_job()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running')
        with patch('core.management.commands.process_pdf_exports.subprocess.Popen') as popen, \
                patch('core.management.commands.process_pdf_exports.os.killpg') as kill, \
                patch('core.management.commands.process_pdf_exports.time.monotonic', side_effect=[0, 1, 901]):
            popen.return_value.wait.side_effect = [subprocess.TimeoutExpired('pdf', 5), 0]
            Command().process(job, prepare_storage() / 'heartbeat')
        self.assertTrue(popen.call_args.kwargs['start_new_session'])
        kill.assert_called_once()
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertIn('süresi aşıldı', job.error)

    def test_render_failure_is_reported_without_a_partial_download(self):
        from .paper_pdf import PDFExportError
        job = self.create_job()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running')
        with patch('core.paper_export.build_paper_docx', return_value=b'docx'), \
                patch('core.paper_pdf.paper_docx_to_pdf', side_effect=PDFExportError('PDF hatası')):
            run_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.error, 'PDF hatası')
        self.assertFalse(output_path(job).exists())

    def test_pdf_subprocess_uses_the_background_budget_for_wall_and_cpu_limits(self):
        from .paper_pdf import paper_docx_to_pdf
        with patch('core.paper_pdf.subprocess.run', return_value=subprocess.CompletedProcess([], 0, b'%PDF-test')) as render:
            paper_docx_to_pdf(b'docx', timeout=900)
        self.assertEqual(render.call_args.kwargs['timeout'], 900)
        self.assertEqual(render.call_args.args[0][-1], '900')

    def test_background_job_can_finish_after_the_old_sixty_second_limit(self):
        from .management.commands.process_pdf_exports import Command
        job = self.create_job()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running')
        def finished(**kwargs):
            PDFExportJob.objects.filter(pk=job.pk).update(status='ready')
            return 0
        with patch('core.management.commands.process_pdf_exports.subprocess.Popen') as popen, \
                patch('core.management.commands.process_pdf_exports.os.killpg'), \
                patch('core.management.commands.process_pdf_exports.time.monotonic', side_effect=[0, 61]):
            popen.return_value.wait.side_effect = finished
            Command().process(job, prepare_storage() / 'heartbeat')
            popen.return_value.wait.assert_any_call(timeout=5)
        job.refresh_from_db()
        self.assertEqual(job.status, 'ready')

    def test_revoked_admin_permission_cannot_render_or_fetch_someone_elses_export(self):
        self.user.is_superuser = True
        self.user.save()
        job = enqueue_pdf(self.user, self.other, [self.foreign.pk], None)
        self.user.is_superuser = False
        self.user.save()
        PDFExportJob.objects.filter(pk=job.pk).update(status='running')
        with patch('core.paper_export.build_paper_docx') as build:
            run_job(job.pk)
        build.assert_not_called()
        for name in ('pdf_export_status', 'pdf_export_file'):
            self.assertEqual(self.client.get(reverse(name, args=[job.pk])).status_code, 404)


class PDFConnectionTests(TestCase):
    module = 'core.management.commands.process_pdf_exports'

    def test_lookup_failure_after_recycling_connection_recovers_before_cleanup(self):
        with TemporaryDirectory() as directory, self.settings(PDF_EXPORT_ROOT=Path(directory)):
            with patch(self.module + '.connection') as db, patch(self.module + '.time.sleep') as sleep, \
                    patch(self.module + '.clean_expired_jobs') as cleanup, \
                    patch(self.module + '.close_old_connections'), self.assertLogs(self.module) as logs:
                db.cursor.side_effect = [MagicMock(), OperationalError(2005, 'private host'), MagicMock()]
                call_command('process_pdf_exports', once=True)
            cleanup.assert_called_once()
            sleep.assert_called_once_with(1)
            self.assertNotIn('private host', str(logs.output))
            self.assertFalse(worker_available())

    def test_child_retries_lookup_without_replaying_the_render(self):
        with patch(self.module + '.connection') as db, patch(self.module + '.time.sleep') as sleep, \
                patch(self.module + '.run_job') as run, self.assertLogs(self.module):
            db.cursor.side_effect = [OperationalError(2005, 'DNS'), OperationalError(2005, 'DNS'), MagicMock()]
            call_command('process_pdf_exports', job='example-job')
        self.assertEqual(sleep.call_args_list, [call(1), call(2)])
        run.assert_called_once_with('example-job')

    def test_persistent_failure_is_bounded_and_removes_heartbeat(self):
        with TemporaryDirectory() as directory, self.settings(PDF_EXPORT_ROOT=Path(directory)):
            heartbeat = Path(directory) / 'heartbeat'
            heartbeat.touch()
            with patch(self.module + '.connection') as db, patch(self.module + '.time.sleep') as sleep, \
                    self.assertLogs(self.module), self.assertRaises(CommandError):
                db.cursor.side_effect = OperationalError(2005, 'DNS')
                call_command('process_pdf_exports', once=True)
            self.assertEqual(db.cursor.call_count, 5)
            self.assertEqual(sleep.call_args_list, [call(1), call(2), call(4), call(8)])
            self.assertFalse(heartbeat.exists())

    def test_other_errors_are_not_retried(self):
        with patch(self.module + '.connection') as db, patch(self.module + '.time.sleep') as sleep, \
                patch(self.module + '.run_job') as run:
            db.cursor.side_effect = OperationalError(1045, 'access denied')
            with self.assertRaises(OperationalError):
                call_command('process_pdf_exports', job='example-job')
        sleep.assert_not_called()
        run.assert_not_called()
