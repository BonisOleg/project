"""Очищення HTML-описів товарів (nh3, allowlist) і перетворення в простий текст."""
from __future__ import annotations

import html
import re

import nh3

ALLOWED_TAGS = {
    'p', 'br', 'strong', 'b', 'em', 'i', 'u', 'ul', 'ol', 'li',
    'h2', 'h3', 'h4', 'a', 'img', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
}
ALLOWED_ATTRIBUTES = {'a': {'href'}, 'img': {'src', 'alt', 'width', 'height'}}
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


_DIV_CLOSE_RE = re.compile(r'</div\s*>', re.IGNORECASE)
_DIV_MARK = '\u2039\u2039BR\u203a\u203a'
_DIV_MARK_RE = re.compile(r'(?:\s*' + re.escape(_DIV_MARK) + r')+')
_BLOCK_START = r'(?:<(?:p|ul|ol|li|h[2-4]|table|tr|td|th)\b)'
_BLOCK_END = r'(?:</(?:p|ul|ol|li|h[2-4]|table|tr|td|th)>)'
_BROKEN_TAG_RE = re.compile(r'(</?[a-zA-Z][a-zA-Z0-9]*)(?=<)')
_H1_OPEN_RE = re.compile(r'<h1(?=[\s>/])', re.IGNORECASE)
_H1_CLOSE_RE = re.compile(r'</h1\s*>', re.IGNORECASE)


def clean_product_html(raw: str | None) -> str:
    """Безпечний HTML для опису: allowlist тегів, без порожніх <p>&nbsp;</p>.

    <h1> в описі стає <h2> (на сторінці товару вже є свій h1), заголовок не губиться.
    """
    text = _unescape_html((raw or '').strip())
    if not text:
        return ''
    # Зламані теги з вигрузок: «</p<p>» → «</p><p>» (інакше абзаци склеюються)
    text = _BROKEN_TAG_RE.sub(r'\1>', text)
    text = _H1_CLOSE_RE.sub('</h2>', _H1_OPEN_RE.sub('<h2', text))
    # Закриття <div> — це межа блоку: без пробілу слова злипаються («…відновленнюХарактеристики»)
    text = _DIV_CLOSE_RE.sub(_DIV_MARK, text)
    cleaned = nh3.clean(
        text,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
        link_rel='noopener noreferrer nofollow',
    )
    # Межа колишнього <div>: <br> між рядками тексту, нічого — біля абзаців/списків
    cleaned = re.sub(
        r'(' + _BLOCK_END + r'\s*)?((?:\s*' + re.escape(_DIV_MARK) + r')+)(\s*' + _BLOCK_START + r')?',
        lambda m: (m.group(1) or '') + ('' if (m.group(1) or m.group(3)) else '<br>') + (m.group(3) or ''),
        cleaned,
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


_COUNTED_TAGS = ('a', 'img', 'ul', 'ol', 'li', 'h2', 'h3', 'h4', 'table', 'tr', 'td', 'th')
_GROUPS = {'strong': ('strong', 'b'), 'em': ('em', 'i')}
_OPEN_TAG_RE = re.compile(r'<\s*([a-zA-Z0-9]+)\b[^>]*>')
_HREF_RE = re.compile(r'<\s*a\b[^>]*\bhref\s*=\s*["\']([^"\']*)["\']', re.IGNORECASE)


def _tag_profile(html_text: str) -> dict:
    counts: dict[str, int] = {}
    for name in _OPEN_TAG_RE.findall(html_text):
        counts[name.lower()] = counts.get(name.lower(), 0) + 1
    profile = {t: counts.get(t, 0) for t in _COUNTED_TAGS}
    for key, names in _GROUPS.items():
        profile[key] = sum(counts.get(n, 0) for n in names)
    profile['hrefs'] = sorted(_HREF_RE.findall(html_text))
    return profile


def description_loss(old_raw: str | None, new_html: str) -> list[str]:
    """Що саме пропало б при заміні old → new. Порожній список = безпечно."""
    problems: list[str] = []
    old_text = html_to_plain_text(old_raw)
    new_text = html_to_plain_text(new_html)
    if old_text != new_text:
        problems.append('видимий текст відрізняється')
    old_norm = _H1_CLOSE_RE.sub('</h2>', _H1_OPEN_RE.sub('<h2', _unescape_html(old_raw or '')))
    old_p, new_p = _tag_profile(old_norm), _tag_profile(new_html)
    for key, old_val in old_p.items():
        if key in _GROUPS and new_p[key] >= old_val:
            continue  # парсер міг розділити <strong> навколо абзаців: жирного не менше
        if old_val != new_p[key]:
            problems.append(f'{key}: {old_val if key != "hrefs" else len(old_val)}→'
                            f'{new_p[key] if key != "hrefs" else len(new_p[key])}')
    return problems
