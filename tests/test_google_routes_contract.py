"""Contract coverage for google-routes (#74).

Outputs are checked against the published JSON schemas, the real HTTP adapter is
exercised against a local server, and the CLI layer is driven through run().
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "google-routes"
sys.path.insert(0, str(SKILL / "scripts"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


google_routes = _load("google_routes_contract", SKILL / "scripts" / "google_routes.py")
smoke = _load("google_routes_smoke_contract", SKILL / "scripts" / "smoke_test.py")
validator = _load("validate_repository_contract", ROOT / "scripts" / "validate_repository.py")


def assert_schema(case: unittest.TestCase, value: object, schema_name: str) -> None:
    schema_path = SKILL / "schemas" / schema_name
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = validator._validate_schema_value(
        value, schema, schema_path=schema_path, value_path="$"
    )
    case.assertEqual(errors, [], f"{schema_name}: {errors}")


def future() -> str:
    return (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()


def summary_batch(*travel_modes: str) -> dict[str, object]:
    return {
        "schema_version": "1",
        "profile": "summary",
        "rate_limit_qpm": 3000,
        "requests": [
            {
                "request_id": f"route-{index}",
                "origin": {"address": "示例市起點路 1 號"},
                "destination": {"place_id": "ChIJExampleDestination"},
                "travel_mode": mode,
                "departure_time": future(),
            }
            for index, mode in enumerate(travel_modes or ("DRIVE",))
        ],
    }


def itinerary_batch(travel_mode: str = "TWO_WHEELER", points: int = 3) -> dict[str, object]:
    return {
        "schema_version": "2",
        "profile": "itinerary_summary",
        "rate_limit_qpm": 3000,
        "requests": [
            {
                "request_id": "itinerary-1",
                "points": [
                    {"label": f"站 {index}", "location": {"address": f"示例市第 {index} 站"}}
                    for index in range(points)
                ],
                "travel_mode": travel_mode,
                "departure_time": future(),
            }
        ],
    }


def itinerary_response(leg_count: int) -> dict[str, object]:
    legs = [
        {"distanceMeters": 1000 + index, "duration": f"{300 + index}s", "staticDuration": "280s"}
        for index in range(leg_count)
    ]
    return {
        "routes": [
            {
                "distanceMeters": sum(leg["distanceMeters"] for leg in legs),
                "duration": f"{sum(300 + index for index in range(leg_count))}s",
                "staticDuration": f"{280 * leg_count}s",
                "legs": legs,
            }
        ]
    }


class FakeTransport:
    def __init__(self, *responses: object) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def send(self, url, headers, body, timeout_seconds):
        self.calls.append({"headers": headers, "body": body})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def ok(body: dict[str, object]):
    return google_routes.HttpResponse(200, body, {})


class LocalServer:
    """A one-route HTTP server on 127.0.0.1 driven by a handler function."""

    def __init__(self, handle) -> None:
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 (http.server API)
                length = int(self.headers.get("Content-Length", "0"))
                self.rfile.read(length)
                handle(self)

            def log_message(self, *args: object) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/route"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "LocalServer":
        self.thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.server.shutdown()
        self.server.server_close()


def reply(status: int, body: bytes, headers: dict[str, str] | None = None):
    def handle(request: BaseHTTPRequestHandler) -> None:
        request.send_response(status)
        for key, value in (headers or {}).items():
            request.send_header(key, value)
        request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        request.wfile.write(body)

    return handle


class UrllibTransportTests(unittest.TestCase):
    def _send(self, server: LocalServer, timeout: float = 5.0):
        return google_routes.UrllibTransport().send(
            server.url, {"Content-Type": "application/json"}, {"probe": True}, timeout
        )

    def test_http_error_keeps_status_json_body_and_headers(self) -> None:
        body = json.dumps({"error": {"status": "RESOURCE_EXHAUSTED"}}).encode()
        with LocalServer(reply(429, body, {"Retry-After": "7"})) as server:
            response = self._send(server)

        self.assertEqual(response.status, 429)
        self.assertEqual(response.body, {"error": {"status": "RESOURCE_EXHAUSTED"}})
        self.assertEqual(response.headers.get("Retry-After"), "7")

    def test_non_json_body_becomes_an_empty_object(self) -> None:
        with LocalServer(reply(200, b"<html>proxy page</html>")) as server:
            response = self._send(server)

        self.assertEqual((response.status, response.body), (200, {}))

    def test_redirect_is_not_followed(self) -> None:
        followed: list[str] = []

        def handle(request: BaseHTTPRequestHandler) -> None:
            if request.path == "/elsewhere":
                followed.append(request.headers.get("X-Goog-Api-Key", ""))
                reply(200, b"{}")(request)
            else:
                reply(302, b"", {"Location": "/elsewhere"})(request)

        with LocalServer(handle) as server:
            response = google_routes.UrllibTransport().send(
                server.url, {"X-Goog-Api-Key": "test-key"}, {}, 5.0
            )

        self.assertEqual(response.status, 302)
        self.assertEqual(followed, [])

    def test_timeout_is_a_network_error(self) -> None:
        def slow(request: BaseHTTPRequestHandler) -> None:
            time.sleep(1.0)
            reply(200, b"{}")(request)

        with LocalServer(slow) as server:
            with self.assertRaises(google_routes.NetworkTransportError):
                self._send(server, timeout=0.2)

    def test_redirect_becomes_a_non_retried_error_result(self) -> None:
        transport = FakeTransport(google_routes.HttpResponse(302, {}, {"Location": "/x"}))

        result, exit_code = google_routes.execute_batch(
            summary_batch(), api_key="test-key", transport=transport
        )

        self.assertEqual(exit_code, 4)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(
            result["results"][0]["error"],
            {"code": "http_302", "message": "Google Routes API 回傳 HTTP 302",
             "retryable": False, "http_status": 302},
        )
        assert_schema(self, result, "result-v1.schema.json")


class ItineraryTests(unittest.TestCase):
    def test_two_wheeler_itinerary_end_to_end_matches_result_v2(self) -> None:
        transport = FakeTransport(ok(itinerary_response(2)))

        result, exit_code = google_routes.execute_batch(
            itinerary_batch("TWO_WHEELER", 3), api_key="test-key", transport=transport
        )

        self.assertEqual(exit_code, 0)
        body = transport.calls[0]["body"]
        self.assertEqual(body["travelMode"], "TWO_WHEELER")
        self.assertEqual(body["routingPreference"], "TRAFFIC_AWARE")
        self.assertNotIn("trafficModel", body)
        self.assertEqual(len(body["intermediates"]), 1)
        item = result["results"][0]
        self.assertEqual(
            [(leg["from_label"], leg["to_label"]) for leg in item["legs"]],
            [("站 0", "站 1"), ("站 1", "站 2")],
        )
        self.assertNotIn("示例市", json.dumps(result, ensure_ascii=False))
        assert_schema(self, result, "result-v2.schema.json")

    def test_provider_itinerary_problems_become_per_item_errors(self) -> None:
        cases = {
            "leg count differs from points": itinerary_response(1),
            "leg is not an object": {**itinerary_response(2), "routes": [
                {**itinerary_response(2)["routes"][0], "legs": ["bad", "bad"]}
            ]},
            "leg duration missing": {"routes": [
                {**itinerary_response(2)["routes"][0],
                 "legs": [{"distanceMeters": 1}, {"distanceMeters": 1}]}
            ]},
            "no routes": {"routes": []},
        }
        for name, response in cases.items():
            with self.subTest(name):
                result, exit_code = google_routes.execute_batch(
                    itinerary_batch(), api_key="test-key", transport=FakeTransport(ok(response))
                )
                self.assertEqual(exit_code, 4)
                self.assertEqual(
                    result["results"][0]["error"]["code"], "invalid_provider_response"
                )
                assert_schema(self, result, "result-v2.schema.json")


class SummarySchemaTests(unittest.TestCase):
    def test_mixed_batch_output_matches_result_v1(self) -> None:
        transport = FakeTransport(
            ok({"routes": [{"distanceMeters": 10, "duration": "60s", "staticDuration": "55s"}],
                "fallbackInfo": {"routingMode": "FALLBACK_TRAFFIC_UNAWARE", "reason": "SERVER_ERROR"}}),
            google_routes.HttpResponse(400, {"error": {"status": "INVALID_ARGUMENT"}}, {}),
        )

        result, exit_code = google_routes.execute_batch(
            summary_batch("DRIVE", "TWO_WHEELER"), api_key="test-key", transport=transport
        )

        self.assertEqual(exit_code, 3)
        self.assertEqual(
            [item["status"] for item in result["results"]], ["degraded", "error"]
        )
        assert_schema(self, result, "result-v1.schema.json")


class SmokeCapTests(unittest.TestCase):
    def _run(self, payload: dict[str, object]) -> tuple[int, str, list[object]]:
        transport = FakeTransport()
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "smoke.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            exit_code = smoke.run(
                ["--confirm-billable-smoke", str(path)],
                environ={},
                credential_path=Path(directory) / "missing.toml",
                transport=transport,
                stdout=io.StringIO(),
                stderr=stderr,
            )
        return exit_code, stderr.getvalue(), transport.calls

    def test_more_than_two_requests_or_a_repeated_mode_is_refused_before_credentials(self) -> None:
        for payload in (
            summary_batch("DRIVE", "TWO_WHEELER", "DRIVE"),
            summary_batch("DRIVE", "DRIVE"),
        ):
            with self.subTest(modes=[r["travel_mode"] for r in payload["requests"]]):
                exit_code, stderr, calls = self._run(payload)
                self.assertEqual(exit_code, 2)
                self.assertIn("最多兩筆", stderr)
                self.assertNotIn("credential", stderr.lower())
                self.assertEqual(calls, [])


class CliLayerTests(unittest.TestCase):
    def _run(self, argv: list[str], stdin: str = "", **kwargs: object):
        stdout = io.StringIO()
        stderr = io.StringIO()
        exit_code = google_routes.run(
            argv,
            stdin=io.StringIO(stdin),
            stdout=stdout,
            stderr=stderr,
            environ=kwargs.pop("environ", {}),
            platform_name="linux",
            **kwargs,
        )
        return exit_code, json.loads(stdout.getvalue()), stderr.getvalue()

    def _credential(self, directory: Path) -> Path:
        path = directory / "google-routes.toml"
        path.write_text('schema_version = "1"\napi_key = "test-key-not-real"\n', encoding="utf-8")
        if os.name != "nt":
            path.chmod(0o600)
        return path

    def test_query_success_is_one_json_envelope_matching_the_schema(self) -> None:
        transport = FakeTransport(ok(itinerary_response(2)))
        with tempfile.TemporaryDirectory() as directory:
            exit_code, output, stderr = self._run(
                ["query"],
                json.dumps(itinerary_batch("DRIVE")),
                transport=transport,
                credential_path=self._credential(Path(directory)),
            )

        self.assertEqual(exit_code, 0)
        assert_schema(self, output, "result-v2.schema.json")
        self.assertIn("路線批次完成", stderr)
        self.assertNotIn("test-key-not-real", json.dumps(output) + stderr)

    def test_every_exit_2_envelope_matches_the_error_schema(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cases = {
                "usage_error": (["route"], ""),
                "invalid_input": (["query"], "{not json"),
                "credential_file_not_found": (["query"], json.dumps(summary_batch())),
            }
            for code, (argv, stdin) in cases.items():
                with self.subTest(code=code):
                    exit_code, output, _ = self._run(
                        argv,
                        stdin,
                        transport=FakeTransport(),
                        credential_path=root / "missing.toml",
                    )
                    self.assertEqual(exit_code, 2)
                    self.assertEqual(output["error"]["code"], code)
                    assert_schema(self, output, "error-v1.schema.json")

    def test_error_envelope_version_stays_1_for_query_v2(self) -> None:
        payload = itinerary_batch()
        payload["requests"][0]["departure_time"] = "2000-01-01T00:00:00Z"

        exit_code, output, _ = self._run(["query"], json.dumps(payload))

        self.assertEqual(exit_code, 2)
        self.assertEqual(output["schema_version"], "1")
        self.assertEqual(output["error"]["path"], "$.requests[0].departure_time")
        assert_schema(self, output, "error-v1.schema.json")


if __name__ == "__main__":
    unittest.main()
