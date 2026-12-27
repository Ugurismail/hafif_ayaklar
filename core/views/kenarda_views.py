"""
Kenarda (draft) views
- kenarda_save
- kenarda_preview
- kenarda_list
- kenarda_sil
- kenarda_gonder
"""

import json
from ..reference_history import bind_reference_history
import re

from django.db import transaction
from django.views.decorators.cache import never_cache
from ..answer_drafts import answer_drafts, draft_pk
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..answer_git import create_answer_revision
from ..content_limits import EDITOR_CONTENT_MAX_LENGTH
from ..models import Kenarda, Question, Answer

UNICODE_ESCAPE_RE = re.compile(r'\\u([0-9a-fA-F]{4})')
HEX_ESCAPE_RE = re.compile(r'\\x([0-9a-fA-F]{2})')


def _decode_legacy_js_escapes(value: str) -> str:
    """
    Decode legacy JS escape sequences that may have been stored in old drafts
    (e.g. "\\u0027" instead of apostrophe).
    """
    if not isinstance(value, str) or '\\' not in value:
        return value

    value = UNICODE_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), value)
    value = HEX_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), value)
    return value


def _content_too_long_response():
    return JsonResponse(
        {"status": "fail", "error": f"İçerik çok uzun (max {EDITOR_CONTENT_MAX_LENGTH} karakter)"},
        status=400,
    )


def _save_subquestion_draft(request, data):
    title = data.get('title', '')
    content = data.get('content', '')
    if not isinstance(title, str) or not isinstance(content, str):
        return JsonResponse({'status': 'fail', 'error': 'Başlık ve içerik metin olmalıdır.'}, status=400)
    title = _decode_legacy_js_escapes(title.strip())
    if len(content) > EDITOR_CONTENT_MAX_LENGTH:
        return _content_too_long_response()
    if len(title) > 200 or (not title and not content.strip()) or data.get('answer_id'):
        return JsonResponse({'status': 'fail', 'error': 'Geçerli bir alt başlık veya içerik girin (başlık en fazla 200 karakter).'}, status=400)
    ids = {}
    for name in ('question_id', 'draft_id'):
        value = data.get(name)
        if name == 'draft_id' and value in (None, ''):
            ids[name] = None
            continue
        if (not isinstance(value, (int, str)) or isinstance(value, bool)
                or len(str(value)) > 19 or not str(value).isascii()
                or not str(value).isdecimal() or not 0 < int(value) <= 9223372036854775807):
            return JsonResponse({'status': 'fail', 'error': 'Geçersiz taslak bağlamı.'}, status=400)
        ids[name] = int(value)
    parent = Question.objects.filter(pk=ids['question_id']).first()
    if not parent:
        return JsonResponse({'status': 'fail', 'error': 'Üst başlık bulunamadı.'}, status=404)
    with transaction.atomic():
        if ids['draft_id'] is not None:
            draft = Kenarda.objects.select_for_update().filter(
                pk=ids['draft_id'], user=request.user, question=parent,
                draft_source='subquestion', answer__isnull=True, is_sent=False,
            ).first()
            if not draft:
                return JsonResponse({'status': 'fail', 'error': 'Taslak bulunamadı veya bu alt başlığa ait değil.'}, status=404)
            draft.title = title
            draft.content = content
            draft.save(update_fields=['title', 'content', 'updated_at'])
        else:
            # New child drafts never replace a sibling, even when titles match.
            draft = Kenarda.objects.create(
                user=request.user, question=parent, title=title, content=content,
                draft_source='subquestion',
            )
        bind_reference_history(request.user, data, draft=draft)
    return JsonResponse({'status': 'ok', 'draft_id': draft.pk})


