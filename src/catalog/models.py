from django.db import models
from django.db.models import Avg, Count, Q
from django.urls import reverse
from slugify import slugify

from src.core.utils.html_clean import clean_product_html, html_to_plain_text

from .category_icons import (
    CATEGORY_ICON_CHOICES,
    DEFAULT_CATEGORY_COLOR,
    SLUG_TO_ICON_KEY,
)


class CategoryQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class Category(models.Model):
    name = models.CharField('Назва', max_length=200)
    slug = models.SlugField('Слаг (URL)', max_length=220, unique=True)
    external_id = models.CharField(
        'ID у вигрузці Siker',
        max_length=32,
        blank=True,
        default='',
        db_index=True,
        help_text='Стабільний id з YML (category id). Потрібен для коректної ієрархії.',
    )
    parent = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.CASCADE,
        related_name='children', verbose_name='Батьківська категорія',
    )
    description = models.TextField('Опис', blank=True)
    image = models.ImageField('Зображення', upload_to='categories/', blank=True)
    icon = models.CharField('Іконка (CSS-клас, застаріле)', max_length=50, blank=True)
    icon_key = models.CharField(
        'Іконка зі списку',
        max_length=30,
        choices=CATEGORY_ICON_CHOICES,
        default='grid',
        blank=True,
        help_text='Одна з 12 готових іконок для категорії.',
    )
    icon_file = models.FileField(
        'Власна іконка',
        upload_to='categories/icons/',
        blank=True,
        help_text='Завантажте SVG, PNG або JPG. Якщо файл є — він замінює іконку зі списку.',
    )
    color = models.CharField(
        'Колір категорії',
        max_length=7,
        default=DEFAULT_CATEGORY_COLOR,
        help_text='Оберіть колір у форматі HEX, наприклад #2453E0.',
    )
    sort_order = models.PositiveIntegerField('Порядок', default=0)
    is_active = models.BooleanField('Активна', default=True)
    FEED_SEASON_WINTER = 'winter'
    FEED_SEASON_SPRING = 'spring_summer'
    FEED_SEASON_ALL = 'all_season'
    FEED_SEASON_CHOICES = [
        ('', 'Як у батьківської'),
        (FEED_SEASON_WINTER, 'Зима'),
        (FEED_SEASON_SPRING, 'Весна-літо'),
        (FEED_SEASON_ALL, 'Всесезон'),
    ]
    feed_season = models.CharField(
        'Сезонність (custom_label_2)',
        max_length=20,
        choices=FEED_SEASON_CHOICES,
        blank=True,
        default='',
        help_text=(
            'Порожнє значення бере сезон батьківської категорії. '
            '«Всесезон» зупиняє спадковість.'
        ),
    )
    meta_title = models.CharField('SEO-заголовок', max_length=255, blank=True)
    meta_description = models.TextField('SEO-опис', blank=True)

    objects = CategoryQuerySet.as_manager()

    class Meta:
        verbose_name = 'Категорія'
        verbose_name_plural = 'Категорії'
        ordering = ['sort_order', 'name']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('catalog:category', kwargs={'slug': self.slug})

    @property
    def is_root(self):
        return self.parent_id is None

    def get_descendant_ids(self):
        ids = [self.pk]
        for child in self.children.filter(is_active=True):
            ids.extend(child.get_descendant_ids())
        return ids

    def resolved_icon_key(self):
        if self.icon_key:
            return self.icon_key
        return SLUG_TO_ICON_KEY.get(self.slug, 'grid')

    def resolved_color(self):
        color = (self.color or '').strip()
        if color.startswith('#') and len(color) in (4, 7):
            return color
        return DEFAULT_CATEGORY_COLOR

    def resolved_card_image(self):
        """
        Фото для превʼю: власне → предки → корінь з тією ж назвою, що має фото.
        (Після імпорту Siker часто лишаються дублікати коренів без image.)
        """
        node = self
        seen: set[int] = set()
        while node is not None and node.pk not in seen:
            seen.add(node.pk)
            if getattr(node.image, 'name', None):
                return node.image
            node = node.parent

        # Корінь-близнюк з фото (напр. sport vs sport-i-vidpochinok)
        names = []
        if self.name:
            names.append(self.name)
        if self.parent_id and self.parent and self.parent.name:
            names.append(self.parent.name)
        for name in names:
            twin = (
                Category.objects.filter(parent__isnull=True, name=name)
                .exclude(pk__in=seen)
                .exclude(image='')
                .exclude(image__isnull=True)
                .order_by('-is_active', 'sort_order')
                .first()
            )
            if twin and getattr(twin.image, 'name', None):
                return twin.image
        return None


