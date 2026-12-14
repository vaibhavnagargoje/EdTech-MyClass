import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.products.models import Order
from apps.products.utils import SubscriptionManager

from .forms import ChangePasswordForm, DeleteAccountForm, NewPasswordForm, ProfileForm, RegisterForm
from .models import OTPVerification, PasswordResetToken, Profile

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- helpers

def get_safe_next(request):
    """
    The page to open after signing in, for example the checkout the visitor
    started from. Links to other websites are ignored.
    """
    url = request.POST.get('next') or request.GET.get('next') or ''
    allowed = url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return url if allowed else ''


def find_user(email):
    """Find an account by email, whatever capital letters were used."""
    matches = list(User.objects.filter(email__iexact=email))
    exact = [user for user in matches if user.email == email]
    return (exact or matches or [None])[0]


def send_site_email(subject, body, to):
    """Send an email and report success, so the visitor gets a clear message."""
    signature = f'\n\n{settings.SITE_NAME} by {settings.SITE_OWNER}\n{settings.SITE_URL}'
    try:
        return bool(send_mail(subject, body + signature, settings.DEFAULT_FROM_EMAIL, [to]))
    except Exception:
        logger.exception('Could not send email: %s', subject)
        return False


def send_otp(record):
    return send_site_email(
        f'Your {settings.SITE_NAME} verification code: {record.otp}',
        f'Your verification code is {record.otp}\n\nIt works for 5 minutes. '
        'If you did not create an account, you can ignore this email.',
        record.email,
    )


def get_profile(user):
    profile, _ = Profile.objects.get_or_create(user=user)
    return profile


# ------------------------------------------------- sign in, register, OTP

def user_login(request):
    next_url = get_safe_next(request)
    if request.user.is_authenticated:
        return redirect(next_url or 'dashboard:dashboard')

    email = request.POST.get('email', '').strip()
    if request.method == 'POST':
        password = request.POST.get('password', '')
        account = find_user(email)
        user = authenticate(request, username=account.username if account else email, password=password)
        if user is not None:
            login(request, user)
            return redirect(next_url or 'dashboard:dashboard')
        messages.error(request, "The email or password is not correct.")

    return render(request, 'user/login.html', {'next': next_url, 'email': email})


def register(request):
    next_url = get_safe_next(request)
    if request.user.is_authenticated:
        return redirect(next_url or 'dashboard:dashboard')

    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        OTPVerification.objects.filter(username=data['email']).delete()
        record = OTPVerification(
            email=data['email'],
            username=data['email'],
            password=make_password(data['password']),
            first_name=data['first_name'],
            last_name=data['last_name'],
        )
        record.renew_code()
        record.save()

        if send_otp(record):
            request.session['otp_id'] = record.pk
            request.session['after_login'] = next_url
            return redirect('user:verify_otp')
        messages.error(request, "We could not send the verification email. Please try again in a few minutes.")

    return render(request, 'user/register.html', {'form': form, 'next': next_url})


def get_pending_registration(request):
    # Tied to the visitor's own record. If someone else registers the same email,
    # this visitor cannot confirm an account that has the other person's password.
    record_id = request.session.get('otp_id')
    return OTPVerification.objects.filter(pk=record_id).first() if record_id else None


def verify_otp(request):
    record = get_pending_registration(request)
    if record is None:
        if request.user.is_authenticated:
            return redirect('dashboard:dashboard')
        messages.error(request, "Please register first.")
        return redirect('user:register')

    if request.method == 'POST':
        code = request.POST.get('otp', '').strip()
        if record.is_expired():
            messages.error(request, "This code has expired. Please ask for a new one.")
        elif record.is_locked():
            messages.error(request, "Too many wrong codes. Please ask for a new one.")
        elif code != record.otp:
            OTPVerification.objects.filter(pk=record.pk).update(attempts=F('attempts') + 1)
            messages.error(request, "That code is not correct. Please try again.")
        elif find_user(record.email):
            record.delete()
            messages.info(request, "This account already exists. Please sign in.")
            return redirect('user:login')
        else:
            with transaction.atomic():
                user = User.objects.create(
                    username=record.username,
                    email=record.email,
                    password=record.password,  # already hashed
                    first_name=record.first_name,
                    last_name=record.last_name,
                )
                record.delete()
            next_url = request.session.pop('after_login', '')
            request.session.pop('otp_id', None)
            login(request, user)
            messages.success(request, f"Welcome, {user.first_name}! Your account is ready.")
            return redirect(next_url or 'dashboard:dashboard')

    return render(request, 'user/verify_otp.html', {'email': record.email})


@require_POST
def resend_otp(request):
    record = get_pending_registration(request)
    if record is None:
        return redirect('user:register')

    if not record.can_resend():
        messages.info(request, "Please wait one minute before asking for a new code.")
    else:
        record.renew_code()
        record.save()
        if send_otp(record):
            messages.success(request, "We sent you a new code.")
        else:
            messages.error(request, "We could not send the email. Please try again in a few minutes.")
    return redirect('user:verify_otp')


