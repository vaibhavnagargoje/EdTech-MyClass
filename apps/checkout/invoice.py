"""The PDF invoice of a paid order."""
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import Truncator
from fpdf import FPDF

# The fonts built into PDF have no rupee sign, so we bring our own.
FONTS = Path(__file__).resolve().parent / 'fonts'

BLUE, DARK, GREY, LINE, RED = (30, 64, 175), (15, 23, 42), (100, 116, 139), (226, 232, 240), (185, 28, 28)


def money(amount):
    return f'₹{amount:,.2f}'


def day(moment):
    return date_format(timezone.localtime(moment), 'j M Y')


def get_buyer_lines(user):
    lines = [user.get_full_name() or user.username, user.email]
    profile = getattr(user, 'profile', None)
    if profile:
        place = ' '.join(part for part in (profile.state, profile.pin_code) if part)
        address = ', '.join(part for part in (profile.address, profile.city, place, profile.country) if part)
        # An address typed over many lines is joined, so that it cannot fill the page.
        lines += [profile.phone_number, Truncator(' '.join(address.split())).chars(250)]
    return [line for line in lines if line]


class InvoicePDF(FPDF):
    def __init__(self):
        super().__init__(format='A4')
        self.set_margin(18)
        self.set_auto_page_break(True, margin=28)
        self.add_font('Noto', '', FONTS / 'NotoSans-Regular.ttf')
        self.add_font('Noto', 'B', FONTS / 'NotoSans-Bold.ttf')

    def write_text(self, text, size=10, bold=False, color=DARK, x=None, width=0, align='L'):
        """Write one paragraph and move below it. Long text continues on the next line."""
        self.set_font('Noto', 'B' if bold else '', size)
        self.set_text_color(color)
        if x is not None:
            self.set_x(x)
        self.multi_cell(width, size * 0.53, text, align=align, new_x='LMARGIN', new_y='NEXT')

    def write_pair(self, label, value, x, width, **style):
        """A label on the left and its value on the right, on the same line."""
        top = self.get_y()
        self.set_font('Noto', 'B' if style.get('bold') else '', style.get('size', 10))
        value_width = min(self.get_string_width(value) + 3, width * 0.7)
        self.write_text(label, x=x, width=width - value_width, **{'color': GREY, **style})
        bottom = self.get_y()
        self.set_y(top)
        self.write_text(value, x=x + width - value_width, width=value_width, align='R', **style)
        self.set_y(max(bottom, self.get_y()) + 1.5)

    def draw_line(self, space=5):
        self.ln(space)
        self.set_draw_color(LINE)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(space)

    def footer(self):
        self.set_y(-22)
        help_text = f'Questions? {settings.SUPPORT_EMAIL or settings.SITE_URL}'
        self.write_text('This invoice was made by a computer and needs no signature.', size=8, color=GREY, align='C')
        self.write_text(help_text, size=8, color=GREY, align='C')


def make_invoice(order):
    """Return the invoice of a paid order as PDF bytes."""
    pdf = InvoicePDF()
    pdf.set_title(f'Invoice {order.order_id}')
    pdf.set_author(settings.SITE_OWNER)
    pdf.add_page()
    middle = pdf.w / 2 + 4
    half = pdf.w - pdf.r_margin - middle

    # Seller on the left, title on the right
    top = pdf.get_y()
    pdf.write_text('INVOICE', size=20, bold=True, x=middle, width=half, align='R')
    if order.status == 'refunded':
        pdf.write_text('REFUNDED', bold=True, color=RED, x=middle, width=half, align='R')
    bottom = pdf.get_y()
    pdf.set_y(top)
    pdf.write_text(settings.SITE_NAME, size=20, bold=True, color=BLUE, width=half)
    for line in (f'by {settings.SITE_OWNER}', settings.BUSINESS_ADDRESS, settings.SITE_URL, settings.SUPPORT_EMAIL):
        if line:
            pdf.write_text(line, color=GREY, width=half)
    pdf.set_y(max(bottom, pdf.get_y()))
    pdf.draw_line()

    # Buyer on the left, payment details on the right
    top = pdf.get_y()
    pdf.write_text('Billed to', size=9, bold=True, color=GREY, width=half)
    pdf.ln(1)
    name, *details = get_buyer_lines(order.user)
    pdf.write_text(name, bold=True, width=half)
    for line in details:
        pdf.write_text(line, width=half)
    bottom = pdf.get_y()

    pdf.set_y(top)
    pdf.write_pair('Invoice number', order.order_id, middle, half)
    pdf.write_pair('Date', day(order.payment_completed_at or order.created_at), middle, half)
    if order.razorpay_payment_id:
        pdf.write_pair('Payment ID', order.razorpay_payment_id, middle, half)
    pdf.set_y(max(bottom, pdf.get_y()))
    pdf.draw_line()

    # What was bought
    pdf.write_pair('Course', 'Price', pdf.l_margin, pdf.epw, size=9, bold=True, color=GREY)
    top = pdf.get_y()
    pdf.write_text(money(order.original_price), x=middle, width=half, align='R')
    pdf.set_y(top)
    pdf.write_text(order.item.name if order.item else 'Course', bold=True, width=pdf.epw - 40)
    # A refunded order gives no access, so it lists no dates.
    subscriptions = order.subscriptions.select_related('product').order_by('pk')
    for access in subscriptions if order.status == 'completed' else []:
        dates = f'{day(access.start_date)} to {day(access.expiry_date)}'
        text = f'• {access.product}: {dates}' if order.bundled_plan else f'Access {dates}'
        pdf.write_text(text, size=9, color=GREY, width=pdf.epw - 40)
    pdf.draw_line()

    # Totals
    pdf.write_pair('Price', money(order.original_price), middle, half)
    if order.discount_amount:
        label = f'Coupon {order.coupon_code}' if order.coupon_code else 'Discount'
        pdf.write_pair(label, f'-{money(order.discount_amount)}', middle, half)
    if order.tax_amount:
        pdf.write_pair('Tax', money(order.tax_amount), middle, half)
    pdf.ln(1)
    pdf.write_pair('Total paid', money(order.final_price), middle, half, size=13, bold=True, color=DARK)
    if order.status == 'refunded':
        pdf.write_text('This payment was refunded.', color=RED, x=middle, width=half, align='R')

    return bytes(pdf.output())