class Brand(models.Model):
    name = models.CharField('Назва', max_length=120)
    slug = models.SlugField('Слаг (URL)', max_length=140, unique=True)
    is_active = models.BooleanField('Активний', default=True)

    class Meta:
        verbose_name = 'Бренд'
        verbose_name_plural = 'Бренди'
        ordering = ['name']

    def __str__(self):
        return self.name


class Supplier(models.Model):
    """Постачальник товарів для імпорту прайсів і привʼязки до Product."""

    name = models.CharField('Назва', max_length=200)
    slug = models.SlugField('Слаг (URL)', max_length=220, unique=True)
    code = models.CharField(
        'Код',
        max_length=64,
        blank=True,
        null=True,
        unique=True,
        help_text='Опційний унікальний код постачальника.',
    )
    is_active = models.BooleanField('Активний', default=True)
    created_at = models.DateTimeField('Створено', auto_now_add=True)
    updated_at = models.DateTimeField('Оновлено', auto_now=True)

    class Meta:
        verbose_name = 'Постачальник'
        verbose_name_plural = 'Постачальники'
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.code == '':
            self.code = None
        if not self.slug:
            self.slug = make_slug(self)
        super().save(*args, **kwargs)


class ProductQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)

    def on_storefront(self):
        """Активні товари у видимих (is_active) категоріях."""
        return self.active().filter(category__is_active=True)

    def top_sales(self):
        return self.on_storefront().filter(is_top_sale=True).order_by('-sort_order', '-created_at')

    def new_arrivals(self):
        return self.on_storefront().filter(is_new=True).order_by('-created_at')

    def most_viewed(self):
        return self.on_storefront().order_by('-views_count', '-created_at')

    def on_sale(self):
        return self.on_storefront().filter(old_price__isnull=False, old_price__gt=models.F('price'))

    def with_category(self):
        return self.select_related('category', 'brand', 'supplier').prefetch_related('images')

    def annotate_rating(self):
        return self.annotate(
            avg_rating=Avg('reviews__rating', filter=Q(reviews__is_published=True)),
            review_count=Count('reviews', filter=Q(reviews__is_published=True)),
        )


