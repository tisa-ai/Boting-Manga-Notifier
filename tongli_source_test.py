#!/usr/bin/env python3
"""Read-only diagnostic for Tong Li's public manga pages. No notifications."""
import html
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser

TARGETS = [
    ("預定出書表", "https://www.tongli.com.tw/Search1.aspx?Page=1"),
    ("出版訊息列表", "https://www.tongli.com.tw/TNews_List.aspx?Type=0&Page=1"),
    ("第6集商品頁", "https://www.tongli.com.tw/BooksDetail.aspx?Bd=DK0002006A"),
]
KEYWORDS = ("魔法少年賈修", "金色のガッシュ", "雷句誠")

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1
        if tag in ("p", "div", "tr", "li", "br", "h1", "h2", "h3", "td"):
            self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1
        if tag in ("p", "div", "tr", "li", "h1", "h2", "h3", "td"):
            self.parts.append("\n")
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

def decode_page(payload, content_type):
    candidates = []
    header_match = re.search(r"charset\s*=\s*([\w-]+)", content_type, re.I)
    meta_match = re.search(rb"charset\s*=\s*['\"]?([\w-]+)", payload[:8192], re.I)
    for value in (header_match.group(1) if header_match else None,
                  meta_match.group(1).decode("ascii", "ignore") if meta_match else None,
                  "utf-8", "big5", "cp950"):
        if value and value.lower() not in [x.lower() for x in candidates]:
            candidates.append(value)
    for encoding in candidates:
        try:
            return payload.decode(encoding), encoding
        except (UnicodeDecodeError, LookupError):
            continue
    return payload.decode("utf-8", errors="replace"), "utf-8 (replacement)"

def inspect(label, url):
    print(f"\n=== {label} ===\nURL: {url}")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; MangaSourceDiagnostic/1.0)",
        "Accept": "text/html,application/xhtml+xml",
    })
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            payload = response.read(2_000_001)
            status = response.status
            final_url = response.url
            content_type = response.headers.get("Content-Type", "")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"讀取失敗: {type(exc).__name__}: {exc}")
        return False
    if len(payload) > 2_000_000:
        print("警告: 頁面超過 2 MB，僅分析前 2 MB")
    text, encoding = decode_page(payload, content_type)
    parser = TextExtractor()
    parser.feed(text)
    plain = html.unescape(" ".join(parser.parts))
    plain = re.sub(r"[\s\u3000]+", " ", plain)
    print(f"HTTP: {status} | 最終網址: {final_url}")
    print(f"內容類型: {content_type} | 解碼: {encoding} | 位元組: {len(payload)}")
    print(f"可見文字長度: {len(plain)}")
    matches = list(re.finditer("|".join(map(re.escape, KEYWORDS)), plain, re.I))
    print(f"目標關鍵字命中: {len(matches)}")
    for match in matches[:8]:
        start, end = max(0, match.start() - 85), min(len(plain), match.end() + 125)
        print("  片段:", plain[start:end])
    if not matches:
        print("  未找到目標關鍵字。這不代表沒有新集數；也可能是列表分頁或動態載入。")
    print("  頁面開頭:", plain[:250])
    return status == 200 and len(plain) > 100

def main():
    print("東立官方網站資料讀取診斷（唯讀，不傳 Telegram，不儲存狀態）")
    outcomes = [inspect(label, url) for label, url in TARGETS]
    print("\n=== 測試總結 ===")
    for (label, _), ok in zip(TARGETS, outcomes):
        print(f"{label}: {'可讀取' if ok else '需排查'}")
    if not all(outcomes):
        print("部分來源無法讀取，請檢查上方 HTTP/錯誤資訊。")
        return 1
    print("三個來源均可讀取；尚未驗證完整分頁、集數判定或上市判定邏輯。")
    return 0

if __name__ == "__main__":
    sys.exit(main())
