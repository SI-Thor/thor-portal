#!/usr/bin/env python3
"""Tiny :80 -> :8100 redirect so http://thor.local just works on phones."""
from http.server import BaseHTTPRequestHandler, HTTPServer

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        host = (self.headers.get("Host") or "thor.local").split(":")[0]
        self.send_response(302)
        self.send_header("Location", f"http://{host}:8100{self.path}")
        self.end_headers()
    def do_POST(self):
        self.do_GET()
    def log_message(self, *a):
        pass

HTTPServer(("0.0.0.0", 80), H).serve_forever()
