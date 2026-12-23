#!/usr/bin/env python3
"""台股市場週期（初升→主升→末升→修正）＋籌碼判讀 → data/tw_market_cycle.json

2026-12-23 新增（使用者要求：台股景氣循環要加籌碼判斷，並分辨期貨部位是避險還是真看多看空）。
與美林時鐘並列、不取代：美林看景氣基本面，這裡看「指數位置＋籌碼」。

設計：
- 讀 data/tw_chips.json（fetch_tw_chips.py 產生），每次從頭重播整段歷史跑狀態機，
  所以不需要狀態檔，結果可重現。門檻在 data/macro_thresholds.json 的 tw_market（我的假設值）。
- 階段只依序前進；跌幅夠深可從任何階段直接進修正期（跳階會標註）。換階段後至少停 min_dwell 個交易日。
- 期貨避險判斷：外資近 5 日現貨買賣超 vs 同期台指期淨部位變化（以口數×指數×200 換成金額，排除價格漲跌造成的金額變動）。
框架推演，非預測、非投資建議。
"""
import json, os, sys
from datetime import datetime, timezone

D = os.path.join(os.path.dirname(__file__), '..', 'data')
ORDER = ['初升段', '主升段', '末升段', '修正期']
DEF = {
    'min_dwell': 20,             # 換階段後至少停幾個交易日
    'corr_dd_pct': -10,          # 距一年高點跌幅 ≤ 此值且跌破季線 → 修正證據
    'crash_dd_pct': -15,         # 跌幅 ≤ 此值且跌破半年線 → 可從任何階段直接進修正
    'rebound_pct': 10,           # 自修正低點反彈 ≥ 此值
    'margin_wash_pct': -15,      # 融資自前高減少 ≥ 此值＝洗籌碼
    'late_bias_pct': 25,         # 指數高於年線 ≥ 此值＝乖離過大
    'near_high_pct': -5,         # 距一年高點在此範圍內＝仍在高檔
    'hedge_ratio': 0.5,          # 期貨加空金額 ≥ 現貨買超 × 此值 → 視為避險
    'small_spot': 50,            # 近5日外資現貨 |買賣超| < 此值(億) 視為不明顯
    'small_fut': 100,            # 近5日期貨部位變化 |金額| < 此值(億) 視為不明顯
}
MULT = 200  # 台指期每點 200 元


def ma(xs, i, n):
    return sum(xs[i - n + 1:i + 1]) / n if i >= n - 1 else None


def ssum(xs, i, n):
    w = [x for x in xs[max(0, i - n + 1):i + 1] if x is not None]
    return round(sum(w), 1) if w else None


