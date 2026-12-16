import logging

from django.contrib import admin, messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils import timezone
from unfold.admin import ModelAdmin, TabularInline

from src.core.admin_filters import DropdownFiltersMixin, UkChoicesDropdownFilter

from .export import build_orders_workbook, placed_orders_q
from .models import Order, OrderItem

logger = logging.getLogger('src.orders.export')

EXPORT_PERMISSION = 'orders.export_orders'


class OrderItemInline(TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ('product', 'product_name', 'product_sku', 'price', 'quantity', 'line_total')
    can_delete = False


@admin.register(Order)
class OrderAdmin(DropdownFiltersMixin, ModelAdmin):
    change_list_template = 'admin/orders/order/change_list.html'
    list_display = (
        'order_number', 'email', 'phone', 'total',
        'payment_method', 'status', 'created_at',
    )
    list_filter = [
        ('status', UkChoicesDropdownFilter),
        ('payment_method', UkChoicesDropdownFilter),
        ('delivery_service', UkChoicesDropdownFilter),
    ]
    date_hierarchy = 'created_at'
    search_fields = ('order_number', 'email', 'phone', 'first_name', 'last_name', 'tracking_number')
    readonly_fields = (
        'order_number', 'idempotency_key', 'liqpay_order_id', 'liqpay_transaction_id',
        'subtotal', 'discount', 'delivery_cost', 'total', 'created_at', 'updated_at',
    )
    autocomplete_fields = ('user',)
    inlines = [OrderItemInline]
    actions = ['export_selected_xlsx']
    fieldsets = (
        ('Замовлення', {
            'fields': ('order_number', 'status', 'payment_method', 'user', 'promo_code', 'comment'),
        }),
        ('Клієнт', {'fields': ('first_name', 'last_name', 'phone', 'email', 'create_account')}),
        ('Доставка', {
            'fields': (
                'delivery_service', 'delivery_city', 'delivery_type',
                'delivery_address', 'tracking_number',
            ),
        }),
        ('Суми', {'fields': ('subtotal', 'discount', 'delivery_cost', 'total')}),
        ('Оплата', {
            'fields': ('liqpay_order_id', 'liqpay_transaction_id', 'idempotency_key'),
            'classes': ('collapse',),
        }),
        ('Службове', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    # ---- вивантаження в Excel ----

    def has_export_permission(self, request) -> bool:
        return request.user.is_active and request.user.is_staff and (
            request.user.is_superuser or request.user.has_perm(EXPORT_PERMISSION)
        )

    def get_actions(self, request):
        actions = super().get_actions(request)
        if not self.has_export_permission(request):
            actions.pop('export_selected_xlsx', None)
        return actions

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                'export-xlsx/',
                self.admin_site.admin_view(self.export_xlsx_view),
                name='orders_order_export_xlsx',
            ),
        ]
        return custom + urls

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        if self.has_export_permission(request):
            url = reverse('admin:orders_order_export_xlsx')
            query = request.GET.urlencode()
            extra_context['orders_export_url'] = f'{url}?{query}' if query else url
        return super().changelist_view(request, extra_context=extra_context)

    def _xlsx_response(self, request, queryset, source: str):
        queryset = queryset.filter(placed_orders_q()).order_by('-created_at')
        count = queryset.count()
        content = build_orders_workbook(queryset, request=request)
        filename = f"Oyra_архів_замовлень_{timezone.localdate():%Y-%m-%d}.xlsx"
        LogEntry.objects.log_actions(
            user_id=request.user.pk,
            queryset=queryset[:1],
            action_flag=CHANGE,
            change_message=f'Вивантаження замовлень в Excel ({source}): {count} зам.',
            single_object=False,
        ) if count else None
        logger.info(
            'orders xlsx export user=%s source=%s count=%s query=%s',
            request.user.get_username(), source, count, request.GET.urlencode(),
        )
        from urllib.parse import quote
        response = HttpResponse(
            content,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = (
            f"attachment; filename=\"oyra_orders.xlsx\"; filename*=UTF-8''{quote(filename)}"
        )
        return response

    def export_xlsx_view(self, request):
        """Кнопка «Вивантажити в Excel»: усі замовлення за поточними фільтрами списку."""
        if not self.has_export_permission(request):
            raise PermissionDenied
        try:
            changelist = self.get_changelist_instance(request)
        except Exception:
            messages.error(request, 'Не вдалося застосувати фільтри списку.')
            return redirect('admin:orders_order_changelist')
        return self._xlsx_response(request, changelist.get_queryset(request), 'кнопка')

    @admin.action(description='Вивантажити в Excel вибрані замовлення')
    def export_selected_xlsx(self, request, queryset):
        if not self.has_export_permission(request):
            raise PermissionDenied
        return self._xlsx_response(request, queryset, 'вибрані')
