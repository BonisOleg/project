"""Вивантаження замовлень Oyra в Excel: простий архів, один рядок = одне замовлення."""
from __future__ import annotations

import re
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import Order

KYIV = ZoneInfo('Europe/Kyiv')

GRAPH = '34312D'
GOLD = 'B8955A'
ZEBRA = 'F8F5F0'
LINE = 'DDD5C7'
MONEY = '#,##0.00 "₴"'
DATE = 'dd.mm.yyyy'
TIME = 'hh:mm'

# (розділ картки замовлення, [(заголовок, ширина)])
GROUPS = [
    ('Замовлення', [
        ('Номер', 13), ('Дата', 12), ('Час', 8), ('Статус', 15), ('Спосіб оплати', 26),
        ('Користувач', 24), ('Промокод', 11), ('Коментар', 26),
    ]),
    ('Клієнт', [
        ('Імʼя', 13), ('Прізвище', 14), ('Клієнт (ПІБ)', 24), ('Телефон', 18), ('Email', 26),
        ('Тип клієнта', 13), ('Створити акаунт', 12),
    ]),
    ('Доставка', [
        ('Спосіб доставки', 20), ('Місто', 17), ('Тип НП', 12), ('Адреса / відділення', 30), ('ТТН', 17),
    ]),
    ('Позиції замовлення', [
        ('Кількість позицій', 11), ('Кількість одиниць', 11), ('Товари', 58),
    ]),
    ('Суми', [
        ('Сума товарів', 13), ('Знижка', 11), ('Вартість доставки', 12), ('Разом', 13),
    ]),
    ('Оплата', [
        ('LiqPay order ID', 18), ('LiqPay transaction', 18), ('Idempotency key', 34),
    ]),
    ('Службове', [
        ('Оновлено', 17),
    ]),
    ('', [
        ('Картка в адмінці', 18),
    ]),
]

ITEM_HEADERS = [
    ('Номер', 13), ('Дата', 12), ('Статус', 15), ('Клієнт (ПІБ)', 24), ('Місто', 17),
    ('Артикул', 13), ('Назва товару', 44), ('Ціна', 12), ('Кількість', 11), ('Сума', 13),
]


def normalize_phone(phone: str) -> str:
    digits = re.sub(r'\D', '', phone or '')
    return digits[-9:] if len(digits) >= 9 else digits


def placed_orders_q() -> Q:
    """Чернетки оформлення без телефону не є замовленнями і у вивантаження не йдуть."""
    return ~Q(phone='')


def client_history() -> dict[int, bool]:
    """pk замовлення -> чи був у цього клієнта раніший заказ в усій історії бази.

    Клієнт визначається за телефоном (останні 9 цифр), email або акаунтом.
    """
    rows = (
        Order.objects.filter(placed_orders_q())
        .order_by('created_at', 'pk')
        .values_list('pk', 'phone', 'email', 'user_id')
    )
    seen_phones: set[str] = set()
    seen_emails: set[str] = set()
    seen_users: set[int] = set()
    repeat: dict[int, bool] = {}
    for pk, phone, email, user_id in rows:
        p = normalize_phone(phone)
        e = (email or '').strip().lower()
        repeat[pk] = bool(
            (p and p in seen_phones)
            or (e and e in seen_emails)
            or (user_id and user_id in seen_users)
        )
        if p:
            seen_phones.add(p)
        if e:
            seen_emails.add(e)
        if user_id:
            seen_users.add(user_id)
    return repeat


def _kyiv(value):
    if value is None:
        return None
    return timezone.localtime(value, KYIV).replace(tzinfo=None)


def _money_text(value: Decimal) -> str:
    if value == value.to_integral_value():
        return f'{value:,.0f}'.replace(',', ' ') + ' ₴'
    return f'{value:,.2f}'.replace(',', ' ').replace('.', ',') + ' ₴'


def _styles():
    thin = Side(style='thin', color=LINE)
    head_font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
    return {
        'border': Border(left=thin, right=thin, top=thin, bottom=thin),
        'head_font': head_font,
        'head_fill': PatternFill('solid', fgColor=GRAPH),
        'group_fill': PatternFill('solid', fgColor=GOLD),
        'zebra': PatternFill('solid', fgColor=ZEBRA),
        'link': Font(name='Calibri', size=11, color='1F5FA8', underline='single'),
    }


