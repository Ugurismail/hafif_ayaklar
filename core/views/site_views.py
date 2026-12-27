"""Site/home related views."""

from functools import partial
import random
import time
from hashlib import blake2s

from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core import signing
from django.core.cache import cache, caches
from django.db.models import Count, Exists, F, Max, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_GET
from django.views.decorators.vary import vary_on_headers

from ..answer_git import attach_answer_revision_metadata, render_answer_content_html as _render_answer_content_html
from ..content_link_preload import preload_content_links
from ..models import Answer, Question, QuestionRelationship, Reference, StartingQuestion, UserProfile, Vote
from ..querysets import get_active_left_frame_pin_q, get_today_questions_queryset
from ..left_frame import left_frame_context
from ..services import VoteSaveService, with_answer_flags
from ..templatetags.custom_tags import truncate_math_safe
from ..utils import build_reference_usage_counts, paginate_queryset
from ..visitor_statistics import today_visitors, visitor_report
from ..word_statistics import site_text_statistics

render_answer_content_html = partial(_render_answer_content_html, published=True)

HOMEPAGE_ANSWER_CACHE_SECONDS = 120
HOMEPAGE_STATIC_CARD_SECONDS = 3600
HOMEPAGE_MAX_CARD_BYTES = 16 * 1024
HOMEPAGE_ANSWER_CACHE_VERSION = '6'
RECENT_ANSWER_IDS_CACHE_KEY = 'homepage:recent-answer-ids:v1'
RECENT_ANSWER_IDS_CACHE_SECONDS = 30


def get_today_questions_page(request, per_page=25):
    """Helper for paginating today's questions."""
    queryset = get_today_questions_queryset()
    return paginate_queryset(queryset, request, 'page', per_page)


def _attach_homepage_answer_content(answers):
    cards = caches['homepage_cards']
    items = {}
    for answer in answers:
        text = answer.answer_text or ''
        answer.card_content_is_truncated = len(text) > 1000
        # Bulk edits can bypass auto_now. Include the content as well as the revision time.
        digest = blake2s(text.encode(), digest_size=16).hexdigest()
        key = f'card:{HOMEPAGE_ANSWER_CACHE_VERSION}:{answer.pk}:{answer.updated_at.isoformat()}:{digest}'
        items[key] = answer

    cached_content = cards.get_many(items)
    missing_items = []
    for key, answer in items.items():
        if key in cached_content:
            answer.card_rendered_html = mark_safe(cached_content[key])
        else:
            source_text = answer.answer_text or ''
            if answer.card_content_is_truncated:
                source_text = truncate_math_safe(source_text, 1000)
            missing_items.append((answer, source_text, key))

    if not missing_items:
        return 0

    # Only the public body is reusable. Authors, actions, votes, and drafts stay request-local.
    static_cards = {}
    linked_cards = {}
    with preload_content_links(source_text for _, source_text, _ in missing_items):
        for answer, source_text, cache_key in missing_items:
            rendered_html = render_answer_content_html(source_text)
            answer.card_rendered_html = mark_safe(rendered_html)
            if len(rendered_html.encode()) > HOMEPAGE_MAX_CARD_BYTES:
                continue
            # Mentions, citations, definitions and entry links can change independently.
            if any(marker in source_text for marker in ('@', '(', '#', '&')):
                linked_cards[cache_key] = rendered_html
            else:
                static_cards[cache_key] = rendered_html
    if static_cards:
        cards.set_many(static_cards, HOMEPAGE_STATIC_CARD_SECONDS)
    if linked_cards:
        cards.set_many(linked_cards, HOMEPAGE_ANSWER_CACHE_SECONDS)
    return len(missing_items)


def _home_card_context(selected_answer_ids, user):
    answer_map = {
        answer.id: answer
        for answer in with_answer_flags(Answer.objects.filter(id__in=selected_answer_ids), user).select_related(
            'question',
            'user',
        ).only(
            'answer_text', 'created_at', 'updated_at', 'upvotes', 'downvotes',
            'question__slug', 'question__question_text', 'user__username',
        )
    }
    random_items = [
        answer_map[answer_id]
        for answer_id in selected_answer_ids
        if answer_id in answer_map
    ]
    attach_answer_revision_metadata(random_items, current_user=user)

    if random_items:
        saved_answer_ids, answer_save_dict = VoteSaveService.get_save_info(random_items, user, Answer)
    else:
        saved_answer_ids = set()
        answer_save_dict = {}

    return {
        'random_items': random_items,
        'saved_answer_ids': saved_answer_ids,
        'answer_save_dict': answer_save_dict,
    }


