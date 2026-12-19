import re
import unicodedata
from datetime import date, datetime, time, timedelta

from django.contrib.auth.models import User
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db.models import Count, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from ..models import Answer, Question, UserProfile


def _window(params, default):
    try:
        offset = int(params.get('offset', 0))
        limit = int(params.get('limit', default))
    except ValueError:
        return 0, default
    return max(0, min(offset, 2**63 - 1)), max(1, min(limit, 100))


def search_suggestions(request):
    query = request.GET.get('q', '')
    offset, limit = _window(request.GET, 20)
    compact = request.GET.get('compact') == '1'

    suggestions = []

    if offset == 0:
        users = User.objects.filter(username__icontains=query).only('username')[:10]
        for user in users:
            suggestions.append({
                'type': 'user',
                'label': '@' + user.username,
                'url': reverse('user_profile', args=[user.username]),
            })

        from core.models import Hashtag
        if query.startswith('#'):
            hashtag_query = query.lstrip('#')
            if hashtag_query:
                hashtags = Hashtag.objects.filter(
                    name__icontains=hashtag_query
                ).annotate(
                    usage_count=Count('usages')
                ).filter(
                    usage_count__gt=0
                ).order_by('-usage_count')[:5]
                for hashtag in hashtags:
                    suggestions.append({
                        'type': 'hashtag',
                        'label': '#' + hashtag.name,
                        'url': reverse('hashtag_view', args=[hashtag.name]),
                    })

    matches = Question.objects.filter(question_text__icontains=query)
    # The navbar only needs to know if another batch exists.
    size = limit + 1 if compact else limit * 3
    questions = list(matches.order_by('-created_at', '-pk').values_list(
        'question_text', 'slug'
    )[offset:offset + size])

    def normalize_search_label(value):
        normalized = unicodedata.normalize('NFKC', value or '')
        normalized = normalized.replace('’', "'").replace('`', "'").replace('´', "'")
        normalized = re.sub(r'\s+', ' ', normalized).strip().casefold()
        return normalized

    seen_question_labels = set()
    appended_question_count = 0
    for label, slug in (questions[:limit] if compact else questions):
        normalized_label = normalize_search_label(label)
        if not normalized_label or normalized_label in seen_question_labels:
            continue
        seen_question_labels.add(normalized_label)
        suggestions.append({
            'type': 'question',
            'label': label,
            'url': reverse('question_detail', args=[slug]),
        })
        appended_question_count += 1
        if appended_question_count >= limit:
            break

    if compact:
        total_questions = None
        has_more = len(questions) > limit
    else:
        total_questions = matches.order_by().values('question_text').distinct().count()
        has_more = offset + limit < total_questions

    return JsonResponse({
        'suggestions': suggestions,
        'has_more': has_more,
        'total': total_questions,
        'next_offset': offset + limit if has_more else None,
    })


def load_more_questions(request):
    offset = int(request.GET.get('offset', 0))
    limit = int(request.GET.get('limit', 20))

    # Count via the indexed foreign key instead of joining all entries before LIMIT.
    counts = Answer.objects.filter(question_id=OuterRef('pk')).order_by().values(
        'question_id'
    ).annotate(total=Count('pk')).values('total')
    questions = Question.objects.only('slug', 'question_text').annotate(
        answers_count=Coalesce(Subquery(counts), 0),
    ).order_by('-created_at', '-pk')[offset:offset + limit]

    total_questions = Question.objects.count()
    has_more = (offset + limit) < total_questions

    questions_data = [{
        'slug': q.slug,
        'text': q.question_text,
        'answers_count': q.answers_count,
    } for q in questions]

    return JsonResponse({
        'questions': questions_data,
        'has_more': has_more,
        'total': total_questions,
        'next_offset': offset + limit if has_more else None,
    })


def _result_keys(queryset, kind):
    # Clear model ordering inside UNION (required by SQLite).
    return queryset.order_by().values('id', 'created_at', kind=Value(kind))


