"""Loopback-only dashboard. Start with python dashboard.py."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
import traceback
import webbrowser
from http.client import HTTPConnection

import briefing
import collector

LOCK = Lock()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, mime='application/json'):
        raw = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime+'; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(raw)

    @property
    def host(self):
        return '127.0.0.1:'+str(self.server.server_port)

    def do_GET(self):
        if self.headers.get('Host') != self.host:
            return self.reply(403,'{}')
        if self.path == '/':
            return self.reply(200,briefing.page(briefing.snapshot(collector.DB)),'text/html')
        if self.path == '/health':
            return self.reply(200,'{"app":"software-brief"}')
        if self.path == '/briefs':
            return self.reply(200,json.dumps(briefing.snapshot(collector.DB)))
        if self.path == '/favicon.ico':
            return self.reply(204,'')
        return self.reply(404,'{}')

    def do_POST(self):
        if (self.path != '/refresh' or self.headers.get('Host') != self.host
                or self.headers.get('Origin') != 'http://'+self.host
                or self.headers.get('X-Local-Refresh') != '1'):
            return self.reply(403,'{}')
        if not LOCK.acquire(blocking=False):
            return self.reply(409,'{}')
        try:
            data = collector.collect()
            collector.report(data)
            briefing.export(collector.DB)
            result = briefing.snapshot(collector.DB)
        except Exception:
            traceback.print_exc()
            return self.reply(500,'{}')
        finally:
            LOCK.release()
        self.reply(200,json.dumps(result))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--export', action='store_true')
    parser.add_argument('--port',type=int,default=8765)
    args=parser.parse_args()
    collector.initialize(collector.DB)
    briefing.export(collector.DB)
    if not args.export:
        try:
            listener=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
        except OSError:
            # A second launch should open the existing local dashboard.
            conn=HTTPConnection('127.0.0.1',args.port,timeout=2)
            try:
                conn.request('GET','/health')
                if conn.getresponse().read(100)!=b'{"app":"software-brief"}':
                    raise SystemExit('Dashboard port in use. Choose another --port.')
            finally:
                conn.close()
            if not args.no_browser:
                webbrowser.open(f'http://127.0.0.1:{args.port}/')
            raise SystemExit(0)
        with listener as server:
            url='http://127.0.0.1:'+str(server.server_port)+'/'
            print('Open',url,'- Press Ctrl+C to stop.',flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass

