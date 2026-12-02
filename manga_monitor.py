#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Boting manga monitor V2.2 production. Real read-only scan + isolated simulated state tests.
No external dependencies. Real alerts only on sufficiently evidenced official items.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

BASE = 'https://www.tongli.com.tw'
TITLE = re.compile(r'魔法\s*少年\s*賈修\s*(?:II|Ⅱ|２|2)(?!\d)', re.I)
VOLUME = re.compile(r'第\s*(\d+)\s*集|\(\s*(\d+)\s*\)')
DATE = re.compile(r'(20\d\d)[/.-](\d{1,2})[/.-](\d{1,2})')
BASELINE = 6
STATE_FILE = Path('manga_state.json')
# This file must be committed after a successful live run.
SCAN_PAGES = 5

class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]; self.links=[]; self.href=None; self.link_text=[]; self.skip=0
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag in ('script','style','noscript'): self.skip+=1
        if tag=='a': self.href=a.get('href',''); self.link_text=[]
        if tag in ('br','p','div','li','tr','td','h1','h2','h3'): self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','noscript') and self.skip: self.skip-=1
        if tag=='a' and self.href is not None:
            self.links.append((self.href, norm(' '.join(self.link_text))))
            self.href=None
        if tag in ('p','div','li','tr','td','h1','h2','h3'): self.parts.append('\n')
    def handle_data(self,data):
        if not self.skip:
            self.parts.append(data)
            if self.href is not None: self.link_text.append(data)

def norm(s): return re.sub(r'\s+',' ',html.unescape(s)).strip()
def fetch(url):
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; BotingMangaMonitor/2.0)'})
    with urllib.request.urlopen(req,timeout=25) as r:
        if r.status!=200: raise ValueError('HTTP '+str(r.status))
        raw=r.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('Response too large')
        charset=r.headers.get_content_charset() or 'utf-8'
    try: text=raw.decode(charset)
    except (LookupError,UnicodeDecodeError): text=raw.decode('utf-8')
    p=Parser(); p.feed(text)
    return norm(' '.join(p.parts)),p.links

def valid_title(s): return bool(TITLE.search(s))
def volume(s):
    m=VOLUME.search(s)
    return int(next(g for g in m.groups() if g)) if m else None

def canonical_date(s):
    m=DATE.search(s)
    if not m: return None
    try: return dt.date(*map(int,m.groups())).isoformat()
    except ValueError: return None

def item(vol,stage,date,source,detail=''):
    return {'volume':vol,'stage':stage,'date':date,'source':source,'detail':detail}

def parse_book(url):
    text,_=fetch(url)
    if not valid_title(text): return None
    m=re.search(r'集數\s*[:：]?\s*第\s*(\d+)\s*集',text)
    vol=int(m.group(1)) if m else None
    if not vol or vol<=BASELINE: return None
    d=re.search(r'出版日期\s*[:：]?\s*(20\d\d[/.-]\d{1,2}[/.-]\d{1,2})',text)
    date=canonical_date(d.group(1)) if d else None
    # Book page is evidence of a listing and date, NOT confirmation of release.
    return item(vol,'date' if date else 'preview',date,url,'官方商品頁')

