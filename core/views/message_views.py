"""
Message-related views
- message_list
- message_detail
- sent_messages
- view_message
- send_message_from_answer
- send_message_from_user
- check_new_messages
"""

from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db.models import Case, Count, F, Max, OuterRef, Q, Subquery, When
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import cache_control

from ..models import Message, Answer
from ..forms import MessageForm
from ..left_frame import left_frame_context


def _conversation_page(user, page_number):
    # Aggregate both directions before pagination. Never load bodies for off-page threads.
    threads = (
        Message.objects.filter(Q(sender=user) | Q(recipient=user))
        .exclude(sender=user, recipient=user)
        .values(peer_id=Case(When(sender=user, then=F('recipient_id')), default=F('sender_id')))
        .annotate(
            last_message_time=Max('timestamp'),
            unread_count=Count('pk', filter=Q(recipient=user, is_read=False)),
        )
        .order_by('-last_message_time', 'peer_id')
    )
    page = Paginator(threads, 20).get_page(page_number)
    rows = list(page.object_list)
    # A timestamp alone cannot identify the newest message when two are tied.
    latest = Message.objects.filter(
        Q(sender=user, recipient_id=OuterRef('pk')) |
        Q(recipient=user, sender_id=OuterRef('pk'))
    ).order_by('-timestamp', '-pk')
    peers = User.objects.select_related('userprofile').only(
        'username', 'userprofile__photo', 'userprofile__user_id',
    ).annotate(latest_id=Subquery(latest.values('pk')[:1])).in_bulk(
        [row['peer_id'] for row in rows]
    )
    previews = Message.objects.filter(Q(sender=user) | Q(recipient=user)).only(
        'sender_id', 'body', 'timestamp',
    ).in_bulk([peer.latest_id for peer in peers.values() if peer.latest_id is not None])
    conversations = []
    for row in rows:
        peer = peers.get(row['peer_id'])
        if peer is None or peer.latest_id not in previews:
            continue  # Deleted between the grouped query and the page fetch.
        conversations.append({
            'user': peer,
            'latest_message': previews[peer.latest_id],
            'unread_count': row['unread_count'],
            'last_message_time': row['last_message_time'],
        })
    page.object_list = conversations
    return page


@login_required
@cache_control(no_cache=True, must_revalidate=True, no_store=True)
def message_list(request):
    page_obj = _conversation_page(request.user, request.GET.get('message_page', 1))

    context = {
        'page_obj': page_obj,
        **left_frame_context(request, 'page'),
    }
    return render(request, 'core/message_list.html', context)


@login_required
@cache_control(no_cache=True, must_revalidate=True, no_store=True)
def message_detail(request, username):
    other_user = get_object_or_404(User, username=username)
    Message.objects.filter(sender=other_user, recipient=request.user, is_read=False).update(is_read=True)

    # Mesajları doğru şekilde sıralayın: en eski önce, en yeni sonra
    conversation_messages = Message.objects.filter(
        Q(sender=request.user, recipient=other_user) |
        Q(sender=other_user, recipient=request.user)
    ).only('sender_id', 'body', 'timestamp').order_by('timestamp', 'pk')

    if request.method == 'POST':
        body = request.POST.get('body', '').strip()

        # Boş mesaj kontrolü
        if not body:
            from django.contrib import messages as django_messages
            django_messages.error(request, 'Mesaj boş olamaz.')
            return redirect('message_detail', username=username)

        # Maksimum uzunluk kontrolü
        if len(body) > 5000:
            from django.contrib import messages as django_messages
            django_messages.error(request, 'Mesaj çok uzun (max 5000 karakter).')
            return redirect('message_detail', username=username)

        # Rate limiting: Son 1 dakikada kaç mesaj göndermiş?
        from datetime import timedelta
        recent_messages_count = Message.objects.filter(
            sender=request.user,
            timestamp__gte=timezone.now() - timedelta(minutes=1)
        ).count()

        if recent_messages_count >= 10:
            from django.contrib import messages as django_messages
            django_messages.error(request, 'Çok hızlı mesaj gönderiyorsunuz. Lütfen 1 dakika bekleyin.')
            return redirect('message_detail', username=username)

        Message.objects.create(
            sender=request.user,
            recipient=other_user,
            body=body,
            timestamp=timezone.now(),
            is_read=False
        )
        return redirect('message_detail', username=username)
    context = {
        'other_user': other_user,
        'conversation_messages': conversation_messages,
        **left_frame_context(request, 'page'),
    }
    return render(request, 'core/message_detail.html', context)


@login_required
def sent_messages(request):
    sent_messages_list = Message.objects.filter(sender=request.user).order_by('-timestamp')
    return render(request, 'core/sent_messages.html', {'sent_messages_list': sent_messages_list})


@login_required
def view_message(request, message_id):
    message = get_object_or_404(Message, id=message_id)
    if message.recipient != request.user and message.sender != request.user:
        return redirect('inbox')
    if message.recipient == request.user:
        message.is_read = True
        message.save()
    return render(request, 'core/view_message.html', {'message': message})


@login_required
def send_message_from_answer(request, answer_id):
    answer = get_object_or_404(Answer, id=answer_id)
    recipient = answer.user

    # İlgili yanıta ait path ve tam URL

    answer_url_path = reverse('single_answer', args=[answer.question.slug, answer.id])  # Use slug instead of id
    answer_full_url = request.build_absolute_uri(answer_url_path)

    if request.method == 'POST':
        form = MessageForm(request.POST)
        if form.is_valid():
            message = form.save(commit=False)
            message.sender = request.user
            message.recipient = recipient
            # Sadece POST aşamasında, bir kere ekliyoruz:
            message.body = f"{answer_full_url} {message.body}"
            message.timestamp = timezone.now()
            message.is_read = False
            message.save()
            return redirect('message_detail', username=recipient.username)
    else:
        # GET aşamasında link eklemiyoruz, sadece boş bir form dönüyoruz.
        form = MessageForm(initial={'recipient': recipient})

    context = {
        'form': form,
        'recipient': recipient,
        'answer': answer,
    }
    return render(request, 'core/send_message_from_answer.html', context)


@login_required
def check_new_messages(request):
    # Kullanıcının okunmamış mesajlarını say
    unread_count = Message.objects.filter(recipient=request.user, is_read=False).count()
    return JsonResponse({'unread_count': unread_count})


@login_required
def send_message_from_user(request, user_id):
    recipient = get_object_or_404(User, id=user_id)

    if request.method == 'GET':
        return redirect('message_detail', username=recipient.username)

    if request.method == 'POST':
        form = MessageForm(request.POST)
        if form.is_valid():
            message = form.save(commit=False)
            message.sender = request.user
            message.recipient = recipient
            message.save()
            return redirect('message_detail', username=recipient.username)

    context = {
        'form': form,
        'recipient': recipient,
    }
    return render(request, 'core/send_message_from_answer.html', context)