@login_required
@never_cache
@transaction.atomic
def kenarda_save(request):
    if request.method == "POST":
        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"status": "fail", "error": "Geçersiz JSON formatı"}, status=400)

        if not isinstance(data, dict):
            return JsonResponse({'status': 'fail', 'error': 'Geçersiz taslak verisi.'}, status=400)
        if data.get('draft_source') == 'subquestion':
            return _save_subquestion_draft(request, data)

        for field in ('question_id', 'answer_id', 'draft_id'):
            if data.get(field) not in (None, '') and draft_pk(data[field]) is None:
                return JsonResponse({'status': 'fail', 'error': 'Geçersiz taslak numarası.'}, status=400)
        if (not isinstance(data.get('content'), str) or not isinstance(data.get('title', ''), str)
                or data.get('draft_source') not in (None, '', 'answer', 'answer_edit', 'starting_question', 'question_from_search')):
            return JsonResponse({'status': 'fail', 'error': 'Geçersiz taslak.'}, status=400)
        question_id = data.get("question_id")
        answer_id = data.get("answer_id")
        content = (data.get("content") or "")
        title = _decode_legacy_js_escapes((data.get("title") or "").strip())  # Yeni başlıklar için başlık metni
        draft_source = data.get("draft_source")  # Taslağın kaynağı

        if len(title) > 200 or (question_id and draft_source in ('starting_question', 'question_from_search')):
            return JsonResponse({'status': 'fail', 'error': 'Geçersiz başlık.'}, status=400)
        if len(content) > EDITOR_CONTENT_MAX_LENGTH:
            return _content_too_long_response()

        # En az bir bağlam bilgisi olmalı; aksi halde taslak "başlangıç sorusu" gibi yanlış yerde açılabilir.
        if not answer_id and not question_id and not title:
            return JsonResponse(
                {"status": "fail", "error": "Taslak bağlamı eksik (answer_id/question_id/title gerekli)"},
                status=400,
            )

        # Kaynak bazlı basit doğrulamalar
        if draft_source in {"starting_question", "question_from_search"} and not title:
            return JsonResponse({"status": "fail", "error": "Başlık boş olamaz"}, status=400)

        question = None
        answer = None

        if question_id:
            try:
                question = Question.objects.get(id=question_id)
            except Question.DoesNotExist:
                return JsonResponse({'status': 'fail', 'error': 'Başlık bulunamadı.'}, status=404)

        if answer_id:
            try:
                answer = Answer.objects.get(id=answer_id, user=request.user)
                question = answer.question  # Answer'dan question'ı al
            except Answer.DoesNotExist:
                return JsonResponse({"status": "fail", "error": "Yanıt bulunamadı veya size ait değil"}, status=403)

        # Bazı edge-case'lerde client answer_id göndermeyebilir; ancak kullanıcı bu soruda tek bir yanıt
        # yazdıysa, bunu "yanıt düzenleme" taslağı olarak yorumlayabiliriz (özellikle "ilk entry" durumu).
        if not answer and question and draft_source == "answer_edit":
            qs = Answer.objects.filter(question=question, user=request.user).order_by("created_at")
            if qs.count() == 1:
                answer = qs.first()
                question = answer.question

        # Eğer answer_id ile gelindiyse bu taslak kesinlikle "yanıt düzenleme" taslağıdır.
        # (Client yanlışlıkla draft_source göndermese bile sınıflandırma bozulmasın.)
        if answer:
            draft_source = "answer_edit"

        if draft_source == 'answer_edit' and not answer:
            return JsonResponse({'status': 'fail', 'error': 'Yanıt bulunamadı.'}, status=404)
        if question:
            drafts = answer_drafts(request.user, question, answer).select_for_update()
            if data.get('draft_id'):
                existing = drafts.filter(pk=data['draft_id']).first()
                if not existing:
                    return JsonResponse({'status': 'fail', 'error': 'Taslak bulunamadı.'}, status=404)
                if data.get('draft_version') and existing.updated_at.isoformat() != data['draft_version']:
                    return JsonResponse({'status': 'fail', 'error': 'Taslak başka bir sekmede değişti. Metninizi koruyup son sürümü kontrol edin.'}, status=409)
            else:
                # New editors explicitly send an empty ID. Older clients omitted it.
                existing = None if 'draft_id' in data else drafts.first()
        elif title:
            existing = Kenarda.objects.select_for_update().filter(
                user=request.user, title=title, draft_source=draft_source,
                question__isnull=True, answer__isnull=True, is_sent=False,
            ).first()
        else:
            existing = None

        if existing:
            existing.content = content
            if title and not existing.answer:
                existing.title = title
            if draft_source:  # Kaynağı güncelle
                existing.draft_source = draft_source
            existing.updated_at = timezone.now()
            existing.save()
        else:
            existing = Kenarda.objects.create(
                user=request.user,
                question=question,
                answer=answer,
                title=title if (title and not answer) else None,
                content=content,
                draft_source=draft_source,
                is_sent=False
            )
        bind_reference_history(request.user, data, draft=existing)
        return JsonResponse({"status": "ok", "draft_id": existing.pk, "draft_version": existing.updated_at.isoformat()})
    return JsonResponse({"status": "fail", "error": "Yetkisiz veya geçersiz istek"})


