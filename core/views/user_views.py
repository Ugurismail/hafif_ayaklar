"""
User-related views
- profile
- user_profile
- user_settings
- user_list
- follow_user
- unfollow_user
- update_profile_photo
- get_user_id
- get_user_color
- get_invitation_tree
- get_user_questions
"""

import re
import colorsys
import time
from collections import Counter

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import redirect_to_login
from django.contrib.contenttypes.models import ContentType
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.db import transaction
from django.db.models import Q, Count, Sum, OuterRef, Subquery
from django.db.models.functions import Lower
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from ..answer_git import render_answer_content_html
from ..templatetags.custom_tags import truncate_math_safe
from ..content_link_preload import preload_content_links
from ..models import (
    Invitation, InvitationTransfer, UserProfile, Question, Answer,
    SavedItem, Definition, Reference,
    AnswerRevision, QuestionRelationship,
)
from ..forms import ProfilePhotoForm
from ..font_catalog import additional_font_options
from ..invitations import issue_invitation
from ..word_statistics import excluded_word_set, normalize_word, word_tokens
from ..utils import build_reference_usage_counts


PROFILE_APPEARANCE_FIELDS = (
    'background_color', 'text_color', 'header_background_color', 'header_text_color',
    'link_color', 'link_hover_color', 'button_background_color',
    'button_hover_background_color', 'button_text_color', 'hover_background_color',
    'icon_color', 'icon_hover_color', 'answer_background_color',
    'content_background_color', 'tab_background_color', 'tab_text_color',
    'tab_active_background_color', 'tab_active_text_color', 'dropdown_text_color',
    'dropdown_hover_background_color', 'dropdown_hover_text_color',
    'nav_link_hover_color', 'nav_link_hover_bg', 'message_bubble_color',
    'tbas_color', 'font_size', 'pagination_background_color', 'pagination_text_color',
    'yanit_card', 'secondary_button_background_color', 'secondary_button_text_color',
    'secondary_button_hover_background_color', 'font_family',
)


def _redirect_profile_login(request):
    messages.warning(request, 'Giriş yapmadan profilleri göremezsiniz.')
    return redirect_to_login(request.get_full_path(), login_url=reverse('login'))


def profile(request):
    if not request.user.is_authenticated:
        return _redirect_profile_login(request)

    target = reverse('user_profile', args=[request.user.username])
    return redirect(f'{target}?{request.GET.urlencode()}' if request.GET else target)


def public_author(request, user_id):
    """Public author identity and already-public contributions only."""
    author = get_object_or_404(User, pk=user_id, is_active=True)
    entries = author.answers.select_related('question').order_by('-created_at', '-pk')
    page = Paginator(entries, 20).get_page(request.GET.get('page'))
    author_url = request.build_absolute_uri(reverse('public_author', args=[author.pk]))
    canonical_url = author_url
    if page.number > 1:
        canonical_url += f'?page={page.number}'
    return render(request, 'core/public_author.html', {
        'author': author,
        'entries_page': page,
        'author_questions': author.questions.order_by('-created_at', '-pk')[:20],
        'author_url': author_url,
        'canonical_url': canonical_url,
    })


