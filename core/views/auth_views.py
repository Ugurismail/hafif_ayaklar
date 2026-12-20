"""
Authentication and invitation views
- signup
- user_login
- user_logout
- send_invitation
- create_invitation
"""

import time
import uuid
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from ..hashers import measure_password_work
from ..models import Invitation, UserProfile
from ..forms import SignupForm, LoginForm, InvitationForm
from ..invitations import issue_invitation


@sensitive_post_parameters('password1', 'password2', 'invitation_code')
@never_cache
def signup(request):
    if request.method == 'POST':
        form = SignupForm(request.POST)
        if form.is_valid():
            invitation_code = form.cleaned_data['invitation_code']
            try:
                # Kodun geçerli bir UUID olup olmadığını kontrol et
                from django.core.exceptions import ValidationError
                code_uuid = uuid.UUID(str(invitation_code))
            except ValueError:
                messages.error(request, 'Geçersiz veya kullanılmış davetiye kodu.')
                return render(request, 'core/signup.html', {'form': form})
            except ValidationError:
                messages.error(request, 'Geçersiz veya kullanılmış davetiye kodu.')
                return render(request, 'core/signup.html', {'form': form})

            try:
                with transaction.atomic():
                    invitation = (
                        Invitation.objects
                        .select_for_update()
                        .get(code=code_uuid, is_used=False, cancelled_at__isnull=True)
                    )

                    user = form.save()

                    # Kullanıcıya profil oluştur
                    user_profile, created = UserProfile.objects.get_or_create(user=user)
                    if user.is_superuser:
                        user_profile.invitation_quota = 999999999
                    user_profile.invitation_quota += invitation.quota_granted
                    user_profile.save()

                    # Davetiyeyi kullanılmış yap
                    invitation.is_used = True
                    invitation.used_by = user
                    invitation.save(update_fields=['is_used', 'used_by'])
            except Invitation.DoesNotExist:
                messages.error(request, 'Bu davetiye kodu geçersiz, kullanılmış veya iptal edilmiş. Lütfen farklı bir davetiye kodu deneyin.')
                return render(request, 'core/signup.html', {'form': form})

            login(request, user)
            return redirect('user_homepage')
        else:
            # Display form errors in a user-friendly way
            field_labels = {
                'username': 'Kullanıcı adı',
                'email': 'E-posta',
                'password1': 'Şifre',
                'password2': 'Şifre (tekrar)',
                'invitation_code': 'Davetiye kodu'
            }
            for field, errors in form.errors.items():
                field_label = field_labels.get(field, field)
                for error in errors:
                    messages.error(request, f"{field_label}: {error}")
    else:
        form = SignupForm()
    return render(request, 'core/signup.html', {'form': form})


@sensitive_post_parameters('password')
@never_cache
@require_http_methods(['GET', 'POST'])
def user_login(request):
    next_url = request.POST.get('next', request.GET.get('next', '')).strip()
    if not url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        next_url = reverse('user_homepage')
    remember_me = bool(request.POST.get('remember_me'))
    if request.method == 'POST':
        form = LoginForm(request, data=request.POST)
        auth_start = time.perf_counter()
        auth_cpu = time.thread_time()
        with measure_password_work() as password_times:
            valid = form.is_valid()
        if valid:
            auth_cpu = time.thread_time() - auth_cpu
            auth_end = time.perf_counter()
            user = form.get_user()

            login(request, user)
            # Record timings only after successful login. No account or form values.
            request.login_phases = (auth_start, auth_end, time.perf_counter(), auth_cpu, password_times)

            # Eğer "beni hatırla" seçilmediyse, oturum tarayıcı kapanınca sonlansın
            if not remember_me:
                request.session.set_expiry(0)  # Tarayıcı kapanınca oturum sona erer
            else:
                request.session.set_expiry(1209600)  # 2 hafta (14 gün)

            if next_url == reverse('user_homepage') and request.POST.get('progressive_home') == '1':
                request.session['progressive_home'] = True
            return HttpResponseRedirect(next_url)
        else:
            messages.error(request, "Kullanıcı adı veya şifre hatalı.")
    else:
        form = LoginForm(request)
    return render(request, 'core/login.html', {
        'form': form, 'next': next_url, 'remember_me': remember_me,
    })


@never_cache
@require_POST
def user_logout(request):
    logout(request)
    return redirect('user_homepage')


@login_required
def send_invitation(request):
    user_profile = request.user.userprofile
    if request.method == 'POST':
        form = InvitationForm(request.POST)
        if form.is_valid():
            quota_granted = form.cleaned_data['quota_granted']
            invitation = issue_invitation(request.user, quota_granted)
            user_profile.refresh_from_db(fields=['invitation_quota'])
            if invitation is not None:
                # Oluşturulan kodu ve güncel davet hakkını şablona aktar
                return render(request, 'core/send_invitation.html', {
                    'form': InvitationForm(),  # Yeni davetler için boş form
                    'invitation_code': invitation.code,
                    'quota_granted': quota_granted,
                    'invitation_quota': user_profile.invitation_quota,
                })
            else:
                messages.error(request, 'Yeterli davet hakkınız yok.')
    else:
        form = InvitationForm()

    return render(request, 'core/send_invitation.html', {
        'form': form,
        'invitation_quota': user_profile.invitation_quota,
    })


@login_required
def create_invitation(request):
    """Redirect to profile page with invitations tab"""
    return redirect(f'/profile/{request.user.username}/?tab=davetler')
