"""Scope draft selection to one editor and one author, even across tabs."""
from django.db import transaction
from django.db.models import Q
from django.utils.cache import add_never_cache_headers
from django.shortcuts import render

from .models import Definition, Kenarda
from .reference_history import bind_reference_history


def draft_pk(value):
    raw = str(value)
    if len(raw) <= 19 and raw.isascii() and raw.isdecimal() and 0 < int(raw) < 2**63:
        return int(raw)
    return None


def answer_drafts(user, question, answer=None):
    drafts = Kenarda.objects.filter(user=user, question=question, answer=answer, is_sent=False)
    sources = Q(draft_source__isnull=True) | Q(draft_source='')
    if answer is not None:
        sources |= Q(draft_source='answer_edit')
    else:
        sources |= Q(draft_source='answer')
    return drafts.filter(sources)


def selected_draft(request, question, answer=None, *, lock=False):
    pk = draft_pk(request.POST.get('draft_id', request.GET.get('draft_id')))
    if not pk or not request.user.is_authenticated:
        return None
    drafts = answer_drafts(request.user, question, answer)
    if lock:
        drafts = drafts.select_for_update()
    draft = drafts.filter(pk=pk).first()
    version = request.POST.get('draft_version')
    if draft and version and draft.updated_at.isoformat() != version:
        return None
    return draft


def editor_context(request, question, answer=None):
    draft = selected_draft(request, question, answer)
    return {
        'draft_id': draft.pk if draft else '',
        'draft_version': draft.updated_at.isoformat() if draft else '',
        # Never replace a rejected form's submitted text with an older copy.
        'draft_content': draft.content if draft and request.method == 'GET' else None,
    }


def render_editor(request, template, context):
    response = render(request, template, context)
    if context.get('draft_id') or request.method == 'POST':
        add_never_cache_headers(response)
    return response


def finish_publication(request, answer, *, editing=False):
    # A definition can be linked to a single published answer.
    if not editing:
        pk = draft_pk(request.POST.get('inserted_definition'))
        if pk:
            definition = Definition.objects.select_for_update().filter(
                pk=pk, user=request.user, question=answer.question, answer=None,
            ).first()
            if definition and definition.definition_text in answer.answer_text:
                definition.answer = answer
                definition.save(update_fields=['answer'])
    draft = selected_draft(request, answer.question, answer if editing else None, lock=True)
    bind_reference_history(request.user, {'reference_context': request.POST.get('reference_context')},
                           answer=answer, prior_draft=draft)
    if draft:
        draft.delete()


@transaction.atomic
def publish_answer(request, form, question):
    answer = form.save(commit=False)
    answer.user = request.user
    answer.question = question
    answer.save()
    finish_publication(request, answer)
    return answer