def user_profile(request, username):
    # Independent counts avoid joining the two follow lists into a cross product.
    def follow_count(field):
        links = UserProfile.following.through.objects.filter(**{field: OuterRef('userprofile__pk')})
        return Subquery(links.values(field).annotate(n=Count('pk')).values('n'))

    profiles = User.objects.select_related('userprofile', 'pinnedentry__answer__question').annotate(
        followers_total=follow_count('to_userprofile_id'),
        following_total=follow_count('from_userprofile_id'),
    )
    profile_user = get_object_or_404(profiles, username=username, is_active=True)
    user_profile = profile_user.userprofile
    active_tab = request.GET.get('tab', 'girdiler')
    is_own_profile = (request.user == profile_user)
    if is_own_profile:
        request.user.userprofile = user_profile
    if request.method == 'POST' and not is_own_profile:
        return HttpResponseForbidden()
    if active_tab in {'kaydedilenler', 'davetler', 'davet_aagac'} and not is_own_profile:
        return HttpResponseForbidden()

    # Handle invitation creation POST request
    if request.method == 'POST' and is_own_profile and active_tab == 'davetler':
        from ..forms import InvitationForm

        form = InvitationForm(request.POST)
        if form.is_valid():
            quota_granted = form.cleaned_data.get('quota_granted', 0)
            invitation = issue_invitation(request.user, quota_granted)
            if invitation is not None:
                messages.success(request, f'Davetiye kodu oluşturuldu: {invitation.code}')
            else:
                messages.error(request, 'Yetersiz davet hakkı.')

        # Redirect to same page to prevent form resubmission
        return redirect(f'/profile/{username}/?tab=davetler')

    context = {
        'profile_user': profile_user,
        'user_profile': user_profile,
        'is_own_profile': is_own_profile,
        'active_tab': active_tab,
        'profile_canonical_url': request.build_absolute_uri(reverse('user_profile', args=[profile_user.username])),
        'author_identity_url': request.build_absolute_uri(reverse('public_author', args=[profile_user.pk])),
        'answers': None,
        'profile_starting_questions': None,
        'definitions_page': None,
        'references_page': None,
        'saved_items_page': None,
        'top_words': None,
        'exclude_words': None,
        'exclude_words_list': None,
        'search_word': None,
        'search_word_count': None,
        'revision_activity': None,
        'suggestion_activity': None,
        'suggestions_made': None,
        'can_view_profile_corrections': (
            request.user.is_authenticated
            and (request.user == profile_user or request.user.is_superuser)
        ),
    }

    # Profil fotoğrafı kontrolü - güvenli bir şekilde
    has_profile_photo = False
    profile_photo_url = None
    try:
        if user_profile.photo and user_profile.photo.name:
            # Dosyanın gerçekten var olduğundan emin ol
            profile_photo_url = user_profile.photo.url  # Bu satır hata fırlatabilir
            has_profile_photo = True
    except (ValueError, FileNotFoundError, AttributeError):
        has_profile_photo = False
        profile_photo_url = None
    context['has_profile_photo'] = has_profile_photo
    context['profile_photo_url'] = profile_photo_url

    # Takip ve takipçi sayısı
    context['follower_count'] = profile_user.followers_total or 0
    context['following_count'] = profile_user.following_total or 0
    context['is_following'] = (
        request.user.is_authenticated and
        request.user != profile_user and
        user_profile.followers.filter(user=request.user).exists()
    )

    context['pinned_entry'] = getattr(profile_user, 'pinnedentry', None)

    # Sadece ilgili sekmenin contextini doldur
    if active_tab == 'girdiler':
        answers_list = (
            Answer.objects.filter(user=profile_user).select_related('question')
            .only('user_id', 'created_at', 'answer_text', 'question__slug', 'question__question_text')
            .order_by('-created_at', '-pk')
        )
        query = request.GET.get('entry_q', '').strip()
        context['entry_query'] = query
        if query:
            answers_list = answers_list.filter(
                Q(answer_text__icontains=query) | Q(question__question_text__icontains=query)
            )
        answer_paginator = Paginator(answers_list, 10)
        answer_page = request.GET.get('answer_page', 1)
        try:
            context['answers'] = answer_paginator.page(answer_page)
        except (PageNotAnInteger, EmptyPage):
            context['answers'] = answer_paginator.page(1)
        if context['answers'].number > 1:
            context['profile_canonical_url'] += f"?answer_page={context['answers'].number}"

    elif active_tab == 'baslangic_sorulari':
        # Match the user's own starting list, including shared questions they
        # chose as roots, and exclude questions placed below another question.
        child_ids = QuestionRelationship.objects.filter(user=profile_user).values('child_id')
        roots = (Question.objects.filter(starter_users__user=profile_user)
                 .exclude(pk__in=child_ids).distinct().order_by('question_text', 'pk'))
        context['profile_starting_questions'] = Paginator(roots, 20).get_page(
            request.GET.get('root_page')
        )

    elif active_tab == 'revizyonlar':
        revision_qs = AnswerRevision.objects.filter(
            answer__user=profile_user
        ).select_related(
            'answer',
            'answer__question',
            'created_by',
            'accepted_suggestion',
            'accepted_suggestion__proposed_by',
        ).order_by('-created_at')
        revision_paginator = Paginator(revision_qs, 8)
        try:
            context['revision_activity'] = revision_paginator.page(request.GET.get('rev_page', 1))
        except (PageNotAnInteger, EmptyPage):
            context['revision_activity'] = revision_paginator.page(1)

    elif active_tab == 'tanimlar':
        definitions_qs = Definition.objects.filter(user=profile_user).select_related('question').order_by('-created_at', '-pk')
        search_query = request.GET.get('q', '').strip()
        if search_query:
            definitions_qs = definitions_qs.filter(
                Q(definition_text__icontains=search_query) |
                Q(question__question_text__icontains=search_query)
            )
        def_paginator = Paginator(definitions_qs, 5)
        def_page = request.GET.get('d_page', 1)
        try:
            context['definitions_page'] = def_paginator.page(def_page)
        except (PageNotAnInteger, EmptyPage):
            context['definitions_page'] = def_paginator.page(1)

    elif active_tab == 'kaynaklarim':
        user_references = Reference.objects.filter(created_by=profile_user)
        search_query = request.GET.get('q', '').strip()
        if search_query:
            user_references = user_references.filter(
                Q(author_surname__icontains=search_query) |
                Q(author_name__icontains=search_query) |
                Q(rest__icontains=search_query) |
                Q(abbreviation__icontains=search_query)
            )
        reference_sort = request.GET.get('sort', 'alpha')
        reference_order = request.GET.get('order', 'asc')
        context['reference_sort'] = reference_sort
        context['reference_order'] = reference_order

        if reference_sort == 'year':
            ordering = '-year' if reference_order == 'desc' else 'year'
            user_references = user_references.order_by(ordering, Lower('author_surname'), Lower('author_name'))
            ref_items = None
        elif reference_sort == 'created':
            ordering = '-id' if reference_order == 'desc' else 'id'
            user_references = user_references.order_by(ordering)
            ref_items = None
        elif reference_sort == 'usage':
            ref_items = list(user_references.values_list('pk', flat=True))
            usage_counts = build_reference_usage_counts(reference_ids=ref_items) if ref_items else {}
            ref_items.sort(
                key=lambda pk: (usage_counts.get(pk, 0), pk),
                reverse=(reference_order != 'asc'),
            )
        else:
            user_references = user_references.order_by(Lower('author_surname'), 'year')
            ref_items = None

        ref_paginator = Paginator(ref_items if ref_items is not None else user_references, 5)
        r_page = request.GET.get('r_page', 1)
        try:
            references_page = ref_paginator.page(r_page)
        except (PageNotAnInteger, EmptyPage):
            references_page = ref_paginator.page(1)

        if ref_items is not None:
            page_ids = references_page.object_list
            rows = user_references.in_bulk(page_ids)
            references_page.object_list = [rows[pk] for pk in page_ids if pk in rows]
        else:
            page_ids = [ref.pk for ref in references_page.object_list]
            usage_counts = build_reference_usage_counts(reference_ids=page_ids) if page_ids else {}
        for ref in references_page.object_list:
            ref.usage_count = usage_counts.get(ref.pk, 0)

        context['references_page'] = references_page

    elif active_tab == 'kaydedilenler' and is_own_profile:
        question_ct = ContentType.objects.get_for_model(Question)
        answer_ct = ContentType.objects.get_for_model(Answer)

        # Exclude stale generic links before counting and slicing, then fetch at most five targets.
        user_saved = SavedItem.objects.filter(user=profile_user).filter(
            Q(content_type=question_ct, object_id__in=Question.objects.values('pk')) |
            Q(content_type=answer_ct, object_id__in=Answer.objects.values('pk'))
        ).order_by('-saved_at', '-pk').values_list('content_type_id', 'object_id')
        saved_paginator = Paginator(user_saved, 5)
        try:
            page = saved_paginator.page(request.GET.get('s_page', 1))
        except (PageNotAnInteger, EmptyPage):
            page = saved_paginator.page(1)

        targets = {}
        for ct, kind, queryset in (
            (question_ct, 'question', Question.objects.select_related('user')),
            (answer_ct, 'answer', Answer.objects.select_related('question', 'user')),
        ):
            ids = [pk for type_id, pk in page.object_list if type_id == ct.pk]
            for pk, obj in queryset.in_bulk(ids).items():
                targets[(ct.pk, pk)] = {'type': kind, 'object': obj}
        page.object_list = [targets[key] for key in page.object_list if key in targets]
        context['saved_items_page'] = page

    elif active_tab in ['istatistikler', 'kelimeler']:
        questions_list = Question.objects.filter(user=profile_user)
        answers_list = Answer.objects.filter(user=profile_user)
        # Clean text from markdown references and citations
        def clean_text_for_word_count(text):
            if not text:
                return ''
            # Remove markdown links but keep the link text: [text](url) -> text (must be FIRST)
            text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
            # Remove bibliography citations: (kaynak:ID[, sayfa:NUM]) and short form (k:ID[ s:NUM])
            text = re.sub(r'\((?:kaynak|k):\d+(?:(?:,\s*sayfa:[^\)]+)|(?:\s*s:[^\)]+))?\)', '', text)
            # Remove footnote references: [^ref], [1], [2], etc.
            text = re.sub(r'\[\^[^\]]+\]', '', text)  # [^1], [^ref], etc.
            text = re.sub(r'\[\d+\]', '', text)  # [1], [2], [3], etc.
            # Remove (bkz: ...) references
            text = re.sub(r'\(bkz:\s*[^\)]+\)', '', text)
            # Remove (def: ...) references
            text = re.sub(r'\(def:\s*[^\)]+\)', '', text)
            # Remove HTML tags
            text = re.sub(r'<[^>]+>', '', text)
            return text

        all_word_counts = Counter()
        total_chars = total_entries = total_upvotes = total_downvotes = 0
        include_votes = active_tab == 'istatistikler'
        for queryset, field in ((questions_list, 'question_text'), (answers_list, 'answer_text')):
            columns = (field, 'upvotes', 'downvotes') if include_votes else (field,)
            for row in queryset.values_list(*columns).iterator(chunk_size=200):
                text = row[0]
                if include_votes:
                    total_upvotes += row[1] or 0
                    total_downvotes += row[2] or 0
                if not text:
                    continue
                entry = clean_text_for_word_count(text)
                all_word_counts.update(word_tokens(entry))
                total_chars += len(entry.replace(" ", ""))
                if field == 'answer_text':
                    total_entries += 1
        total_words = sum(all_word_counts.values())
        avg_words_per_entry = total_words / total_entries if total_entries else 0

        # Profildeki çıkarılmış kelimeleri yükle (kalıcı)
        profile_excluded_words = user_profile.excluded_words if user_profile.excluded_words else ''
        exclude_words_set = excluded_word_set(profile_excluded_words)

        # Eğer kullanıcı yeni kelimeler ekliyorsa (virgülle ayrılmış toplu ekleme)
        new_exclude_words = request.GET.get('exclude_words', '').strip()
        if new_exclude_words:
            # Virgülle ayır ve ekle
            exclude_words_set.update(excluded_word_set(new_exclude_words))

        # Tek kelime ekleme (eski mantık)
        exclude_word = normalize_word(request.GET.get('exclude_word', ''))

        if exclude_word:
            exclude_words_set.add(exclude_word)

        # Kelime geri alma
        include_word = normalize_word(request.GET.get('include_word', ''))
        if include_word and include_word in exclude_words_set:
            exclude_words_set.remove(include_word)

        # Profilde güncelle (sadece kendi profili ise)
        if is_own_profile and (new_exclude_words or exclude_word or include_word):
            user_profile.excluded_words = ', '.join(sorted(exclude_words_set))
            user_profile.save(update_fields=['excluded_words'])

        exclude_words_list = sorted(list(exclude_words_set))
        exclude_words_str = ', '.join(exclude_words_list)
        word_counts = Counter({word: count for word, count in all_word_counts.items() if word not in exclude_words_set})
        top_words = word_counts.most_common(20)
        search_word = normalize_word(request.GET.get('search_word', ''))
        search_word_count = None
        if search_word:
            search_word_count = all_word_counts.get(search_word, 0)

        context.update({
            'total_words': total_words,
            'total_chars': total_chars,
            'total_entries': total_entries,
            'avg_words_per_entry': round(avg_words_per_entry, 2),
            'top_words': top_words,
            'exclude_words': exclude_words_str,
            'exclude_words_list': exclude_words_list,
            'search_word': search_word,
            'search_word_count': search_word_count,
        })
        if active_tab == 'istatistikler':
            content_type_question = ContentType.objects.get_for_model(Question)
            content_type_answer = ContentType.objects.get_for_model(Answer)
            total_saves = SavedItem.objects.filter(
                Q(content_type=content_type_question, object_id__in=questions_list) |
                Q(content_type=content_type_answer, object_id__in=answers_list)
            ).count()

            answers_list = answers_list.select_related('question')
            most_upvoted_question = questions_list.order_by('-upvotes').first()
            most_upvoted_answer = answers_list.order_by('-upvotes').first()
            most_upvoted_entry = max(
                (e for e in [most_upvoted_question, most_upvoted_answer] if e),
                key=lambda x: x.upvotes,
                default=None
            )
            most_downvoted_question = questions_list.order_by('-downvotes').first()
            most_downvoted_answer = answers_list.order_by('-downvotes').first()
            most_downvoted_entry = max(
                (e for e in [most_downvoted_question, most_downvoted_answer] if e),
                key=lambda x: x.downvotes,
                default=None
            )
            most_saved_question = questions_list.annotate(save_count=Count('saveditem')).order_by('-save_count').first()
            most_saved_answer = answers_list.annotate(save_count=Count('saveditem')).order_by('-save_count').first()
            most_saved_entry = max(
                (e for e in [most_saved_question, most_saved_answer] if e),
                key=lambda x: getattr(x, 'save_count', 0),
                default=None
            )

            # Kaynak sayısı
            total_references = Reference.objects.filter(created_by=profile_user).count()

            context.update({
                'total_upvotes': total_upvotes,
                'total_downvotes': total_downvotes,
                'total_saves': total_saves,
                'most_upvoted_entry': most_upvoted_entry,
                'most_downvoted_entry': most_downvoted_entry,
                'most_saved_entry': most_saved_entry,
                'total_references': total_references,
            })

    if active_tab == 'davetler' and is_own_profile:
        invitations = list(Invitation.objects.filter(
            sender=request.user, cancelled_at__isnull=True,
        ).select_related('used_by').order_by('-created_at', '-pk'))
        recipient_ids = {invite.used_by_id for invite in invitations if invite.is_used and invite.used_by_id}
        extra_grants = dict(InvitationTransfer.objects.filter(
            sender=request.user, recipient_id__in=recipient_ids,
        ).order_by().values('recipient_id').annotate(total=Sum('amount')).values_list('recipient_id', 'total'))
        for invite in invitations:
            invite.extra_quota_granted = extra_grants.get(invite.used_by_id, 0) if invite.is_used else 0
            invite.total_quota_granted = invite.quota_granted + invite.extra_quota_granted
        total_invitations = len(invitations)
        used_invitations = sum(invite.is_used for invite in invitations)
        remaining_invitations = user_profile.invitation_quota
        context.update({
            'invitations': invitations,
            'total_invitations': total_invitations,
            'used_invitations': used_invitations,
            'remaining_invitations': remaining_invitations,
        })

    if active_tab == 'davet_aagac' and is_own_profile:
        context['invitation_tree'] = get_invitation_tree(request.user)

    # Only resolve references in visible text. Full entries use the existing
    # expansion endpoint, including entries in a refreshed search result.
    entries_only = active_tab == 'girdiler' and request.GET.get('entries_only') == '1'
    entries = context['answers'] or ()
    pinned = context['pinned_entry']
    request.page_render_start = time.perf_counter()
    previews = [(entry, truncate_math_safe(entry.answer_text, 1000)) for entry in entries]
    if not entries_only and pinned and pinned.answer:
        previews.append((pinned.answer, truncate_math_safe(pinned.answer.answer_text, 500)))
    texts = [text for _, text in previews]
    if context['revision_activity']:
        texts.extend(revision.content for revision in context['revision_activity'])
    if context['saved_items_page']:
        texts.extend(
            item['object'].answer_text for item in context['saved_items_page'] if item['type'] == 'answer'
        )
    with preload_content_links(texts):
        links_ready = time.perf_counter()
        for entry, text in previews:
            entry.profile_preview = mark_safe(render_answer_content_html(text, published=True))
        cards_ready = time.perf_counter()
        template = 'core/_profile_entries.html' if entries_only else 'core/user_profile.html'
        response = render(request, template, context)
    if active_tab == 'girdiler':
        response['Server-Timing'] = (
            f'profile-links;dur={(links_ready - request.page_render_start) * 1000:.1f}, '
            f'profile-cards;dur={(cards_ready - links_ready) * 1000:.1f}, '
            f'profile-template;dur={(time.perf_counter() - cards_ready) * 1000:.1f}'
        )
    return response