def build_orders_workbook(orders, request=None) -> bytes:
    """Повертає xlsx: аркуш «Архів замовлень» + аркуш «Товари»."""
    st = _styles()
    orders = list(orders.prefetch_related('items').select_related('user'))
    repeat = client_history()

    wb = Workbook()
    ws = wb.active
    ws.title = 'Архів замовлень'

    col = 1
    headers: list[str] = []
    for group_name, cols in GROUPS:
        start = col
        for title, width in cols:
            cell = ws.cell(row=2, column=col, value=title)
            cell.font = st['head_font']
            cell.fill = st['head_fill']
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.border = st['border']
            ws.column_dimensions[get_column_letter(col)].width = width
            headers.append(title)
            col += 1
        ws.cell(row=1, column=start, value=group_name)
        if col - 1 > start:
            ws.merge_cells(start_row=1, start_column=start, end_row=1, end_column=col - 1)
        for c in range(start, col):
            g = ws.cell(row=1, column=c)
            g.fill = st['group_fill']
            g.font = st['head_font']
            g.alignment = Alignment(horizontal='center', vertical='center')
            g.border = st['border']
    ncol = col - 1
    index = {h: i for i, h in enumerate(headers, 1)}

    money_cols = {'Сума товарів', 'Знижка', 'Вартість доставки', 'Разом'}
    center_cols = {
        'Номер', 'Дата', 'Час', 'Статус', 'Тип клієнта', 'Створити акаунт',
        'Тип НП', 'Кількість позицій', 'Кількість одиниць', 'Картка в адмінці',
    }

    row = 3
    for n, order in enumerate(orders):
        created = _kyiv(order.created_at)
        items = list(order.items.all())
        products = '\n'.join(
            f'{it.product_name} ({it.product_sku}) × {it.quantity} — {_money_text(it.line_total)}'
            for it in items
        )
        user_label = ''
        if order.user_id:
            user_label = order.user.email or order.user.get_username()
        values = {
            'Номер': order.order_number,
            'Дата': created.date() if created else None,
            'Час': created.time().replace(second=0, microsecond=0) if created else None,
            'Статус': order.get_status_display(),
            'Спосіб оплати': order.get_payment_method_display(),
            'Користувач': user_label or '—',
            'Промокод': order.promo_code,
            'Коментар': order.comment,
            'Імʼя': order.first_name,
            'Прізвище': order.last_name,
            'Клієнт (ПІБ)': f'{order.first_name} {order.last_name}'.strip(),
            'Телефон': order.phone,
            'Email': order.email,
            'Тип клієнта': 'Повторний' if repeat.get(order.pk) else 'Новий',
            'Створити акаунт': 'Так' if order.create_account else 'Ні',
            'Спосіб доставки': order.get_delivery_service_display(),
            'Місто': order.delivery_city,
            'Тип НП': order.get_delivery_type_display() if order.delivery_type else '',
            'Адреса / відділення': order.delivery_address,
            'ТТН': order.tracking_number,
            'Кількість позицій': len(items),
            'Кількість одиниць': sum(it.quantity for it in items),
            'Товари': products,
            'Сума товарів': order.subtotal,
            'Знижка': order.discount,
            'Вартість доставки': order.delivery_cost,
            'Разом': order.total,
            'LiqPay order ID': order.liqpay_order_id,
            'LiqPay transaction': order.liqpay_transaction_id,
            'Idempotency key': order.idempotency_key,
            'Оновлено': _kyiv(order.updated_at),
        }
        fill = st['zebra'] if n % 2 else None
        for title in headers:
            cell = ws.cell(row=row, column=index[title])
            if title == 'Картка в адмінці':
                url = reverse('admin:orders_order_change', args=[order.pk])
                if request is not None:
                    url = request.build_absolute_uri(url)
                cell.value = 'Відкрити картку'
                cell.hyperlink = url
                cell.font = st['link']
            else:
                cell.value = values[title]
            if title in money_cols:
                cell.number_format = MONEY
            elif title == 'Дата':
                cell.number_format = DATE
            elif title == 'Час':
                cell.number_format = TIME
            elif title == 'Оновлено':
                cell.number_format = 'dd.mm.yyyy hh:mm'
            cell.alignment = Alignment(
                vertical='top', wrap_text=True,
                horizontal='center' if title in center_cols else 'left',
            )
            cell.border = st['border']
            if fill:
                cell.fill = fill
        ws.row_dimensions[row].height = max(18, 15 * len(items) + 4)
        row += 1

    ws.freeze_panes = 'B3'
    ws.auto_filter.ref = f'A2:{get_column_letter(ncol)}{max(row - 1, 2)}'
    ws.row_dimensions[2].height = 32
    ws.page_setup.orientation = 'landscape'
    ws.print_title_rows = '1:2'

    wt = wb.create_sheet('Товари')
    for i, (title, width) in enumerate(ITEM_HEADERS, 1):
        cell = wt.cell(row=1, column=i, value=title)
        cell.font = st['head_font']
        cell.fill = st['head_fill']
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = st['border']
        wt.column_dimensions[get_column_letter(i)].width = width
    r = 2
    for n, order in enumerate(orders):
        created = _kyiv(order.created_at)
        full_name = f'{order.first_name} {order.last_name}'.strip()
        for it in order.items.all():
            vals = [
                order.order_number, created.date() if created else None, order.get_status_display(),
                full_name, order.delivery_city, it.product_sku, it.product_name,
                it.price, it.quantity, it.line_total,
            ]
            for i, v in enumerate(vals, 1):
                cell = wt.cell(row=r, column=i, value=v)
                cell.border = st['border']
                cell.alignment = Alignment(vertical='top', wrap_text=True)
                if n % 2:
                    cell.fill = st['zebra']
            wt.cell(row=r, column=2).number_format = DATE
            wt.cell(row=r, column=8).number_format = MONEY
            wt.cell(row=r, column=10).number_format = MONEY
            r += 1
    wt.freeze_panes = 'A2'
    wt.auto_filter.ref = f'A1:{get_column_letter(len(ITEM_HEADERS))}{max(r - 1, 1)}'

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