def discover():
    """Conservative discovery: scan official visible lists, then linked book pages.
    Announcement headlines are NOT release proof; inspect detail pages for an explicit
    release marker and target volume. Missing a listing is not proof of no publication.
    """
    candidates=[]; errors=[]; book_urls=set(); news_urls=set(); diagnostics=[]
    for name,template,pages in [
        ('planned',BASE+'/Search1.aspx?Page={}',SCAN_PAGES),
        ('news',BASE+'/TNews_List.aspx?Type=0&Page={}',SCAN_PAGES)]:
        for page in range(1,pages+1):
            url=template.format(page)
            try: text,links=fetch(url)
            except Exception as e:
                errors.append(f'{name} page {page}: {type(e).__name__}: {e}'); continue
            diagnostics.append(f'{name} page {page}: {len(text)} visible characters, {len(links)} links')
            # Only accept a match in a short local context containing title and volume.
            for m in TITLE.finditer(text):
                snippet=text[max(0,m.start()-60):m.end()+90]
                vol=volume(snippet)
                if vol and vol>BASELINE:
                    candidates.append(item(vol,'preview',None,url,'官方列表出現書名與集數（尚待確認）'))
            for href,label in links:
                u=urllib.parse.urljoin(BASE+'/',href)
                p=urllib.parse.urlsplit(u)
                if p.hostname!='www.tongli.com.tw': continue
                if 'BooksDetail.aspx' in p.path and 'Bd=' in p.query and valid_title(label):
                    book_urls.add(u)
                if name=='news' and ('TNews' in p.path or 'News' in p.path) and 'List' not in p.path:
                    news_urls.add(u)
    for url in sorted(book_urls)[:20]:
        try:
            entry=parse_book(url)
            if entry: candidates.append(entry)
        except Exception as e: errors.append(f'book {url}: {type(e).__name__}: {e}')
    # Inspect news details; require both a dated '出書' marker and the title+volume.
    for url in sorted(news_urls)[:30]:
        try: text,_=fetch(url)
        except Exception as e:
            errors.append(f'news {url}: {type(e).__name__}: {e}'); continue
        if not re.search(r'出書',text): continue
        for m in TITLE.finditer(text):
            snippet=text[max(0,m.start()-60):m.end()+65]
            vol=volume(snippet)
            if vol and vol>BASELINE:
                d=canonical_date(text[:250])
                if d and d<=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat():
                    candidates.append(item(vol,'released',d,url,'官方出書公告全文'))
    return candidates,errors,diagnostics

def default_state(): return {'version':2,'sent':{}}
def load_state(path):
    if not path.exists(): return default_state()
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or not isinstance(data.get('sent'),dict): raise ValueError('Invalid state file')
    return data

def event_key(entry):
    # date updates get a new notification, release and preview once per volume.
    return f"{entry['volume']}:{entry['stage']}:{entry['date'] if entry['stage']=='date' else ''}"

def merge_candidates(entries):
    # Higher-confidence stages suppress generic preview for the same volume in same run.
    stages={'preview':0,'date':1,'released':2}
    chosen={}
    for e in entries:
        if not isinstance(e.get('volume'),int) or e['volume']<=BASELINE: continue
        if e.get('stage') not in stages: continue
        k=event_key(e)
        if k not in chosen or len(e.get('detail',''))>len(chosen[k].get('detail','')): chosen[k]=e
    volumes_with_detail={e['volume'] for e in chosen.values() if e['stage']!='preview'}
    return sorted((e for e in chosen.values() if not(e['stage']=='preview' and e['volume'] in volumes_with_detail)),key=lambda x:(x['volume'],stages[x['stage']],x.get('date') or ''))

def message(e):
    titles={'preview':'📢 新集數預告','date':'📅 發售日期資訊','released':'🎉 正式出書公告'}
    return (f"{titles[e['stage']]}\n魔法少年賈修 II（東立中文版） 第{e['volume']}集\n"
            + (f"日期：{e['date']}\n" if e.get('date') else '日期：尚未確認\n')
            +f"來源：{e['source']}\n備註：{e.get('detail','')}")

def send_telegram(text):
    token=os.environ.get('TELEGRAM_BOT_TOKEN'); chat=os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat: raise RuntimeError('Missing Telegram secrets')
    url=f'https://api.telegram.org/bot{token}/sendMessage'
    data=urllib.parse.urlencode({'chat_id':chat,'text':text}).encode()
    with urllib.request.urlopen(urllib.request.Request(url,data=data,method='POST'),timeout=25) as r:
        result=json.load(r)
    if not result.get('ok'): raise RuntimeError('Telegram rejected message')

