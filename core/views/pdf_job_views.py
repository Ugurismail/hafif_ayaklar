from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ..models import PDFExportJob
from ..pdf_jobs import ACTIVE, output_path, worker_available


def _owned_job(request, job_id):
    job = get_object_or_404(PDFExportJob, pk=job_id, requested_by=request.user,
                            expires_at__gt=timezone.now())
    if job.target_user_id != request.user.pk and not request.user.is_superuser:
        raise Http404
    return job


@login_required
@never_cache
@require_GET
def pdf_export_status(request, job_id):
    job = _owned_job(request, job_id)
    messages = {
        'queued': 'PDF hazırlama sırasına alındı…',
        'document': 'Seçtiğiniz entryler ve kaynakça düzenleniyor…',
        'pdf': 'PDF sayfaları hazırlanıyor… Büyük belgeler birkaç dakika sürebilir.',
        'ready': 'PDF hazır. İndirme başlıyor…',
    }
    data = {'status': job.status, 'message': messages.get(job.stage, 'PDF hazırlanıyor…')}
    if job.status == 'failed':
        data['message'] = job.error
    elif job.status in ACTIVE and not worker_available():
        data.update(status='failed', message='PDF hazırlama hizmeti geçici olarak durdu. Lütfen biraz sonra tekrar deneyin.')
    elif job.status == 'ready':
        data['download_url'] = reverse('pdf_export_file', args=[job.pk])
    response = JsonResponse(data)
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
@never_cache
@require_GET
def pdf_export_file(request, job_id):
    job = _owned_job(request, job_id)
    if job.status != 'ready':
        raise Http404
    try:
        handle = output_path(job).open('rb')
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(handle, as_attachment=True, filename=job.filename, content_type='application/pdf')
    response['Cache-Control'] = 'private, no-store'
    return response
