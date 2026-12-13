from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from .models import BundledPlan, MyProducts, ProductCategory
from .utils import SubscriptionManager, get_item_or_404


def mark_owned(items, manager):
    """Tell the template which items should say "Go to course" instead of "Buy now"."""
    items = list(items)
    owned_ids = set(manager.get_active_subscriptions().values_list('product_id', flat=True)) if manager else set()
    for item in items:
        if item.kind == 'bundle':
            product_ids = {product.id for product in item.products.all()}
        else:
            product_ids = {item.id}
        item.is_owned = bool(product_ids) and product_ids <= owned_ids
        item.course_id = min(product_ids) if product_ids else ''
    return items


@login_required
def products_plans(request):
    manager = SubscriptionManager(request.user)
    bundles = BundledPlan.objects.filter(is_active=True).prefetch_related('products')
    products = MyProducts.objects.filter(is_active=True).select_related('category')
    items = mark_owned(bundles, manager) + mark_owned(products, manager)

    used_category_ids = {item.category_id for item in items if item.kind == 'product'}
    return render(request, 'products/all_products.html', {
        'items': items,
        'has_bundles': any(item.kind == 'bundle' for item in items),
        'categories': ProductCategory.objects.filter(is_active=True, id__in=used_category_ids),
    })


def product_detail(request, type, slug):
    """
    Details of one course or bundle. Everyone can open it: visitors see it in the
    public layout, signed-in students in their own layout.
    """
    item = get_item_or_404(type, slug)
    signed_in = request.user.is_authenticated
    manager = SubscriptionManager(request.user) if signed_in else None

    if item.kind == 'bundle':
        related = BundledPlan.objects.prefetch_related('products')
    else:
        related = MyProducts.objects.all()
        if item.category_id:
            related = related.filter(category_id=item.category_id)
    related = related.filter(is_active=True).exclude(id=item.id)[:3]

    return render(request, 'products/product_detail.html', {
        'item': mark_owned([item], manager)[0],
        'related_items': related,
        'layout': 'dashboard/core_base.html' if signed_in else 'base.html',
    })
