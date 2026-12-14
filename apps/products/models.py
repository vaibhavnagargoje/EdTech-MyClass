from django.db import models, transaction
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
import uuid


class ExamType(models.Model):
    """
    Exam types that can be managed dynamically
    E.g., NEET, JEE, MH-CET, BITSAT, etc.
    """
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=50, unique=True, help_text="Short code for the exam (e.g., 'neet', 'jee')")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    display_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'exam_types'
        verbose_name = 'Exam Type'
        verbose_name_plural = 'Exam Types'
        ordering = ['display_order', 'name']
    
    def __str__(self):
        return self.name


class ProductCategory(models.Model):
    """
    Categories for different types of products
    E.g., Counselling, College Predictor, Mock Tests, etc.
    """
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    icon = models.CharField(max_length=50, blank=True, help_text="Font Awesome icon class")
    is_active = models.BooleanField(default=True)
    display_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'product_categories'
        verbose_name = 'Product Category'
        verbose_name_plural = 'Product Categories'
        ordering = ['display_order', 'name']
    
    def __str__(self):
        return self.name


class MyProducts(models.Model):
    """
    Individual products that can be sold independently or bundled
    E.g., JEE Counselling, NEET Counselling, College Predictor, etc.
    """

    
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    category = models.ForeignKey(ProductCategory, on_delete=models.PROTECT, related_name='products',blank=True, null=True)
    exam_type = models.ForeignKey(ExamType, on_delete=models.SET_NULL, null=True, blank=True, related_name='products')
    
    description = models.TextField(blank=True, null=True)
    short_description = models.CharField(max_length=300, blank=True)
    
    # Features as JSON field
    features = models.JSONField(default=list, help_text="List of product features", blank=True, null=True)
    
    # Pricing (can be overridden in bundled plans)
    base_price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    
    # Product validity
    validity_days = models.IntegerField(default=365, help_text="Number of days the product is valid")
    
    # Media
    image = models.ImageField(upload_to='products/', blank=True, null=True)
    thumbnail = models.ImageField(upload_to='products/thumbnails/', blank=True, null=True)
    
    # Status
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    display_order = models.IntegerField(default=0)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'my_products'
        verbose_name = 'Product'
        verbose_name_plural = 'Products'
        ordering = ['display_order', 'name']
        indexes = [
            models.Index(fields=['slug']),
            models.Index(fields=['is_active']),
        ]
    
    def __str__(self):
        return self.name

    # Same names as on BundledPlan, so views and templates can treat both alike.
    kind = 'product'

    @property
    def price(self):
        return self.base_price


class BundledPlan(models.Model):
    """
    Bundled plans that can include multiple products
    E.g., Premium Engineering Package, NEET Complete, Individual Services
    """
    PLAN_TYPE_CHOICES = [
        ('basic', 'Basic'),
        ('standard', 'Standard'),
        ('premium', 'Premium'),
        ('enterprise', 'Enterprise'),
    ]
    
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    plan_type = models.CharField(max_length=20, choices=PLAN_TYPE_CHOICES)
    
    description = models.TextField(blank=True, null=True)
    short_description = models.CharField(max_length=300, blank=True)
    
    # Products included in this bundled plan
    products = models.ManyToManyField(MyProducts, through='PlanProduct', related_name='bundled_plans')
    
    # Pricing
    original_price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    selling_price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    discount_percentage = models.IntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    
    # Plan validity
    validity_days = models.IntegerField(default=365, help_text="Number of days the plan is valid")
    
    # Features and benefits
    features = models.JSONField(default=list, help_text="List of plan features", blank=True, null=True)
    
    # Media
    image = models.ImageField(upload_to='bundled_plans/', blank=True, null=True)
    thumbnail = models.ImageField(upload_to='bundled_plans/thumbnails/', blank=True, null=True)
    
    # Status and visibility
    is_active = models.BooleanField(default=True)
    is_popular = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    display_order = models.IntegerField(default=0)
    
    # Limits
    max_purchases_per_user = models.IntegerField(
        default=1,
        help_text="Maximum times a user can purchase this plan. 0 = unlimited"
    )
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'bundled_plans'
        verbose_name = 'Bundled Plan'
        verbose_name_plural = 'Bundled Plans'
        ordering = ['display_order', 'name']
        indexes = [
            models.Index(fields=['slug']),
            models.Index(fields=['is_active', 'is_featured']),
        ]
    
    def __str__(self):
        return self.name

    kind = 'bundle'

    @property
    def price(self):
        return self.selling_price
    
    def calculate_discount(self):
        """Calculate discount percentage"""
        if self.original_price > 0:
            return int(((self.original_price - self.selling_price) / self.original_price) * 100)
        return 0
    
    def save(self, *args, **kwargs):
        # Auto-calculate discount percentage
        if self.original_price and self.selling_price:
            self.discount_percentage = self.calculate_discount()
        super().save(*args, **kwargs)


