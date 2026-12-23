#!/usr/bin/env python3
"""台股大盤籌碼 → data/tw_chips.json（2026-12-23 新增，給台股市場週期判斷用）

每個交易日一筆：
  taiex      加權指數收盤          value   成交金額（億元）
  fi/it/dl   外資/投信/自營商(自行買賣) 現貨買賣超（億元）   dl_h 自營商避險（億元）
  m_twse/m_tpex 融資餘額（億元，上市/上櫃）
  fut_oi     外資台指期未平倉淨口數   fut_amt 淨契約金額（億元）
  opt_c/opt_p 外資台指選擇權 CALL/PUT 未平倉淨契約金額（億元）

資料源皆為官方免費端點（不需 token）：
  TWSE FMTQIK（月）、BFI82U（日）、MI_MARGN（日）；TPEX margin/balance（日）；
  TAIFEX futContractsDateDown / callsAndPutsDateDown（可一次抓區間）。

用法：無參數＝增量（只補缺的日子，近 40 天）；--backfill N＝補近 N 天缺的日子。
🔴 兩種模式都是「合併」不會清掉現有資料（記取 ohlcv --backfill 覆蓋事故）。
"""
import json, os, sys, time, urllib.request, urllib.parse
from datetime import date, timedelta

D = os.path.join(os.path.dirname(__file__), '..', 'data')
OUT = os.path.join(D, 'tw_chips.json')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
YI = 1e8  # 億


def get(url, data=None, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=UA)
            return urllib.request.urlopen(req, timeout=40).read()
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def num(s):
    s = str(s).replace(',', '').strip()
    try:
        return float(s)
    except ValueError:
        return None


def taiex_month(d):
    """回傳 {YYYY-MM-DD: (指數, 成交金額億)}"""
    j = json.loads(get(f"https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date={d:%Y%m01}&response=json"))
    out = {}
    for r in j.get('data') or []:
        y, m, dd = r[0].split('/')
        out[f"{int(y) + 1911}-{m}-{dd}"] = (num(r[4]), round(num(r[2]) / YI, 1))
    return out


def inst_day(ds):
    j = json.loads(get(f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate={ds.replace('-', '')}&response=json"))
    if j.get('stat') != 'OK':
        return None
    v = {r[0]: num(r[3]) / YI for r in j['data']}
    pick = lambda k: round(next((x for n, x in v.items() if n.startswith(k)), 0.0), 2)
    return {'fi': pick('外資及陸資'), 'it': pick('投信'), 'dl': pick('自營商(自行'), 'dl_h': pick('自營商(避險')}


def margin_day(ds):
    out = {}
    j = json.loads(get(f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={ds.replace('-', '')}&selectType=MS&response=json"))
    if j.get('stat') == 'OK':
        for r in j['tables'][0]['data']:
            if r[0].startswith('融資金額'):
                out['m_twse'] = round(num(r[5]) * 1000 / YI, 1)
    y, m, dd = ds.split('-')
    try:
        j = json.loads(get(f"https://www.tpex.org.tw/www/zh-tw/margin/balance?date={y}/{m}/{dd}&response=json"))
        for r in j['tables'][0].get('summary') or []:
            if '融資金' in r[1]:
                out['m_tpex'] = round(num(r[6]) * 1000 / YI, 1)
    except Exception as e:
        print('  TPEX 融資失敗', ds, e)
    return out


def taifex(start, end):
    """回傳 {日期: {fut_oi, fut_amt, opt_c, opt_p}}，只取外資"""
    out = {}
    body = lambda c: urllib.parse.urlencode({'queryStartDate': start.strftime('%Y/%m/%d'),
                                             'queryEndDate': end.strftime('%Y/%m/%d'), 'commodityId': c}).encode()
    txt = get('https://www.taifex.com.tw/cht/3/futContractsDateDown', body('TXF')).decode('big5', 'replace')
    for ln in txt.strip().splitlines()[1:]:
        c = ln.split(',')
        if len(c) > 14 and c[2].startswith('外資'):
            out.setdefault(c[0].replace('/', '-'), {}).update(fut_oi=int(num(c[13])), fut_amt=round(num(c[14]) * 1000 / YI, 1))
    txt = get('https://www.taifex.com.tw/cht/3/callsAndPutsDateDown', body('TXO')).decode('big5', 'replace')
    for ln in txt.strip().splitlines()[1:]:
        c = ln.split(',')
        if len(c) > 15 and c[3].startswith('外資'):
            k = 'opt_c' if c[2].upper() == 'CALL' else 'opt_p'
            out.setdefault(c[0].replace('/', '-'), {})[k] = round(num(c[15]) * 1000 / YI, 2)
    return out


def main():
    days_back = 40
    if '--backfill' in sys.argv:
        days_back = int(sys.argv[sys.argv.index('--backfill') + 1])
    db = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {'days': {}}
    days = db['days']
    today = date.today()
    start = today - timedelta(days=days_back)

    # 1) 交易日與指數（每月一次請求）
    trade = {}
    m = date(start.year, start.month, 1)
    while m <= today:
        try:
            trade.update(taiex_month(m))
        except Exception as e:
            print('FMTQIK 失敗', m, e)
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        time.sleep(1.2)
    trade = {k: v for k, v in trade.items() if k >= start.isoformat()}
    for k, (px, val) in trade.items():
        days.setdefault(k, {}).update(taiex=px, value=val)

    # 2) 期交所：一次抓區間（單次最多約一年，分段）
    # 🔴 結束日若晚於最後交易日（例如今天還沒收盤），期交所整段回空 → 結束日夾到最後交易日
    if not trade:
        print('區間內無交易日'); return
    last = date.fromisoformat(max(trade))
    s = date.fromisoformat(min(trade))
    while s <= last:
        e = min(s + timedelta(days=330), last)
        try:
            for k, v in taifex(s, e).items():
                if k in days:
                    days[k].update(v)
        except Exception as ex:
            print('TAIFEX 失敗', s, e, ex)
        s = e + timedelta(days=1)
        time.sleep(1.5)

    # 3) 逐日：法人金額、融資（只補缺的）
    todo = [k for k in sorted(trade) if 'fi' not in days[k] or 'm_twse' not in days[k]]
    print(f'交易日 {len(trade)}，需逐日補 {len(todo)} 天')
    for i, k in enumerate(todo):
        try:
            if 'fi' not in days[k]:
                r = inst_day(k)
                if r:
                    days[k].update(r)
                time.sleep(1.6)
            if 'm_twse' not in days[k]:
                days[k].update(margin_day(k))
                time.sleep(1.6)
        except Exception as e:
            print('  逐日失敗', k, e)
            time.sleep(5)
        if i % 20 == 19:
            print(f'  {i + 1}/{len(todo)}')
            json.dump(db, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))

    db['days'] = dict(sorted(days.items()))
    db['updated'] = max(db['days']) if db['days'] else None
    db['unit'] = '金額單位：億元；fut_oi 單位：口'
    json.dump(db, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    last = db['days'].get(db['updated'], {})
    print('最新', db['updated'], last)


if __name__ == '__main__':
    main()
