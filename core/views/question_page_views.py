"""
Question page/create/delete views.
"""

import re
from ..answer_drafts import draft_pk, editor_context, publish_answer, render_editor
from ..reference_history import bind_saved_answer
import time
from collections import defaultdict

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

from ..answer_git import attach_answer_revision_metadata
from ..content_link_preload import preload_content_links
from ..services import VoteSaveService, with_answer_flags, with_question_flags
from ..forms import AnswerForm, QuestionForm, StartingQuestionForm
from ..models import (
    Answer,
    Definition,
    Kenarda,
    Question,
    QuestionRelationship,
    StartingQuestion,
    UserProfile,
)
from ..left_frame import left_frame_context

UNICODE_ESCAPE_RE = re.compile(r'\\u([0-9a-fA-F]{4})')
HEX_ESCAPE_RE = re.compile(r'\\x([0-9a-fA-F]{2})')


def _decode_legacy_js_escapes(value: str) -> str:
    if not isinstance(value, str) or '\\' not in value:
        return value
    value = UNICODE_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), value)
    value = HEX_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), value)
    return value


def _redirect_back_with_writer_warning(request):
    messages.warning(request, "Bu başlığı açmak için yazar olmalısınız.")
    referer = request.META.get("HTTP_REFERER", "")
    if referer and url_has_allowed_host_and_scheme(
        referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(referer)
    return redirect("user_homepage")


def _normalize_answer_text(value: str) -> str:
    if not isinstance(value, str):
        return ""
    return value.replace("\r\n", "\n").replace("\r", "\n")


def question_detail(request, slug):
    left_context = left_frame_context(request, 'q_page')

    questions = with_question_flags(Question.objects.select_related('user'), request.user)
    question = get_object_or_404(questions, slug=slug)

    my_answers = request.GET.get('my_answers')
    followed = request.GET.get('followed')
    username = request.GET.get('username', '').strip()
    keyword = request.GET.get('keyword', '').strip()

    all_answers = question.answers.select_related('user').order_by('created_at')

    if request.user.is_authenticated and my_answers == 'on':
        all_answers = all_answers.filter(user=request.user)
    if request.user.is_authenticated and followed == 'on':
        all_answers = all_answers.filter(user_id__in=request.user.userprofile.following.values('user_id'))
    if username:
        all_answers = all_answers.filter(user__username__iexact=username)
    if keyword:
        all_answers = all_answers.filter(answer_text__icontains=keyword)

    a_page_number = request.GET.get('a_page', 1)
    a_paginator = Paginator(with_answer_flags(all_answers, request.user, follows=True), 10)
    answers_page = a_paginator.get_page(a_page_number)
    answers_page.object_list = attach_answer_revision_metadata(list(answers_page.object_list), current_user=request.user)

    if request.method == 'POST':
        form = AnswerForm(request.POST)
        if form.is_valid():
            new_answer = publish_answer(request, form, question)
            return redirect('single_answer', slug=question.slug, answer_id=new_answer.id)
    else:
        form = AnswerForm()

    saved_answer_ids, answer_save_dict = VoteSaveService.get_save_info(answers_page, request.user, Answer)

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

    can_unlink_parent = request.user.is_authenticated and any(rel.user_id == request.user.pk for rel in parent_rels)
    parents_list = [
        {'question': parent, 'added_by_users': users}
        for parent, users in parents_map.items()
    ]

    followed_answer_ids = [a.pk for a in answers_page if getattr(a, 'viewer_follows', False)]

    context = {
        'question': question,
        'form': form,
        **left_context,
        'answers_page': answers_page,
        'saved_answer_ids': list(saved_answer_ids),
        'answer_save_dict': answer_save_dict,
        'my_answers': my_answers,
        'followed': followed,
        'filter_username': username,
        'filter_keyword': keyword,
        'is_on_map': question.is_start or bool(parents_list or subquestions_list),
        'user_is_following_question': getattr(question, 'viewer_follows', False),
        'followed_answer_ids': followed_answer_ids,
        'subquestions_list': subquestions_list,
        'parents_list': parents_list,
        'can_unlink_parent': can_unlink_parent,
        **editor_context(request, question),
    }
    request.page_render_start = time.perf_counter()
    with preload_content_links(answer.answer_text for answer in answers_page):
        return render_editor(request, 'core/question_detail.html', context)


@login_required
def add_question(request):
    if request.method == 'POST':
        form = QuestionForm(request.POST)
        if form.is_valid():
            question_text = form.cleaned_data['question_text']
            question, created = Question.objects.get_or_create(
                question_text=question_text,
                defaults={'user': request.user}
            )
            question.users.add(request.user)
            question.save()
            StartingQuestion.objects.create(user=request.user, question=question)

            definition_text = request.POST.get('definition_text', '').strip()
            answer_text = _normalize_answer_text(form.cleaned_data.get('answer_text', ''))

            answer = Answer.objects.create(
                question=question,
                user=request.user,
                answer_text=answer_text
            )
            bind_saved_answer(request, answer)

            if definition_text:
                Definition.objects.create(
                    user=request.user,
                    question=question,
                    definition_text=definition_text,
                    answer=answer
                )

            return redirect('user_homepage')
    else:
        form = QuestionForm()

    user_definitions = Definition.objects.filter(user=request.user).select_related('question').order_by('-created_at')[:10]

    return render(request, 'core/add_question.html', {
        'form': form,
        'user_definitions': user_definitions,
    })


@login_required
@transaction.atomic
@never_cache
def add_subquestion(request, slug):
    parent_question = get_object_or_404(Question, slug=slug)
    draft_title = None
    draft_content = None

    taslak = None
    draft_id = request.POST.get('draft_id') or request.GET.get('draft_id')
    if draft_id:
        if len(draft_id) > 19 or not draft_id.isascii() or not draft_id.isdecimal() or not 0 < int(draft_id) <= 9223372036854775807:
            raise Http404
        drafts = Kenarda.objects.all()
        if request.method == 'POST':
            drafts = drafts.select_for_update()
        taslak = get_object_or_404(
            drafts, pk=int(draft_id), user=request.user, question=parent_question,
            answer__isnull=True, is_sent=False, draft_source='subquestion',
        )
        draft_title = taslak.title
        draft_content = taslak.content

    if request.method == 'POST':
        form = QuestionForm(request.POST)
        if form.is_valid():
            subquestion_text = form.cleaned_data['question_text']
            answer_text = form.cleaned_data.get('answer_text', '')
            definition_text = request.POST.get('definition_text', '')

            subquestion, created = Question.objects.get_or_create(
                question_text=subquestion_text,
                defaults={'user': request.user}
            )
            subquestion.users.add(request.user)
            QuestionRelationship.objects.get_or_create(
                parent=parent_question,
                child=subquestion,
                user=request.user
            )

            answer = Answer.objects.create(
                question=subquestion,
                user=request.user,
                answer_text=answer_text
            )
            bind_saved_answer(request, answer)

            if definition_text:
                Definition.objects.create(
                    user=request.user,
                    question=subquestion,
                    definition_text=definition_text,
                    answer=answer
                )

            if taslak:
                taslak.delete()
            messages.success(request, 'Alt başlık başarıyla eklendi.')
            return redirect('question_detail', slug=subquestion.slug)
    else:
        form = QuestionForm(initial={
            'question_text': draft_title or '',
            'answer_text': draft_content or '',
        })

    user_definitions = Definition.objects.filter(user=request.user).select_related('question').order_by('-created_at')[:10]

    context = {
        'form': form,
        'parent_question': parent_question,
        **left_frame_context(request, 'page'),
        'user_definitions': user_definitions,
        'draft_title': draft_title,
        'draft_content': draft_content,
        'draft_id': taslak.pk if taslak else None,
    }
    return render(request, 'core/add_subquestion.html', context)


@login_required
def delete_question(request, slug):
    question = get_object_or_404(Question, slug=slug)

    if request.method == 'POST':
        if request.user == question.user:
            with transaction.atomic():
                Answer.objects.filter(question=question, user=request.user).delete()
                question.users.remove(request.user)
                if question.users.count() == 0:
                    delete_question_and_subquestions(question)
                    messages.success(request, 'Başlık ve alt başlıkları başarıyla silindi.')
                else:
                    messages.success(request, 'Başlık sizin için silindi.')
            return redirect('user_homepage')
        else:
            messages.error(request, 'Bu başlığı silme yetkiniz yok.')
            return redirect('question_detail', slug=question.slug)
    else:
        return render(request, 'core/confirm_delete_question.html', {'question': question})


def delete_question_and_subquestions(question):
    subquestions = question.subquestions.all()
    for sub in subquestions:
        delete_question_and_subquestions(sub)
    question.delete()


@never_cache
def add_question_from_search(request):
    query = _decode_legacy_js_escapes(request.GET.get('q', '').strip())

    if not request.user.is_authenticated:
        return _redirect_back_with_writer_warning(request)

    draft_content = None
    draft_id = request.GET.get('draft_id')
    if draft_id:
        try:
            taslak = Kenarda.objects.get(
                Q(draft_source='question_from_search') | Q(draft_source__isnull=True) | Q(draft_source=''),
                pk=draft_pk(draft_id), user=request.user, is_sent=False, question=None, answer=None,
            )
            draft_content = taslak.content
            if not query and taslak.title:
                query = _decode_legacy_js_escapes(taslak.title)
        except Kenarda.DoesNotExist:
            pass

    if request.method == 'POST':
        answer_form = AnswerForm(request.POST)
        if answer_form.is_valid():
            question, created = Question.objects.get_or_create(
                question_text=query,
                defaults={'user': request.user, 'from_search': True}
            )
            question.users.add(request.user)

            definition_text = request.POST.get('definition_text', '').strip()
            answer_text = _normalize_answer_text(answer_form.cleaned_data.get('answer_text', ''))

            answer = answer_form.save(commit=False)
            answer.user = request.user
            answer.question = question
            answer.answer_text = answer_text
            answer.save()
            bind_saved_answer(request, answer)

            if definition_text:
                Definition.objects.create(
                    user=request.user,
                    question=question,
                    definition_text=definition_text,
                    answer=answer
                )

            return redirect('single_answer', slug=question.slug, answer_id=answer.id)
    else:
        answer_form = AnswerForm()

    user_definitions = Definition.objects.filter(user=request.user).select_related('question').order_by('-created_at')[:10]

    return render(request, 'core/add_question_from_search.html', {
        'query': query,
        'answer_form': answer_form,
        **left_frame_context(request, 'page'),
        'user_definitions': user_definitions,
        'draft_content': draft_content,
    })


def bkz_view(request, query):
    question = Question.objects.filter(question_text__iexact=query).first()
    if question:
        return redirect('question_detail', slug=question.slug)
    else:
        if not request.user.is_authenticated:
            return _redirect_back_with_writer_warning(request)
        from urllib.parse import urlencode
        return redirect(f'{reverse("add_question_from_search")}?{urlencode({"q": query})}')


@login_required
@never_cache
def add_starting_question(request):
    if request.method == 'POST':
        form = StartingQuestionForm(request.POST)
        if form.is_valid():
            question_text = form.cleaned_data['question_text']
            question, created = Question.objects.get_or_create(
                question_text=question_text,
                defaults={'user': request.user}
            )
            question.users.add(request.user)
            question.save()
            StartingQuestion.objects.create(user=request.user, question=question)

            definition_text = request.POST.get('definition_text', '').strip()
            answer_text = _normalize_answer_text(form.cleaned_data['answer_text'])

            answer = Answer.objects.create(
                question=question,
                user=request.user,
                answer_text=answer_text
            )
            bind_saved_answer(request, answer)

            if definition_text:
                Definition.objects.create(
                    user=request.user,
                    question=question,
                    definition_text=definition_text,
                    answer=answer
                )

            return redirect('question_detail', slug=question.slug)
    else:
        form = StartingQuestionForm()

    user_definitions = Definition.objects.filter(user=request.user).select_related('question').order_by('-created_at')[:10]

    draft_title = None
    draft_content = None
    draft_id = request.GET.get('draft_id')
    if draft_id:
        try:
            taslak = Kenarda.objects.get(
                Q(draft_source='starting_question') | Q(draft_source__isnull=True) | Q(draft_source=''),
                pk=draft_pk(draft_id), user=request.user, is_sent=False, question=None, answer=None,
            )
            draft_title = taslak.title
            draft_content = taslak.content
        except Kenarda.DoesNotExist:
            pass

    return render(request, 'core/add_starting_question.html', {
        'form': form,
        **left_frame_context(request, 'page'),
        'user_definitions': user_definitions,
        'draft_title': draft_title,
        'draft_content': draft_content,
    })