class Product(models.Model):
    AVAIL_IN_STOCK = 'in_stock'
    AVAIL_OUT = 'out_of_stock'
    AVAIL_EXPECTED = 'expected'
    AVAILABILITY_CHOICES = [
        (AVAIL_IN_STOCK, 'Є в наявності'),
        (AVAIL_OUT, 'Немає в наявності'),
        (AVAIL_EXPECTED, 'Очікується'),
    ]

    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name='products', verbose_name='Категорія',
    )
    brand = models.ForeignKey(
        Brand, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='products', verbose_name='Бренд',
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='products',
        verbose_name='Постачальник',
    )
    name = models.CharField('Назва', max_length=300)
    slug = models.SlugField('Слаг (URL)', max_length=320, unique=True)
    sku = models.CharField('Артикул', max_length=80, unique=True)
    short_description = models.TextField('Короткий опис', blank=True)
    description = models.TextField('Опис', blank=True)
    price = models.DecimalField('Ціна', max_digits=10, decimal_places=2)
    old_price = models.DecimalField('Стара ціна', max_digits=10, decimal_places=2, null=True, blank=True)
    stock_quantity = models.PositiveIntegerField('Залишок', default=0)
    availability = models.CharField(
        'Наявність', max_length=20, choices=AVAILABILITY_CHOICES, default=AVAIL_IN_STOCK,
        help_text=(
            'Якщо змінити вручну, сайт запам’ятає вибір і імпорт його не перезапише '
            '(автоматично ставиться галочка «Наявність вручну»).'
        ),
    )
    availability_manual = models.BooleanField(
        'Наявність вручну',
        default=False,
        help_text=(
            'Увімкнено: статус наявності ставите ви, залишок з імпорту його не змінює. '
            'Вимкніть, щоб статус знову рахувався за залишком.'
        ),
    )
    is_active = models.BooleanField('Активний', default=True)
    is_top_sale = models.BooleanField('Хіт продажу', default=False)
    FEED_PRIORITY_GENERATORS = 'generators'
    FEED_PRIORITY_HIT = 'hit'
    FEED_PRIORITY_STANDARD = 'standard'
    FEED_PRIORITY_CHOICES = [
        ('', 'Авто'),
        (FEED_PRIORITY_GENERATORS, 'Генератори'),
        (FEED_PRIORITY_HIT, 'Хіт'),
        (FEED_PRIORITY_STANDARD, 'Стандарт'),
    ]
    feed_priority = models.CharField(
        'Пріоритет (custom_label_3)',
        max_length=20,
        choices=FEED_PRIORITY_CHOICES,
        blank=True,
        default='',
        help_text=(
            'Порожнє: категорія «Генератори» → Генератори, '
            'інакше галочка «Хіт продажу» → Хіт, інакше Стандарт.'
        ),
    )
    is_new = models.BooleanField('Новинка', default=False)
    is_on_sale = models.BooleanField('Акція', default=False)
    has_video = models.BooleanField('Є відео', default=False)
    requires_prepayment = models.BooleanField('Передоплата 100%', default=False)
    youtube_url = models.URLField('YouTube', blank=True)
    video_url = models.URLField('Відео URL', blank=True)
    views_count = models.PositiveIntegerField('Перегляди', default=0)
    sort_order = models.IntegerField('Порядок', default=0)
    sale_ends_at = models.DateTimeField('Акція до', null=True, blank=True)
    meta_title = models.CharField('SEO-заголовок', max_length=255, blank=True)
    meta_description = models.TextField('SEO-опис', blank=True)
    created_at = models.DateTimeField('Створено', auto_now_add=True)
    updated_at = models.DateTimeField('Оновлено', auto_now=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        verbose_name = 'Товар'
        verbose_name_plural = 'Товари'
        ordering = ['-sort_order', '-created_at']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('catalog:product', kwargs={'slug': self.slug})

    def sync_availability_from_stock(self) -> None:
        """Авто-режим: availability рахується із stock_quantity. Ручний режим не чіпаємо."""
        if self.availability_manual:
            return
        if self.stock_quantity > 0:
            self.availability = self.AVAIL_IN_STOCK
        else:
            self.availability = self.AVAIL_OUT

    def save(self, *args, **kwargs):
        self.sync_availability_from_stock()
        # Опис: короткий — простий текст, повний — безпечний HTML без порожніх <p>
        self.short_description = html_to_plain_text(self.short_description)
        self.description = clean_product_html(self.description)
        super().save(*args, **kwargs)

    @property
    def is_available(self):
        return self.availability == self.AVAIL_IN_STOCK

    @property
    def discount_percent(self):
        if self.old_price and self.old_price > self.price:
            return int((1 - float(self.price) / float(self.old_price)) * 100)
        return 0

    @property
    def main_image(self):
        img = self.images.filter(is_main=True).first()
        if img:
            return img
        return self.images.first()

    def increment_views(self):
        Product.objects.filter(pk=self.pk).update(views_count=models.F('views_count') + 1)


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField('Зображення', upload_to='products/', max_length=255)
    alt_text = models.CharField('Alt-текст', max_length=200, blank=True)
    sort_order = models.PositiveIntegerField('Порядок', default=0)
    is_main = models.BooleanField('Головне', default=False)

    class Meta:
        verbose_name = 'Зображення товару'
        verbose_name_plural = 'Зображення товарів'
        ordering = ['sort_order']


class AttributeGroup(models.Model):
    name = models.CharField('Група', max_length=120)
    sort_order = models.PositiveIntegerField('Порядок', default=0)

    class Meta:
        verbose_name = 'Група характеристик'
        verbose_name_plural = 'Групи характеристик'
        ordering = ['sort_order']

    def __str__(self):
        return self.name


class ProductAttribute(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='attributes')
    group = models.ForeignKey(
        AttributeGroup, on_delete=models.SET_NULL, null=True, blank=True,
    )
    name = models.CharField('Назва', max_length=120)
    value = models.CharField('Значення', max_length=255)
    sort_order = models.PositiveIntegerField('Порядок', default=0)
    show_in_compare = models.BooleanField('У порівнянні', default=True)

    class Meta:
        verbose_name = 'Характеристика'
        verbose_name_plural = 'Характеристики'
        ordering = ['sort_order', 'name']


class CatalogFilter(models.Model):
    """Фільтр каталогу — керується з адмінки (порядок, показ, значення)."""

    TYPE_BRAND = 'brand'
    TYPE_PRICE = 'price'
    TYPE_CATEGORY = 'category'
    TYPE_IN_STOCK = 'in_stock'
    TYPE_ATTRIBUTE = 'attribute'
    TYPE_CHOICES = [
        (TYPE_BRAND, 'Бренд'),
        (TYPE_PRICE, 'Ціна'),
        (TYPE_CATEGORY, 'Вид (категорії)'),
        (TYPE_IN_STOCK, 'Наявність'),
        (TYPE_ATTRIBUTE, 'Характеристика товару'),
    ]

    name = models.CharField('Назва у фільтрі', max_length=120)
    filter_type = models.CharField('Тип фільтра', max_length=20, choices=TYPE_CHOICES)
    attribute_name = models.CharField(
        'Назва характеристики',
        max_length=120,
        blank=True,
        help_text='Для типу «Характеристика товару» вкажіть точну назву атрибута (наприклад: Колір).',
    )
    fallback_values = models.TextField(
        'Значення за замовчуванням',
        blank=True,
        help_text='Кожне значення з нового рядка. Показуються, якщо в товарів ще немає таких атрибутів.',
    )
    sort_order = models.PositiveIntegerField('Порядок показу', default=0)
    is_active = models.BooleanField('Показувати на сайті', default=True)
    open_by_default = models.BooleanField('Розгорнути за замовчуванням', default=False)

    class Meta:
        verbose_name = 'Фільтр каталогу'
        verbose_name_plural = 'Фільтри каталогу'
        ordering = ['sort_order', 'name']

    def __str__(self):
        return self.name

    def fallback_list(self):
        return [
            line.strip()
            for line in (self.fallback_values or '').splitlines()
            if line.strip()
        ]


def make_slug(instance, source_field='name'):
    # Лише ASCII: Django <slug:> = [-a-zA-Z0-9_]+, unicode ламає reverse()/каталог
    base = slugify(getattr(instance, source_field)) or 'item'
    slug = base
    counter = 1
    model = instance.__class__
    while model.objects.filter(slug=slug).exclude(pk=instance.pk).exists():
        slug = f'{base}-{counter}'
        counter += 1
    return slug


class TopSaleProduct(Product):
    class Meta:
        proxy = True
        verbose_name = 'Топ продажу'
        verbose_name_plural = 'Топ продажу'


class NewArrivalProduct(Product):
    class Meta:
        proxy = True
        verbose_name = 'Новинка'
        verbose_name_plural = 'Новинки'


class MostViewedProduct(Product):
    class Meta:
        proxy = True
        verbose_name = 'Топ переглядів'
        verbose_name_plural = 'Топ переглядів'


class OnSaleProduct(Product):
    class Meta:
        proxy = True
        verbose_name = 'Товар на акції'
        verbose_name_plural = 'Товари на акції'