@require_POST
@login_required
@never_cache
def kenarda_preview(request):
    """
    Render a private, server-side preview of a draft as if it were posted.
    This is meant to be used right after kenarda_save succeeds.
    """
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"status": "fail", "error": "Geçersiz JSON formatı"}, status=400)

    question_id = data.get("question_id")
    answer_id = data.get("answer_id")
    content = (data.get("content") or "")
    title = _decode_legacy_js_escapes((data.get("title") or "").strip())

    if len(content) > EDITOR_CONTENT_MAX_LENGTH:
        return _content_too_long_response()

    if not answer_id and not question_id and not title:
        return JsonResponse(
            {"status": "fail", "error": "Taslak bağlamı eksik (answer_id/question_id/title gerekli)"},
            status=400,
        )

    question = None
    if question_id:
        question = Question.objects.filter(id=question_id).first()

    if answer_id:
        answer = Answer.objects.filter(id=answer_id, user=request.user).select_related("question").first()
        if not answer:
            return JsonResponse({"status": "fail", "error": "Yanıt bulunamadı veya size ait değil"}, status=403)
        question = answer.question

    question_text = title or (question.question_text if question else "")
    preview_key = f"draft-{request.user.id}-{int(timezone.now().timestamp())}"

    html = render_to_string(
        "core/_answer_preview_card.html",
        {
            "preview_text": content,
            "preview_user": request.user,
            "preview_created_at": timezone.now(),
            "preview_question_text": question_text,
            "preview_question_slug": getattr(question, "slug", None),
            "preview_key": preview_key,
        },
        request=request,
    )

    return JsonResponse({"status": "ok", "html": html})


@login_required
@never_cache
def kenarda_list(request):
    taslaklar = Kenarda.objects.filter(user=request.user, is_sent=False).select_related('question', 'answer').order_by('-updated_at')
    for taslak in taslaklar:
        if taslak.title:
            taslak.title = _decode_legacy_js_escapes(taslak.title)
    return render(request, 'core/kenarda_list.html', {'taslaklar': taslaklar})


def _draft_conflict(request, draft):
    version = request.POST.get('draft_version')
    if version and version != draft.updated_at.isoformat():
        return JsonResponse({'status': 'fail', 'error': 'Taslak değişti. Sayfayı yenileyip tekrar deneyin.'}, status=409)


@require_POST
@login_required
@transaction.atomic
def kenarda_sil(request, pk):
    try:
        taslak = Kenarda.objects.select_for_update().get(pk=pk, user=request.user, is_sent=False)
        if conflict := _draft_conflict(request, taslak):
            return conflict
        taslak.delete()
        return JsonResponse({"status":"ok"})
    except Kenarda.DoesNotExist:
        return JsonResponse({"status":"fail"})


@require_POST
@login_required
@never_cache
def kenarda_gonder(request, pk):
    try:
        return _publish_draft(request, pk)
    except Kenarda.DoesNotExist:
        return JsonResponse({"status": "fail", "error": "Taslak bulunamadı"}, status=404)


@transaction.atomic
def _publish_draft(request, pk):
    taslak = Kenarda.objects.select_for_update().get(pk=pk, user=request.user, is_sent=False)

    if conflict := _draft_conflict(request, taslak):
        return conflict

    if taslak.draft_source == 'subquestion':
        return JsonResponse({
            'status': 'fail', 'error': 'Alt başlık taslağını düzenleme ekranından yayımlayın.',
        }, status=400)

    # Taslak bir soruya bağlı mı kontrol et
    if taslak.question is None:
        return JsonResponse({"status":"fail", "error": "Taslak bir başlığa bağlı değil"}, status=400)

    # Var olan yanıtın düzenleme taslağı mı, yoksa yeni yanıt mı?
    if taslak.answer:
        # Var olan yanıtı güncelle
        answer = taslak.answer
        if answer.user_id != request.user.pk or answer.question_id != taslak.question_id:
            raise Kenarda.DoesNotExist
        create_answer_revision(
            answer,
            content=taslak.content,
            created_by=request.user,
            source='author_edit',
            change_summary='Kenarda taslağından düzenleme',
        )
    else:
        # Yeni yanıt oluştur
        answer = Answer.objects.create(
            question=taslak.question,
            answer_text=taslak.content,
            user=request.user
        )

    answer.refresh_from_db()
    bind_reference_history(request.user, {}, answer=answer, prior_draft=taslak)
    question_slug = taslak.question.slug
    answer_id = answer.id
    taslak.delete()

    return JsonResponse({
        "status": "ok",
        "question_slug": question_slug,
        "answer_id": answer_id
    })