def custom_logout(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, "You are signed out.")
    return redirect('user:login')


# --------------------------------------------------------- forgot password

def forgot_password(request):
    if request.method == 'POST':
        user = find_user(request.POST.get('email', '').strip())
        if user and user.is_active:
            PasswordResetToken.objects.filter(email=user.email, used=False).update(used=True)
            token = PasswordResetToken.objects.create(email=user.email)
            link = request.build_absolute_uri(reverse('user:reset_password', args=[token.token]))
            send_site_email(
                'Reset your password',
                f'Hello {user.first_name or "there"},\n\nOpen this link to choose a new password:\n{link}\n\n'
                'The link works for 1 hour. If you did not ask for this, you can ignore this email.',
                user.email,
            )
        # The same answer for every email, so nobody can check who has an account.
        messages.success(request, "If this email has an account, a reset link is on its way. Please check your inbox.")
        return redirect('user:login')

    return render(request, 'user/forgot_password.html')


def reset_password(request, token):
    reset_token = PasswordResetToken.objects.filter(token=token).first()
    user = find_user(reset_token.email) if reset_token and reset_token.is_valid() else None
    if user is None or not user.is_active:
        messages.error(request, "This link has expired or was already used. Please ask for a new one.")
        return redirect('user:forgot_password')

    form = NewPasswordForm(user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        reset_token.used = True
        reset_token.save()
        messages.success(request, "Your new password is saved. Please sign in.")
        return redirect('user:login')

    return render(request, 'user/reset_password.html', {'form': form, 'user_email': user.email})


# ------------------------------------------------------------ account pages

@login_required
def user_profile(request):
    profile = get_profile(request.user)
    form = ProfileForm(request.POST or None, request.FILES or None, instance=profile)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile is saved.")
            return redirect('user:user_profile')
        messages.error(request, "Please check the marked fields.")
        # Show the saved picture and name in the header, not the rejected ones.
        profile = Profile.objects.get(pk=profile.pk)

    return render(request, 'user/user_profile.html', {'form': form, 'profile': profile})


@login_required
def my_purchases(request):
    orders = (
        Order.objects.filter(user=request.user)
        .exclude(status='failed')
        .select_related('product', 'bundled_plan')
        .prefetch_related('subscriptions__product')
    )

    manager = SubscriptionManager(request.user)
    visible_orders, waiting_items = [], set()
    for order in orders:
        item = order.item
        # Staff can also give access by hand, before an order is marked as paid.
        order.access = next((sub for sub in order.subscriptions.all() if sub.is_valid()), None)
        if not order.access and order.status in ('pending', 'processing') and item:
            # One "Complete payment" per course is enough.
            key = (item.kind, item.pk)
            if key in waiting_items or not manager.can_purchase(item)[0]:
                continue
            waiting_items.add(key)
        order.can_buy_again = bool(
            item and order.has_invoice and not order.access and manager.can_purchase(item)[0]
        )
        visible_orders.append(order)

    return render(request, 'user/my_purchases.html', {'orders': visible_orders})


@login_required
def account_settings(request):
    return render(request, 'user/settings.html')


@login_required
def change_password(request):
    form = ChangePasswordForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)  # stay signed in
        messages.success(request, "Your password is changed.")
        return redirect('user:settings')
    return render(request, 'user/change_password.html', {'form': form})


def close_account(user):
    """
    Remove personal details and block sign in. Orders stay, because they are
    needed for accounting and the database does not allow deleting them.
    """
    email = user.email
    profile = get_profile(user)
    files = [profile.profile_picture] if profile.profile_picture else []
    files += [item.file_upload for item in user.my_deliverables.all() if item.file_upload]

    with transaction.atomic():
        user.my_deliverables.all().delete()
        user.subscriptions.update(status='cancelled', is_active=False)
        OTPVerification.objects.filter(email__iexact=email).delete()
        PasswordResetToken.objects.filter(email__iexact=email).delete()
        profile.delete()

        user = User.objects.get(pk=user.pk)
        user.username = f'deleted-{user.pk}'
        user.email = user.first_name = user.last_name = ''
        user.is_active = False
        user.set_unusable_password()
        user.save()  # also creates a new, empty profile

    for stored_file in files:
        stored_file.storage.delete(stored_file.name)


@login_required
def delete_account(request):
    if request.user.is_staff:
        messages.error(request, "Staff accounts can only be removed from the admin panel.")
        return redirect('user:settings')

    form = DeleteAccountForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = User.objects.get(pk=request.user.pk)
        logout(request)
        close_account(user)
        messages.success(request, "Your account is deleted.")
        return redirect('landing_page:index')
    return render(request, 'user/delete_account.html', {'form': form})