@never_cache
@require_GET
def _remaining_home_cards(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=403)
    try:
        ids = signing.loads(request.headers['X-Home-Cards'], salt=f'home-cards:{request.user.pk}', max_age=300)
    except signing.BadSignature:
        return HttpResponse(status=400)
    context = _home_card_context(ids, request.user)
    _attach_homepage_answer_content(context['random_items'])
    response = render(request, 'core/_homepage_cards.html', context)
    response['X-Home-Cards'] = '1'
    return response


@vary_on_headers('X-Home-Cards')
def user_homepage(request):
    if 'X-Home-Cards' in request.headers:
        return _remaining_home_cards(request)
    start = time.perf_counter()
    cpu_start = time.thread_time()
    left_context = left_frame_context(request, 'page')

    candidate_answer_ids = cache.get(RECENT_ANSWER_IDS_CACHE_KEY)
    if candidate_answer_ids is None:
        candidate_answer_ids = list(
            Answer.objects.order_by('-created_at').values_list('id', flat=True)[:500]
        )
        cache.set(
            RECENT_ANSWER_IDS_CACHE_KEY,
            candidate_answer_ids,
            RECENT_ANSWER_IDS_CACHE_SECONDS,
        )
    selected_answer_ids = random.sample(
        candidate_answer_ids,
        min(20, len(candidate_answer_ids)),
    )
    # Sample only once. A refresh, non-JS login or ordinary visit still gets the full list.
    remaining = ''
    progressive = request.user.is_authenticated and (
        request.session.pop('progressive_home', False) or request.GET.get('quick_home') == '1'
    )
    if progressive and len(selected_answer_ids) > 4:
        remaining = signing.dumps(selected_answer_ids[4:], salt=f'home-cards:{request.user.pk}')
        selected_answer_ids = selected_answer_ids[:4]
    context = _home_card_context(selected_answer_ids, request.user)

    if request.user.is_authenticated:
        relationships = QuestionRelationship.objects.filter(user=request.user)
        children = relationships.filter(parent_id=OuterRef('question_id')).order_by().values('parent_id')
        starting_questions_qs = (
            StartingQuestion.objects.filter(user=request.user)
            .exclude(question_id__in=relationships.values('child_id'))
            .select_related('question')
            .only('question__slug', 'question__question_text')
            .annotate(
                total_subquestions=Coalesce(Subquery(children.annotate(n=Count('pk')).values('n')), 0),
                latest_subquestion_date=Subquery(children.annotate(dt=Max('created_at')).values('dt')),
            )
            .order_by(F('latest_subquestion_date').desc(nulls_last=True), 'pk')
        )
        starting_questions = paginate_queryset(starting_questions_qs, request, 'starting_page', 10)
    else:
        starting_questions = None

    context.update(left_context, starting_questions=starting_questions, remaining_home_cards=remaining)
    cards_start = time.perf_counter()
    misses = _attach_homepage_answer_content(context['random_items'])
    template_start = time.perf_counter()
    response = render(request, 'core/user_homepage.html', context)
    end = time.perf_counter()
    # Includes any lazy queries evaluated by the template. CPU excludes waits on this thread.
    response['Server-Timing'] = (
        f'home-data;dur={(cards_start - start) * 1000:.1f}, '
        f'home-cards;dur={(template_start - cards_start) * 1000:.1f};desc="{misses} rendered", '
        f'home-template;dur={(end - template_start) * 1000:.1f}, '
        f'home-cpu;dur={(time.thread_time() - cpu_start) * 1000:.1f}'
    )
    return response


STATISTICS_TABS = {
    'word-analysis': 'Kelime Analizi',
    'general': 'Genel',
    'visitor-trend': 'Ziyaretçiler',
    'users': 'Kullanıcılar',
    'questions-answers': 'Başlıklar & Yanıtlar',
    'likes-saves': 'Beğeniler & Kaydetmeler',
    'references': 'Kaynaklar',
}


def _general_statistics(params):
    totals = site_text_statistics(params, frequencies=False)
    # A join across both relations multiplies every author's questions by their answers.
    contributors = User.objects.filter(
        Exists(Question.objects.filter(user_id=OuterRef('pk'))) |
        Exists(Answer.objects.filter(user_id=OuterRef('pk')))
    ).count()
    entries = totals['total_questions'] + totals['total_answers']
    votes = Vote.objects.aggregate(
        total_likes=Count('pk', filter=Q(value=1)),
        total_dislikes=Count('pk', filter=Q(value=-1)),
    )
    return {
        **totals, **votes,
        'user_count': contributors,
        'avg_entries_per_user': round(entries / contributors, 2) if contributors else 0,
        'total_references_count': Reference.objects.count(),
        'today_visitors': today_visitors(),
    }


def _reference_statistics(request):
    counts = build_reference_usage_counts(use_cache=False)
    # Rank lightweight IDs and only hydrate the selected page of references.
    ids = sorted(Reference.objects.values_list('pk', flat=True),
                 key=lambda pk: (counts[pk], pk), reverse=True)
    page = paginate_queryset(ids, request, 'reference_page', 20)
    references = Reference.objects.in_bulk(page.object_list)
    page.object_list = [references[pk] for pk in page.object_list if pk in references]
    for ref in page.object_list:
        ref.usage_count = counts[ref.pk]
    return page


@login_required
def site_statistics(request):
    tab = request.GET.get('tab')
    if tab not in STATISTICS_TABS:
        tab = 'word-analysis'
    context = {'active_tab': tab, 'statistics_tabs': STATISTICS_TABS.items()}
    if tab == 'visitor-trend':
        context.update(visitor_report(request.GET))
    elif tab == 'word-analysis':
        context.update(site_text_statistics(request.GET, frequencies=True))
    elif tab == 'general':
        context.update(_general_statistics(request.GET))
    elif tab == 'users':
        context.update(
            top_question_users=User.objects.annotate(question_count=Count('questions')).order_by('-question_count')[:5],
            top_answer_users=User.objects.annotate(answer_count=Count('answers')).order_by('-answer_count')[:5],
        )
    elif tab == 'questions-answers':
        context.update(
            top_liked_questions=Question.objects.annotate(like_count=F('upvotes')).order_by('-like_count')[:5],
            top_liked_answers=Answer.objects.select_related('question', 'user').annotate(
                like_count=F('upvotes')).order_by('-like_count')[:5],
        )
    elif tab == 'likes-saves':
        context.update(
            top_saved_questions=Question.objects.annotate(save_count=Count('saveditem')).order_by('-save_count')[:5],
            top_saved_answers=Answer.objects.annotate(save_count=Count('saveditem')).order_by('-save_count')[:5],
        )
    elif tab == 'references':
        context['top_references'] = _reference_statistics(request)
    request.page_render_start = time.perf_counter()
    return render(request, 'core/site_statistics.html', context)


def about(request):
    return render(request, 'core/about.html')


@require_POST
def random_question_id(request):
    ids = list(Question.objects.values_list('id', flat=True))
    if not ids:
        return JsonResponse({'question_id': None})
    random_id = random.choice(ids)
    return JsonResponse({'question_id': random_id})


def shuffle_questions(request):
    all_ids = list(Question.objects.values_list('id', flat=True))
    if not all_ids:
        return JsonResponse({'questions': []})
    sample_size = min(20, len(all_ids))
    selected_ids = random.sample(all_ids, sample_size)
    questions = (
        Question.objects.filter(id__in=selected_ids)
        .annotate(answers_count=Count('answers'))
        .values('id', 'slug', 'question_text', 'answers_count')
    )
    questions = list(questions)
    random.shuffle(questions)
    return JsonResponse({
        'questions': [
            {'id': q['id'], 'slug': q['slug'], 'text': q['question_text'], 'answers_count': q['answers_count']}
            for q in questions
        ]
    })
