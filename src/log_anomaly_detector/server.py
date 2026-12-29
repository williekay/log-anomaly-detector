"""Thin http.server wrapper around api.handle_request."""

from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .api import handle_request
from .config import AppConfig, load_config
from .logging_setup import configure_logging
from .service import AnalysisService
from .storage import IncidentRepository

logger = logging.getLogger("log_anomaly_detector.server")
MAX_BODY_BYTES = 10 * 1024 * 1024


def make_handler(service: AnalysisService, repository: IncidentRepository):
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, method: str) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY_BYTES:
                return self._send(413, {"error": "request body too large"})
            raw = self.rfile.read(length) if length else b""
            try:
                body = json.loads(raw) if raw else {}
                if not isinstance(body, dict):
                    raise ValueError("body must be a JSON object")
            except ValueError as exc:
                return self._send(400, {"error": f"invalid JSON body: {exc}"})
            status, payload = handle_request(
                service, repository, method, parsed.path,
                parse_qs(parsed.query), body)
            self._send(status, payload)

        def _send(self, status: int, payload: dict) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._reply("GET")

        def do_POST(self):
            self._reply("POST")

        def do_PUT(self):
            self._reply("PUT")

        def do_DELETE(self):
            self._reply("DELETE")

        def log_message(self, *args):  # structured logger instead
            logger.debug("http request", extra={"request": self.requestline})

    return Handler


def build_server(config: AppConfig) -> ThreadingHTTPServer:
    repository = IncidentRepository(config.database_path)
    service = AnalysisService(config, repository)
    return ThreadingHTTPServer((config.host, config.port),
                               make_handler(service, repository))


def serve(config: AppConfig | None = None) -> None:
    config = config or load_config()
    configure_logging(config.log_level)
    server = build_server(config)
    logger.info("listening", extra={"host": config.host, "port": config.port})
    print(f"log-anomaly-detector listening on http://{config.host}:{config.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
