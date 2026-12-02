#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tong Li manga source diagnostic V1.1: read-only, no Telegram, no persistent state.
Python 3.11+; standard library only.
"""
import html
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

BASE = 'https://www.tongli.com.tw'
TITLE_PATTERN = re.compile(r'魔法\s*少年\s*賈修\s*(?:II|Ⅱ|2|２)(?!\d)', re.I)
ORIGINAL_PATTERN = re.compile(r'金色のガッシュ\s*!{0,2}\s*2', re.I)
VOLUME_PATTERN = re.compile(r'第\s*(\d+)\s*集|\(\s*(\d+)\s*\)')
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; TongliReadOnlyDiagnostic/1.1)',
           'Accept': 'text/html,application/xhtml+xml'}
PAGE_LIMIT = 5
MAX_BOOKS = 12
MAX_BYTES = 2_000_000

class Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links, self.skip = [], [], 0
        self.current_href = None
        self.link_parts = []
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('script', 'style', 'noscript'):
            self.skip += 1
        if tag == 'a':
            self.current_href = attrs.get('href', '')
            self.link_parts = []
        if tag in ('p', 'div', 'tr', 'li', 'br', 'h1', 'h2', 'h3', 'td'):
            self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript') and self.skip:
            self.skip -= 1
        if tag == 'a' and self.current_href is not None:
            self.links.append((self.current_href, normalize(' '.join(self.link_parts))))
            self.current_href = None
        if tag in ('p', 'div', 'tr', 'li', 'h1', 'h2', 'h3', 'td'):
            self.parts.append('\n')
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)
            if self.current_href is not None:
                self.link_parts.append(data)

def normalize(text):
    return re.sub(r'\s+', ' ', html.unescape(text)).strip()

def fetch(url):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=25) as response:
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('HTML over 2 MB limit')
        ctype = response.headers.get('Content-Type', '')
        status, final = response.status, response.url
    if status != 200:
        raise ValueError(f'HTTP {status}')
    charset = re.search(r'charset\s*=\s*[\'\"]?([\w-]+)', ctype, re.I)
    encodings = [charset.group(1)] if charset else []
    meta = re.search(rb'charset\s*=\s*[\'\"]?([\w-]+)', raw[:8192], re.I)
    if meta:
        encodings.append(meta.group(1).decode('ascii', 'ignore'))
    encodings.extend(['utf-8', 'big5', 'cp950'])
    text = None
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
            break
        except (LookupError, UnicodeDecodeError):
            continue
    if text is None:
        raise ValueError('Unable to decode HTML without replacement')
    parser = Extractor()
    parser.feed(text)
    return normalize(' '.join(parser.parts)), parser.links, final, len(raw)

def is_target(text):
    return bool(TITLE_PATTERN.search(text) or ORIGINAL_PATTERN.search(text))

def excerpts(text, limit=4):
    pattern = re.compile(r'魔法\s*少年\s*賈修|金色のガッシュ', re.I)
    matches = list(pattern.finditer(text))
    for match in matches[:limit]:
        print('    相關文字:', text[max(0, match.start()-75):match.end()+150])
    return len(matches)

def candidate_links(links):
    results = []
    for href, label in links:
        absolute = urllib.parse.urljoin(BASE + '/', href)
        parsed = urllib.parse.urlparse(absolute)
        if parsed.netloc.lower() != 'www.tongli.com.tw':
            continue
        if 'BooksDetail.aspx' in parsed.path and 'Bd=' in parsed.query:
            results.append((absolute, label))
    return results

def list_scan(name, url_template):
    print('\n=== ' + name + ' ===')
    all_candidates = {}
    successful_pages = 0
    for page in range(1, PAGE_LIMIT + 1):
        url = url_template.format(page=page)
        try:
            text, links, final, size = fetch(url)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            print(f'  Page {page}: ERROR {type(exc).__name__}: {exc}')
            continue
        successful_pages += 1
        matches = excerpts(text, 2) if is_target(text) or '賈修' in text else 0
        print(f'  Page {page}: HTTP 200, {size} bytes, {len(text)} chars, target={is_target(text)}, keyword_hits={matches}, book_links={len(candidate_links(links))}')
        for href, label in candidate_links(links):
            if href not in all_candidates:
                all_candidates[href] = label
            if is_target(label):
                print('    TARGET LINK:', label, href)
        # Small delay between requests; avoid hammering publisher's website.
        time.sleep(0.35)
    print(f"  來源讀取結果: {successful_pages}/{PAGE_LIMIT} 頁成功")
    return all_candidates, successful_pages

def book_detail(url, origin):
    try:
        text, links, final, size = fetch(url)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        print(f'  商品頁失敗 ({origin}): {url}: {type(exc).__name__}: {exc}')
        return None
    if not is_target(text):
        return None
    volume = re.search(r'集數\s*[:：]?\s*第\s*(\d+)\s*集', text)
    date = re.search(r'出版日期\s*[:：]?\s*(\d{4}/\d{1,2}/\d{1,2})', text)
    isbn = re.search(r'ISBN\s*[:：]?\s*([\d-]{10,20})', text, re.I)
    title = TITLE_PATTERN.search(text)
    data = {'volume': int(volume.group(1)) if volume else None,
            'date': date.group(1) if date else None,
            'isbn': isbn.group(1) if isbn else None,
            'title': title.group(0) if title else '金色のガッシュ!! 2',
            'url': final, 'origin': origin}
    print('  商品命中:', data)
    return data

def main():
    print('東立資料來源診斷 V1.1 | 唯讀 | 無 Telegram | 無排程 | 無狀態寫入')
    print('範圍：預定出書前5頁、出版訊息前5頁、官方已知第6集及列表中找到的商品連結')
    print('提醒：未找到第7集不等於尚未出版；公告摘要不等於正式上市證明。')
    planned, planned_ok = list_scan('預定出書表', BASE + '/Search1.aspx?Page={page}')
    news, news_ok = list_scan('出版訊息列表', BASE + '/TNews_List.aspx?Type=0&Page={page}')
    print('\n=== 商品資料 ===')
    found = []
    baseline = BASE + '/BooksDetail.aspx?Bd=DK0002006A'
    known = book_detail(baseline, '已知第6集基準')
    if known:
        found.append(known)
    candidates = {**planned, **news}
    # Only follow product links whose anchor mentions the target; do not guess IDs.
    target_urls = [(url, label) for url, label in candidates.items() if is_target(label) and url != baseline]
    print(f'列表中找到商品連結 {len(candidates)} 個，其中目標書名連結 {len(target_urls)} 個')
    for url, label in target_urls[:MAX_BOOKS]:
        result = book_detail(url, '列表連結: ' + label[:60])
        if result:
            found.append(result)
        time.sleep(0.35)
    print('\n=== V1.1 結果摘要 ===')
    print('掃描頁數: 預定出書', PAGE_LIMIT, '/ 出版訊息', PAGE_LIMIT)
    print('商品頁解析成功:', len(found))
    for row in sorted(found, key=lambda x: (x['volume'] or 0, x['url'])):
        print(f"  第{row['volume'] or '?'}集 | 出版日期={row['date'] or '未取得'} | ISBN={row['isbn'] or '未取得'} | {row['url']}")
    volume7 = [row for row in found if row['volume'] == 7]
    if volume7:
        print('第7集: 在已解析商品頁中找到；仍須另外確認預告/上市狀態')
    else:
        print('第7集: 本次有限範圍掃描未確認。不可據此判定尚未出版。')
    print('注意：新聞列表可能僅含標題；後續版本須確認公告全文、搜尋機制及完整分頁。')
    if not known or planned_ok == 0 or news_ok == 0:
        print('診斷未通過：至少一個來源完全無法讀取；請查看上方 HTTP 錯誤。')
        return 1
    if planned_ok < PAGE_LIMIT or news_ok < PAGE_LIMIT:
        print('診斷部分通過：部分分頁讀取失敗。')
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
