"""Loopback-only local AfterMidnight web demo. No public server is started.

Usage: python web/serve.py [--port 8765] [--model qwen3:1.7b]
Set SENTRY_DSN only in the local environment if you intend to send real traces.
Raw interactive prompts are not included in tracing. No secret is sent to the browser.
"""
from __future__ import annotations
import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import aftermidnight as agent
from export_replay import public_row

FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/results.json": ("results.json", "application/json; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/favicon.ico": ("favicon.svg", "image/svg+xml"),
}
COMPARE_LOCK = Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Avoid recording arbitrary browser URLs, query strings, or prompts.
        return

    def _send(self, status, mime, data):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; connect-src 'self'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, status, data):
        self._send(status, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8"))

    def _allowed(self):
        port = self.server.server_address[1]
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self._json(403, {"error": "Use the loopback URL directly."})
            return False
        return True

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._allowed():
            return
        path = urlsplit(self.path).path
        if path == "/api/status":
            return self._json(200, {"local": True, "model": self.server.model})
        entry = FILES.get(path)
        if entry is None:
            return self._json(404, {"error": "Not found."})
        filename, mime = entry
        try:
            data = (HERE / filename).read_bytes()
        except FileNotFoundError:
            return self._json(404, {"error": "Recorded benchmark not exported yet."})
        return self._send(200, mime, data)

    def do_POST(self):
        if not self._allowed():
            return
        if urlsplit(self.path).path != "/api/compare":
            return self._json(404, {"error": "Not found."})
        expected = "http://" + self.headers.get("Host", "")
        origin = self.headers.get("Origin", "")
        if origin != expected or self.headers.get_content_type() != "application/json":
            return self._json(403, {"error": "Only a same-origin local browser may run the comparison."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 5000:
                raise ValueError()
            body = json.loads(self.rfile.read(length))
            q = body.get("question") if isinstance(body, dict) else None
            if not isinstance(q, str) or not 1 <= len(q.strip()) <= 700:
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            return self._json(400, {"error": "Supply a question with 1–700 characters."})
        if not COMPARE_LOCK.acquire(blocking=False):
            return self._json(409, {"error": "Another comparison is running locally."})
        try:
            outputs = {}
            for name, variant in (("baseline", "baseline"), ("fixed", "improved")):
                result = agent.run_agent(q.strip(), variant=variant, model=self.server.model,
                                         case_id="interactive_web", trace_synthetic=False)
                row = public_row(result)
                # Correlation identifier is available ONLY for the local demo. Static
                # report export intentionally never carries these identifiers.
                if result.get("trace_id"):
                    row["trace_id"] = str(result["trace_id"])
                outputs[name] = row
            agent.flush_traces()
            return self._json(200, outputs)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            return self._json(500, {"error": "The local agent or trace flush failed. Check the local runner configuration."})
        finally:
            COMPARE_LOCK.release()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--model", default=agent.DEFAULT_MODEL)
    args = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.model = args.model
    print(f"AfterMidnight local demo: http://127.0.0.1:{args.port}/", flush=True)
    print("Uses the fictional timetable only. No public endpoint; stop with Ctrl+C.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()


