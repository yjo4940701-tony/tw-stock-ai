"""FRED 共用抓取。有 FRED_API_KEY → 官方 API；沒有 → 免 key CSV（2026-12-19 起網站以 403 擋程式）。
收到 403 就不再重試後續序列，避免整個流程拖十幾分鐘。"""
import csv, io, json, os, subprocess, time

CSV = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id='
API = 'https://api.stlouisfed.org/fred/series/observations?file_type=json&series_id='
_blocked = False


def fetch(sid):
    """回傳 [(日期, 值)]，由舊到新；失敗丟例外，不補假值。"""
    global _blocked
    if _blocked:
        raise RuntimeError('FRED 拒絕存取(403)，需設定 FRED_API_KEY')
    key = os.environ.get('FRED_API_KEY', '').strip()
    url = f'{API}{sid}&api_key={key}' if key else CSV + sid
    err = ''
    for i in range(3):
        # 網址走 stdin，不讓 key 出現在程序參數或錯誤訊息
        p = subprocess.run(['curl', '-s', '-m', '45', '-w', '\n%{http_code}', '-K', '-'],
                           input=f'url = "{url}"\n'.encode(), capture_output=True, timeout=60)
        body, _, code = p.stdout.decode('utf-8', 'replace').rpartition('\n')
        if p.returncode == 0 and code == '200':
            if key:
                rows = [(o['date'], o['value']) for o in json.loads(body)['observations']]
            else:
                rows = [tuple(r[:2]) for r in list(csv.reader(io.StringIO(body)))[1:]]
            return [(d, float(v)) for d, v in rows if v not in ('', '.')]
        err = f'curl exit {p.returncode}, HTTP {code}'
        if code == '403' and not key:
            _blocked = True
            raise RuntimeError('FRED 拒絕存取(403)，需設定 FRED_API_KEY')
        if code == '400':
            break  # key 或序列代號錯，重試無用
        time.sleep(3)
    raise RuntimeError(err)