def process(entries,state,notify=False):
    sent=state['sent']; fresh=[]
    for e in merge_candidates(entries):
        k=event_key(e)
        if k in sent: continue
        text=message(e)
        if notify: send_telegram(text)
        print(('SENT ' if notify else 'WOULD SEND ')+k+' '+text.replace('\n',' | '))
        sent[k]={'source':e['source'],'recorded_at':dt.datetime.now(dt.timezone.utc).isoformat()}
        fresh.append(k)
    return fresh

def simulation(notify=False):
    # Isolated in-memory state. Never reads/writes real manga_state.json.
    state=default_state(); url=BASE+'/BooksDetail.aspx?Bd=EXAMPLE'
    scenarios=[
        ('首次預告',[item(7,'preview',None,url,'模擬資料')],1),
        ('重複預告',[item(7,'preview',None,url,'模擬資料')],0),
        ('日期公布',[item(7,'date','2027-01-15',url,'模擬資料')],1),
        ('重複日期',[item(7,'date','2027-01-15',url,'模擬資料')],0),
        ('日期異動',[item(7,'date','2027-01-22',url,'模擬資料')],1),
        ('正式上市',[item(7,'released','2027-01-22',url,'模擬資料')],1),
        ('重複上市',[item(7,'released','2027-01-22',url,'模擬資料')],0),
        ('下一集',[item(8,'preview',None,url,'模擬資料')],1),
        ('無更新',[],0),
    ]
    print('SIMULATION: all events are SYNTHETIC; no real publication claims.')
    for label,entries,expected in scenarios:
        got=len(process(entries,state,notify=notify))
        print(f'{label}: {got} new, expected {expected}')
        assert got==expected,(label,got,expected)
    print('PASS: all 9 simulation scenarios; real state unchanged')

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--mode',choices=['simulate','scan','live'],default='simulate')
    ap.add_argument('--notify-simulation',action='store_true',help='Send clearly labeled simulated Telegram messages')
    args=ap.parse_args()
    if args.mode=='simulate':
        if args.notify_simulation:
            original=send_telegram
            def labeled(text): original('🧪【模擬測試，非真實出版消息】\n'+text)
            globals()['send_telegram']=labeled
        simulation(notify=args.notify_simulation)
        return
    entries,errors,diagnostics=discover()
    for line in diagnostics: print('SCAN:',line)
    print(f'官方來源候選事件: {len(entries)}; 讀取錯誤: {len(errors)}')
    for e in errors: print('ERROR:',e)
    if errors:
        print('部分來源失敗，禁止本次正式發送以免資訊不完整。')
        if args.mode=='live': sys.exit(1)
    if args.mode=='scan':
        for e in merge_candidates(entries): print('CANDIDATE:',json.dumps(e,ensure_ascii=False))
        print('Scan-only: no Telegram, no state changes')
        return
    if os.environ.get('ALLOW_LIVE_NOTIFICATIONS') != 'YES':
        sys.exit('安全限制：live 需要 ALLOW_LIVE_NOTIFICATIONS=YES；測試版不會自動發送真實通知')
    if not STATE_FILE.exists():
        sys.exit('缺少已提交的 manga_state.json，禁止 live 以避免重複通知')
    state=load_state(STATE_FILE)
    # Write state after each successful notification so partial failures are recoverable.
    fresh=[]
    for entry in merge_candidates(entries):
        key=event_key(entry)
        if key in state['sent']:
            continue
        send_telegram(message(entry))
        print('SENT:',key,entry['source'])
        state['sent'][key]={'source':entry['source'],'recorded_at':dt.datetime.now(dt.timezone.utc).isoformat()}
        STATE_FILE.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        fresh.append(key)
    print(f'Live complete: {len(fresh)} new notifications; commit manga_state.json to persist state')

if __name__=='__main__': main()
