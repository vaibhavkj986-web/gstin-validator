#!/usr/bin/env python3
"""GSTIN Validator — local web service.
Serves the HTML UI and proxies live GST-portal lookups (captcha solved in-process).
"""
import json
import os
import re
import sys
import time
import base64
import random
import queue
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from solver import solve  # noqa: E402

HOST = '0.0.0.0'
PORT = int(os.environ.get('PORT', 8765))

GST_RE = re.compile(r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$')
CS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def gval(c):
    return ord(c) - 55 if c.isalpha() else int(c)


def check_digit(s14):
    tot = 0
    for i, ch in enumerate(s14):
        v = gval(ch) * (2 if i % 2 else 1)
        tot += v // 36 + v % 36
    return CS[(36 - tot % 36) % 36]


def precheck(g):
    if not GST_RE.match(g):
        return 'format'
    if check_digit(g[:14]) != g[14]:
        return 'checksum'
    return 'ok'


# ---------------------------------------------------------------- portal ----
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


class PortalError(Exception):
    pass


class Portal:
    """Single-threaded playwright session against services.gst.gov.in."""

    def __init__(self):
        self.pw = None
        self.browser = None
        self.page = None
        self.queries = 0

    def ensure(self):
        self.last_used = time.time()
        if self.page is not None:
            return
        from playwright.sync_api import sync_playwright
        if self.pw is None:
            self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(
            headless=True,
            args=['--no-sandbox', '--disable-blink-features=AutomationControlled',
                  '--disable-dev-shm-usage', '--disable-gpu',
                  '--no-first-run', '--disable-extensions'])
        ctx = self.browser.new_context(user_agent=UA, viewport={'width': 1280, 'height': 900})
        self.page = ctx.new_page()
        self.page.goto('https://services.gst.gov.in/services/searchtp',
                       wait_until='domcontentloaded', timeout=60000)
        time.sleep(3)
        self.queries = 0

    def reset(self):
        for obj in (self.browser,):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass
        self.browser = None
        self.page = None

    def _captcha(self):
        cap = self.page.evaluate("""async () => {
            const r = await fetch('/services/captcha?rnd=' + Math.random());
            const buf = await r.arrayBuffer();
            let bin=''; const bytes=new Uint8Array(buf);
            for (let i=0;i<bytes.length;i++) bin+=String.fromCharCode(bytes[i]);
            return btoa(bin);
        }""")
        return base64.b64decode(cap)

    def _post(self, gstin, captcha):
        return self.page.evaluate("""async ([gstin, captcha]) => {
            try {
                const r = await fetch('/services/api/search/taxpayerDetails', {
                    method:'POST', headers:{'Content-Type':'application/json'},
                    body: JSON.stringify({gstin, captcha})
                });
                return await r.text();
            } catch(e) { return 'JSERR:' + e.message; }
        }""", [gstin, captcha])

    def query(self, gstin, cancel_event=None):
        """Return {'found': bool, 'data': {...}} or {'found': False, 'errorCode': ...}."""
        last_err = None
        for _ in range(10):
            if cancel_event is not None and cancel_event.is_set():
                return {'found': False, 'errorCode': 'CANCELLED'}
            try:
                cap = self._captcha()
                guess, _ = solve(cap)
            except Exception as e:
                last_err = 'solve: %s' % e
                time.sleep(1.5)
                continue
            if len(guess) != 6 or not guess.isalnum():
                continue
            try:
                resp = self._post(gstin, guess)
            except Exception as e:
                raise PortalError(str(e))
            if not resp or resp.startswith('JSERR'):
                last_err = resp or 'empty'
                time.sleep(1.5)
                continue
            try:
                j = json.loads(resp)
            except Exception:
                last_err = 'badjson: %s' % resp[:80]
                time.sleep(1)
                continue
            ec = j.get('errorCode') or (j.get('error') or {}).get('error_cd')
            if ec == 'SWEB_9000':
                continue  # wrong captcha -> retry
            if j.get('gstin') or j.get('lgnm'):
                return {'found': True, 'data': j}
            return {'found': False, 'errorCode': ec or 'UNKNOWN',
                    'message': j.get('message') or (j.get('error') or {}).get('message')}
        return {'found': False, 'errorCode': 'CAPTCHA_FAIL', 'message': last_err}


portal = Portal()
CACHE = {}
CACHE_FILE = os.path.join(ROOT, 'cache.jsonl')
try:
    for _line in open(CACHE_FILE):
        _line = _line.strip()
        if _line:
            _o = json.loads(_line)
            CACHE[_o['g']] = _o['r']
except FileNotFoundError:
    pass
except Exception:
    traceback.print_exc()

JOBS = {}
JOBS_Q = queue.Queue()
JOBS_LOCK = threading.Lock()


def cache_put(g, res):
    CACHE[g] = res
    try:
        with open(CACHE_FILE, 'a') as _f:
            _f.write(json.dumps({'g': g, 'r': res}) + '\n')
    except Exception:
        pass


def data_subset(d):
    pradr = d.get('pradr') or {}
    return {
        'gstin': d.get('gstin', ''),
        'lgnm': d.get('lgnm', ''),
        'tradeNam': d.get('tradeNam', ''),
        'sts': d.get('sts', ''),
        'rgdt': d.get('rgdt', ''),
        'cxdt': d.get('cxdt', ''),
        'ctb': d.get('ctb', ''),
        'dty': d.get('dty', ''),
        'adr': pradr.get('adr', ''),
        'nba': ', '.join(d.get('nba') or []),
        'stj': d.get('stj', ''),
        'ctj': d.get('ctj', ''),
        'einvoiceStatus': d.get('einvoiceStatus', ''),
        'adhrVFlag': d.get('adhrVFlag', ''),
        'ekycVFlag': d.get('ekycVFlag', ''),
        'cmpRt': d.get('cmpRt', ''),
        'isFieldVisitConducted': d.get('isFieldVisitConducted', ''),
    }


def worker():
    while True:
        job = JOBS_Q.get()
        try:
            job['status'] = 'running'
            portal_ok = True
            for i, g in enumerate(job['gstins']):
                if job.get('cancel'):
                    job['status'] = 'cancelled'
                    break
                job['current'] = g
                pre = precheck(g)
                if g in CACHE:
                    res = dict(CACHE[g])
                else:
                    res = None
                    if portal_ok:
                        for attempt in range(3):
                            try:
                                portal.ensure()
                                res = portal.query(g)
                                # refresh session periodically
                                portal.queries += 1
                                if portal.queries >= 45:
                                    portal.reset()
                                break
                            except Exception as e:
                                traceback.print_exc()
                                portal.reset()
                                time.sleep(3)
                        if res is None:
                            res = {'found': False, 'errorCode': 'PORTAL_UNREACHABLE',
                                   'message': 'portal session failed'}
                            portal_ok = False
                    else:
                        res = {'found': False, 'errorCode': 'PORTAL_UNREACHABLE'}
                    if res.get('errorCode') not in ('CAPTCHA_FAIL', 'PORTAL_UNREACHABLE', 'CANCELLED'):
                        cache_put(g, res)
                rec = {'gstin': g, 'pre': pre}
                if res.get('found'):
                    rec['found'] = True
                    rec['data'] = data_subset(res['data'])
                else:
                    rec['found'] = False
                    rec['errorCode'] = res.get('errorCode')
                    rec['message'] = res.get('message')
                job['results'].append(rec)
                job['done'] += 1
                if not job.get('cancel'):
                    time.sleep(random.uniform(0.5, 0.9))
            else:
                job['status'] = 'done'
            if job.get('cancel') and job['status'] != 'cancelled':
                job['status'] = 'cancelled'
        except Exception:
            traceback.print_exc()
            job['status'] = 'error'
            job['error'] = traceback.format_exc(limit=2)
        finally:
            JOBS_Q.task_done()


threading.Thread(target=worker, daemon=True).start()


def _portal_reaper():
    """Close the idle browser after 10 min so free-tier RAM stays low."""
    while True:
        time.sleep(60)
        try:
            if portal.page is not None and time.time() - getattr(portal, 'last_used', 0) > 600:
                portal.reset()
        except Exception:
            pass


threading.Thread(target=_portal_reaper, daemon=True).start()


# ----------------------------------------------------------------- http ----
class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        sys.stderr.write("[http] %s\n" % (fmt % args))

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype, download=None):
        with open(path, 'rb') as f:
            body = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        if download:
            self.send_header('Content-Disposition', 'attachment; filename="%s"' % download)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(n) or b'{}')

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/api/ping':
            return self._json({'ok': True, 'service': 'gst-validator'})
        if path in ('/', '/index.html'):
            return self._file(os.path.join(ROOT, 'index.html'),
                              'text/html; charset=utf-8')
        if path == '/api/full-list':
            try:
                gs = [l.strip() for l in open(os.path.join(ROOT, 'gstins_final.txt')) if l.strip()]
                return self._json({'gstins': gs})
            except Exception as e:
                return self._json({'error': str(e)}, 500)
        if path == '/api/export':
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            ids = [x for x in (q.get('job') or [''])[0].split(',') if x]
            rows, seen = [], set()
            with JOBS_LOCK:
                for jid in ids:
                    job = JOBS.get(jid)
                    if job:
                        for r in job['results']:
                            if r['gstin'] not in seen:
                                seen.add(r['gstin'])
                                rows.append(r)
            if not rows:
                return self._json({'error': 'no results for that job'}, 404)
            return self._build_xlsx(rows)
        if path.startswith('/api/job/'):
            jid = path.rsplit('/', 1)[-1]
            with JOBS_LOCK:
                job = JOBS.get(jid)
                if not job:
                    return self._json({'error': 'unknown job'}, 404)
                try:
                    offset = int(self.path.split('offset=')[1].split('&')[0])
                except Exception:
                    offset = 0
                return self._json({
                    'status': job['status'],
                    'total': job['total'],
                    'done': job['done'],
                    'current': job.get('current'),
                    'offset': offset,
                    'new': job['results'][offset:],
                    'error': job.get('error'),
                })
        self.send_response(404)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_POST(self):
        path = self.path.split('?')[0]
        try:
            body = self._body()
        except Exception:
            return self._json({'error': 'bad json'}, 400)

        if path == '/api/validate':
            gstins = body.get('gstins') or []
            gstins = [str(g).strip().upper() for g in gstins if str(g).strip()]
            seen, uniq = set(), []
            for g in gstins:
                if g not in seen:
                    seen.add(g)
                    uniq.append(g)
            if not uniq:
                return self._json({'error': 'no GSTINs supplied'}, 400)
            if len(uniq) > 600:
                return self._json({'error': 'max 600 GSTINs per run'}, 400)
            jid = '%08x' % random.getrandbits(32)
            job = {'id': jid, 'gstins': uniq, 'results': [], 'done': 0,
                   'total': len(uniq), 'status': 'queued', 'cancel': False,
                   'created': time.time()}
            with JOBS_LOCK:
                JOBS[jid] = job
                if len(JOBS) > 40:
                    for k in sorted(JOBS, key=lambda k: JOBS[k]['created'])[:10]:
                        if JOBS[k]['status'] in ('done', 'cancelled', 'error'):
                            del JOBS[k]
            JOBS_Q.put(job)
            return self._json({'job': jid, 'total': job['total']})

        if path == '/api/cancel':
            jid = body.get('job')
            with JOBS_LOCK:
                job = JOBS.get(jid)
                if job:
                    job['cancel'] = True
            return self._json({'ok': True})

        if path == '/api/export':
            rows = body.get('results') or []
            return self._build_xlsx(rows)

        self._json({'error': 'not found'}, 404)

    # ----------------------------------------------------------- export ----
    def _build_xlsx(self, rows):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter
        wb = Workbook()
        ws = wb.active
        ws.title = 'GSTIN Validation'
        headers = [
            ('S.No.', 7), ('GSTIN', 20), ('Format & Checksum', 17),
            ('Trade Name', 40), ('Legal Name of Business', 40), ('Status', 14),
            ('Date of Registration', 18), ('Constitution of Business', 24),
            ('Type of Taxpayer', 14), ('Principal Place of Business', 52),
            ('Nature of Business', 38), ('Jurisdiction - State (GST)', 42),
            ('Jurisdiction - Centre (CBIC)', 42), ('Cancellation Date', 16),
            ('e-Invoice Applicable', 16), ('Aadhaar Verification', 16),
            ('e-KYC Verification', 16), ('Composition Type', 14),
            ('Field Visit Conducted', 16), ('GST Portal Lookup Result', 24),
        ]
        hdr_fill = PatternFill('solid', fgColor='1F4E79')
        hdr_font = Font(bold=True, color='FFFFFF', size=10)
        thin = Side(style='thin', color='B0B0B0')
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        for c, (h, w) in enumerate(headers, 1):
            cell = ws.cell(row=1, column=c, value=h)
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.border = border
            ws.column_dimensions[get_column_letter(c)].width = w
        ws.row_dimensions[1].height = 34
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = 'A1:%s1' % get_column_letter(len(headers))

        green = PatternFill('solid', fgColor='C6EFCE')
        red = PatternFill('solid', fgColor='FFC7CE')
        amber = PatternFill('solid', fgColor='FFEB9C')
        pre_lbl = {'ok': 'Valid', 'checksum': 'Checksum mismatch',
                   'format': 'Invalid format'}

        for idx, r in enumerate(rows):
            row = idx + 2
            g = r.get('gstin', '')
            pre = r.get('pre', '')
            d = r.get('data') or {}
            if r.get('found'):
                lookup = 'Found on GST portal'
                sts = d.get('sts', '')
            else:
                ec = r.get('errorCode') or ''
                if ec in ('SWEB_9032', 'SWEB_9035'):
                    lookup = 'Not found (invalid GSTIN)'
                elif ec == 'CAPTCHA_FAIL':
                    lookup = 'Lookup failed (captcha)'
                elif ec == 'PORTAL_UNREACHABLE':
                    lookup = 'Portal unreachable'
                elif ec == 'CANCELLED':
                    lookup = 'Cancelled by user'
                else:
                    lookup = ('Error %s' % ec).strip()
                sts = 'NOT FOUND'
            vals = [
                idx + 1, g, pre_lbl.get(pre, pre),
                d.get('tradeNam', ''), d.get('lgnm', ''), sts,
                d.get('rgdt', ''), d.get('ctb', ''), d.get('dty', ''),
                d.get('adr', ''), d.get('nba', ''), d.get('stj', ''),
                d.get('ctj', ''), d.get('cxdt', '') or '',
                d.get('einvoiceStatus', ''), d.get('adhrVFlag', ''),
                d.get('ekycVFlag', ''), d.get('cmpRt', ''),
                d.get('isFieldVisitConducted', ''), lookup,
            ]
            for c, v in enumerate(vals, 1):
                cell = ws.cell(row=row, column=c, value=v)
                cell.border = border
                cell.alignment = Alignment(vertical='top',
                                           wrap_text=(c in (4, 5, 10, 11, 12, 13)))
                cell.font = Font(size=10)
            sc = ws.cell(row=row, column=6)
            sc.font = Font(size=10, bold=True)
            if r.get('found'):
                sc.fill = green
            elif sts == 'NOT FOUND':
                sc.fill = red
            pc = ws.cell(row=row, column=3)
            if pre == 'ok':
                pc.fill = green
            else:
                pc.fill = amber if pre else red

        ws2 = wb.create_sheet('Summary')
        ws2['A1'] = 'GSTIN Validation Report'
        ws2['A1'].font = Font(bold=True, size=14)
        found = sum(1 for r in rows if r.get('found'))
        from collections import Counter
        sts_counts = Counter((r.get('data') or {}).get('sts', 'NOT FOUND')
                             for r in rows if r.get('found'))
        lines = [
            ('Source', 'GSTIN Validator web app'),
            ('Validation source',
             'GST Portal - https://services.gst.gov.in/services/searchtp'),
            ('Date of validation', os.environ.get('DATE_OVERRIDE') or time.strftime('%Y-%m-%d')),
            ('Total GSTINs', len(rows)),
            ('Found on portal', found),
            ('Not found', len(rows) - found),
        ]
        r = 3
        for k, v in lines:
            ws2.cell(row=r, column=1, value=k).font = Font(bold=True)
            ws2.cell(row=r, column=2, value=v)
            r += 1
        r += 1
        ws2.cell(row=r, column=1, value='Status breakdown').font = Font(bold=True)
        r += 1
        for k, v in sorted(sts_counts.items(), key=lambda kv: -kv[1]):
            ws2.cell(row=r, column=1, value=k)
            ws2.cell(row=r, column=2, value=v)
            r += 1
        ws2.column_dimensions['A'].width = 28
        ws2.column_dimensions['B'].width = 95

        out = os.path.join(ROOT, 'export_%s.xlsx' % time.strftime('%Y%m%d_%H%M%S'))
        wb.save(out)
        try:
            os.makedirs(os.path.join(ROOT, 'exports'), exist_ok=True)
            wb.save(os.path.join(ROOT, 'exports', 'GSTIN_Validation_Report.xlsx'))
        except Exception:
            traceback.print_exc()
        return self._file(out, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                          download='GSTIN_Validation_Report.xlsx')


def main():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print('GSTIN Validator listening on %s:%d' % (HOST, PORT), flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
