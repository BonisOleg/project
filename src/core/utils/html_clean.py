"""Очищення HTML-описів товарів (nh3, allowlist) і перетворення в простий текст."""
from __future__ import annotations

import html
import re

import nh3

ALLOWED_TAGS = {
    'p', 'br', 'strong', 'b', 'em', 'i', 'u', 'ul', 'ol', 'li',
    'h2', 'h3', 'h4', 'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
}
ALLOWED_ATTRIBUTES = {'a': {'href'}}
ALLOWED_URL_SCHEMES = {'http', 'https', 'mailto', 'tel'}

_TAG_RE = re.compile(r'<[^>]+>')
_WS_RE = re.compile(r'[\s\u00a0]+')
# Порожні абзаци/заголовки: <p>&nbsp;</p>, <p><br></p>, <h2> </h2>
_EMPTY_BLOCK_RE = re.compile(
    r'<(p|h2|h3|h4|li|strong|b|em|i|u)>(?:\s|&nbsp;|\u00a0|<br\s*/?>)*</\1>',
    re.IGNORECASE,
)


def _unescape_html(text: str) -> str:
    """Якщо HTML збережено екранованим (&lt;p&gt;) — повертає теги назад."""
    for _ in range(3):
        if '&lt;' in text or '&amp;lt;' in text:
            text = html.unescape(text)
        else:
            break
    return text


def clean_product_html(raw: str | None) -> str:
    """Безпечний HTML для опису: allowlist тегів, без порожніх <p>&nbsp;</p>."""
    text = _unescape_html((raw or '').strip())
    if not text:
        return ''
    cleaned = nh3.clean(
        text,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
        link_rel='noopener noreferrer nofollow',
    )
    # Кілька проходів: вкладені порожні теги (<p><strong> </strong></p>)
    for _ in range(3):
        new = _EMPTY_BLOCK_RE.sub('', cleaned)
        if new == cleaned:
            break
        cleaned = new
    return cleaned.strip()


def html_to_plain_text(raw: str | None, max_len: int | None = None) -> str:
    """Простий текст без тегів і &nbsp; (для короткого опису, мета-тегів)."""
    text = _unescape_html((raw or '').strip())
    text = _TAG_RE.sub(' ', text)
    text = html.unescape(text)
    text = _WS_RE.sub(' ', text).strip()
    if max_len and len(text) > max_len:
        text = text[: max_len - 1].rstrip() + '…'
    return text