@login_required
def user_settings(request):
    profile, created = UserProfile.objects.get_or_create(user=request.user)
    if request.method == 'POST':
        if 'reset' in request.POST:
            # Varsayılan değerlere dön (Old Money)
            profile.background_color = '#F5F0E6'
            profile.text_color = '#1F1A14'
            profile.header_background_color = '#22312B'
            profile.header_text_color = '#F7F2E8'
            profile.link_color = '#2F6B4F'
            profile.link_hover_color = '#1E4D38'
            profile.button_background_color = '#B08D57'
            profile.button_hover_background_color = '#9A7747'
            profile.button_text_color = '#FAF7F0'
            profile.hover_background_color = '#E7DFD2'
            profile.icon_color = '#22312B'
            profile.icon_hover_color = '#B08D57'
            profile.answer_background_color = '#F5F0E6'
            profile.content_background_color = '#FFF9F0'
            profile.tab_background_color = '#EFE6D8'
            profile.tab_text_color = '#1F1A14'
            profile.tab_active_background_color = '#FFF9F0'
            profile.tab_active_text_color = '#22312B'
            profile.dropdown_text_color = '#1F1A14'
            profile.dropdown_hover_background_color = '#E7DFD2'
            profile.dropdown_hover_text_color = '#22312B'
            profile.nav_link_hover_color = '#FAF7F0'
            profile.nav_link_hover_bg = '#2B3D35'

            profile.message_bubble_color = '#DCE8DE'
            profile.tbas_color = '#1F1A14'
            profile.font_size = '18'
            profile.pagination_background_color = '#FFF9F0'
            profile.pagination_text_color = '#22312B'
            profile.yanit_card = '#FFF9F0'
            profile.secondary_button_background_color = '#2E3A2F'
            profile.secondary_button_text_color = '#F7F2E8'
            profile.secondary_button_hover_background_color = '#243028'
            profile.font_family = 'Crimson+Text'
            profile.save(update_fields=PROFILE_APPEARANCE_FIELDS)
            messages.success(request, 'Renk ayarlarınız varsayılan değerlere döndürüldü.')
            return redirect('user_settings')
        else:
            # Formdan gelen değerleri kaydet
            profile.secondary_button_background_color = request.POST.get('secondary_button_background_color','#2E3A2F')
            profile.secondary_button_text_color = request.POST.get('secondary_button_text_color','#F7F2E8')
            profile.secondary_button_hover_background_color = request.POST.get('secondary_button_hover_background_color','#243028')

            profile.font_size = int(request.POST.get('font_size', 18))  # Sayıya çeviriyoruz

            #benim eklediklerim
            profile.message_bubble_color = request.POST.get('message_bubble_color', '#DCE8DE')
            profile.tbas_color = request.POST.get('tbas_color', '#1F1A14')
            profile.background_color = request.POST.get('background_color', '#F5F0E6')
            profile.text_color = request.POST.get('text_color', '#1F1A14')
            profile.header_background_color = request.POST.get('header_background_color', '#22312B')
            profile.header_text_color = request.POST.get('header_text_color', '#F7F2E8')
            profile.link_color = request.POST.get('link_color', '#2F6B4F')
            profile.link_hover_color = request.POST.get('link_hover_color', '#1E4D38')
            profile.button_background_color = request.POST.get('button_background_color', '#B08D57')
            profile.button_hover_background_color = request.POST.get('button_hover_background_color', '#9A7747')
            profile.button_text_color = request.POST.get('button_text_color', '#FAF7F0')
            profile.hover_background_color = request.POST.get('hover_background_color', '#E7DFD2')
            profile.icon_color = request.POST.get('icon_color', '#22312B')
            profile.icon_hover_color = request.POST.get('icon_hover_color', '#B08D57')
            profile.answer_background_color = request.POST.get('answer_background_color', '#F5F0E6')
            profile.content_background_color = request.POST.get('content_background_color', '#FFF9F0')
            profile.tab_background_color = request.POST.get('tab_background_color', '#EFE6D8')
            profile.tab_text_color = request.POST.get('tab_text_color', '#1F1A14')
            profile.tab_active_background_color = request.POST.get('tab_active_background_color', '#FFF9F0')
            profile.tab_active_text_color = request.POST.get('tab_active_text_color', '#22312B')
            profile.dropdown_text_color = request.POST.get('dropdown_text_color', '#1F1A14')
            profile.dropdown_hover_background_color = request.POST.get('dropdown_hover_background_color', '#E7DFD2')
            profile.dropdown_hover_text_color = request.POST.get('dropdown_hover_text_color', '#22312B')
            profile.nav_link_hover_color = request.POST.get('nav_link_hover_color', '#FAF7F0')
            profile.nav_link_hover_bg = request.POST.get('nav_link_hover_bg', '#2B3D35')

            profile.pagination_background_color = request.POST.get('pagination_background_color', '#FFF9F0')
            profile.pagination_text_color = request.POST.get('pagination_text_color', '#22312B')
            # profile.pagination_active_background_color = request.POST.get('pagination_active_background_color', '#007bff')
            # profile.pagination_active_text_color = request.POST.get('pagination_active_text_color', '#ffffff')
            profile.yanit_card= request.POST.get('yanit_card','#FFF9F0')
            profile.font_family = request.POST.get('font_family', 'Crimson+Text')
            # Diğer renk alanlarını da kaydedin
            profile.save(update_fields=PROFILE_APPEARANCE_FIELDS)
            messages.success(request, 'Renk ayarlarınız güncellendi.')
            return redirect('user_settings')
    return render(request, 'core/user_settings.html', {
        'user_profile': profile, 'additional_fonts': additional_font_options(),
    })


