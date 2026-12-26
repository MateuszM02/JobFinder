"""100% Python-stdlib localhost Web UI for JobFinder configuration, 2-mode filtering & cost simulation.

Run via:
    job-finder --web
    job-finder web
    job-finder-web --port 8765
"""
import argparse
import json
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import config_store
import search_runner
from cost_optimizer import estimate_pipeline_savings
from criteria_engine import filter_offers

MAX_BODY_BYTES = 1_048_576  # 1 MB


_SAMPLE_LOCK = threading.Lock()
_SAMPLE_CACHE: dict[str, object] = {"key": None, "data": []}


def _sample_offers() -> list[dict]:
    """Load the 37 sample offers from evals/offers.json for live filter simulation (mtime-cached)."""
    path = config_store.project_dir() / "evals" / "offers.json"
    try:
        st = path.stat()
    except OSError:
        return []
    cache_key = (str(path), st.st_mtime_ns, st.st_size)
    with _SAMPLE_LOCK:
        if _SAMPLE_CACHE["key"] == cache_key and isinstance(_SAMPLE_CACHE["data"], list):
            return [dict(o) for o in _SAMPLE_CACHE["data"]]
        try:
            offers = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        for i, offer in enumerate(offers, 1):
            offer.setdefault("id", f"https://sample.local/{i}")
            offer.setdefault("link", f"https://sample.local/{i}")
        _SAMPLE_CACHE["key"] = cache_key
        _SAMPLE_CACHE["data"] = offers
        return [dict(o) for o in offers]


def _reload_configuration_module() -> None:
    """Refresh in-memory configuration constants if configuration.py was already imported."""
    import sys

    cfg = sys.modules.get("configuration")
    if cfg is None or not hasattr(cfg, "reload_config"):
        return
    try:
        cfg.reload_config()
    except (OSError, RuntimeError, SystemExit, ValueError):
        pass


HTML_PAGE = (Path(__file__).resolve().parent / "web" / "index.html").read_text(encoding="utf-8")


def _json_response(status: int, data) -> tuple[int, str, bytes]:
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    return int(status), "application/json; charset=utf-8", raw


def _parse_json_body(body: bytes):
    if len(body) > MAX_BODY_BYTES:
        return None, "request body too large"
    if not body:
        return {}, None
    try:
        return json.loads(body.decode("utf-8")), None
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return None, f"invalid JSON: {e}"


def _with_offer_cache_info(payload: dict) -> dict:
    from evaluated_cache import cache_stats

    payload["offer_cache_info"] = cache_stats(configured_dir=payload["settings"].get("offer_cache_dir") or "")
    return payload


def _handle_get(path: str, raw_path: str) -> tuple[int, str, bytes]:
    if path in ("/", "/index.html"):
        return int(HTTPStatus.OK), "text/html; charset=utf-8", HTML_PAGE.encode("utf-8")
    if path == "/api/health":
        return _json_response(HTTPStatus.OK, {"ok": True})
    if path == "/api/config":
        profile_name = (parse_qs(urlsplit(raw_path).query).get("profile") or [""])[0]
        try:
            return _json_response(HTTPStatus.OK, _with_offer_cache_info(config_store.load_all_config(profile_name)))
        except FileNotFoundError as e:
            return _json_response(HTTPStatus.NOT_FOUND, {"error": str(e)})
        except (OSError, RuntimeError, SystemExit, ValueError) as e:
            return _json_response(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})
    if path == "/api/search":
        since = (parse_qs(urlsplit(raw_path).query).get("since") or ["0"])[0]
        return _json_response(HTTPStatus.OK, search_runner.status(int(since) if since.isdigit() else 0))
    if path.startswith("/api/reports/"):
        name = unquote(path.removeprefix("/api/reports/"))
        content = config_store.read_report(name)
        if content is None:
            return _json_response(HTTPStatus.NOT_FOUND, {"error": "report not found"})
        return int(HTTPStatus.OK), "text/plain; charset=utf-8", content.encode("utf-8")
    return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})


def _handle_put(path: str, body: bytes) -> tuple[int, str, bytes]:
    if path != "/api/config":
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})
    payload, err = _parse_json_body(body)
    if err or not isinstance(payload, dict):
        return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [err or "invalid payload"]})
    errors = config_store.save_all_config(payload)
    if errors:
        return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
    _reload_configuration_module()
    config = _with_offer_cache_info(config_store.load_all_config(payload.get("profile_name") or ""))
    return _json_response(HTTPStatus.OK, {"ok": True, "config": config})


