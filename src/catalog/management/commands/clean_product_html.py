"""Чистить HTML в описах товарів. За замовчуванням — лише показує, що змінить (dry-run)."""
from django.core.management.base import BaseCommand

from src.catalog.models import Product
from src.core.utils.html_clean import clean_product_html, html_to_plain_text


class Command(BaseCommand):
    help = (
        'Короткий опис → простий текст; повний опис → безпечний HTML без порожніх <p>&nbsp;</p>. '
        'Без --apply нічого не записує, лише друкує список змін.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Записати зміни в БД')
        parser.add_argument('--limit', type=int, default=0, help='Показати не більше N рядків')

    def handle(self, *args, **options):
        apply = options['apply']
        changed = 0
        shown = 0
        for product in Product.objects.order_by('pk').iterator():
            new_short = html_to_plain_text(product.short_description)
            new_desc = clean_product_html(product.description)
            fields = {}
            if new_short != product.short_description:
                fields['short_description'] = new_short
            if new_desc != product.description:
                fields['description'] = new_desc
            if not fields:
                continue
            changed += 1
            if not options['limit'] or shown < options['limit']:
                shown += 1
                self.stdout.write(
                    f'#{product.pk} {product.sku} «{product.name[:60]}»: '
                    + ', '.join(
                        f'{name} {len(getattr(product, name))}→{len(value)} симв.'
                        for name, value in fields.items()
                    )
                )
            if apply:
                # update() — без save(), щоб не чіпати updated_at/наявність
                Product.objects.filter(pk=product.pk).update(**fields)
        mode = 'ЗАПИСАНО' if apply else 'DRY-RUN (нічого не записано, додайте --apply)'
        self.stdout.write(self.style.SUCCESS(f'{mode}: товарів зі змінами — {changed}'))