def main():
    T = {**DEF, **json.load(open(os.path.join(D, 'macro_thresholds.json'), encoding='utf-8')).get('tw_market', {})}
    db = json.load(open(os.path.join(D, 'tw_chips.json'), encoding='utf-8'))
    dates = [k for k, v in db['days'].items() if v.get('taiex')]
    rows = [db['days'][k] for k in dates]
    n = len(rows)
    if n < 260:
        print(f'資料只有 {n} 天，不足 260 天（年線＋暖機），略過'); return 1
    P = [r['taiex'] for r in rows]
    FI = [r.get('fi') for r in rows]
    IT = [r.get('it') for r in rows]
    DL = [r.get('dl') for r in rows]
    M = [(r['m_twse'] + r.get('m_tpex', 0)) if r.get('m_twse') is not None else None for r in rows]
    OI = [r.get('fut_oi') for r in rows]
    # 證交所融資約晚上 9 點才公布，17:00 那班會缺當天 → 沿用前一日，報告標註
    m_lag = 0
    for k in range(1, n):
        if M[k] is None and M[k - 1] is not None:
            M[k] = M[k - 1]
            if k == n - 1:
                m_lag = 1

    def metrics(i):
        hi = max(P[max(0, i - 239):i + 1])
        m60, m120, m240 = ma(P, i, 60), ma(P, i, 120), ma(P, i, 240)
        m60p = ma(P, i - 5, 60)
        mm = [x for x in M[max(0, i - 239):i + 1] if x is not None]
        mpk = max(mm) if mm else None
        x = {'dd': (P[i] / hi - 1) * 100, 'm60': m60, 'm120': m120, 'm240': m240,
             'm60_up': m60p is not None and m60 > m60p,
             'bias240': (P[i] / m240 - 1) * 100,
             'fi5': ssum(FI, i, 5), 'fi20': ssum(FI, i, 20), 'fi60': ssum(FI, i, 60),
             'it20': ssum(IT, i, 20), 'dl20': ssum(DL, i, 20),
             'p20': (P[i] / P[i - 20] - 1) * 100,
             'm_now': M[i], 'm_peak': mpk,
             'm_from_peak': (M[i] / mpk - 1) * 100 if M[i] and mpk else None,
             'm20': (M[i] / M[i - 20] - 1) * 100 if M[i] and M[i - 20] else None,
             'oi': OI[i],
             'doi5': OI[i] - OI[i - 5] if OI[i] is not None and OI[i - 5] is not None else None}
        x['dfut5_amt'] = round(x['doi5'] * P[i] * MULT / 1e8, 1) if x['doi5'] is not None else None
        return x

    def hedge(x):
        s, f = x['fi5'], x['dfut5_amt']
        if s is None or f is None:
            return '資料不足', '期貨或現貨資料缺'
        if abs(s) < T['small_spot'] and abs(f) < T['small_fut']:
            return '不明顯', '現貨與期貨變化都小'
        if s > 0 and f < 0:
            if -f >= s * T['hedge_ratio']:
                return '避險', f'買現貨 {s:+.0f} 億、同時加空期貨約 {f:+.0f} 億，空單主要在保護現貨，不算看空'
            return '偏多', f'買現貨 {s:+.0f} 億，期貨小幅加空 {f:+.0f} 億，以看多為主'
        if s <= 0 and f < 0:
            return '真看空', f'賣現貨 {s:+.0f} 億、期貨也加空 {f:+.0f} 億，現貨期貨同向偏空'
        if s >= 0 and f >= 0:
            return '真看多', f'買現貨 {s:+.0f} 億、期貨淨部位偏多 {f:+.0f} 億，現貨期貨同向偏多'
        return '避險解除', f'賣現貨 {s:+.0f} 億、但回補期貨空單 {f:+.0f} 億，較像調節或解除避險，方向不明'

    def evidence(i, x, low_since, m_min_since):
        corr = x['dd'] <= T['corr_dd_pct'] and P[i] < x['m60']
        crash = x['dd'] <= T['crash_dd_pct'] and P[i] < x['m120']
        reb = low_since and P[i] >= low_since * (1 + T['rebound_pct'] / 100)
        washed = (m_min_since is not None and x['m_peak'] and
                  (m_min_since / x['m_peak'] - 1) * 100 <= T['margin_wash_pct'])
        early_c = [P[i] > x['m60'] and x['m60_up'], bool(reb), (x['fi20'] or 0) > 0, bool(washed)]
        main_c = [P[i] > x['m60'] > x['m120'] > x['m240'], (x['fi60'] or 0) > 0 or (x['it20'] or 0) > 0]
        hg, _ = hedge(x)
        late_w = [x['p20'] > 0 and (x['fi20'] or 0) < 0,
                  x['m20'] is not None and x['m20'] > max(x['p20'], 0) and x['m_from_peak'] is not None and x['m_from_peak'] > -2,
                  x['bias240'] >= T['late_bias_pct'],
                  hg == '真看空' and x['p20'] > 0]
        late = x['dd'] > T['near_high_pct'] and sum(late_w) >= 2
        return {'修正期': corr, 'crash': crash, '初升段': sum(early_c) >= 3, '主升段': all(main_c), '末升段': late}, \
               {'early': early_c, 'main': main_c, 'late': late_w, 'washed': washed, 'reb': reb}

    # ---- 重播歷史 ----
    start = 250
    x0 = metrics(start)
    ph = '修正期' if x0['dd'] <= T['corr_dd_pct'] else ('主升段' if P[start] > x0['m60'] > x0['m120'] > x0['m240'] else '初升段')
    since, hist = start, [[dates[start], ph, '初始歸類']]
    low_since, m_min = P[start], M[start]
    for i in range(start + 1, n):
        x = metrics(i)
        low_since = min(low_since, P[i])
        if M[i] is not None:
            m_min = M[i] if m_min is None else min(m_min, M[i])
        ev, _ = evidence(i, x, low_since, m_min)
        nxt = ORDER[(ORDER.index(ph) + 1) % 4]
        dwell = i - since
        new, why = None, ''
        if ph != '修正期' and nxt != '修正期' and ev['crash']:
            new, why = '修正期', f'由{ph}跳階（跌幅深且破半年線）'
        elif ev[nxt] and dwell >= T['min_dwell']:
            new, why = nxt, f'由{ph}前進'
        if new:
            ph, since = new, i
            hist.append([dates[i], ph, why])
            low_since, m_min = P[i], M[i]

    i = n - 1
    x = metrics(i)
    ev, det = evidence(i, x, low_since, m_min)
    nxt = ORDER[(ORDER.index(ph) + 1) % 4]
    dwell = i - since
    if ev[nxt] and dwell < T['min_dwell']:
        note = f'下一階段（{nxt}）條件已符合，但本階段才 {dwell} 個交易日（需 ≥{T["min_dwell"]}），暫不前進'
    else:
        note = f'維持{ph} {dwell} 個交易日；下一階段（{nxt}）條件' + ('已符合' if ev[nxt] else '未符合')
    hg, hg_txt = hedge(x)
    f = lambda v, s='': '—' if v is None else f'{v:+,.0f}{s}'
    pct = lambda v: '—' if v is None else f'{v:+.1f}%'
    ok = lambda b: '✅' if b else '—'
    E = det['early']; Mn = det['main']; L = det['late']
    cond = {
        '修正期': [(ok(ev['修正期']), f"距一年高點 {pct(x['dd'])}（門檻 {T['corr_dd_pct']}%）且跌破季線")],
        '初升段': [(ok(E[0]), '站上季線且季線上彎'), (ok(E[1]), f"自修正低點反彈 ≥{T['rebound_pct']}%"),
                 (ok(E[2]), f"外資近20日買超（{f(x['fi20'], ' 億')}）"),
                 (ok(E[3]), f"修正期間融資自前高減少 ≥{-T['margin_wash_pct']}%（洗籌碼）")],
        '主升段': [(ok(Mn[0]), '多頭排列：指數 > 季線 > 半年線 > 年線'),
                 (ok(Mn[1]), f"外資近60日買超（{f(x['fi60'], ' 億')}）或投信近20日買超（{f(x['it20'], ' 億')}）")],
        '末升段': [(ok(x['dd'] > T['near_high_pct']), f"仍在高檔（距高點 {pct(x['dd'])}）"),
                 (ok(L[0]), '指數近20日上漲但外資賣超（外資撤、內資撐）'),
                 (ok(L[1]), f"融資增幅 {pct(x['m20'])} 大於指數漲幅且融資在近一年高點（散戶追價）"),
                 (ok(L[2]), f"指數高於年線 {pct(x['bias240'])}（門檻 {T['late_bias_pct']}%）"),
                 (ok(L[3]), '外資現貨期貨同向偏空但指數仍漲')],
    }
    rule = {'初升段': '4 項中符合 3 項', '主升段': '2 項都符合', '末升段': '仍在高檔，且警訊 4 項中至少 2 項', '修正期': '條件符合（或跌幅 ≤%s%% 且破半年線可直接跳階）' % T['crash_dd_pct']}
    last = db['days'][dates[i]]
    chips = [
        ('加權指數', f"{P[i]:,.0f}（距一年高點 {pct(x['dd'])}；季線 {x['m60']:,.0f}、半年線 {x['m120']:,.0f}、年線 {x['m240']:,.0f}）"),
        ('外資現貨', f"近5日 {f(x['fi5'], ' 億')}｜近20日 {f(x['fi20'], ' 億')}｜近60日 {f(x['fi60'], ' 億')}"),
        ('投信／自營商', f"投信近20日 {f(x['it20'], ' 億')}｜自營商(自行買賣)近20日 {f(x['dl20'], ' 億')}"),
        ('融資餘額', f"{x['m_now']:,.0f} 億（上市＋上櫃）｜近20日 {pct(x['m20'])}｜距一年高點 {pct(x['m_from_peak'])}" + ('（當日融資尚未公布，沿用前一日）' if m_lag else '') if x['m_now'] else '無資料'),
        ('外資台指期', f"淨部位 {x['oi']:,} 口｜近5日變化 {x['doi5']:+,} 口（約 {f(x['dfut5_amt'], ' 億')}）" if x['oi'] is not None else '無資料'),
        ('外資台指選擇權', f"CALL 淨未平倉 {f(last.get('opt_c'), ' 億')}｜PUT 淨未平倉 {f(last.get('opt_p'), ' 億')}（金額小，僅供參考）"),
    ]
    out = {'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'data_date': dates[i],
           'phase': ph, 'since': dates[since], 'next_phase': nxt, 'note': note,
           'conditions': cond, 'rules': rule, 'chips': chips,
           'hedge': {'label': hg, 'text': hg_txt},
           'history': hist[-12:],
           'caveats': ['融資維持率官方沒有公布大盤數字，改用「融資餘額自前高減幅」判斷是否洗籌碼',
                       '期貨部位變化以口數×指數×200 換算金額，避免把價格漲跌誤當成加減碼',
                       '外資期貨空單可能是替持有的現貨避險，所以要和現貨一起看，不能單看空單多寡',
                       '階段由近兩年資料重播得出，門檻為假設值（macro_thresholds.json 的 tw_market）'],
           'disclaimer': '框架推演，非預測、非投資建議。'}
    json.dump(out, open(os.path.join(D, 'tw_market_cycle.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('台股市場週期:', ph, '自', dates[since], '|', note)
    print('避險判斷:', hg, hg_txt)
    for k, v in chips:
        print(' ', k, v)
    print('歷史:', hist[-8:])


if __name__ == '__main__':
    sys.exit(main())
