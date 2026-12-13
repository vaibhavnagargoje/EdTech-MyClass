"""Small helpers shared by the tests of several apps."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from apps.products.models import BundledPlan, Coupon, MyProducts, Order, PlanProduct

PASSWORD = 'Strong-pass-42'


def make_user(email='asha@example.com', **extra):
    return User.objects.create_user(username=email, email=email, password=PASSWORD, first_name='Asha', **extra)


def make_course(slug='python', price=1000, **extra):
    return MyProducts.objects.create(
        name=f'Course {slug}', slug=slug, base_price=price, validity_days=90, **extra
    )


def make_bundle(*courses, slug='full-plan', price=1500, **extra):
    bundle = BundledPlan.objects.create(
        name=f'Bundle {slug}', slug=slug, plan_type=BundledPlan.PLAN_TYPE_CHOICES[0][0],
        original_price=2000, selling_price=price, **extra
    )
    for course in courses:
        PlanProduct.objects.create(plan=bundle, product=course)
    return bundle


def make_coupon(code='SAVE10', value=10, **extra):
    now = timezone.now()
    details = {
        'discount_type': 'percentage', 'apply_to_all': True,
        'valid_from': now - timedelta(days=1), 'valid_until': now + timedelta(days=1),
    }
    return Coupon.objects.create(code=code, discount_value=value, **{**details, **extra})


def give_access(user, course):
    """Let the user own a course, the same way as a real purchase."""
    order = Order.objects.create(user=user, product=course, original_price=course.price, final_price=course.price)
    order.mark_completed(payment_id='pay_test')
    return order
