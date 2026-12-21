#!/usr/bin/env python3
"""美國 Izaax 4 週期判斷（依《景氣循環投資》愛榭克，2026-12-06 加）→ data/macro_izaax.json

與美林時鐘（macro_regime.py）並列，不取代。
- 4 階段只依序前進：復甦→成長→榮景→衰退→復甦（書中規則）。
  例外：出現明確衰退證據時可直接跳到衰退，並標「跳階（書中規則外）」——2020 疫情即是此類。
- 上一次的階段存在 data/macro_izaax_state.json（由 workflow commit，滾動保存）。
- 每次換階段後至少停留 MIN_DWELL_DAYS 才能再往前（避免同一批月資料一天連跳兩階；這是我的假設，不是書中規則）。
- 門檻全是把書中文字量化的「假設值」，寫在本檔常數區。缺資料標「無資料」，不猜。
- 只呈現框架與書中觀點，非預測、非投資建議。
"""
import json, os, sys, subprocess
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from fred import fetch  # 官方 API 或 CSV（含重試）

D = os.path.join(os.path.dirname(__file__), '..', 'data')
STATE = os.path.join(D, 'macro_izaax_state.json')
WORKER = 'https://tw-stock-news.yjo4940701.workers.dev/'
ORDER = ['復甦期', '成長期', '榮景期', '衰退期']
MIN_DWELL_DAYS = 60

SERIES = {
    'ICSA': '初領失業救濟金(週)', 'RSAFS': '零售銷售', 'UMCSENT': '密大消費者信心',
    'DGORDER': '耐久財訂單', 'PCEC96': '實質個人消費支出', 'PNFI': '民間非住宅投資(季)',
    'SLCE': '州與地方政府支出(季)', 'IMPGS': '進口(季)', 'DRCCLACBS': '信用卡違約率%(季)',
    'DRBLACBS': '企業貸款違約率%(季)', 'DRTSCILM': '銀行緊縮企業放款淨比例%(季)',
    'PAYEMS': '非農就業', 'UNRATE': '失業率%', 'CPIAUCSL': 'CPI',
}

# 書中各階段觀點（第 1 課總表）。只做標註，報告中明示「書中觀點，非建議」
BOOK_VIEW = {
    '復甦期': '股市：勇敢大舉加碼｜高收益債：布局｜公債：獲利了結｜原物料：短期行情｜黃金：賣出',
    '成長期': '股市：買進持有、拉回做多｜高收益債：持有｜公債：避開（升息）｜原物料：前期漲、後期避開',
    '榮景期': '股市：逐年降持股 70%→50%→30%（最低 30%）｜高收益債：不持有｜長債：末跌段布局｜原物料：最後一波，小心',
    '衰退期': '股市：分批低接、時間拉長｜高收益債：大跌時可布局｜公債：主要避風港｜美元：持有',
}


def ma(xs, n):
    return [sum(xs[i - n + 1:i + 1]) / n for i in range(n - 1, len(xs))]


def yoy_at(pts, back, lag):
    """pts 最新往回 back 期的年增率；lag=12(月)/4(季)"""
    i = len(pts) - 1 - back
    if i - lag < 0:
        return None
    return (pts[i][1] / pts[i - lag][1] - 1) * 100


def light(c):
    return {'red': '🔴', 'yellow': '🟡', 'green': '🟢', 'none': '⚪'}[c]


def ism_series():
    # TV 日曆單次最多回 2000 筆（美國事件多，約 3 個月就滿），分 40 天一段抓近 240 天
    now = datetime.now(timezone.utc)
    out = {}
    for k in range(6):
        a, b = now - timedelta(days=40 * (k + 1)), now - timedelta(days=40 * k) + timedelta(days=1)
        url = (f"{WORKER}?type=tvcal&countries=US&from={a.strftime('%Y-%m-%dT00:00:00.000Z')}"
               f"&to={b.strftime('%Y-%m-%dT00:00:00.000Z')}")
        p = subprocess.run(['curl', '-sf', '-m', '60', url], capture_output=True, timeout=90)
        if p.returncode:
            raise RuntimeError(f'curl exit {p.returncode}')
        for e in json.loads(p.stdout.decode()).get('result', []):
            if e.get('title') == 'ISM Manufacturing PMI' and e.get('actual') is not None:
                out[e['date'][:10]] = float(e['actual'])
    return sorted(out.items())


