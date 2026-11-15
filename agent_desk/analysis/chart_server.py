"""A tiny local JSON endpoint the price chart polls.

Streamlit redraws a whole page when anything changes, which would rebuild the chart and
throw away its zoom and scroll. Instead the chart is drawn once and fetches fresh data from
this endpoint every few seconds, updating in place.

It listens on 127.0.0.1 only, answers GET only, and serves nothing but chart data:
    GET /chart?pair=EUR_USD&tf=H4&price=B
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol
from urllib.parse import parse_qs, urlparse


class ChartSource(Protocol):
    def chart(self, instrument: str, timeframe: str, price: str = "B") -> dict[str, Any]: ...


def make_handler(source: ChartSource) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")  # the chart runs in a sandboxed frame
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802 (name set by http.server)
            url = urlparse(self.path)
            if url.path != "/chart":
                self._send(404, {"error": "not found"})
                return
            q = parse_qs(url.query)
            try:
                self._send(200, source.chart(q.get("pair", [""])[0].upper(), q.get("tf", [""])[0].upper(),
                                             q.get("price", ["B"])[0].upper()))
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
            except Exception as exc:  # keep serving; the chart shows the message
                self._send(500, {"error": f"{type(exc).__name__}: {exc}"})

        def log_message(self, *args: Any) -> None:  # stay quiet in the Streamlit console
            pass

    return Handler


class ChartServer:
    def __init__(self, source: ChartSource, port: int = 0):
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(source))
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="chart-server", daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> ChartServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