def user_list(request):
    # Arama sorgusu
    search_query = request.GET.get('q', '').strip()

    # Kullanıcıları filtrele: is_active=True VE userprofile var olanlar
    users = User.objects.filter(is_active=True) \
                        .exclude(id=request.user.id if request.user.is_authenticated else None)

    # UserProfile olmayan kullanıcıları filtrele (silinmiş veya eksik profiller)
    users = users.filter(userprofile__isnull=False)

    # Arama varsa filtrele
    if search_query:
        users = users.filter(username__icontains=search_query)

    users = users.annotate(username_lower=Lower('username')) \
                 .order_by('username_lower')

    paginator = Paginator(users, 36)  # Sayfa başına 36 kullanıcı
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'core/user_list.html', {
        'users': page_obj,
        'search_query': search_query
    })


@login_required
@require_POST
def follow_user(request, username):
    from ..models import Notification

    target_user = get_object_or_404(User, username=username, is_active=True)
    if target_user.pk == request.user.pk:
        return HttpResponseForbidden()
    user_profile = request.user.userprofile
    target_profile = target_user.userprofile
    with transaction.atomic():
        _, created = UserProfile.following.through.objects.get_or_create(
            from_userprofile_id=user_profile.pk, to_userprofile_id=target_profile.pk,
        )
        if created:
            Notification.create_new_follower_notification(
                recipient=target_user, follower=request.user,
            )

    return redirect('user_profile', username=username)