def main():
    data, errs = {}, []
    for sid in SERIES:
        try:
            data[sid] = fetch(sid)
        except Exception as ex:
            errs.append(f'{SERIES[sid]} 抓取失敗')
            print(f'FAIL {sid}: {ex}', file=sys.stderr)
    try:
        data['ISM'] = ism_series()
    except Exception as ex:
        errs.append('ISM 抓取失敗')
        print('FAIL ISM:', ex, file=sys.stderr)
    g = lambda k: data.get(k) or []

    facts = {}   # 指標快照，報告用
    # ---------- 初領失業金：13 週均線（≈書中 3 個月均線）----------
    claims = g('ICSA')
    c_ma = ma([v for _, v in claims], 13) if len(claims) > 120 else []
    c = {}
    if c_ma:
        last = c_ma[-1]
        w52, w104, w156 = c_ma[-52:], c_ma[-104:], c_ma[-156:]
        low104 = min(w104); low_age = len(w104) - 1 - w104.index(low104)
        high52 = max(w52); high_age = len(w52) - 1 - w52.index(high52)
        c = dict(last=last, low104=low104, low_age=low_age, high52=high52, high_age=high_age,
                 low52=min(w52), low156=min(w156), date=claims[-1][0], raw=claims[-1][1])
        facts['初領失業金'] = f"{claims[-1][1]/10000:.1f} 萬（{claims[-1][0]}），13週均 {last/10000:.1f} 萬；近2年低點 {low104/10000:.1f} 萬（{low_age} 週前）"

    def mon_yoy(k, back=0):
        return yoy_at(g(k), back, 12) if len(g(k)) > 13 + back else None

    def q_yoy(k, back=0):
        return yoy_at(g(k), back, 4) if len(g(k)) > 5 + back else None

    def q_saar(k, back=0):
        p = g(k)
        i = len(p) - 1 - back
        return ((p[i][1] / p[i - 1][1]) ** 4 - 1) * 100 if i >= 1 else None

    def mom_saar(k, back=0):
        p = g(k)
        i = len(p) - 1 - back
        return ((p[i][1] / p[i - 1][1]) ** 12 - 1) * 100 if i >= 1 else None

    # ---------- 各訊號 ----------
    late, bottom = [], []   # 榮景尾聲清單、衰退落底/復甦起點清單：(項目, 燈, 事實, 書中依據)

    # 1. 初領失業金 U 型底
    if c:
        if c['last'] <= c['low104'] * 1.01:
            lt, tx = 'green', '仍在創近2年新低 → 書：榮景期至少再延長約3季'
        elif c['last'] >= c['low104'] * 1.05 and c['low_age'] >= 8:
            lt, tx = 'red', f"已離低點 {(c['last']/c['low104']-1)*100:.1f}%、低點在 {c['low_age']} 週前 → U 型底右端翹起"
        else:
            lt, tx = 'yellow', f"離低點 {(c['last']/c['low104']-1)*100:+.1f}%，未再創低但也未明顯翹起"
        late.append(('初領失業金 U 型底', lt, tx, '書：7 指標排第一，過去半世紀未失準'))
    else:
        late.append(('初領失業金 U 型底', 'none', '無資料', ''))

    # 2. 零售銷售比整體消費更早轉弱
    r_y = [mon_yoy('RSAFS', b) for b in range(6)]
    p_y = [mon_yoy('PCEC96', b) for b in range(6)]
    if None not in r_y:
        r3 = [sum(r_y[b:b + 3]) / 3 for b in range(4)]  # r3[0]=最新3月均
        falling = r3[0] < r3[1] < r3[2] < r3[3]
        lt = 'red' if falling and r3[0] < r3[3] - 1 else ('yellow' if falling else 'green')
        late.append(('零售銷售轉弱', lt, f"零售年增 3 月均 {r3[0]:.1f}%（3 個月前 {r3[3]:.1f}%）" + ('，連 3 個月走低' if falling else ''),
                     '書：零售比整體消費更早轉弱為警訊'))
        facts['零售銷售'] = f"年增 {r_y[0]:.1f}%（{g('RSAFS')[-1][0][:7]}）"
    else:
        late.append(('零售銷售轉弱', 'none', '無資料', ''))

    # 3. 消費者信心見頂
    u = [v for _, v in g('UMCSENT')]
    if len(u) > 15:
        u3 = ma(u, 3)[-12:]
        mx = max(u3); mx_age = len(u3) - 1 - u3.index(mx)
        if u3[-1] >= mx:
            lt, tx = 'green', f'3月均 {u3[-1]:.1f} 創近 12 個月新高 → 書：美股尚有高點'
        elif u3[-1] <= mx * 0.9 and mx_age >= 3:
            lt, tx = 'red', f'3月均 {u3[-1]:.1f}，較 {mx_age} 個月前高點 {mx:.1f} 回落 {(1-u3[-1]/mx)*100:.0f}% → 書：見頂後約 3–6 個月美股見頂'
        else:
            lt, tx = 'yellow', f'3月均 {u3[-1]:.1f}（近12月高 {mx:.1f}）'
        late.append(('消費者信心見頂', lt, tx, '書：信心見頂後約 3–6 個月美股見頂'))
        facts['消費者信心'] = f"{u[-1]}（{g('UMCSENT')[-1][0][:7]}）"
    else:
        late.append(('消費者信心見頂', 'none', '無資料', ''))

    # 4. 耐久財第二波支出潮（粗略量化）
    dg0, dg6, dg3 = mon_yoy('DGORDER'), mon_yoy('DGORDER', 6), mon_yoy('DGORDER', 3)
    if dg0 is not None and dg6 is not None:
        lt = 'yellow' if dg0 > 5 and dg0 > dg6 + 5 else 'green'
        late.append(('耐久財第二波支出潮', lt, f'年增 {dg0:.1f}%（6 個月前 {dg6:.1f}%）' + ('，再加速' if lt == 'yellow' else ''),
                     '書：出現第二波耐久財支出潮即開始倒數（此項量化較粗略）'))
        facts['耐久財訂單'] = f"年增 {dg0:.1f}%（{g('DGORDER')[-1][0][:7]}）"
    else:
        late.append(('耐久財第二波支出潮', 'none', '無資料', ''))

    # 5. 地方政府支出年增率高點轉向
    sl = [q_yoy('SLCE', b) for b in range(6)]
    if None not in sl:
        lt = 'yellow' if sl[0] < max(sl) - 1 else 'green'
        late.append(('地方政府支出轉向', lt, f'年增 {sl[0]:.1f}%（近 6 季高 {max(sl):.1f}%）', '書：年增率高點轉向，對應過去 3 次轉折'))
    else:
        late.append(('地方政府支出轉向', 'none', '無資料', ''))

    # 6. 庫存：無法客觀量化「第三次庫存增加期」
    late.append(('第三次庫存增加期', 'none', '未納入（書中定義難以客觀量化）', ''))

    # 7. 違約率跳升 + 銀行緊縮放款
    cc, bl, tg = g('DRCCLACBS'), g('DRBLACBS'), g('DRTSCILM')
    if len(cc) > 5 and len(bl) > 5 and tg:
        dcc, dbl = cc[-1][1] - cc[-5][1], bl[-1][1] - bl[-5][1]
        dq = dcc >= 0.5 or dbl >= 0.3
        tight = tg[-1][1] >= 20
        lt = 'red' if dq and tight else ('yellow' if dq or tight else 'green')
        late.append(('違約率跳升＋緊縮放款', lt, f"信用卡違約 {cc[-1][1]}%（年變 {dcc:+.2f}）、企業貸款違約 {bl[-1][1]}%（年變 {dbl:+.2f}）、銀行緊縮淨比例 {tg[-1][1]}%",
                     '書：違約率明顯跳升＋銀行緊縮放款可能觸發反轉'))
    else:
        late.append(('違約率跳升＋緊縮放款', 'none', '無資料', ''))

    # ---- 衰退落底 / 復甦起點 ----
    if c:
        off = c['last'] <= c['high52'] * 0.9 and c['high_age'] >= 4
        bottom.append(('初領失業金見高回落', 'green' if off else 'none',
                       f"13週均較近一年高點 {c['high52']/10000:.1f} 萬 {(c['last']/c['high52']-1)*100:+.1f}%", '書：過去 4 次復甦起點幾乎同步'))
    rs0, rs1 = mom_saar('RSAFS'), mom_saar('RSAFS', 1)
    if rs0 is not None:
        ok = rs0 > 0 and rs1 > 0
        bottom.append(('零售銷售月增年率轉正', 'green' if ok else 'none', f'最新 {rs0:+.1f}%、前月 {rs1:+.1f}%（年化）', '書：作者 2009/2 喊進美股的主要依據'))
    if dg0 is not None and dg3 is not None:
        ok = dg0 >= dg3
        bottom.append(('耐久財訂單不再惡化', 'green' if ok else 'none', f'年增 {dg0:.1f}%（3 個月前 {dg3:.1f}%）', '書：不再惡化即可判定衰退期結束'))
    ism = g('ISM')
    if len(ism) >= 3:
        lo6 = min(v for _, v in ism[-6:])
        ok = ism[-1][1] >= lo6 + 2 and ism[-1][1] > ism[-2][1]
        bottom.append(('ISM 製造業 PMI 底部反彈', 'green' if ok else 'none', f"{ism[-1][1]}（{ism[-1][0][:7]}，近6期低 {lo6}）", '書：底部止跌反彈'))
        facts['ISM 製造業'] = f"{ism[-1][1]}（{ism[-1][0][:7]}）"
    pi0, pi1 = q_saar('PNFI'), q_saar('PNFI', 1)
    if pi0 is not None:
        ok = pi0 > pi1
        bottom.append(('民間投資季增年率好轉', 'green' if ok else 'none', f'{pi0:+.1f}%（前季 {pi1:+.1f}%）', '書：設備投資約早整體一季落底'))
        facts['民間非住宅投資'] = f"季增年率 {pi0:+.1f}%（{g('PNFI')[-1][0][:7]}）"
    im0, im1 = q_yoy('IMPGS'), q_yoy('IMPGS', 1)
    if im0 is not None:
        bottom.append(('進口年增率回溫', 'green' if im0 > im1 else 'none', f'{im0:.1f}%（前季 {im1:.1f}%）', '書：進口金額年增率率先回溫'))
    rec_score = sum(1 for x in bottom if x[1] == 'green')

    # ---- 衰退證據：2 次消費陡降 ----
    pq = [mon_yoy('PCEC96', b) for b in (0, 3, 6, 9, 12, 15)]
    pce_drop = None not in pq and pq[5] > pq[4] > pq[3] > pq[2] > pq[1] and pq[0] <= pq[1]
    if pq[0] is not None:
        facts['實質個人消費'] = f"年增 {pq[0]:.1f}%（{g('PCEC96')[-1][0][:7]}）" + ('，已出現「2 次消費陡降」' if pce_drop else '')
    claims_jump = bool(c) and c['last'] >= c['low52'] * 1.25
    rec_evidence = pce_drop or (claims_jump and pi0 is not None and pi0 < 0)

    # ---- 成長期 / 榮景期證據 ----
    pay = g('PAYEMS')
    pay3 = (pay[-1][1] - pay[-4][1]) / 3 if len(pay) > 4 else None
    cpi = mon_yoy('CPIAUCSL')
    growth_ev = pay3 is not None and cpi is not None and pay3 >= 100 and cpi <= 3.5
    ur = [v for _, v in g('UNRATE')][-12:]
    boom_ev = (bool(c) and c['last'] <= c['low156'] * 1.05 and len(ur) == 12 and ur[-1] <= min(ur) + 0.2
               and (not ism or ism[-1][1] >= 50))
    ev = {'衰退期': rec_evidence, '復甦期': rec_score >= 3, '成長期': growth_ev, '榮景期': boom_ev}
    ev_txt = {
        '衰退期': f"2次消費陡降={'是' if pce_drop else '否'}；失業金13週均較一年低點 +25%以上={'是' if claims_jump else '否'}且民間投資負成長",
        '復甦期': f'落底/復甦訊號亮 {rec_score}/{len(bottom)} 項（需 ≥3）',
        '成長期': f"非農 3 月均增 {pay3:.0f}千（需≥100）、CPI 年增 {cpi:.1f}%（需≤3.5）" if pay3 is not None and cpi is not None else '無資料',
        '榮景期': '失業金13週均接近3年低點(5%內)、失業率在近12月低點附近、ISM≥50' + ('：符合' if boom_ev else '：未全符合'),
    }

    # ---------- 階段狀態機 ----------
    today = date.today()
    st = json.load(open(STATE, encoding='utf-8')) if os.path.exists(STATE) else None
    note = ''
    if len(errs) > len(SERIES) / 2:
        if not st:
            print('資料不足且無歷史狀態，不判定'); return 1
        note = f"資料不足（{len(errs)} 項抓取失敗），本次不重新判定，沿用上次的{st['phase']}"
    elif not st:
        # 首次：無歷史狀態，依目前證據直接歸類（之後才依序前進）
        ph = '衰退期' if ev['衰退期'] else '榮景期' if ev['榮景期'] else '成長期' if ev['成長期'] else '復甦期'
        st = {'phase': ph, 'since': today.isoformat(), 'history': [[today.isoformat(), ph, '初次歸類']]}
        note = '初次歸類（無歷史狀態，依目前證據直接判定，之後依序前進）'
    else:
        ph = st['phase']
        dwell = (today - date.fromisoformat(st['since'])).days
        nxt = ORDER[(ORDER.index(ph) + 1) % 4]
        if ph != '衰退期' and nxt != '衰退期' and ev['衰退期']:
            st.update(phase='衰退期', since=today.isoformat())
            st['history'].append([today.isoformat(), '衰退期', f'由{ph}跳階（書中規則外）'])
            note = f'由{ph}跳階進入衰退期（書中規則外，因衰退證據明確）'
        elif ev[nxt] and (dwell >= MIN_DWELL_DAYS or nxt == '衰退期'):
            st.update(phase=nxt, since=today.isoformat())
            st['history'].append([today.isoformat(), nxt, f'由{ph}前進'])
            note = f'由{ph}前進到{nxt}'
        elif ev[nxt]:
            note = f'下一階段（{nxt}）條件已符合，但本階段才 {dwell} 天（需 ≥{MIN_DWELL_DAYS}），暫不前進'
        else:
            note = f'維持{ph}；下一階段（{nxt}）條件未符合'
    st['history'] = st['history'][-30:]
    st['updated'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    json.dump(st, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    reds = sum(1 for x in late if x[1] == 'red')
    yellows = sum(1 for x in late if x[1] == 'yellow')
    out = {
        'generated': st['updated'], 'phase': st['phase'], 'since': st['since'], 'note': note,
        'next_phase': ORDER[(ORDER.index(st['phase']) + 1) % 4],
        'evidence': {k: {'met': bool(v), 'detail': ev_txt[k]} for k, v in ev.items()},
        'late_boom': [{'item': a, 'light': light(b), 'level': b, 'fact': c_, 'basis': d} for a, b, c_, d in late],
        'late_boom_count': {'red': reds, 'yellow': yellows},
        'bottom': [{'item': a, 'light': light(b), 'fact': c_, 'basis': d} for a, b, c_, d in bottom],
        'bottom_count': rec_score,
        'facts': facts, 'book_view': BOOK_VIEW[st['phase']], 'history': st['history'][-6:],
        'errors': errs,
        'disclaimer': '依《景氣循環投資》（愛榭克，2019）框架量化，門檻為我的假設值；書中觀點僅供對照，非預測、非投資建議。',
    }
    json.dump(out, open(os.path.join(D, 'macro_izaax.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('Izaax 階段:', st['phase'], '|', note)
    for x in late:
        print(' ', light(x[1]), x[0], x[2])
    print(' 落底訊號', rec_score, '/', len(bottom), '| 錯誤', errs or '無')
    return 0


if __name__ == '__main__':
    sys.exit(main())