def _handle_post(path: str, body: bytes) -> tuple[int, str, bytes]:
    if path not in ("/api/preview", "/api/search", "/api/search/stop", "/api/profiles", "/api/presets"):
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})
    payload, err = _parse_json_body(body)
    if err or not isinstance(payload, dict):
        return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [err or "invalid payload"]})
    if path == "/api/preview":
        raw_profile = payload.get("profile")
        if raw_profile is not None and not isinstance(raw_profile, dict):
            return _json_response(HTTPStatus.BAD_REQUEST, {"errors": ["profile must be an object"]})
        raw_offers = payload.get("offers")
        if raw_offers is not None and (not isinstance(raw_offers, list) or not all(isinstance(o, dict) for o in raw_offers)):
            return _json_response(HTTPStatus.BAD_REQUEST, {"errors": ["offers must be a list of objects"]})
        profile = raw_profile if raw_profile is not None else config_store.load_all_config()["profile"]
        offers = raw_offers if raw_offers is not None else _sample_offers()
        report = filter_offers(offers, profile)
        savings = estimate_pipeline_savings(offers, profile, report=report)
        items = [
            {
                "stanowisko": ev.offer.get("stanowisko", ""),
                "firma": ev.offer.get("firma", ""),
                "technologie": ev.offer.get("technologie", []),
                "wynagrodzenie": ev.offer.get("wynagrodzenie", ""),
                "lokalizacja": ev.offer.get("lokalizacja", ""),
                "tryb_pracy": ev.offer.get("tryb_pracy", ""),
                "accepted": ev.accepted,
                "rejection_reasons": ev.rejection_reasons,
                "preference_points": ev.preference_points,
                "preference_max_scored": ev.preference_max_scored,
                "deferred_to_llm": ev.deferred_to_llm,
            }
            for ev in report.evaluations
        ]
        return _json_response(HTTPStatus.OK, {"savings": savings, "items": items})
    if path in ("/api/search", "/api/search/stop"):
        if path == "/api/search/stop":
            errors = search_runner.stop()
        else:
            name = str(payload.get("profile") or "")
            prof_path = config_store.profile_path(name)
            if prof_path is None or not prof_path.is_file():
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [f"no profile called {name!r}"]})
            errors = search_runner.start(name)
        if errors:
            return _json_response(HTTPStatus.CONFLICT, {"errors": errors})
        return _json_response(HTTPStatus.OK, search_runner.status())
    if path == "/api/profiles":
        errors = config_store.create_profile(str(payload.get("name") or ""), str(payload.get("copy_from") or ""))
        if errors:
            return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
        return _json_response(HTTPStatus.OK, {"ok": True, "profiles": config_store.list_profiles()})
    errors = config_store.save_preset(payload.get("name", ""), payload)
    if errors:
        return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
    return _json_response(HTTPStatus.OK, {"ok": True, "presets": config_store.load_presets()})


def _handle_delete(path: str) -> tuple[int, str, bytes]:
    if not path.startswith("/api/presets/"):
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})
    name = unquote(path.removeprefix("/api/presets/"))
    errors = config_store.delete_preset(name)
    if errors:
        return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
    return _json_response(HTTPStatus.OK, {"ok": True, "presets": config_store.load_presets()})


def dispatch_request(method: str, raw_path: str, body: bytes = b"") -> tuple[int, str, bytes]:
    """Pure in-process HTTP router used by JobFinderHandler (and testable without sockets)."""
    path = urlsplit(raw_path).path
    method = method.upper()
    if method == "GET":
        return _handle_get(path, raw_path)
    if method == "PUT":
        return _handle_put(path, body)
    if method == "POST":
        return _handle_post(path, body)
    if method == "DELETE":
        return _handle_delete(path)
    return _json_response(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method not allowed"})


_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _validate_local_request(method: str, headers, content_length: int = 0) -> tuple[int, str] | None:
    """Reject cross-origin / DNS-rebinding requests against the localhost server."""
    host_header = (headers.get("Host") or "").strip() if headers else ""
    if not host_header:
        return int(HTTPStatus.FORBIDDEN), "missing Host header"
    try:
        host_name = (urlsplit(f"http://{host_header}").hostname or "").lower()
    except ValueError:
        return int(HTTPStatus.BAD_REQUEST), f"invalid Host header: {host_header}"
    if not host_name or host_name not in _LOCAL_HOSTS:
        return int(HTTPStatus.FORBIDDEN), f"forbidden Host header: {host_header}"
    if method in ("PUT", "POST", "DELETE"):
        origin = (headers.get("Origin") or "").strip() if headers else ""
        if origin:
            try:
                origin_host = (urlsplit(origin).hostname or "").lower()
            except ValueError:
                return int(HTTPStatus.FORBIDDEN), f"invalid Origin header: {origin}"
            if origin_host not in _LOCAL_HOSTS:
                return int(HTTPStatus.FORBIDDEN), f"forbidden cross-origin request: {origin}"
        ctype = (headers.get("Content-Type") or "").strip().lower() if headers else ""
        if content_length > 0 and (not ctype or not ctype.startswith("application/json")):
            return int(HTTPStatus.UNSUPPORTED_MEDIA_TYPE), "Content-Type must be application/json"
    return None


_CSP_HEADER = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:"


class JobFinderHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _handle(self, method: str) -> None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            status, ctype, raw = _json_response(HTTPStatus.BAD_REQUEST, {"errors": ["invalid Content-Length"]})
        else:
            if length < 0 or length > MAX_BODY_BYTES:
                status, ctype, raw = _json_response(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"errors": ["request body too large"]})
            elif rejected := _validate_local_request(method, self.headers, length):
                code, msg = rejected
                status, ctype, raw = _json_response(code, {"errors": [msg]})
            else:
                try:
                    body = self.rfile.read(length) if length else b""
                    status, ctype, raw = dispatch_request(method, self.path, body)
                except Exception as exc:  # noqa: BLE001 - HTTP boundary must return 500 JSON
                    status, ctype, raw = _json_response(HTTPStatus.INTERNAL_SERVER_ERROR, {"errors": [f"internal error: {exc}"]})
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", _CSP_HEADER)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._handle("GET")

    def do_PUT(self):
        self._handle("PUT")

    def do_POST(self):
        self._handle("POST")

    def do_DELETE(self):
        self._handle("DELETE")


def create_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    config_store.ensure_your_data()
    return ThreadingHTTPServer((host, port), JobFinderHandler)


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> int:
    server = create_server(host, port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"[INFO] JobFinder Config UI running at {url} (Ctrl+C to stop)")
    print(f"[INFO] Editing configs in: {config_store.your_data_dir()}")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="job-finder-web", description="Localhost config & 2-mode filter UI for JobFinder.")
    parser.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="do not auto-open the browser")
    args = parser.parse_args(argv)
    return serve(host=args.host, port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
