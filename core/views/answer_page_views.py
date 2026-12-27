"""
Answer page/create/edit/delete views.
"""

import time
from collections import defaultdict
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, F, Max, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.vary import vary_on_headers
from django.views.decorators.http import require_GET, require_safe

from ..answer_drafts import editor_context, finish_publication, publish_answer, render_editor
from ..redirects import local_return_url
from ..answer_git import (
    attach_answer_revision_metadata,
    create_answer_revision,
    ensure_initial_revision,
    render_answer_content_html,
)
from ..content_link_preload import preload_content_links
from ..forms import AnswerForm
from ..models import (
    Answer,
    Question,
    QuestionRelationship,
    SavedItem,
    StartingQuestion,
    UserProfile,
)
from ..left_frame import left_frame_context
from ..services import VoteSaveService, with_answer_flags, with_question_flags
from ..utils import paginate_queryset


EXPANDED_ANSWER_CACHE_SECONDS = 600
EXPANDED_ANSWER_CACHE_VERSION = '2'


@require_safe
def entry_permalink(request, answer_id):
    from ..entry_references import MAX_ENTRY_ID

    if not 0 < answer_id <= MAX_ENTRY_ID:
        raise Http404
    answer = get_object_or_404(
        Answer.objects.select_related('question').only('id', 'question__slug'),
        id=answer_id, user__is_active=True,
    )
    # A temporary redirect follows future title/slug changes without stale caches.
    return redirect('single_answer', slug=answer.question.slug, answer_id=answer.id)


@require_GET
def expanded_answer_content(request, answer_id):
    answer = get_object_or_404(
        Answer.objects.only('answer_text', 'updated_at'),
        id=answer_id,
    )
    if request.GET.get('profile') == '1':
        # Profile previews resolve linked entries and references on each read.
        # Only cache the sanitized Markdown stage, never those live lookups.
        with preload_content_links([answer.answer_text]):
            return JsonResponse({'html': render_answer_content_html(answer.answer_text, published=True)})

    updated_token = answer.updated_at.strftime('%Y%m%d%H%M%S%f')
    cache_key = (
        f'expanded-answer-html:{EXPANDED_ANSWER_CACHE_VERSION}:'
        f'{answer.id}:{updated_token}'
    )
    rendered_html = cache.get(cache_key)
    if rendered_html is None:
        with preload_content_links([answer.answer_text]):
            rendered_html = render_answer_content_html(answer.answer_text)
        cache.set(cache_key, rendered_html, EXPANDED_ANSWER_CACHE_SECONDS)

    return JsonResponse({'html': str(rendered_html)})


@login_required
def add_answer(request, slug):
    from ..models import Definition

    question = get_object_or_404(Question, slug=slug)

    if request.method == 'POST':
        form = AnswerForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                question = Question.objects.select_for_update().get(slug=slug)

                answer = publish_answer(request, form, question)

                definition_text = request.POST.get('definition_text', '').strip()
                if definition_text:
                    Definition.objects.create(
                        user=request.user,
                        question=question,
                        definition_text=definition_text,
                        answer=None
                    )

            return redirect('single_answer', slug=question.slug, answer_id=answer.id)
    else:
        form = AnswerForm()

    return render(request, 'core/add_answer.html', {
        'form': form,
        'question': question
    })


@login_required
@never_cache
def edit_answer(request, answer_id):
    answer = get_object_or_404(Answer, id=answer_id, user=request.user)
    user_child_ids = QuestionRelationship.objects.filter(
        user=request.user
    ).values_list('child_id', flat=True).distinct()
    starting_questions = StartingQuestion.objects.filter(
        user=request.user
    ).exclude(
        question_id__in=user_child_ids
    ).annotate(
        total_subquestions=Count('question__child_relationships', filter=Q(question__child_relationships__user=request.user)),
        latest_subquestion_date=Max('question__child_relationships__created_at', filter=Q(question__child_relationships__user=request.user))
    ).order_by(F('latest_subquestion_date').desc(nulls_last=True))

    draft = editor_context(request, answer.question, answer)
    draft_content = draft["draft_content"]

    if request.method == 'POST':
        form = AnswerForm(request.POST, instance=answer)
        if form.is_valid():
            with transaction.atomic():
                updated_text = form.cleaned_data['answer_text']
                updated_answer = answer
                revision, created = create_answer_revision(
                    answer,
                    content=updated_text,
                    created_by=request.user,
                    source='author_edit',
                    change_summary='Yazar düzenlemesi',
                )
                if created:
                    updated_answer = revision.answer
                finish_publication(request, updated_answer, editing=True)

            messages.success(request, 'Yanıt başarıyla güncellendi.')
            return redirect('question_detail', slug=answer.question.slug)
    else:
        if draft_content:
            form = AnswerForm(initial={'answer_text': draft_content})
        else:
            form = AnswerForm(instance=answer)

    return render(request, 'core/edit_answer.html', {
        'form': form,
        'answer': answer,
        **left_frame_context(request, 'page'),
        'starting_questions': starting_questions,
        **draft,
    })


