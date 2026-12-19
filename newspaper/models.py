import re

import pytils.translit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils.text import slugify


class NewspaperSettings(models.Model):
    """Глобальные настройки газеты (одна запись). Название издания редакторы
    могут менять прямо в конструкторе — оно подшается в шапку-мачту
    электронной версии газеты на сайте."""

    publication_name = models.CharField(
        max_length=200,
        default="Газета мечети Джамиг",
        verbose_name="Название газеты",
        help_text="Выводится крупно в шапке-мачте каждого номера.",
    )
    tagline = models.CharField(
        max_length=300,
        blank=True,
        default="Весть мечети Джамиг",
        verbose_name="Девиз / подзаголовок",
        help_text="Небольшая строка под названием газеты (необязательно).",
    )
    address = models.CharField(
        max_length=300,
        blank=True,
        verbose_name="Адрес и контакты",
        help_text="Например: г. Казань, ул. ..., тел. ... — выводится в выходных данных номера.",
    )
    founder = models.CharField(
        max_length=300,
        blank=True,
        verbose_name="Учредитель",
        help_text="Например: Местная религиозная организация «Мечеть Джамиг».",
    )

    class Meta:
        verbose_name = "Настройки газеты"
        verbose_name_plural = "Настройки газеты"

    def save(self, *args, **kwargs):
        """Храним ровно одну запись настроек (pk всегда = 1)."""
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return self.publication_name


class NewspaperIssue(models.Model):
    """Выпуск газеты мечети (электронная версия)"""

    STATUS_CHOICES = (
        ("draft", "Черновик"),
        ("published", "Опубликовано"),
        ("archived", "В архиве"),
    )

    title = models.CharField(
        max_length=200,
        verbose_name="Тема номера",
        help_text="Краткое название этого выпуска (например: «Рамадан 1447»).",
    )
    slug = models.SlugField(
        max_length=220, unique=True, blank=True, verbose_name="URL-адрес"
    )
    number = models.CharField(
        max_length=20, verbose_name="Номер выпуска", help_text="Например: 12 (254)"
    )
    issue_date = models.DateField(verbose_name="Дата выпуска")
    cover_image = models.ImageField(
        upload_to="newspaper/covers/%Y/%m/",
        blank=True,
        verbose_name="Обложка выпуска",
    )
    description = models.TextField(
        blank=True, verbose_name="Анонс", help_text="Краткое описание для главной страницы"
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="draft", verbose_name="Статус"
    )
    editor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="edited_issues",
        verbose_name="Редактор",
    )
    views_count = models.PositiveIntegerField(
        default=0, verbose_name="Количество просмотров"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата обновления")
    published_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Дата публикации"
    )

    class Meta:
        verbose_name = "Выпуск газеты"
        verbose_name_plural = "Выпуски газеты"
        ordering = ("-issue_date", "-created_at")

    def save(self, *args, **kwargs):
        """Генерирует slug из названия и номера выпуска, проставляет дату публикации."""
        if not self.slug:
            base = pytils.translit.slugify(f"{self.title} {self.number}")
            self.slug = slugify(base) or base
        if not self.slug:
            from django.utils.crypto import get_random_string

            self.slug = f"vypusk-{get_random_string(6)}"
        if self.status == "published" and not self.published_at:
            from django.utils import timezone

            self.published_at = timezone.now()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        """Возвращает абсолютный URL страницы выпуска."""
        return reverse("newspaper_issue_detail", kwargs={"slug": self.slug})

    # ---------- АВТОМАТИЧЕСКИЙ АНОНС (по первой полосе) ----------

    @property
    def front_page_blocks(self):
        """Блоки, помеченные как «первая полоса» (или первые по порядку)."""
        blocks = [
            b
            for b in self.blocks.all()  # related_name динамический для Pylance
            if not (b.block_type == "ad" and not b.ad_paid)
        ]
        front = [b for b in blocks if b.is_front_page]
        return front or blocks[:1]

    @property
    def announce_image(self):
        """Главное фото анонса: обложка, иначе первое фото первой полосы."""
        if self.cover_image:
            return self.cover_image
        for block in self.front_page_blocks:
            if block.photo:
                return block.photo
            gallery = block.get_gallery_images()
            if gallery:
                return gallery[0]
        return None

    @property
    def announce_headline(self):
        """Главный заголовок анонса: первая полоса, самый крупный материал."""
        lead = None
        for block in self.front_page_blocks:
            if not block.title:
                continue
            if lead is None or block.size_weight > lead.size_weight:
                lead = block
        if lead is not None:
            return lead.title
        return self.title

    @property
    def announce_text(self):
        """Текст анонса: явное поле description, иначе лид первой полосы."""
        if self.description:
            return self.description
        for block in self.front_page_blocks:
            if block.subtitle:
                return block.subtitle
        for block in self.front_page_blocks:
            plain = block.get_lead_paragraph()
            if plain:
                return plain
        return ""

    # ---------- ВЫХОДНЫЕ ДАННЫЕ (электронная версия) ----------

    @property
    def publication_name(self):
        """Название газеты из общих настроек (редактируется редакторами)."""
        try:
            return NewspaperSettings.load().publication_name
        except Exception:
            return "Газета мечети Джамиг"

    def colophon_lines(self):
        """Выходные данные номера — выводятся в подвале электронной версии."""
        lines = [f"«{self.publication_name}»"]
        if self.founder_from_settings:
            lines.append(f"Учредитель: {self.founder_from_settings}")
        editor_name = self.editor.get_full_name() if self.editor else ""
        if editor_name:
            lines.append(f"Редактор: {editor_name}")
        if self.address_from_settings:
            lines.append(self.address_from_settings)
        lines.append(f"№ {self.number} от {self.issue_date.strftime('%d.%m.%Y')}")
        return lines

    @property
    def founder_from_settings(self):
        try:
            return NewspaperSettings.load().founder
        except Exception:
            return ""

    @property
    def address_from_settings(self):
        try:
            return NewspaperSettings.load().address
        except Exception:
            return ""

    def __str__(self):
        """Строковое представление выпуска: номер и название."""
        return f"{self.number} — {self.title}"


