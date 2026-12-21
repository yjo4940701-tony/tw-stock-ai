#!/usr/bin/env python3
"""各市場強弱表＋市場快訊＋重要數據行程 → data/macro_markets.json（2026-12-21 使用者要求）

行情：TradingView Scanner（延遲報價快照）；快訊：金十數據（經 Worker type=jin10，只有最新約 50 則）；
行程：TV 財經日曆。三段各自獨立，任一段失敗只略過該段，不補假值。
排名只描述「已經發生的漲跌」，不是預測或買賣建議。
"""
import json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

D = os.path.join(os.path.dirname(__file__), '..', 'data')
WORKER = 'https://tw-stock-news.yjo4940701.workers.dev/'
TPE = timezone(timedelta(hours=8))

# (代號, 名稱, 類別)；債券用 ETF 價格，不含配息
MARKETS = [
    ('TWSE:IX0001', '台股加權', '股市'), ('SP:SPX', 'S&P 500', '股市'),
    ('NASDAQ:NDX', '那斯達克100', '股市'), ('NASDAQ:SOX', '費城半導體', '股市'),
    ('NASDAQ:TLT', '美國長債(TLT)', '債券'), ('NASDAQ:SHY', '美國短債(SHY)', '債券'),
    ('AMEX:LQD', '投資級公司債(LQD)', '債券'), ('TVC:GOLD', '黃金', '黃金'),
    ('TVC:USOIL', '西德州原油', '原油'), ('TVC:DXY', '美元指數', '美元'),
]
KEYWORDS = re.compile('黄金|白银|原油|布伦特|欧佩克|OPEC|霍尔木兹|胡塞|美债|国债|收益率|美联储|加息|降息|通胀|'
                      '非农|美元|美股|标普|纳指|台积电|英伟达|半导体|关税|伊朗|日本央行|欧洲央行')
EVENTS = {
    'Core PCE Price Index MoM': '核心 PCE 月增', 'Core PCE Price Index YoY': '核心 PCE 年增', 'PCE Price Index YoY': 'PCE 年增',
    'Inflation Rate YoY': 'CPI 年增', 'Inflation Rate MoM': 'CPI 月增', 'Core Inflation Rate YoY': '核心 CPI 年增',
    'Core Inflation Rate MoM': '核心 CPI 月增', 'PPI MoM': 'PPI 月增',
    'Non Farm Payrolls': '非農就業', 'Unemployment Rate': '失業率', 'Retail Sales MoM': '零售銷售月增',
    'Retail Sales YoY': '零售銷售年增', 'GDP Growth Rate QoQ Final': 'GDP 季增年率（終值）', 'GDP Growth Rate QoQ Adv': 'GDP 季增年率（初值）',
    'GDP Growth Rate QoQ 2nd Est': 'GDP 季增年率（修正值）', 'Durable Goods Orders MoM': '耐久財訂單月增',
    'Personal Spending MoM': '個人支出月增', 'Personal Income MoM': '個人所得月增',
    'Fed Interest Rate Decision': 'Fed 利率決議', 'ISM Manufacturing PMI': 'ISM 製造業 PMI', 'ISM Services PMI': 'ISM 服務業 PMI',
    'Interest Rate Decision': '利率決議', 'Export Orders YoY': '外銷訂單年增', 'Exports YoY': '出口年增',
}
COUNTRY = {'US': '美國', 'TW': '台灣', 'CN': '中國', 'JP': '日本', 'EU': '歐元區'}


def curl_json(url):
    p = subprocess.run(['curl', '-sf', '-m', '25', url], capture_output=True, timeout=40)
    if p.returncode:
        raise RuntimeError(f'curl exit {p.returncode}')
    return json.loads(p.stdout.decode())


def to_tw(s):
    try:
        from opencc import OpenCC
        return OpenCC('s2twp').convert(s)
    except Exception:
        return s


