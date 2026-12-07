"""Serves qa/fixtures/ddg.html for every GET and POST on :8899.

web_search POSTs {q, kl} to the search endpoint (backend/app/agent/web.py), and python's
SimpleHTTPRequestHandler answers POST with 501 -- so the fixture needs this two-line handler.
Used by qa/run_all.sh through SEARCH_ENDPOINT; the parser itself is the real one.
"""
import http.server, os

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ddg.html")


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self):
        with open(FIXTURE, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    do_GET = do_POST = do_HEAD = _send

    def log_message(self, *a):
        pass


http.server.HTTPServer(("127.0.0.1", int(os.environ.get("FIXTURE_PORT", "8899"))), Handler).serve_forever()