def _date_range(start, end):
    # Local midnight bounds keep the indexed timestamp bare in SQL.
    bounds = {}
    if start:
        first = date.fromisoformat(start)
        bounds['created_at__gte'] = timezone.make_aware(datetime.combine(first, time.min))
    if end:
        last = date.fromisoformat(end)
        if last < date.max:
            next_day = datetime.combine(last + timedelta(days=1), time.min)
            bounds['created_at__lt'] = timezone.make_aware(next_day)
    return bounds


def _search_keys(request):
    q_param = request.GET.get('q', '').strip()
    username = request.GET.get('username', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    keywords = request.GET.get('keywords', '').strip()
    hashtag_param = request.GET.get('hashtag', '').strip()
    followed_only = request.GET.get('followed_only', '') == '1'
    search_in = request.GET.get('search_in', 'all')

    questions = Question.objects.all()
    answers = Answer.objects.all()

    if q_param:
        questions = questions.filter(question_text__icontains=q_param)
        answers = answers.filter(answer_text__icontains=q_param)

    if username:
        questions = questions.filter(user__username__icontains=username)
        answers = answers.filter(user__username__icontains=username)
    if date_from or date_to:
        try:
            bounds = _date_range(date_from, date_to)
        except (ValueError, OverflowError):
            return _result_keys(Question.objects.none(), 0).order_by('id')
        questions = questions.filter(**bounds)
        answers = answers.filter(**bounds)
    if keywords:
        questions = questions.filter(question_text__icontains=keywords)
        answers = answers.filter(answer_text__icontains=keywords)

    if hashtag_param:
        from core.models import Hashtag
        try:
            hashtag = Hashtag.objects.get(name__iexact=hashtag_param)
            question_ids = hashtag.usages.filter(question__isnull=False).order_by().values_list('question_id', flat=True)
            answer_ids = hashtag.usages.filter(answer__isnull=False).order_by().values_list('answer_id', flat=True)
            questions = questions.filter(id__in=question_ids)
            answers = answers.filter(id__in=answer_ids)
        except Hashtag.DoesNotExist:
            questions = Question.objects.none()
            answers = Answer.objects.none()

    if followed_only and request.user.is_authenticated:
        try:
            user_profile = request.user.userprofile
            followed_user_ids = user_profile.following.order_by().values_list('user_id', flat=True)
            questions = questions.filter(user_id__in=followed_user_ids)
            answers = answers.filter(user_id__in=followed_user_ids)
        except UserProfile.DoesNotExist:
            questions = Question.objects.none()
            answers = Answer.objects.none()

    if search_in == 'question':
        return _result_keys(questions, 0).order_by('created_at', 'pk')
    if search_in == 'answer':
        return _result_keys(answers, 1).order_by('created_at', 'pk')

    # Keep oldest first and questions before answers on tied timestamps.
    return _result_keys(questions, 0).union(
        _result_keys(answers, 1), all=True
    ).order_by('created_at', 'kind', 'id')


def _result_cards(keys):
    rows = list(keys)
    questions = Question.objects.select_related('user').only(
        'question_text', 'slug', 'created_at', 'user__username',
    ).in_bulk(
        [row['id'] for row in rows if row['kind'] == 0]
    )
    answers = Answer.objects.select_related('user', 'question').only(
        'answer_text', 'created_at', 'user__username', 'question__slug', 'question__question_text',
    ).in_bulk(
        [row['id'] for row in rows if row['kind'] == 1]
    )
    cards = []
    for row in rows:
        kind, records = ('question', questions) if row['kind'] == 0 else ('answer', answers)
        obj = records.get(row['id'])
        if obj is not None:  # May have been removed after the page was selected.
            cards.append({'type': kind, 'object': obj, 'created_at': obj.created_at})
    return cards


def search(request):
    is_ajax = request.META.get('HTTP_X_REQUESTED_WITH') == 'XMLHttpRequest' or request.GET.get('ajax') == '1'
    if is_ajax:
        query = request.GET.get('q', '').strip()
        results = []
        if query:
            from core.models import Hashtag

            questions = Question.objects.filter(question_text__icontains=query).only('question_text', 'slug')
            users = User.objects.filter(username__icontains=query).only('username')

            hashtags = []
            if query.startswith('#'):
                hashtag_query = query.lstrip('#')
                if hashtag_query:
                    hashtags = Hashtag.objects.filter(
                        name__icontains=hashtag_query
                    ).annotate(
                        usage_count=Count('usages')
                    ).filter(
                        usage_count__gt=0
                    ).order_by('-usage_count')[:5]

            results += [
                {'type': 'question', 'id': q.id, 'slug': q.slug, 'text': q.question_text, 'url': reverse('question_detail', args=[q.slug])}
                for q in questions
            ]
            results += [
                {'type': 'user', 'id': u.id, 'username': u.username, 'text': '@' + u.username, 'url': reverse('user_profile', args=[u.username])}
                for u in users
            ]
            results += [
                {'type': 'hashtag', 'id': h.id, 'text': '#' + h.name, 'usage_count': h.usage_count, 'url': reverse('hashtag_view', args=[h.name])}
                for h in hashtags
            ]
        return JsonResponse({'results': results})

    q_param = request.GET.get('q', '').strip()
    users_found = User.objects.filter(username__icontains=q_param) if q_param else User.objects.none()
    page_number = request.GET.get('page', 1)
    paginator = Paginator(_search_keys(request), 15)
    try:
        page_obj = paginator.page(page_number)
    except (PageNotAnInteger, EmptyPage):
        page_obj = paginator.page(1)

    page_obj.object_list = _result_cards(page_obj.object_list)

    users_page_number = request.GET.get('users_page', 1)
    users_paginator = Paginator(
        users_found.select_related('userprofile').only('username', 'userprofile__photo').order_by('username'), 10,
    )
    try:
        users_paginated = users_paginator.page(users_page_number)
    except (PageNotAnInteger, EmptyPage):
        users_paginated = users_paginator.page(1)

    get_params = request.GET.copy()
    if 'page' in get_params:
        del get_params['page']
    if 'users_page' in get_params:
        del get_params['users_page']
    querystring = get_params.urlencode()

    context = {
        'results': page_obj,
        'users': users_paginated,
        'query': q_param,
        'username': request.GET.get('username', '').strip(),
        'date_from': request.GET.get('date_from', '').strip(),
        'date_to': request.GET.get('date_to', '').strip(),
        'keywords': request.GET.get('keywords', '').strip(),
        'search_in': request.GET.get('search_in', 'all').strip(),
        'page_obj': page_obj,
        'users_page_obj': users_paginated,
        'querystring': querystring,
        'request': request,
    }
    return render(request, 'core/search_results.html', context)


def load_more_search_results(request):
    offset, limit = _window(request.GET, 15)
    keys = _search_keys(request)
    total_results = keys.count()
    paginated_results = _result_cards(keys[offset:offset + limit])
    has_more = (offset + limit) < total_results

    results_data = []
    for item in paginated_results:
        if item['type'] == 'question':
            q = item['object']
            results_data.append({
                'type': 'question',
                'id': q.id,
                'slug': q.slug,
                'text': q.question_text,
                'username': q.user.username,
                'created_at': q.created_at.strftime('%d %b %Y, %H:%M'),
            })
        elif item['type'] == 'answer':
            a = item['object']
            results_data.append({
                'type': 'answer',
                'id': a.id,
                'text': a.answer_text,
                'question_text': a.question.question_text,
                'question_slug': a.question.slug,
                'username': a.user.username,
                'created_at': a.created_at.strftime('%d %b %Y, %H:%M'),
            })

    return JsonResponse({
        'results': results_data,
        'has_more': has_more,
        'total': total_results,
        'next_offset': offset + limit if has_more else None,
    })


def user_search(request):
    query = request.GET.get('q', '').strip()
    users = User.objects.filter(username__icontains=query)[:10]
    results = [{'id': user.id, 'username': user.username} for user in users]
    return JsonResponse({'results': results})


def reference_search(request):
    query = request.GET.get('q', '').strip()
    results = []
    if query:
        questions = Question.objects.filter(question_text__icontains=query)
        for question in questions:
            results.append({
                'id': question.id,
                'text': question.question_text,
            })
    return JsonResponse({'results': results})
