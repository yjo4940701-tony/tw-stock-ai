#!/usr/bin/env python3
"""產生總經報告：完整 HTML（之後加密）＋ Telegram 短摘要（純文字）。

用法：macro_report.py <輸出目錄> [--slot am|pm]
輸出：<dir>/report.html（明文，只放暫存區，不可 commit）、<dir>/tg.txt
所有數字全來自資料檔，不由 AI 生成；AI 只負責把「已經算好的事實」改寫成白話，
prompt 明講不可預測漲跌、不可給買賣建議、不可捏造數字。無 AI_API_KEY 時整段略過，
報告其餘部分照常（AI 只是加值，不可拖垮主流程，同 weekly_report.py 的原則）。
不含任何持倉/自選股資訊。
"""
import html, json, os, sys, time
from datetime import datetime, timedelta, timezone

try:
    import requests
except ImportError:
    requests = None

D = os.path.join(os.path.dirname(__file__), '..', 'data')
jl = lambda n: json.load(open(os.path.join(D, n), encoding='utf-8'))
e = html.escape
ARROW = {'up': '▲上升', 'down': '▼下降', 'flat': '－持平', 'mixed': '◆矛盾', 'n/a': '—'}


def fmt(v, suf=''):
    return '—' if v is None else f'{v:+.2f}{suf}' if suf == '%' else f'{v}{suf}'


