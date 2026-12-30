#!/usr/bin/env python3
"""My Daily Dashboard V4.2 — category-aware Google News RSS backend."""
import json, os, threading, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parent
PORT = int(os.getenv('PORT', '8000'))
TTL = 5 * 60
CACHE = {}
LOCK = threading.Lock()
QUERIES = {
    'uae': ('أخبار الإمارات دبي أبوظبي', 'UAE Dubai Abu Dhabi latest news'),
    'world': ('أخبار العالم الدولية', 'world international breaking news'),
    'economy': ('أخبار الاقتصاد والأسواق والمال', 'economy business financial markets news'),
    'tech': ('أخبار التكنولوجيا والذكاء الاصطناعي', 'technology AI consumer electronics news'),
    'cars': ('أخبار السيارات والمركبات الكهربائية', 'cars automotive electric vehicles news'),
    'football': ('أخبار كرة القدم العالمية', 'football soccer news'),
    'f1': ('فورمولا 1 سباقات أخبار', 'Formula 1 F1 racing news'),
    'ufc': ('UFC الفنون القتالية المختلطة أخبار', 'UFC MMA fight news'),
}

def fetch_category(category, lang, force=False):
    if category not in QUERIES or lang not in ('ar', 'en'):
        raise ValueError('Invalid category or language')
    key = (category, lang)
    now = time.time()
    with LOCK:
        entry = CACHE.get(key)
        if not force and entry and now - entry['ts'] < TTL:
            return entry['data']
    q = QUERIES[category][0 if lang == 'ar' else 1]
    hl, gl, ceid = ('ar', 'AE', 'AE:ar') if lang == 'ar' else ('en-US', 'US', 'US:en')
    url = 'https://news.google.com/rss/search?' + urllib.parse.urlencode({
        'q': q + ' when:2d', 'hl': hl, 'gl': gl, 'ceid': ceid,
    })
    request = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; MyDailyDashboard/4.2)',
        'Accept': 'application/rss+xml,application/xml,text/xml,*/*',
    })
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read(1_500_000)
        root = ET.fromstring(raw)
        articles = []
        for item in root.findall('./channel/item'):
            title = (item.findtext('title') or '').strip()
            source = item.find('source')
            src = (source.text or '').strip() if source is not None else ''
            if src and title.endswith(' - ' + src):
                title = title[:-(len(src) + 3)]
            link = (item.findtext('link') or '').strip()
            pub = (item.findtext('pubDate') or '').strip()
            if not title or not link.startswith('https://'):
                continue
            articles.append({'title': title, 'source': src or 'Google News',
                             'url': link, 'published': pub, 'category': category})
            if len(articles) >= 10:
                break
        if not articles:
            raise RuntimeError('No articles returned')
        result = {'articles': articles, 'updated': datetime.now(timezone.utc).isoformat(),
                  'category': category, 'language': lang, 'feed': 'Google News RSS'}
        with LOCK:
            CACHE[key] = {'ts': time.time(), 'data': result}
        return result
    except Exception:
        # If the upstream source is briefly unavailable, keep existing headlines
        # but mark them as stale so the UI never calls them freshly updated.
        with LOCK:
            fallback = CACHE.get(key)
        if fallback:
            return {**fallback['data'], 'stale': True}
        raise

def get_news(category, lang, force=False):
    if lang not in ('ar', 'en'):
        raise ValueError('Invalid language')
    if category == 'all':
        # Mix multiple sections rather than showing only UAE headlines.
        sections = ('uae', 'world', 'economy', 'tech', 'cars', 'football', 'f1', 'ufc')
        gathered = []
        stale = False
        with ThreadPoolExecutor(max_workers=len(sections)) as pool:
            futures = [pool.submit(fetch_category, section, lang, force) for section in sections]
            for future in futures:
                try:
                    part = future.result()
                    gathered.append(part['articles'])
                    stale = stale or part.get('stale', False)
                except Exception:
                    continue
        if not gathered:
            raise RuntimeError('All feeds unavailable')
        mixed = []
        for index in range(10):
            for group in gathered:
                if index < len(group):
                    mixed.append(group[index])
        return {'articles': mixed[:40], 'updated': datetime.now(timezone.utc).isoformat(),
                'category': 'all', 'language': lang, 'stale': stale}
    return fetch_category(category, lang, force)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path)
        if path.path == '/api/news':
            p = urllib.parse.parse_qs(path.query)
            category = p.get('category', [p.get('section', ['all'])[0]])[0]
            lang = p.get('lang', ['ar'])[0]
            force = p.get('refresh', ['0'])[0] == '1'
            try:
                result = get_news(category, lang, force)
                status = 200
            except ValueError as exc:
                result, status = {'error': str(exc)}, 400
            except Exception:
                result, status = {'error': 'News source temporarily unavailable. Try again shortly.'}, 503
            body = json.dumps(result, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store, max-age=0')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.path == '/':
            self.path = '/index.html'
        return super().do_GET()

if __name__ == '__main__':
    print(f'My Daily Dashboard listening on {PORT}')
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()