def quote(m):
    sym, name, cls = m
    try:
        q = curl_json(f'https://scanner.tradingview.com/symbol?symbol={sym}'
                      '&fields=close,change,Perf.W,Perf.1M,Perf.3M,Perf.YTD,SMA50,SMA200&no_404=true')
        if not q or q.get('close') is None:
            raise RuntimeError('無資料')
        c, a, b = q['close'], q.get('SMA50'), q.get('SMA200')
        ma = None if a is None or b is None else \
            '都站上' if c > a and c > b else '都在下方' if c < a and c < b else '站上50日' if c > a else '站上200日'
        r = lambda k: None if q.get(k) is None else round(q[k], 1)
        return {'name': name, 'cls': cls, 'close': round(c, 2), 'd': r('change'), 'w': r('Perf.W'),
                'm1': r('Perf.1M'), 'm3': r('Perf.3M'), 'ytd': r('Perf.YTD'), 'ma': ma}
    except Exception as ex:
        print(f'FAIL {name}: {ex}', file=sys.stderr)
        return {'name': name, 'cls': cls, 'error': True}


def flashes():
    out, seen = [], set()
    for x in curl_json(WORKER + '?type=jin10')['data']:
        dt = x.get('data') or {}
        c = re.sub(r'<[^>]+>', '', dt.get('content') or '').strip()
        m = re.match(r'【([^】]+)】', c)
        head = (m.group(1) if m else (dt.get('title') or '').strip()) or re.split(r'[。；]', c)[0]
        # 只取標題或第一句，跳過英文版、廣告與付費導流
        if not re.search('[一-鿿]', head) or not KEYWORDS.search(head) or re.search('解锁|点击|直播|VIP|栏目|图示|一览|>>', head):
            continue
        head = to_tw(head).replace('\u200b', '')
        head = head if len(head) <= 60 else head[:59] + '…'
        if head in seen:
            continue
        seen.add(head)
        out.append({'time': (x.get('time') or '')[5:16], 'text': head, 'important': bool(x.get('important'))})
    out.sort(key=lambda x: x['time'], reverse=True)
    out.sort(key=lambda x: not x['important'])  # 重要的在前，同級依時間新到舊
    return out[:8]


def events():
    now = datetime.now(timezone.utc)
    f = '%Y-%m-%dT%H:%M:%S.000Z'
    res = curl_json(f"{WORKER}?type=tvcal&countries=US,TW,CN,JP,EU&from={now.strftime(f)}&to={(now + timedelta(days=7)).strftime(f)}")['result']
    rank = {t: i for i, t in enumerate(EVENTS)}  # 同一時間依 EVENTS 順序（重要的在前）
    out = []
    for x in sorted(res, key=lambda x: (x['date'], rank.get(x.get('title'), 99))):
        if x.get('title') not in EVENTS or (x.get('importance', -1) < 1 and x['country'] != 'TW'):
            continue
        t = datetime.fromisoformat(x['date'].replace('Z', '+00:00')).astimezone(TPE)
        u = '%' if x.get('unit') == '%' else ''
        v = lambda k: '—' if x.get(k) is None else f'{x[k]}{u}'
        out.append({'time': t.strftime('%m/%d %H:%M'), 'name': COUNTRY.get(x['country'], x['country']) + ' ' + EVENTS[x['title']],
                    'forecast': v('forecast'), 'prev': v('previous')})
    return out[:10]


def main():
    out = {'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'flashes': [], 'events': []}
    with ThreadPoolExecutor(5) as ex:
        out['markets'] = list(ex.map(quote, MARKETS))
    ok = [x for x in out['markets'] if 'error' not in x]
    out['lead'] = {}
    for k in ('m1', 'm3'):
        xs = sorted((x for x in ok if x[k] is not None), key=lambda x: -x[k])
        if len(xs) >= 6:  # 缺太多就不排名，避免誤導
            out['lead'][k] = {'top': [[x['name'], x[k]] for x in xs[:2]], 'bottom': [xs[-1]['name'], xs[-1][k]]}
    for k, fn in (('flashes', flashes), ('events', events)):
        try:
            out[k] = fn()
        except Exception as ex:
            print(f'FAIL {k}: {ex}', file=sys.stderr)
    json.dump(out, open(os.path.join(D, 'macro_markets.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f"macro_markets.json: 行情 {len(ok)}/{len(MARKETS)}、快訊 {len(out['flashes'])}、行程 {len(out['events'])}")
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
