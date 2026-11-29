"""Private, persistent PDF jobs processed by an independent management command."""

from datetime import timedelta
import logging
from pathlib import Path
import time

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from .models import Answer, PDFExportJob

logger = logging.getLogger(__name__)
ACTIVE = ('queued', 'running')


class PDFQueueError(Exception):
    pass


def export_root():
    return Path(settings.PDF_EXPORT_ROOT)


def prepare_storage():
    root = export_root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    return root


def worker_available():
    try:
        return time.time() - (export_root() / 'heartbeat').stat().st_mtime < 30
    except OSError:
        return False


def output_path(job):
    # UUIDs come from the model, never a user-supplied filesystem path.
    return export_root() / f'{job.pk}.pdf'


def enqueue_pdf(requester, target_user, answer_ids, root_question_id):
    if not worker_available():
        raise PDFQueueError('PDF hazırlama hizmeti şu anda çalışmıyor. Lütfen daha sonra tekrar deneyin veya Word biçimini kullanın.')
    with transaction.atomic():
        # Serialize requests from this account so double-clicks cannot fill the queue.
        User.objects.select_for_update().get(pk=requester.pk)
        active = PDFExportJob.objects.filter(requested_by=requester, status__in=ACTIVE).first()
        if active:
            if (active.target_user_id == target_user.pk and active.answer_ids == answer_ids
                    and active.root_question_id == root_question_id):
                return active
            raise PDFQueueError('Bir PDF dosyanız zaten hazırlanıyor. Tamamlandıktan sonra yeni bir indirme başlatabilirsiniz.')
        if PDFExportJob.objects.filter(status__in=ACTIVE).count() >= 100:
            raise PDFQueueError('PDF hazırlama sırası dolu. Lütfen biraz sonra tekrar deneyin.')
        return PDFExportJob.objects.create(
            requested_by=requester, target_user=target_user, answer_ids=answer_ids,
            root_question_id=root_question_id, filename=f'{target_user.username}_entries.pdf',
            expires_at=timezone.now() + timedelta(hours=24),
        )


def fail_job(job_id, message):
    PDFExportJob.objects.filter(pk=job_id, status__in=ACTIVE).update(status='failed', error=message[:500])


def run_job(job_id):
    """Run inside the worker's bounded child process, never in a web request."""
    from .paper_export import build_paper_docx
    from .paper_pdf import PDFExportError, paper_docx_to_pdf

    job = PDFExportJob.objects.select_related('requested_by', 'target_user').get(pk=job_id)
    if job.status != 'running':
        return
    started = time.monotonic()
    temporary = output_path(job).with_suffix('.tmp')
    try:
        if not job.requested_by.is_active or (
            job.requested_by_id != job.target_user_id and not job.requested_by.is_superuser
        ):
            raise PDFQueueError('Bu dosyayı indirme yetkiniz bulunmuyor.')
        answers_by_id = Answer.objects.filter(
            pk__in=job.answer_ids, user_id=job.target_user_id,
        ).select_related('question').in_bulk()
        if set(answers_by_id) != set(job.answer_ids):
            raise PDFQueueError('Seçilen entrylerden biri artık kullanılamıyor. Seçiminizi yenileyerek tekrar deneyin.')
        answers = [answers_by_id[answer_id] for answer_id in job.answer_ids]
        PDFExportJob.objects.filter(pk=job.pk).update(stage='document')
        document = build_paper_docx(answers, job.target_user, root_question_id=job.root_question_id)
        logger.info('PDF job %s: entries=%s, document=%.2fs, docx_bytes=%s',
                    job.pk, len(answers), time.monotonic() - started, len(document))
        PDFExportJob.objects.filter(pk=job.pk).update(stage='pdf')
        data = paper_docx_to_pdf(document, timeout=settings.PDF_EXPORT_JOB_TIMEOUT)
        prepare_storage()
        with temporary.open('wb') as handle:
            temporary.chmod(0o600)
            handle.write(data)
        temporary.replace(output_path(job))
        PDFExportJob.objects.filter(pk=job.pk, status='running').update(status='ready', stage='ready')
        logger.info('PDF job %s: complete=%.2fs, pdf_bytes=%s', job.pk, time.monotonic() - started, len(data))
    except (PDFQueueError, PDFExportError) as exc:
        logger.warning('PDF job %s failed after %.2fs: %s', job.pk, time.monotonic() - started, exc)
        fail_job(job.pk, str(exc))
    except Exception:
        logger.exception('PDF job %s failed after %.2fs', job.pk, time.monotonic() - started)
        fail_job(job.pk, 'PDF hazırlanamadı. Lütfen tekrar deneyin veya Word biçimini kullanın.')
    finally:
        temporary.unlink(missing_ok=True)


def clean_expired_jobs():
    now = timezone.now()
    expired = PDFExportJob.objects.filter(expires_at__lt=now)
    for job in expired.iterator():
        output_path(job).unlink(missing_ok=True)
    expired.delete()
    # Also remove files left behind by deleted accounts or an interrupted worker.
    cutoff = time.time() - 24 * 60 * 60
    for pattern in ('*.pdf', '*.tmp'):
        for path in export_root().glob(pattern):
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