@login_required
@require_POST
def unfollow_user(request, username):
    target_user = get_object_or_404(User, username=username)
    user_profile = request.user.userprofile
    target_profile = target_user.userprofile
    user_profile.following.remove(target_profile)
    return redirect('user_profile', username=username)


@login_required
def update_profile_photo(request):
    profile_user = request.user
    user_profile = profile_user.userprofile

    if request.method == 'POST':
        form = ProfilePhotoForm(request.POST, request.FILES, instance=user_profile)
        remove_photo = (request.POST.get('remove_photo') == 'true')

        if remove_photo:
            if user_profile.photo:
                user_profile.photo.delete(save=False)
            user_profile.photo = None
            user_profile.save(update_fields=['photo'])
            messages.success(request, 'Fotoğrafınız kaldırıldı.')
            return redirect('user_profile', username=profile_user.username)

        if form.is_valid():
            form.save(commit=False).save(update_fields=['photo'])
            messages.success(request, 'Profil fotoğrafınız güncellendi.')
            return redirect('user_profile', username=profile_user.username)
        else:
            # Form hatalıysa modal tekrar açılsın diye user_profile.html'i tekrar render ediyoruz.
            return render(request, 'core/user_profile.html', {
                'profile_user': profile_user,
                'user_profile': user_profile,
                'form': form,
                'is_own_profile': True,  # Kendi profilimiz olduğunu varsayıyoruz
            })
    else:
        # GET isteğinde direkt profiline yönlendir
        return redirect('user_profile', username=profile_user.username)


