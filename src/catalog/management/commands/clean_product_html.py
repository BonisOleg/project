"""Чистить HTML в описах товарів. За замовчуванням — лише показує, що змінить (dry-run)."""
from django.core.management.base import BaseCommand

from src.catalog.models import Product
from src.core.utils.html_clean import (
    clean_product_html,
    description_loss,
    html_to_plain_text,
)


class Command(BaseCommand):
    help = (
        'Короткий опис → простий текст; повний опис → безпечний HTML без порожніх <p>&nbsp;</p>. '
        'Без --apply нічого не записує. З --safe-only чіпає лише товари, де видимий текст, '
        'посилання, фото, списки, жирний і заголовки лишаються без втрат; решту виводить списком.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Записати зміни в БД')
        parser.add_argument('--safe-only', action='store_true',
                            help='Пропускати товари, де щось могло б пропасти (показати причину)')
        parser.add_argument('--limit', type=int, default=0, help='Показати не більше N рядків')

    def handle(self, *args, **options):
        apply, safe_only = options['apply'], options['safe_only']
        changed = excluded = shown = 0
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
            problems = []
            if safe_only:
                if 'short_description' in fields and (
                    html_to_plain_text(product.short_description) != new_short
                ):
                    problems.append('короткий опис: текст відрізняється')
                if 'description' in fields:
                    problems += description_loss(product.description, new_desc)
            label = f'#{product.pk} {product.sku} «{product.name[:60]}»'
            if problems:
                excluded += 1
                self.stdout.write(self.style.WARNING(
                    f'ПРОПУЩЕНО {label}: ' + '; '.join(problems)))
                continue
            changed += 1
            if not options['limit'] or shown < options['limit']:
                shown += 1
                self.stdout.write(
                    f'{label}: ' + ', '.join(
                        f'{name} {len(getattr(product, name))}→{len(value)} симв.'
                        for name, value in fields.items()
                    )
                )
            if apply:
                # update() — без save(), щоб не чіпати updated_at/наявність
                Product.objects.filter(pk=product.pk).update(**fields)
        mode = 'ЗАПИСАНО' if apply else 'DRY-RUN (нічого не записано, додайте --apply)'
        self.stdout.write(self.style.SUCCESS(
            f'{mode}: безпечно змінено — {changed}, пропущено через ризик втрат — {excluded}'))