@login_required
def delete_answer(request, answer_id):
    answer = get_object_or_404(Answer, id=answer_id, user=request.user)
    next_url = local_return_url(request, request.GET.get('next'))

    if request.method == 'POST':
        question_slug = answer.question.slug
        answer.delete()
        if not Question.objects.filter(slug=question_slug).exists():
            return redirect('user_homepage')
    return redirect(next_url)


def _entry_card_context(answers, user):
    attach_answer_revision_metadata(answers, current_user=user)
    ids, counts = VoteSaveService.get_save_info(answers, user, Answer)
    return {'saved_answer_ids': ids, 'answer_save_dict': counts}


def _reply_batch(others, answer_id, cursor):
    # Older clients expect a single complete fragment. New clients request a
    # small first paint and then larger batches to limit network round trips.
    ordered = others.order_by('created_at', 'pk')
    if cursor is None:
        return list(ordered), None

    salt = f'entry-replies:{answer_id}'
    size = 20
    if cursor != 'start':
        try:
            stamp, pk = signing.loads(cursor, salt=salt)
        except signing.BadSignature as exc:
            raise Http404 from exc
        created = datetime.fromisoformat(stamp)
        ordered = ordered.filter(Q(created_at__gt=created) | Q(created_at=created, pk__gt=pk))
        size = 300

    rows = list(ordered[:size + 1])
    if len(rows) <= size:
        return rows, None
    last = rows[size - 1]
    return rows[:size], signing.dumps([last.created_at.isoformat(), last.pk], salt=salt)


@never_cache
@vary_on_headers("X-Entry-Section", "X-Entry-Cursor")
def single_answer(request, slug, answer_id):
    questions = with_question_flags(Question.objects.select_related('user'), request.user)
    question = get_object_or_404(questions, slug=slug)
    answers = with_answer_flags(question.answers.select_related('user'), request.user, follows=True)
    others = answers.exclude(pk=answer_id)
    if request.method == 'GET' and request.headers.get('X-Entry-Section') == 'replies':
        get_object_or_404(question.answers.only('pk'), pk=answer_id)
        replies, next_cursor = _reply_batch(others, answer_id, request.headers.get('X-Entry-Cursor'))
        context = {
            'question': question,
            'answers': replies,
            **_entry_card_context(replies, request.user),
        }
        with preload_content_links(answer.answer_text for answer in replies):
            response = render(request, 'core/_other_answers.html', context)
        response['X-Entry-Section'] = 'replies'
        if next_cursor:
            response['X-Entry-Next'] = next_cursor
        return response

    focused_answer = get_object_or_404(answers, pk=answer_id)
    left_context = left_frame_context(request, 'q_page')
    card_context = _entry_card_context([focused_answer], request.user)
    focused_current_revision = focused_answer.current_revision
    focused_open_suggestions = list(
        focused_answer.git_suggestions.select_related('proposed_by', 'reviewed_by').filter(status='open')[:5]
    )

    if request.method == "POST" and request.user.is_authenticated:
        form = AnswerForm(request.POST)
        if form.is_valid():
            new_answer = publish_answer(request, form, question)
            return redirect('single_answer', slug=question.slug, answer_id=new_answer.id)
    else:
        form = AnswerForm() if request.user.is_authenticated else None

    subquestion_rels = QuestionRelationship.objects.filter(
        parent=question
    ).select_related('child', 'child__user', 'user').order_by('created_at')

    subquestions_map = defaultdict(list)
    for rel in subquestion_rels:
        subquestions_map[rel.child].append(rel.user)

    subquestions_list = [
        {'question': child, 'added_by_users': users}
        for child, users in subquestions_map.items()
    ]

    parent_rels = QuestionRelationship.objects.filter(
        child=question
    ).select_related('parent', 'parent__user', 'user').order_by('created_at')

    parents_map = defaultdict(list)
    for rel in parent_rels:
        parents_map[rel.parent].append(rel.user)

    parents_list = [
        {'question': parent, 'added_by_users': users}
        for parent, users in parents_map.items()
    ]

    context = {
        'question': question,
        'focused_answer': focused_answer,
        'has_other_answers': others.exists(),
        **card_context,
        'form': form,
        **left_context,
        'is_on_map': question.is_start or bool(parents_list or subquestions_list),
        'user_is_following_question': getattr(question, 'viewer_follows', False),
        **editor_context(request, question),
        'user_is_following_focused_answer': getattr(focused_answer, 'viewer_follows', False),
        'subquestions_list': subquestions_list,
        'parents_list': parents_list,
        'can_unlink_parent': request.user.is_authenticated and any(rel.user_id == request.user.pk for rel in parent_rels),
        'focused_current_revision': focused_current_revision,
        'focused_open_suggestions': focused_open_suggestions,
        'focused_pending_contributors': focused_answer.pending_contributors,
        'focused_rejected_contributors': focused_answer.rejected_contributors,
    }
    request.page_render_start = time.perf_counter()
    with preload_content_links([focused_answer.answer_text]):
        return render_editor(request, 'core/single_answer.html', context)