def get_user_id(request, username):
    try:
        user = User.objects.get(username=username)
        return JsonResponse({'user_id': user.id})
    except User.DoesNotExist:
        return JsonResponse({'error': 'User not found'}, status=404)


def get_user_color(user_id):
    hue = (user_id * 137.508) % 360  # Altın açı
    rgb = colorsys.hsv_to_rgb(hue / 360, 0.5, 0.95)
    hex_color = '#%02x%02x%02x' % (int(rgb[0]*255), int(rgb[1]*255), int(rgb[2]*255))
    return hex_color


def get_invitation_tree(user):
    invitations = Invitation.objects.filter(sender=user)
    tree = []
    for invite in invitations:
        if invite.is_used and invite.used_by:
            invited_user = invite.used_by
            subtree = get_invitation_tree(invited_user)
            tree.append({'user': invited_user, 'children': subtree})
        else:
            tree.append({'code': invite.code, 'children': []})
    return tree


@login_required
def get_user_questions(request):
    username = request.GET.get('username')  # Profil sahibinin username'i
    q = request.GET.get('q', '').strip()
    user = get_object_or_404(User, username=username) if username else request.user

    questions = Question.objects.filter(user=user)
    if q:
        questions = questions.filter(question_text__icontains=q)
    data = []
    for question in questions:
        data.append({
            'id': question.id,
            'question_text': question.question_text,
            'detail_url': reverse('question_detail', args=[question.slug]),  # Use slug instead of id
        })
    return JsonResponse({'questions': data})