class PlanProduct(models.Model):
    """
    Through model for BundledPlan-Product relationship
    Allows customization of product within a bundled plan
    """
    plan = models.ForeignKey(BundledPlan, on_delete=models.CASCADE)
    product = models.ForeignKey(MyProducts, on_delete=models.CASCADE)
    
    # Custom validity for this product in this plan (optional)
    custom_validity_days = models.IntegerField(
        null=True,
        blank=True,
        help_text="Override product validity for this plan"
    )
    
    # Order in which products are displayed in the plan
    display_order = models.IntegerField(default=0)
    
    # Additional features specific to this product in this plan
    additional_features = models.JSONField(default=list, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'plan_products'
        verbose_name = 'Plan Product'
        verbose_name_plural = 'Plan Products'
        unique_together = [['plan', 'product']]
        ordering = ['display_order']
    
    def __str__(self):
        return f"{self.plan.name} - {self.product.name}"
    
    def get_validity_days(self):
        """Get validity days, using custom if available, otherwise product default"""
        return self.custom_validity_days if self.custom_validity_days else self.product.validity_days


class Order(models.Model):
    """
    Order model to track purchases
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
        ('cancelled', 'Cancelled'),
    ]
    
    # Order identification
    order_id = models.CharField(max_length=100, unique=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='orders')
    
    # What was purchased
    bundled_plan = models.ForeignKey(BundledPlan, on_delete=models.PROTECT, related_name='orders', null=True, blank=True)
    product = models.ForeignKey(MyProducts, on_delete=models.PROTECT, related_name='orders', null=True, blank=True)
    
    # Pricing details (store at time of purchase)
    original_price = models.DecimalField(max_digits=10, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    final_price = models.DecimalField(max_digits=10, decimal_places=2)
    
    # Coupon/Promo code
    coupon_code = models.CharField(max_length=50, blank=True)
    coupon_discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    # Tax details
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    # Razorpay payment details
    razorpay_order_id = models.CharField(max_length=200, blank=True, help_text="Razorpay Order ID")
    razorpay_payment_id = models.CharField(max_length=200, blank=True, help_text="Razorpay Payment ID")
    razorpay_signature = models.CharField(max_length=500, blank=True, help_text="Razorpay Payment Signature")
    
    # Status
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    payment_completed_at = models.DateTimeField(null=True, blank=True)
    
    # Additional info
    notes = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    
    class Meta:
        db_table = 'orders'
        verbose_name = 'Order'
        verbose_name_plural = 'Orders'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['order_id']),
            models.Index(fields=['user', 'status']),
            models.Index(fields=['created_at']),
        ]
    
    def __str__(self):
        return f"Order {self.order_id} - {self.user.username}"
    
    def save(self, *args, **kwargs):
        if not self.order_id:
            self.order_id = self.generate_order_id()
        super().save(*args, **kwargs)
    
    def generate_order_id(self):
        """Generate unique order ID"""
        return f"ORD-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"
    
    @property
    def amount_in_paise(self):
        """Returns final price in paise for Razorpay integration"""
        return int(self.final_price * 100)

    @property
    def item(self):
        """The bundle or the single course this order is for."""
        return self.bundled_plan or self.product

    @property
    def has_invoice(self):
        """Only a paid order has an invoice. It stays available after a refund."""
        return self.status in ('completed', 'refunded')

    def mark_completed(self, payment_id='', signature=''):
        """
        Record a successful payment and give the buyer access.

        Safe to call more than once: a page refresh or a repeated callback from
        the payment gateway must not create extra access or coupon usage.
        Returns True only the first time.
        """
        with transaction.atomic():
            # Lock the row so two callbacks arriving together run one by one.
            current = Order.objects.select_for_update().get(pk=self.pk)
            first_time = current.status not in ('completed', 'refunded')
            if first_time:
                current.status = 'completed'
                current.payment_completed_at = timezone.now()
                current.razorpay_payment_id = payment_id or current.razorpay_payment_id
                current.razorpay_signature = signature or current.razorpay_signature
                current.save()
            # Both steps skip what already exists.
            current.create_user_subscription()
            current.record_coupon_usage()
        self.refresh_from_db()
        return first_time

    def mark_failed(self):
        """Mark an unpaid order as failed. A paid order is never changed."""
        updated = Order.objects.filter(
            pk=self.pk, status__in=('pending', 'processing')
        ).update(status='failed', updated_at=timezone.now())
        self.refresh_from_db()
        return bool(updated)

    def create_user_subscription(self):
        """Give the buyer access to everything in this order."""
        if self.status != 'completed':
            return

        if self.bundled_plan:
            grants = [
                (plan_product.product, plan_product.get_validity_days())
                for plan_product in self.bundled_plan.planproduct_set.select_related('product')
            ]
        elif self.product:
            grants = [(self.product, self.product.validity_days)]
        else:
            grants = []

        now = timezone.now()
        for product, days in grants:
            if self.subscriptions.filter(product=product).exists():
                continue
            UserSubscription.objects.create(
                user=self.user,
                order=self,
                bundled_plan=self.bundled_plan,
                product=product,
                validity_days=days,
                start_date=now,
                expiry_date=now + timedelta(days=days),
            )

    def record_coupon_usage(self):
        """Count the coupon used on this order once."""
        if not self.coupon_code or self.status != 'completed' or self.coupon_usage.exists():
            return
        coupon = Coupon.objects.filter(code=self.coupon_code).first()
        if coupon is None:
            return
        CouponUsage.objects.create(
            order=self,
            coupon=coupon,
            user=self.user,
            discount_amount=self.coupon_discount,
        )
        Coupon.objects.filter(pk=coupon.pk).update(current_uses=models.F('current_uses') + 1)


class UserSubscription(models.Model):
    """
    Track user's active subscriptions and access to products
    """
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
        ('suspended', 'Suspended'),
    ]
    
    # User and order info
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='subscriptions')
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='subscriptions')
    
    # What was purchased
    bundled_plan = models.ForeignKey(BundledPlan, on_delete=models.PROTECT, null=True, blank=True, related_name='subscriptions')
    product = models.ForeignKey(MyProducts, on_delete=models.PROTECT, related_name='subscriptions', blank=True, null=True)
    
    # Validity
    validity_days = models.IntegerField()
    start_date = models.DateTimeField()
    expiry_date = models.DateTimeField()
    
    # Status
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    is_active = models.BooleanField(default=True)
    
    # Usage tracking
    last_accessed = models.DateTimeField(null=True, blank=True)
    access_count = models.IntegerField(default=0)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'user_subscriptions'
        verbose_name = 'User Subscription'
        verbose_name_plural = 'User Subscriptions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'status', 'is_active']),
            models.Index(fields=['expiry_date']),
            models.Index(fields=['product', 'status']),
        ]
    
    def __str__(self):
        return f"{self.user.username} - {self.product.name if self.product else 'No product'}"
    
    def is_valid(self):
        """Check if subscription is still valid"""
        return (
            self.status == 'active' and
            self.is_active and
            timezone.now() < self.expiry_date
        )
    
    def check_and_update_status(self):
        """Check and update subscription status based on expiry"""
        if self.status == 'active' and timezone.now() >= self.expiry_date:
            self.status = 'expired'
            self.is_active = False
            self.save()
        return self.status
    
    def record_access(self):
        """Record when user accesses the service"""
        self.last_accessed = timezone.now()
        self.access_count += 1
        self.save()
    
    @property
    def days_remaining(self):
        """Whole days of access left, never below zero."""
        return max((self.expiry_date - timezone.now()).days, 0)


class Coupon(models.Model):
    """
    Discount coupons for orders
    """
    DISCOUNT_TYPE_CHOICES = [
        ('percentage', 'Percentage'),
        ('fixed', 'Fixed Amount'),
    ]
    
    code = models.CharField(max_length=50, unique=True)
    description = models.CharField(max_length=200, blank=True)
    
    # Discount details
    discount_type = models.CharField(max_length=20, choices=DISCOUNT_TYPE_CHOICES)
    discount_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)]
    )
    max_discount_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Maximum discount amount for percentage coupons"
    )
    
    # Minimum order value
    min_order_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)]
    )
    
    # Usage limits
    max_uses = models.IntegerField(
        default=0,
        help_text="Maximum number of times this coupon can be used. 0 = unlimited"
    )
    max_uses_per_user = models.IntegerField(
        default=1,
        help_text="Maximum times a single user can use this coupon"
    )
    current_uses = models.IntegerField(default=0)
    
    # Applicable to
    apply_to_all = models.BooleanField(
        default=False,
        help_text="If checked, this coupon applies to ALL products and plans. If unchecked, it only applies to the selected items below."
    )
    applicable_plans = models.ManyToManyField(BundledPlan, blank=True, related_name='coupons')
    applicable_products = models.ManyToManyField(MyProducts, blank=True, related_name='coupons')
    
    # Validity
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    
    # Status
    is_active = models.BooleanField(default=True)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_coupons'
    )
    
    class Meta:
        db_table = 'coupons'
        verbose_name = 'Coupon'
        verbose_name_plural = 'Coupons'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['code']),
            models.Index(fields=['valid_from', 'valid_until']),
        ]
    
    def __str__(self):
        return self.code
    
    def is_valid(self):
        """Check if coupon is valid"""
        now = timezone.now()
        return (
            self.is_active and
            self.valid_from <= now <= self.valid_until and
            (self.max_uses == 0 or self.current_uses < self.max_uses)
        )
    
    def calculate_discount(self, order_amount):
        """Calculate discount amount for given order amount"""
        if not self.is_valid():
            return Decimal('0')
        
        if order_amount < self.min_order_value:
            return Decimal('0')
        
        if self.discount_type == 'percentage':
            discount = (order_amount * self.discount_value) / Decimal('100')
            if self.max_discount_amount:
                discount = min(discount, self.max_discount_amount)
        else:
            discount = self.discount_value
        
        discount = discount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        return min(discount, order_amount)

    def applies_to(self, item):
        """Check if this coupon can be used on a course or a bundle."""
        if self.apply_to_all:
            return True
        if isinstance(item, BundledPlan):
            return self.applicable_plans.filter(pk=item.pk).exists()
        return self.applicable_products.filter(pk=item.pk).exists()

    def get_problem(self, user, item, price):
        """Explain why this user cannot use the coupon. Empty string means it is fine."""
        if not self.is_valid():
            return "This coupon is invalid or has expired."
        if self.max_uses_per_user > 0 and self.usages.filter(user=user).count() >= self.max_uses_per_user:
            return "You have already used this coupon."
        if not self.applies_to(item):
            return "This coupon does not apply to this course."
        if price < self.min_order_value:
            return f"This coupon needs a minimum order of ₹{self.min_order_value}."
        return ''


class CouponUsage(models.Model):
    """
    Track coupon usage by users
    """
    coupon = models.ForeignKey(Coupon, on_delete=models.CASCADE, related_name='usages')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='coupon_usages')
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='coupon_usage')
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2)
    used_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'coupon_usages'
        verbose_name = 'Coupon Usage'
        verbose_name_plural = 'Coupon Usages'
        ordering = ['-used_at']
    
    def __str__(self):
        return f"{self.user.username} - {self.coupon.code}"
