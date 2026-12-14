import logging
from decimal import Decimal

import razorpay
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt

from apps.products.models import Coupon, Order
from apps.products.utils import SubscriptionManager, get_item_or_404

from .emails import send_order_confirmation
from .invoice import make_invoice

logger = logging.getLogger(__name__)

COUPON_SESSION_KEY = 'coupon_code'


def get_razorpay_client():
    if not settings.RAZORPAY_API_KEY or not settings.RAZORPAY_API_SECRET_KEY:
        raise RuntimeError('RAZORPAY_API_KEY and RAZORPAY_API_SECRET_KEY are not set')
    return razorpay.Client(auth=(settings.RAZORPAY_API_KEY, settings.RAZORPAY_API_SECRET_KEY))


def get_session_coupon(request, item):
    """Return the coupon applied by the user, or None if it cannot be used here."""
    code = request.session.get(COUPON_SESSION_KEY)
    if not code:
        return None

    coupon = Coupon.objects.filter(code=code).first()
    problem = coupon.get_problem(request.user, item, item.price) if coupon else "This coupon is no longer available."
    if problem:
        del request.session[COUPON_SESSION_KEY]
        messages.error(request, problem)
        return None
    return coupon


def get_or_create_order(user, item, coupon, discount):
    """
    Reuse the buyer's open order for the same item and price, so that going back
    and trying again does not fill the purchase history with pending orders.
    """
    details = {
        'user': user,
        'bundled_plan': item if item.kind == 'bundle' else None,
        'product': item if item.kind == 'product' else None,
        'original_price': item.price,
        'final_price': item.price - discount,
        'discount_amount': discount,
        'coupon_code': coupon.code if coupon else '',
        'coupon_discount': discount,
        'status': 'pending',
    }
    order = Order.objects.filter(**details).exclude(razorpay_order_id='').first()
    return order or Order.objects.create(**details)


def finish_order(order, payment_id='', signature=''):
    """Give access and send the receipt. Does nothing if it was already done."""
    if order.mark_completed(payment_id=payment_id, signature=signature):
        send_order_confirmation(order)


@login_required
def checkout(request, type, slug):
    item = get_item_or_404(type, slug)

    can_purchase, reason = SubscriptionManager(request.user).can_purchase(item)
    if not can_purchase:
        messages.info(request, reason)
        return redirect('dashboard:dashboard')

    coupon = get_session_coupon(request, item)
    discount = coupon.calculate_discount(item.price) if coupon else Decimal('0')

    if request.method == 'POST':
        return start_payment(request, item, coupon, discount)

    return render(request, 'checkout/checkout.html', {
        'item': item,
        'coupon': coupon,
        'discount_amount': discount,
        'final_price': item.price - discount,
    })


def start_payment(request, item, coupon, discount):
    order = get_or_create_order(request.user, item, coupon, discount)

    # Razorpay does not accept a payment of zero, so a free order ends here.
    if order.final_price <= 0:
        finish_order(order)
        return redirect('checkout:order_complete', order_id=order.order_id)

    if not order.razorpay_order_id:
        try:
            razorpay_order = get_razorpay_client().order.create(data={
                'amount': order.amount_in_paise,
                'currency': 'INR',
                'receipt': order.order_id,
                'payment_capture': '1',
            })
        except Exception:
            logger.exception('Could not start payment for order %s', order.order_id)
            order.delete()
            messages.error(request, "We could not start the payment. You have not been charged. Please try again in a few minutes.")
            return redirect('checkout:checkout_view', type=item.kind, slug=item.slug)
        order.razorpay_order_id = razorpay_order['id']
        order.save()

    profile = getattr(request.user, 'profile', None)
    return render(request, 'checkout/payment.html', {
        'order': order,
        'item': item,
        'razorpay_options': {
            'key': settings.RAZORPAY_API_KEY,
            'amount': order.amount_in_paise,
            'currency': 'INR',
            'order_id': order.razorpay_order_id,
            'name': f'{settings.SITE_NAME} by {settings.SITE_OWNER}',
            'description': item.name,
            'prefill': {
                'name': request.user.get_full_name(),
                'email': request.user.email,
                'contact': profile.phone_number if profile else '',
            },
            'theme': {'color': '#1e40af'},
        },
    })


# The payment itself is proved by Razorpay's signature, not by our CSRF token.
@csrf_exempt
def payment_success(request):
    """Receive the result from Razorpay and check that it is genuine."""
    if request.method != 'POST':
        return redirect('user:my_purchases')

    razorpay_order_id = request.POST.get('razorpay_order_id', '')
    payment_id = request.POST.get('razorpay_payment_id', '')
    signature = request.POST.get('razorpay_signature', '')

    order = Order.objects.filter(razorpay_order_id=razorpay_order_id).first() if razorpay_order_id else None
    if order is None:
        return redirect('checkout:payment_failed')

    try:
        get_razorpay_client().utility.verify_payment_signature({
            'razorpay_order_id': razorpay_order_id,
            'razorpay_payment_id': payment_id,
            'razorpay_signature': signature,
        })
    except Exception:
        logger.warning('Payment could not be verified for order %s', order.order_id, exc_info=True)
        order.mark_failed()
        return redirect('checkout:payment_failed')

    if order.payment_completed_at and order.status != 'completed':
        # This payment was used before and the order was refunded or cancelled since.
        return redirect('user:my_purchases')

    finish_order(order, payment_id=payment_id, signature=signature)
    return redirect('checkout:order_complete', order_id=order.order_id)


@login_required
def order_complete(request, order_id):
    """Thank-you page. Safe to refresh, and only the buyer can open it."""
    order = get_object_or_404(Order, order_id=order_id, user=request.user, status='completed')
    request.session.pop(COUPON_SESSION_KEY, None)

    first_access = order.subscriptions.first()
    course_url = reverse('dashboard:dashboard')
    if first_access and first_access.product_id:
        course_url += f'?course={first_access.product_id}'
    return render(request, 'checkout/success.html', {'order': order, 'course_url': course_url})


@login_required
def download_invoice(request, order_id):
    """The invoice as a PDF file. Only the buyer can open it, and only after paying."""
    order = get_object_or_404(
        Order.objects.select_related('user__profile', 'product', 'bundled_plan'),
        order_id=order_id, user=request.user,
    )
    if not order.has_invoice:
        raise Http404('This order is not paid')
    return HttpResponse(make_invoice(order), content_type='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="invoice-{order.order_id}.pdf"',
    })


@login_required
def payment_failed(request):
    return render(request, 'checkout/failed.html')


@login_required
def apply_coupon(request):
    if request.method != 'POST':
        return redirect('dashboard:products:products')

    item = get_item_or_404(request.POST.get('type', ''), request.POST.get('slug', ''))
    code = request.POST.get('promo_code', '').strip()
    coupon = Coupon.objects.filter(code__iexact=code).first() if code else None

    if not code:
        messages.error(request, "Please enter a coupon code.")
    elif coupon is None:
        messages.error(request, "This coupon code is not valid.")
    else:
        problem = coupon.get_problem(request.user, item, item.price)
        if problem:
            messages.error(request, problem)
        else:
            request.session[COUPON_SESSION_KEY] = coupon.code
            messages.success(request, "Coupon applied.")

    return redirect('checkout:checkout_view', type=item.kind, slug=item.slug)


@login_required
def remove_coupon(request, type, slug):
    if request.session.pop(COUPON_SESSION_KEY, None):
        messages.success(request, "Coupon removed.")
    return redirect('checkout:checkout_view', type=type, slug=slug)