def ai_summary(data_text):
    """把已算好的事實丟給 AI 改寫成白話，禁止預測漲跌/給買賣建議/捏造數字。
    Key 從環境變數 AI_API_KEY（備用 AI_API_KEY2）讀，與 weekly_report.py 同一套邏輯。
    無 Key 或失敗 → 回 None，報告照常出。"""
    key = os.environ.get('AI_API_KEY', '').strip()
    key2 = os.environ.get('AI_API_KEY2', '').strip()
    if not key or requests is None or not data_text.strip():
        print('未設 AI_API_KEY 或缺 requests，略過 AI 白話摘要')
        return None

    prompt = (
        '你是總經框架整理助理。以下是已經算好的事實數據（階段判斷、記分卡、ETF動能、'
        '歷史統計對照），請用繁體中文寫「白話摘要」，3-4句、200字內。\n'
        '規則（違反任一條就是錯的輸出）：\n'
        '1. 只能改寫我提供的數字和結論，不能新增、估算或猜測任何我沒給的數字。\n'
        '2. 不能預測接下來會漲會跌，不能說「建議買/賣」「應該加碼/減碼」，不能給目標價。\n'
        '3. 歷史統計是「過去發生過什麼」，要維持「歷史上」「過去」這種語氣，不能講成對未來的斷言。\n'
        '4. 直接給摘要內容，不要前綴（不要寫「以下是摘要」之類）。\n\n'
        + data_text
    )
    gemini_models = ['gemini-2.5-flash-lite', 'gemini-2.5-flash', 'gemini-2.0-flash', 'gemini-1.5-flash']

    def call(k):
        is_g = not k.startswith('gsk_')
        if is_g:
            last = None
            for model in gemini_models:
                u = (f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key=' + k)
                r = requests.post(u, json={'contents': [{'parts': [{'text': prompt}]}],
                                  'generationConfig': {'temperature': 0.4, 'maxOutputTokens': 400}}, timeout=30)
                if r.status_code in (404, 429, 500, 503):
                    last = f'{model}→HTTP {r.status_code}'
                    continue
                r.raise_for_status()
                return r.json()['candidates'][0]['content']['parts'][0]['text']
            raise RuntimeError(f'所有 Gemini 模型皆不可用（{last}）')
        r = requests.post('https://api.groq.com/openai/v1/chat/completions',
                          headers={'Authorization': 'Bearer ' + k},
                          json={'model': 'openai/gpt-oss-120b',
                                'messages': [{'role': 'user', 'content': prompt}],
                                'temperature': 0.4, 'max_tokens': 400}, timeout=30)
        r.raise_for_status()
        return r.json()['choices'][0]['message']['content']

    for k, label in [(key, '主要'), (key2, '備用')]:
        if not k:
            continue
        for attempt in range(1, 4):
            try:
                txt = call(k).strip().replace('\n', ' ')
                print(f'AI 白話摘要（{label} Key，第 {attempt} 次）完成')
                return txt
            except Exception as ex:
                print(f'AI 白話摘要（{label} Key，第 {attempt} 次）失敗: {ex}')
                if attempt < 3:
                    time.sleep(3)
    return None


def lead_text(mk, k):
    ld = mk.get('lead', {}).get(k)
    if not ld:
        return None
    return '最強 ' + '、'.join(f'{n} {v:+.1f}%' for n, v in ld['top']) + f"；最弱 {ld['bottom'][0]} {ld['bottom'][1]:+.1f}%"


def markets_section(h, mk):
    """各市場強弱＋快訊＋行程（2026-12-21 加）"""
    p = lambda v: '—' if v is None else f'{v:+.1f}%'
    h.append('<h3>各市場強弱比較</h3>')
    for k, lab in (('m1', '近 1 個月'), ('m3', '近 3 個月')):
        if lead_text(mk, k):
            h.append(f'<p><b>{lab}</b>：{e(lead_text(mk, k))}</p>')
    h.append('<table><tr><th>市場</th><th>類別</th><th>1日</th><th>1週</th><th>1月</th><th>3月</th><th>今年</th><th>50／200日均線</th></tr>' + ''.join(
        f"<tr><td>{e(x['name'])}</td><td>{e(x['cls'])}</td>" + ('<td colspan=6>抓取失敗</td></tr>' if 'error' in x else
        ''.join(f'<td>{p(x[c])}</td>' for c in ('d', 'w', 'm1', 'm3', 'ytd')) + f"<td>{e(x['ma'] or '—')}</td></tr>") for x in mk['markets']) + '</table>'
        "<p class='mr-disc'>已發生的漲跌，不是預測或買賣建議。TradingView 延遲報價；債券以 ETF 價格計，不含配息。</p>")
    if mk['flashes']:
        h.append('<h4>市場快訊</h4><ul>' + ''.join(f"<li>{'🔴 ' if x['important'] else ''}{e(x['time'])}　{e(x['text'])}</li>" for x in mk['flashes'])
                 + "</ul><p class='mr-disc'>來源：<a href='https://www.jin10.com/' target='_blank' rel='noopener'>金十數據</a>，報告產生前最新一批中與市場相關的標題，未另行查證。🔴 為金十標記的重要快訊。</p>")
    if mk['events']:
        h.append('<h4>未來 7 天重要數據（台灣時間）</h4><table><tr><th>時間</th><th>項目</th><th>預期</th><th>前值</th></tr>' + ''.join(
            f"<tr><td>{e(x['time'])}</td><td>{e(x['name'])}</td><td>{e(x['forecast'])}</td><td>{e(x['prev'])}</td></tr>" for x in mk['events']) + '</table>')


def izaax_section(h, iz):
    """美國 Izaax 4 週期區塊（《景氣循環投資》框架，2026-12-06 加）"""
    lc = iz['late_boom_count']
    h.append(f"<h3>美國 Izaax 4 週期（《景氣循環投資》框架，與美林時鐘並列）</h3>"
             f"<p><b>目前：{e(iz['phase'])}</b>（自 {e(iz['since'])}）→ 下一階段：{e(iz['next_phase'])}<br>{e(iz['note'])}</p>"
             f"<p class='mr-disc'>書中規則：復甦→成長→榮景→衰退只依序前進，不跳過不倒退。{e(iz['disclaimer'])}</p>")
    h.append('<table><tr><th>階段條件</th><th>符合</th><th>內容</th></tr>' + ''.join(
        f"<tr><td>{e(k)}</td><td>{'✅' if v['met'] else '—'}</td><td>{e(v['detail'])}</td></tr>" for k, v in iz['evidence'].items()) + '</table>')
    tbl = lambda xs: ('<table><tr><th>燈</th><th>指標</th><th>現況</th><th>書中依據</th></tr>' + ''.join(
        f"<tr><td>{x['light']}</td><td>{e(x['item'])}</td><td>{e(x['fact'])}</td><td>{e(x['basis'])}</td></tr>" for x in xs) + '</table>')
    h.append(f"<h4>榮景尾聲警示清單（🔴{lc['red']}｜🟡{lc['yellow']}）</h4>"
             + ('<p class="mr-disc">目前在榮景期，此清單是書中判斷「榮景是否接近結束」的重點。</p>' if iz['phase'] == '榮景期'
                else '<p class="mr-disc">此清單主要在榮景期使用，目前階段僅供參考。</p>') + tbl(iz['late_boom']))
    h.append(f"<h4>衰退落底／復甦起點訊號（亮 {iz['bottom_count']}/{len(iz['bottom'])}）</h4>"
             + ('<p class="mr-disc">目前在衰退期，此清單用來判斷是否落底。</p>' if iz['phase'] == '衰退期'
                else '<p class="mr-disc">此清單只在衰退期才有判斷意義；非衰退期亮燈多屬正常，不代表任何訊號。</p>') + tbl(iz['bottom']))
    if iz['facts']:
        h.append('<p>' + '｜'.join(f'{e(k)}：{e(v)}' for k, v in iz['facts'].items()) + '</p>')
    h.append(f"<div class='mr-warn'><b>📖 書中「{e(iz['phase'])}」觀點（僅供對照，非建議）</b><p>{e(iz['book_view'])}</p>"
             "<p class='mr-disc'>原書撰寫於 2019 年，為作者個人觀點；本報告不據此提出任何買賣或配置建議。</p></div>")
    if iz['errors']:
        h.append('<p class="mr-disc">Izaax 資料警示：' + '、'.join(e(x) for x in iz['errors']) + '</p>')


def twcycle_section(h, tc):
    """台股市場週期＋籌碼區塊（2026-12-23 加）"""
    HG = {'避險': '🛡️', '真看空': '🔻', '真看多': '🔺', '偏多': '🔺', '避險解除': '↔️', '不明顯': '⚖️', '資料不足': '❔'}
    h.append(f"<h3>台股市場週期與籌碼（與美林時鐘並列）</h3>"
             f"<p><b>目前：{e(tc['phase'])}</b>（自 {e(tc['since'])}，資料至 {e(tc['data_date'])}）→ 下一階段：{e(tc['next_phase'])}<br>{e(tc['note'])}</p>"
             f"<p><b>外資期貨是避險還是看空？</b> {HG.get(tc['hedge']['label'], '')}{e(tc['hedge']['label'])}：{e(tc['hedge']['text'])}</p>"
             "<p class='mr-disc'>初升→主升→末升→修正只依序前進；跌幅夠深可直接進修正期。美林看景氣，這裡看指數位置與籌碼。</p>")
    h.append('<table><tr><th>籌碼</th><th>現況</th></tr>' + ''.join(f'<tr><td>{e(k)}</td><td>{e(v)}</td></tr>' for k, v in tc['chips']) + '</table>')
    h.append('<table><tr><th>階段</th><th>判斷規則</th><th>符合</th><th>條件</th></tr>' + ''.join(
        f"<tr><td>{e(st)}</td><td>{e(tc['rules'][st])}</td><td>{m}</td><td>{e(t)}</td></tr>"
        for st, items in tc['conditions'].items() for m, t in items) + '</table>')
    h.append('<p>近期階段變化：' + '；'.join(f'{e(d)} {e(p)}（{e(w)}）' for d, p, w in tc['history'][-5:]) + '</p>')
    h.append('<ul class="mr-disc">' + ''.join(f'<li>{e(c)}</li>' for c in tc['caveats']) + f"</ul><p class='mr-disc'>{e(tc['disclaimer'])}</p>")


def main():
    out_dir = sys.argv[1]
    slot = 'pm' if '--slot' in sys.argv and sys.argv[sys.argv.index('--slot') + 1] == 'pm' else 'am'
    os.makedirs(out_dir, exist_ok=True)
    reg, tg_, us, tw = jl('macro_regime.json'), jl('macro_targets.json'), jl('macro.json')['series'], jl('macro_tw.json')
    hist = None
    try:
        hist = jl('macro_history_stats.json')
    except FileNotFoundError:
        print('macro_history_stats.json 不存在，略過歷史統計區塊')
    mk = None
    try:
        mk = jl('macro_markets.json')
    except FileNotFoundError:
        print('macro_markets.json 不存在，略過各市場強弱區塊')
    iz = None
    try:
        iz = jl('macro_izaax.json')
    except FileNotFoundError:
        print('macro_izaax.json 不存在，略過 Izaax 區塊')
    tc = None
    try:
        tc = jl('tw_market_cycle.json')
    except FileNotFoundError:
        print('tw_market_cycle.json 不存在，略過台股市場週期區塊')
    tpe = datetime.now(timezone(timedelta(hours=8)))
    stamp = tpe.strftime('%Y-%m-%d %H:%M')

    # ---------- HTML ----------
    h = [f'<h2>總經循環報告 <small>{e(stamp)}（台北）{"早報" if slot=="am" else "晚報"}</small></h2>',
         '<p class="mr-disc">框架推演與公開資料整理，非預測、非投資建議。門檻為假設值。</p>']

    ai_text = None
    if requests is not None:
        parts = [f"階段：{reg['regime']}"]
        parts += [f"{r['dim']} {r['dir']} {r['fact']}" for r in reg['scorecard']]
        if reg['triggers']:
            parts.append('觸發：' + '；'.join(reg['triggers']))
        for g, v in tg_['groups'].items():
            if v['etfs']:
                top3 = '、'.join(f"{x['id']}({x['name']}){fmt(x.get('ret_1m'),'%')}" for x in v['etfs'][:3])
                parts.append(f'{g} 候選前3：{top3}')
        if hist:
            cr = hist['current_reading']
            parts.append(f"10Y-2Y利差 {cr['yield_curve']['value']}（{cr['yield_curve'].get('state') or ('倒掛中' if cr['yield_curve']['inverted_now'] else '未倒掛')}）")
            parts.append(f"CPI年增分位 {cr['cpi_yoy']['bucket']}，歷史此分位12個月後平均 {cr['cpi_yoy']['history_of_this_bucket']['12m']}")
            if cr['fed_6m_change']['state']:
                parts.append(f"Fed半年變動狀態 {cr['fed_6m_change']['state']}，歷史此狀態12個月後平均 {cr['fed_6m_change']['history_of_this_state']['12m']}")
        if iz:
            lc = iz['late_boom_count']
            parts.append(f"美國 Izaax 4週期（書中框架）：{iz['phase']}；榮景尾聲警示 紅燈{lc['red']}項、黃燈{lc['yellow']}項；"
                         + '；'.join(f"{x['item']}:{x['fact']}" for x in iz['late_boom'] if x['level'] in ('red', 'yellow')))
        if tc:
            parts.append(f"台股市場週期：{tc['phase']}；外資期貨判讀：{tc['hedge']['label']}（{tc['hedge']['text']}）；"
                         + '；'.join(f'{k}:{v}' for k, v in tc['chips']))
        if mk:
            parts += [f'各市場{lab}：{lead_text(mk, k)}' for k, lab in (('m1', '近1月'), ('m3', '近3月')) if lead_text(mk, k)]
        ai_text = ai_summary('\n'.join(parts))
    if ai_text:
        h.append(f'<div class="mr-warn"><b>🤖 AI 白話摘要</b><p>{e(ai_text)}</p><p class="mr-disc">AI 僅改寫已算好的事實，不預測漲跌、不給買賣建議，數字皆來自下方各節。</p></div>')

    h.append('<h3>階段判斷</h3><ul>' + ''.join(f'<li><b>{e(k)}</b>：{e(v)}</li>' for k, v in reg['regime'].items()) + '</ul>')
    if tc:
        twcycle_section(h, tc)
    if mk:
        markets_section(h, mk)
    bc = reg.get('bias_count')
    if bc:
        h.append(f"<p><b>對股市的框架傾向</b>：🔺偏多 {bc['偏多']} 項｜🔻偏空 {bc['偏空']} 項｜⚖️中性 {bc['中性']} 項"
                 "<br><span class='mr-disc'>依教科書對應：成長上升偏多；通膨、利率、油價上升偏空。是「該方向通常被視為利多或利空」，不是股價預測。</span></p>")
    if reg['triggers']:
        h.append('<div class="mr-warn"><b>需重新檢視（§9 觸發）</b><ul>' + ''.join(f'<li>{e(t)}</li>' for t in reg['triggers']) + '</ul></div>')
    if reg['warnings']:
        h.append('<div class="mr-warn"><b>資料警示</b><ul>' + ''.join(f'<li>{e(t)}</li>' for t in reg['warnings']) + '</ul></div>')
    BIAS_ICON = {'偏多': '🔺偏多', '偏空': '🔻偏空', '中性': '⚖️中性'}
    h.append('<h3>記分卡</h3><table><tr><th>維度</th><th>方向</th><th>對股市</th><th>事實</th><th>備註</th></tr>' + ''.join(
        f"<tr><td>{e(r['dim'])}</td><td>{ARROW.get(r['dir'], e(r['dir']))}</td><td>{BIAS_ICON.get(r.get('bias'), '—')}</td><td>{e(r['fact'])}</td><td>{e(r['note'])}</td></tr>" for r in reg['scorecard']) + '</table>')
    if iz:
        izaax_section(h, iz)

    h.append('<h3>美國指標</h3><table><tr><th>指標</th><th>最新</th><th>年增</th><th>資料日期</th></tr>')
    for sid, s in us.items():
        if 'error' in s:
            h.append(f"<tr><td>{e(s['name'])}</td><td colspan=3>抓取失敗</td></tr>")
        else:
            h.append(f"<tr><td>{e(s['name'])}</td><td>{e(str(s['value']))}</td><td>{fmt(s.get('yoy'), '%') if 'yoy' in s else '—'}</td><td>{e(s['date'])}</td></tr>")
    h.append('</table><h3>台灣指標</h3><table><tr><th>指標</th><th>最新</th><th>前值</th><th>日期</th><th>來源</th></tr>')
    for grp in ('auto', 'manual'):
        for k, v in tw[grp].items():
            h.append(f"<tr><td>{e(v['name'])}</td><td>{e(str(v['value']))}</td><td>{e(str(v.get('prev','—')))}</td><td>{e(v['date'])}</td><td>{e(v['source'][:40])}{'（手動）' if grp=='manual' and not v.get('auto') else ''}</td></tr>")
    h.append('</table>')

    h.append(f"<h3>目前階段對應類別的動能排名</h3><p class='mr-disc'>依目前美林階段查教科書對應類別，列出各類別近 1 個月漲幅前幾名（已漲過的結果），不是推薦清單、不代表接下來仍會漲。候選共 {tg_['universe_count']} 檔全市場 ETF；價格至 {e(tg_['price_data_date'])}、法人至 {e(tg_['inst_data_date'])}</p>")
    for g, v in tg_['groups'].items():
        h.append(f"<h4>{e(g)}：{e(v['sectors'])}（候選池 {v['candidate_pool_size']} 檔、流動性不足排除 {v.get('low_liquidity_excluded', 0)} 檔，取近1月動能前 {len(v['etfs'])} 名）</h4><table><tr><th>ETF</th><th>名稱</th><th>類別</th><th>1月%</th><th>3月%</th><th>距MA60%</th><th>20日均量(張)</th><th>法人5日(張)</th><th>提醒</th></tr>")
        for x in v['etfs']:
            h.append(f"<tr><td>{e(x['id'])}</td><td>{e(x['name'])}</td><td>{e(x['category'])}</td><td>{fmt(x.get('ret_1m'))}</td><td>{fmt(x.get('ret_3m'))}</td><td>{fmt(x.get('vs_ma60_pct'))}</td><td>{x.get('vol20','—')}</td><td>{x.get('inst_5d_total','—')}</td><td>{e(x['note'])}</td></tr>")
        h.append('</table>')
    if tg_.get('next_groups'):
        h.append("<h3>下一階段觀察（美林時鐘典型輪動：復甦→過熱→滯脹→衰退/寬鬆）</h3>"
                 "<p class='mr-disc'>若階段轉換，教科書對應類別的現況動能，供提前了解。<b>不代表會轉換、不是布局或買賣建議</b>；"
                 "階段轉換時間無法預知，也可能停留很久或不照順序。</p>")
        for st, v in tg_['next_groups'].items():
            if v.get('same_as'):
                h.append(f"<h4>{e(st)}（接在 {e(v['from'])} 之後）</h4><p>同上方「目前階段」的「{e(v['same_as'])}」清單，不重複列出。</p>")
                continue
            h.append(f"<h4>{e(st)}（接在 {e(v['from'])} 之後）：{e(v['sectors'])}（候選池 {v['candidate_pool_size']} 檔、流動性不足排除 {v.get('low_liquidity_excluded', 0)} 檔，近1月動能前 {len(v['etfs'])} 名）</h4>"
                     "<table><tr><th>ETF</th><th>名稱</th><th>類別</th><th>1月%</th><th>3月%</th><th>距MA60%</th><th>20日均量(張)</th><th>法人5日(張)</th><th>提醒</th></tr>")
            for x in v['etfs']:
                h.append(f"<tr><td>{e(x['id'])}</td><td>{e(x['name'])}</td><td>{e(x['category'])}</td><td>{fmt(x.get('ret_1m'))}</td><td>{fmt(x.get('ret_3m'))}</td><td>{fmt(x.get('vs_ma60_pct'))}</td><td>{x.get('vol20','—')}</td><td>{x.get('inst_5d_total','—')}</td><td>{e(x['note'])}</td></tr>")
            h.append('</table>')
    h.append('<h4>限制</h4><ul>' + ''.join(f'<li>{e(c)}</li>' for c in tg_['caveats']) + '</ul>')

    if hist:
        h.append('<h3>歷史統計對照（描述性統計，非預測）</h3>')
        h.append(f"<p class='mr-disc'>{e(hist['disclaimer'])}</p>")
        cr = hist['current_reading']
        h.append('<h4>現在的讀數 → 對照歷史上同類情況後來的樣子</h4><table><tr><th>指標</th><th>現在</th><th>歷史分類</th><th>3月後</th><th>6月後</th><th>12月後</th><th>樣本數</th></tr>')
        cb, cbh = cr['cpi_yoy']['bucket'], cr['cpi_yoy']['history_of_this_bucket']
        h.append(f"<tr><td>CPI年增分位</td><td>{fmt(cr['cpi_yoy']['value'],'%')}</td><td>{e(cb)}</td>"
                  f"<td>{fmt(cbh['3m'].get('avg'),'%')}(勝率{cbh['3m'].get('win_rate')}%)</td>"
                  f"<td>{fmt(cbh['6m'].get('avg'),'%')}(勝率{cbh['6m'].get('win_rate')}%)</td>"
                  f"<td>{fmt(cbh['12m'].get('avg'),'%')}(勝率{cbh['12m'].get('win_rate')}%)</td><td>{cbh['3m'].get('n')}</td></tr>")
        if cr['fed_6m_change']['state']:
            fs, fsh = cr['fed_6m_change']['state'], cr['fed_6m_change']['history_of_this_state']
            h.append(f"<tr><td>Fed半年變動</td><td>{fmt(cr['fed_6m_change']['value_pp'])}pp</td><td>{e(fs)}</td>"
                      f"<td>—</td><td>{fmt(fsh['6m'].get('avg'),'%')}(勝率{fsh['6m'].get('win_rate')}%)</td>"
                      f"<td>{fmt(fsh['12m'].get('avg'),'%')}(勝率{fsh['12m'].get('win_rate')}%)</td><td>{fsh['6m'].get('n')}</td></tr>")
        yc = cr['yield_curve']
        yst = yc.get('state') or ('倒掛中' if yc['inverted_now'] else '未倒掛')
        h.append(f"<tr><td>10Y-2Y殖利率利差</td><td>{fmt(yc['value'])}</td><td>{e(yst)}</td><td colspan=4>{e(yc.get('message') or '')}（3個月前 {fmt(yc.get('value_3m_ago'))}）</td><td>—</td></tr>")
        h.append('</table>')
        yi = hist['yield_curve_inversion']
        color = '#f85149' if yst in ('倒掛中', '剛解除倒掛') else ('#d29922' if yst == '接近倒掛' else '#3fb950')
        h.append(f"<div style='border-left:4px solid {color};padding:6px 10px;margin:8px 0'><b>殖利率曲線目前：{e(yst)}</b>（{e(yc['date'])} 利差 {fmt(yc['value'])}）</div>")
        h.append(f"<h4>殖利率倒掛週期全歷史（{e(hist['data_range']['t10y2y'][0])}~今，共 {len(yi['events'])} 輪）</h4><table><tr><th>倒掛起點</th><th>解除日</th><th>倒掛天數</th><th>最深</th><th>6月後</th><th>12月後</th><th>18月後</th><th>解除後12月</th></tr>")
        for ev in yi['events']:
            h.append(f"<tr><td>{e(ev['event_date'])}</td><td>{e(ev.get('end_date') or '進行中')}</td><td>{ev.get('neg_days','—')}</td><td>{fmt(ev.get('min_spread'))}</td>"
                      f"<td>{fmt(ev.get('ret_6m'),'%')}</td><td>{fmt(ev.get('ret_12m'),'%')}</td><td>{fmt(ev.get('ret_18m'),'%')}</td><td>{fmt(ev.get('ret_after_end_12m'),'%')}</td></tr>")
        sae = yi.get('summary_after_end_12m') or {}
        h.append(f"</table><p class='mr-disc'>彙總：6月後平均{fmt(yi['summary']['6m'].get('avg'),'%')}(n={yi['summary']['6m'].get('n')})、"
                  f"12月後平均{fmt(yi['summary']['12m'].get('avg'),'%')}(n={yi['summary']['12m'].get('n')})、"
                  f"18月後平均{fmt(yi['summary']['18m'].get('avg'),'%')}(n={yi['summary']['18m'].get('n')})、"
                  f"解除後12月平均{fmt(sae.get('avg'),'%')}(n={sae.get('n')})。{e(yi['note'])}</p>")
        h.append("<details open><summary><b>倒掛是什麼？會怎樣？利於什麼市場？</b></summary><div class='mr-disc' style='line-height:1.7'>"
                 "<p><b>是什麼</b>：正常時長天期（10年）利率高於短天期（2年）。倒掛＝2年 &gt; 10年，代表市場認為現在利率太緊、未來經濟會轉弱、Fed 終將降息。</p>"
                 "<p><b>會怎樣</b>：1976 年以來美國每次衰退前都出現過倒掛，但領先時間差很多（約 6～24 個月）。"
                 "<b>股市通常不是一倒掛就跌</b>——上表 12 個月後多數還是漲（例：1998、2022 輪）。"
                 "真正危險常在<b>「解除倒掛」</b>：短率因 Fed 急降息而大跌、曲線快速轉陡，往往就是衰退正式到來（2001、2007-08 都是解除後才大跌）。</p>"
                 "<p><b>各階段較有利的資產（歷史傾向，非保證）</b></p><ul>"
                 "<li><b>接近倒掛／剛倒掛</b>：股市常仍有末升段行情；短債、貨幣市場收益高，現金不吃虧。景氣循環股（原物料、金融、景氣敏感電子）開始要減碼。</li>"
                 "<li><b>倒掛中</b>：銀行獲利受壓（借短放長利差縮小）；防禦型股（公用事業、必需消費、醫療）、高股息、短天期債較抗跌；美元通常偏強。</li>"
                 "<li><b>解除倒掛（轉陡）</b>：長天期公債、黃金最常受惠（降息＋避險）；股市波動放大、偏空；新興市場與台股電子對美國衰退敏感，通常跟跌。</li>"
                 "<li><b>衰退落底後</b>：曲線陡峭、Fed 寬鬆，成長股與台股電子通常率先反彈（對應台股「初升段」）。</li></ul>"
                 "<p>※ 本表統計規則：轉正不到 60 個交易日又轉負算同一輪；整輪負值不足 20 個交易日視為雜訊（因此 2019-08 的短暫倒掛、2024-09 的回測零軸都不另計）。</p>"
                 "</div></details>")
        h.append(f"<p class='mr-disc'>{e(cr['how_to_read'])}｜市場代理為那斯達克指數(NASDAQCOM)，不是台股本身的歷史，見腳本說明。</p>")

    open(os.path.join(out_dir, 'report.html'), 'w', encoding='utf-8').write('\n'.join(h))

    # ---------- Telegram 短摘要 ----------
    L = [f"🌐 總經{'早' if slot=='am' else '晚'}報 {stamp}"]
    L += [f'{k}：{v}' for k, v in reg['regime'].items()]
    if tc:
        ch = dict(tc['chips'])
        L.append(f"台股市場週期：{tc['phase']}（自 {tc['since']}）｜外資期貨：{tc['hedge']['label']}")
        L.append(f"  外資現貨 {ch.get('外資現貨', '—')}")
        L.append(f"  融資 {ch.get('融資餘額', '—')[:40]}")
    if hist:
        yc = hist['current_reading']['yield_curve']
        mark = '🚨' if yc.get('alert') else '✅'
        L.append(f"{mark} 殖利率曲線 10Y-2Y {yc['value']}：{yc.get('state', '')}（3月前 {yc.get('value_3m_ago')}）")
    if iz:
        lc = iz['late_boom_count']
        L.append(f"美國 Izaax 週期：{iz['phase']}（榮景尾聲警示 🔴{lc['red']} 🟡{lc['yellow']}）" + ('⚠資料不足，沿用上次' if iz['note'].startswith('資料不足') else ''))
        for x in iz['late_boom']:
            if x['level'] == 'red':
                L.append(f"  🔴 {x['item']}：{x['fact'][:60]}")
    key = {r['dim']: r for r in reg['scorecard']}
    for d in ('台灣成長', '台灣通膨', '美國通膨', '大宗商品(WTI)'):
        if d in key:
            L.append(f"• {d} {ARROW.get(key[d]['dir'],'')}（{key[d].get('bias','')}）{key[d]['fact'][:72]}")
    if reg.get('bias_count'):
        bc = reg['bias_count']
        L.append(f"對股市框架傾向：偏多{bc['偏多']}／偏空{bc['偏空']}／中性{bc['中性']}（非預測）")
    if mk:
        for k, lab in (('m1', '近1月'), ('m3', '近3月')):
            if lead_text(mk, k):
                L.append(f'💹 {lab}{lead_text(mk, k)}')
        for x in mk['flashes'][:3]:
            L.append(f"📰 {x['time'][6:]} {x['text']}")
        if mk['events']:
            x = next((x for x in mk['events'] if x['name'].startswith('美國')), mk['events'][0])
            L.append(f"📅 {x['time']} {x['name']}（預期 {x['forecast']}，前值 {x['prev']}）")
    for t in reg['triggers']:
        L.append(f'⚠ {t}')
    ev = key.get('市場事件觀察')
    if ev and ev['note'].startswith('事件'):
        L.append(f"📉 {ev['note']}")
    for w in reg['warnings'][:3]:
        L.append(f'🕒 {w}')
    top = []
    for g, v in tg_['groups'].items():
        if v['etfs'] and v['etfs'][0].get('ret_1m') is not None:
            top.append(f"{g.split('·')[1]}:{v['etfs'][0]['id']}({v['etfs'][0]['ret_1m']:+.1f}%/月)")
    if top:
        L.append('動能領先 ' + '、'.join(dict.fromkeys(top)))
    L.append('完整報告需密碼（儀表板→🌐總經）。框架推演，非投資建議。')
    open(os.path.join(out_dir, 'tg.txt'), 'w', encoding='utf-8').write('\n'.join(L))
    print('\n'.join(L))


if __name__ == '__main__':
    main()