BLOCK_TYPES = (
    ("article", "Статья"),
    ("interview", "Интервью"),
    ("news", "Заметка"),
    ("photo", "Фоторепортаж"),
    ("announcement", "Объявление"),
    ("ad", "Реклама"),
)

BLOCK_SIZES = (
    ("lead", "Главная (первый экран, крупный шрифт)"),
    ("large", "Крупная статья"),
    ("normal", "Обычная"),
    ("small", "Заметка в колонку"),
)


def validate_image_format(image):
    """Проверяет, что загруженный файл является изображением."""
    from PIL import Image

    try:
        image.seek(0)
        Image.open(image).verify()
    except Exception:
        raise ValidationError(
            "Файл не является изображением. Поддерживаются JPG, PNG, WEBP."
        )
    finally:
        image.seek(0)


class NewspaperBlock(models.Model):
    """Блок (материал) выпуска газеты: заголовок, текст, фото.

    Из блоков конструктора собирается классическая газетная вёрстка:
    заголовок, подзаголовок, автор, главное фото с подписью, галерея,
    текст с выделенными секциями и цитатами.
    """

    title = models.CharField(max_length=250, verbose_name="Заголовок")
    subtitle = models.CharField(
        max_length=350, blank=True, verbose_name="Подзаголовок"
    )
    block_type = models.CharField(
        max_length=20, choices=BLOCK_TYPES, default="article", verbose_name="Тип блока"
    )
    size = models.CharField(
        max_length=10,
        choices=BLOCK_SIZES,
        default="normal",
        verbose_name="Размер в вёрстке",
    )
    content = models.TextField(
        blank=True,
        verbose_name="Текст",
        help_text=(
            "Абзацы — с новой строки. Дополнительные возможности разметки:\n"
            "## Заголовок секции — крупный подзаголовок внутри материала;\n"
            "### Подзаголовок — обычный подзаголовок секции;\n"
            "> Текст — врезка-цитата; --- — разделительная линия."
        ),
    )
    author_name = models.CharField(
        max_length=150, blank=True, verbose_name="Автор материала"
    )
    photo = models.ImageField(
        upload_to="newspaper/blocks/%Y/%m/",
        blank=True,
        verbose_name="Главное фото",
        validators=[validate_image_format],
    )
    photo_caption = models.CharField(
        max_length=300, blank=True, verbose_name="Подпись к фото"
    )
    PHOTO_WIDTH_CHOICES = (
        ("full", "На всю колонку"),
        ("half", "Половина колонки (текст обтекает)"),
        ("third", "Треть колонки (текст обтекает)"),
    )
    photo_width = models.CharField(
        max_length=10,
        choices=PHOTO_WIDTH_CHOICES,
        default="full",
        verbose_name="Ширина фото",
        help_text=(
            "Если выбрать «половину» или «треть» — текст будет обтекать фото, "
            "как в классической газетной колонке."
        ),
    )
    gallery = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Галерея фотографий",
        help_text="Список [{'image': path, 'caption': подпись}] — заполняется в конструкторе.",
    )
    is_front_page = models.BooleanField(
        default=False,
        verbose_name="Первая полоса",
        help_text="Материал участвует в формировании анонса на главной странице.",
    )

    # ---------- РЕКЛАМА ----------
    advertiser_name = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Рекламодатель",
        help_text="Название организации или ФИО (для рекламных материалов).",
    )
    advertiser_contact = models.CharField(
        max_length=300,
        blank=True,
        verbose_name="Контакты рекламодателя",
        help_text="Телефон, адрес, сайт — выводятся под объявлением.",
    )
    ad_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Стоимость размещения, ₽",
    )
    ad_paid = models.BooleanField(
        default=False,
        verbose_name="Оплачено",
        help_text="Отметьте, когда реклама оплачена — неоплаченные объявления не публикуются.",
    )
    ad_discount = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Скидка, %",
    )
    ad_volume = models.CharField(
        max_length=50,
        blank=True,
        verbose_name="Объём объявления",
        help_text="Например: 1/8 полосы, 1/4 полосы, строка.",
    )

    issue = models.ForeignKey(
        NewspaperIssue,
        on_delete=models.CASCADE,
        related_name="blocks",
        verbose_name="Выпуск",
    )
    order = models.PositiveIntegerField(
        default=0, verbose_name="Порядок (полоса)"
    )

    class Meta:
        verbose_name = "Блок газеты"
        verbose_name_plural = "Блоки газеты"
        ordering = ("order", "id")

    @property
    def size_weight(self):
        """Вес размера блока (для выбора главного заголовка анонса)."""
        weights = {"lead": 3, "large": 2, "normal": 1, "small": 0}
        return weights.get(self.size, 1)

    def save(self, *args, **kwargs):
        """Если порядок не задан — ставит блок в конец выпуска."""
        if not self.order:
            last = (
                NewspaperBlock.objects.filter(issue=self.issue)
                .order_by("-order")
                .values_list("order", flat=True)
                .first()
            )
            self.order = (last or 0) + 1
        super().save(*args, **kwargs)

    # ---------- ФОТО ----------

    def get_gallery_images(self):
        """Возвращает список {'url', 'caption'} дополнительных фото блока."""
        items = []
        raw = self.gallery or []
        if isinstance(raw, dict):  # защита от неверного формата
            raw = raw.get("images", [])
        for item in raw:
            if not isinstance(item, dict):
                continue
            path = item.get("image") or item.get("url")
            if not path:
                continue
            url = path if str(path).startswith(("http://", "https://", "/media/")) else f"/media/{path}"
            items.append({"url": url, "caption": item.get("caption", "")})
        return items

    # ---------- РАЗМЕТКА ТЕКСТА ----------

    _HTML_TAG_RE = re.compile(r"<[^>]+>")

    def get_content_html(self):
        """Возвращает текст блока в виде HTML-абзацев с газетной разметкой.

        Поддерживается безопасная inline-разметка (<b>, <i>, <strong>, <em>,
        <a href>, <u>) и блочные маркеры: ## / ### (секции), > (цитата),
        --- (разделитель).
        """
        if not self.content:
            return ""
        allowed_tags = {
            "b", "i", "strong", "em", "u", "s", "span", "br", "a",
            "h2", "h3", "blockquote", "p", "hr", "ul", "ol", "li",
        }
        cleaned = self._strip_unsafe_tags(self.content, allowed_tags)
        # Пустые строки-маркеры ("### " / "> ") после strip() превращаются в
        # "###"/">" — считаем их обычным текстом, а не заголовком/цитатой.
        parts = []
        for line in cleaned.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.startswith("### "):
                parts.append(f"<h4 class='news-section-sub'>{line[4:]}</h4>")
            elif line.startswith("## "):
                parts.append(f"<h3 class='news-section-title'>{line[3:]}</h3>")
            elif line.startswith("# "):
                parts.append(f"<h3 class='news-section-title'>{line[2:]}</h3>")
            elif line.startswith("> "):
                parts.append(f"<blockquote class='news-quote'>{line[2:]}</blockquote>")
            elif set(line) <= {"-", "—", "*"} and len(line) >= 3:
                parts.append("<hr class='news-rule'>")
            else:
                parts.append(f"<p>{line}</p>")
        return "".join(parts)

    @classmethod
    def _strip_unsafe_tags(cls, text, allowed_tags):
        """Удаляет теги, не входящие в белый список, и опасные атрибуты."""
        text = re.sub(r"(?i)<\s*(script|style|iframe|object|embed)[^>]*>.*?<\s*/\s*\1\s*>", "", text, flags=re.S)

        def replace_tag(match):
            closing = match.group(1) == "/"
            tag = match.group(2).lower()
            attrs = match.group(3) or ""
            if tag not in allowed_tags:
                return ""
            if tag == "a":
                href_match = re.search(r"(?i)href\s*=\s*[\"']?([^\"'\s>]+)", attrs)
                href = href_match.group(1) if href_match else ""
                if href.startswith(("http://", "https://", "/", "mailto:")):
                    return f'<a href="{href}" target="_blank" rel="noopener noreferrer">' + ("" if closing else "")
                return ""
            return f"</{tag}>" if closing else f"<{tag}>"

        return re.sub(r"<\s*(/?)\s*([a-zA-Z0-9]+)((?:\s+[^<>]*)?)/?>", replace_tag, text)

    def get_lead_paragraph(self, max_length=220):
        """Возвращает первый текстовый абзац блока plain-текстом (для анонса)."""
        for line in (self.content or "").split("\n"):
            line = line.strip()
            if not line or set(line) <= {"-", "—", "*"}:
                continue
            if line.startswith(("#", ">")):
                continue
            plain = re.sub(r"<[^>]+>", "", line).strip()
            if len(plain) > max_length:
                plain = plain[:max_length].rsplit(" ", 1)[0] + "…"
            return plain
        return ""

    @property
    def is_ad(self):
        """Материал является рекламным объявлением."""
        return self.block_type == "ad"

    @property
    def ad_final_price(self):
        """Итоговая стоимость рекламы со скидкой (для учёта в конструкторе)."""
        if self.ad_price is None:
            return None
        if self.ad_discount:
            return self.ad_price * (100 - self.ad_discount) / 100
        return self.ad_price

    def __str__(self):
        """Строковое представление блока: его заголовок."""
        return self.title