from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "skills" / "google-routes" / "scripts" / "google_routes.py"
sys.path.insert(0, str(MODULE_PATH.parent))
SPEC = importlib.util.spec_from_file_location("google_routes", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
google_routes = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(google_routes)
SMOKE_MODULE_PATH = ROOT / "skills" / "google-routes" / "scripts" / "smoke_test.py"
SMOKE_SPEC = importlib.util.spec_from_file_location("google_routes_smoke", SMOKE_MODULE_PATH)
assert SMOKE_SPEC is not None and SMOKE_SPEC.loader is not None
google_routes_smoke = importlib.util.module_from_spec(SMOKE_SPEC)
SMOKE_SPEC.loader.exec_module(google_routes_smoke)


def route_request(
    request_id: str = "route-1", travel_mode: str = "DRIVE"
) -> dict[str, object]:
    return {
        "request_id": request_id,
        "origin": {"address": "示例市起點路 1 號"},
        "destination": {"place_id": "ChIJExampleDestination"},
        "travel_mode": travel_mode,
        "departure_time": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
    }


def batch(*requests: dict[str, object]) -> dict[str, object]:
    return {
        "schema_version": "1",
        "profile": "summary",
        "rate_limit_qpm": 60,
        "requests": list(requests or (route_request(),)),
    }


def itinerary_request(point_count: int = 3) -> dict[str, object]:
    points = [
        {
            "label": f"地點 {index + 1}",
            "location": {"address": f"示例市第 {index + 1} 站"},
        }
        for index in range(point_count)
    ]
    points[-1]["location"] = {"place_id": "ChIJExampleDestination"}
    return {
        "request_id": "itinerary-1",
        "points": points,
        "travel_mode": "DRIVE",
        "departure_time": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
    }


def itinerary_batch(*requests: dict[str, object]) -> dict[str, object]:
    return {
        "schema_version": "2",
        "profile": "itinerary_summary",
        "rate_limit_qpm": 60,
        "requests": list(requests or (itinerary_request(),)),
    }


def provider_success(*, fallback: bool = False) -> dict[str, object]:
    response: dict[str, object] = {
        "routes": [
            {
                "distanceMeters": 12345,
                "duration": "1250.5s",
                "staticDuration": "1100s",
                "warnings": ["示例警告"],
            }
        ],
        "geocodingResults": {
            "origin": {"placeId": "ChIJResolvedOrigin"},
        },
    }
    if fallback:
        response["fallbackInfo"] = {
            "routingMode": "FALLBACK_TRAFFIC_AWARE",
            "reason": "LATENCY_EXCEEDED",
        }
    return response


class FakeTransport:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, object]] = []

    def send(
        self,
        url: str,
        headers: dict[str, str],
        body: dict[str, object],
        timeout_seconds: float,
    ) -> object:
        self.calls.append(
            {"url": url, "headers": headers, "body": body, "timeout": timeout_seconds}
        )
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class StepClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class ContractTests(unittest.TestCase):
    def test_capabilities_does_not_require_api_key(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()

        exit_code = google_routes.run(
            ["capabilities"],
            stdin=io.StringIO(""),
            stdout=stdout,
            stderr=stderr,
            environ={},
        )

        self.assertEqual(exit_code, 0)
        # Only the default-locale notice (#108); no other diagnostics.
        self.assertEqual(len(stderr.getvalue().splitlines()), 1, stderr.getvalue())
        self.assertIn("2027-02-02", stderr.getvalue())
        result = json.loads(stdout.getvalue())
        self.assertEqual(result["skill_version"], "2.5.1")
        self.assertEqual(result["cli_contract_version"], "2.0.0")
        self.assertEqual(result["schema_versions"], ["1", "2"])
        self.assertEqual(result["travel_modes"], ["DRIVE", "TWO_WHEELER"])
        self.assertEqual(result["output_profiles"], ["summary", "itinerary_summary"])
        self.assertIn("credentials check", result["commands"])

    def test_capabilities_advertise_fixed_order_itinerary_contract(self) -> None:
        result = google_routes.capabilities()

        self.assertEqual(result["skill_version"], "2.5.1")
        self.assertEqual(result["schema_versions"], ["1", "2"])
        self.assertEqual(result["output_profiles"], ["summary", "itinerary_summary"])
        self.assertEqual(
            result["itinerary_limits"],
            {
                "minimum_points": 2,
                "maximum_points": 12,
                "maximum_intermediate_waypoints": 10,
                "waypoint_order": "fixed",
                "intermediate_type": "stopover",
                "optimization_supported": False,
            },
        )

    def test_unknown_field_reports_precise_json_path(self) -> None:
        payload = batch()
        payload["unexpected"] = True

        with self.assertRaises(google_routes.InputError) as context:
            google_routes.validate_batch(payload)

        self.assertEqual(context.exception.path, "$.unexpected")

    def test_location_requires_exactly_one_supported_field(self) -> None:
        payload = batch()
        payload["requests"][0]["origin"] = {
            "address": "示例市起點路 1 號",
            "place_id": "ChIJUnexpected",
        }

        with self.assertRaises(google_routes.InputError) as context:
            google_routes.validate_batch(payload)

        self.assertEqual(context.exception.path, "$.requests[0].origin")

    def test_duplicate_request_ids_are_rejected(self) -> None:
        with self.assertRaises(google_routes.InputError) as context:
            google_routes.validate_batch(batch(route_request(), route_request()))

        self.assertEqual(context.exception.path, "$.requests[1].request_id")

    def test_request_id_cannot_contain_sensitive_free_form_text(self) -> None:
        payload = batch(route_request("home to office"))

        with self.assertRaises(google_routes.InputError) as context:
            google_routes.validate_batch(payload)

        self.assertEqual(context.exception.path, "$.requests[0].request_id")

    def test_itinerary_rejects_too_few_or_too_many_points_at_exact_path(self) -> None:
        for point_count in (1, 13):
            with self.subTest(point_count=point_count):
                payload = itinerary_batch(itinerary_request(point_count))

                with self.assertRaises(google_routes.InputError) as context:
                    google_routes.validate_batch(payload)

                self.assertEqual(context.exception.path, "$.requests[0].points")

    def test_itinerary_point_rejects_unknown_field_at_exact_path(self) -> None:
        payload = itinerary_batch()
        payload["requests"][0]["points"][1]["address"] = "不應存在"

        with self.assertRaises(google_routes.InputError) as context:
            google_routes.validate_batch(payload)

        self.assertEqual(context.exception.path, "$.requests[0].points[1].address")


class ProviderMappingTests(unittest.TestCase):
    def test_drive_uses_optimal_best_guess_and_minimal_field_mask(self) -> None:
        transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(), {})]
        )

        output, exit_code = google_routes.execute_batch(
            batch(route_request(travel_mode="DRIVE")),
            api_key="test-key-not-a-real-secret",
            transport=transport,
        )

        self.assertEqual(exit_code, 0)
        sent = transport.calls[0]
        self.assertEqual(sent["url"], google_routes.ROUTES_ENDPOINT)
        self.assertEqual(sent["headers"]["X-Goog-Api-Key"], "test-key-not-a-real-secret")
        self.assertEqual(sent["headers"]["X-Goog-FieldMask"], google_routes.FIELD_MASK)
        self.assertNotIn("test-key-not-a-real-secret", json.dumps(output))
        self.assertEqual(sent["body"]["routingPreference"], "TRAFFIC_AWARE_OPTIMAL")
        self.assertEqual(sent["body"]["trafficModel"], "BEST_GUESS")
        self.assertEqual(sent["body"]["origin"], {"address": "示例市起點路 1 號"})
        self.assertEqual(
            sent["body"]["destination"], {"placeId": "ChIJExampleDestination"}
        )

    def test_two_wheeler_uses_traffic_aware_without_traffic_model(self) -> None:
        transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(), {})]
        )

        google_routes.execute_batch(
            batch(route_request(travel_mode="TWO_WHEELER")),
            api_key="test-key-not-a-real-secret",
            transport=transport,
        )

        sent_body = transport.calls[0]["body"]
        self.assertEqual(sent_body["routingPreference"], "TRAFFIC_AWARE")
        self.assertNotIn("trafficModel", sent_body)

    def test_itinerary_maps_two_three_and_twelve_ordered_points(self) -> None:
        for point_count in (2, 3, 12):
            with self.subTest(point_count=point_count):
                payload = itinerary_batch(itinerary_request(point_count))
                validated = google_routes.validate_batch(payload)

                sent_body = google_routes.build_provider_request(
                    validated["requests"][0]
                )

                self.assertEqual(sent_body["origin"], {"address": "示例市第 1 站"})
                self.assertEqual(
                    sent_body["destination"], {"placeId": "ChIJExampleDestination"}
                )
                self.assertEqual(len(sent_body.get("intermediates", [])), point_count - 2)
                if point_count > 2:
                    self.assertEqual(
                        sent_body["intermediates"][0], {"address": "示例市第 2 站"}
                    )
                self.assertNotIn("label", json.dumps(sent_body, ensure_ascii=False))
                self.assertNotIn("optimizeWaypointOrder", sent_body)

    def test_itinerary_normalizes_ordered_legs_and_point_place_ids(self) -> None:
        response = provider_success()
        response["routes"][0]["legs"] = [
            {"distanceMeters": 4000, "duration": "500s", "staticDuration": "450s"},
            {"distanceMeters": 8345, "duration": "750.5s", "staticDuration": "650s"},
        ]
        response["geocodingResults"]["intermediates"] = [
            {"intermediateWaypointRequestIndex": 0, "placeId": "ChIJResolvedStop"}
        ]
        transport = FakeTransport([google_routes.HttpResponse(200, response, {})])

        output, exit_code = google_routes.execute_batch(
            itinerary_batch(),
            api_key="test-key-not-a-real-secret",
            transport=transport,
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(output["schema_version"], "2")
        self.assertEqual(output["profile"], "itinerary_summary")
        result = output["results"][0]
        self.assertEqual(
            result["points"],
            [
                {"label": "地點 1", "place_id": "ChIJResolvedOrigin"},
                {"label": "地點 2", "place_id": "ChIJResolvedStop"},
                {"label": "地點 3", "place_id": "ChIJExampleDestination"},
            ],
        )
        self.assertEqual(
            result["legs"],
            [
                {
                    "from_label": "地點 1",
                    "to_label": "地點 2",
                    "distance_meters": 4000,
                    "duration_seconds": 500,
                    "static_duration_seconds": 450,
                },
                {
                    "from_label": "地點 2",
                    "to_label": "地點 3",
                    "distance_meters": 8345,
                    "duration_seconds": 750.5,
                    "static_duration_seconds": 650,
                },
            ],
        )
        self.assertIn(
            "routes.legs.distanceMeters",
            transport.calls[0]["headers"]["X-Goog-FieldMask"],
        )

    def test_summary_normalizes_duration_place_ids_and_fallback(self) -> None:
        transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(fallback=True), {})]
        )

        output, exit_code = google_routes.execute_batch(
            batch(), api_key="test-key-not-a-real-secret", transport=transport
        )

        self.assertEqual(exit_code, 3)
        self.assertEqual(output["status"], "degraded")
        result = output["results"][0]
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["distance_meters"], 12345)
        self.assertEqual(result["duration_seconds"], 1250.5)
        self.assertEqual(result["static_duration_seconds"], 1100)
        self.assertEqual(result["origin_place_id"], "ChIJResolvedOrigin")
        self.assertEqual(result["destination_place_id"], "ChIJExampleDestination")
        self.assertEqual(result["warnings"], ["示例警告"])
        self.assertEqual(
            result["fallback"],
            {
                "routing_mode": "FALLBACK_TRAFFIC_AWARE",
                "reason": "LATENCY_EXCEEDED",
            },
        )
        self.assertNotIn("routes", result)

    def test_invalid_success_response_becomes_per_item_error(self) -> None:
        transport = FakeTransport([google_routes.HttpResponse(200, {}, {})])

        output, exit_code = google_routes.execute_batch(
            batch(), api_key="test-key-not-a-real-secret", transport=transport
        )

        self.assertEqual(exit_code, 4)
        self.assertEqual(
            output["results"][0]["error"]["code"], "invalid_provider_response"
        )


class RetryAndBatchTests(unittest.TestCase):
    def test_429_honors_retry_after_and_retries_at_most_twice(self) -> None:
        clock = StepClock()
        transport = FakeTransport(
            [
                google_routes.HttpResponse(429, {"error": {}}, {"Retry-After": "2"}),
                google_routes.HttpResponse(503, {"error": {}}, {}),
                google_routes.HttpResponse(200, provider_success(), {}),
            ]
        )

        output, exit_code = google_routes.execute_batch(
            batch(),
            api_key="test-key-not-a-real-secret",
            transport=transport,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(transport.calls), 3)
        self.assertIn(2.0, clock.sleeps)
        self.assertEqual(output["results"][0]["attempts"], 3)

    def test_network_failure_retries_twice_then_stops(self) -> None:
        clock = StepClock()
        transport = FakeTransport(
            [
                google_routes.NetworkTransportError(),
                google_routes.NetworkTransportError(),
                google_routes.NetworkTransportError(),
            ]
        )

        output, exit_code = google_routes.execute_batch(
            batch(),
            api_key="test-key-not-a-real-secret",
            transport=transport,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
        )

        self.assertEqual(exit_code, 4)
        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(output["results"][0]["attempts"], 3)
        self.assertEqual(output["results"][0]["error"]["code"], "network_error")

    def test_5xx_retries_twice_then_stops(self) -> None:
        clock = StepClock()
        transport = FakeTransport(
            [google_routes.HttpResponse(503, {}, {}) for _ in range(3)]
        )

        output, exit_code = google_routes.execute_batch(
            batch(),
            api_key="test-key-not-a-real-secret",
            transport=transport,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
        )

        self.assertEqual(exit_code, 4)
        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(output["results"][0]["error"]["http_status"], 503)

    def test_zero_retry_mode_hard_caps_one_attempt_per_item(self) -> None:
        transport = FakeTransport(
            [google_routes.HttpResponse(503, {}, {})]
        )

        output, exit_code = google_routes.execute_batch(
            batch(),
            api_key="test-key-not-a-real-secret",
            transport=transport,
            max_retries=0,
        )

        self.assertEqual(exit_code, 4)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(output["results"][0]["attempts"], 1)


class RateLimitBackoffTests(unittest.TestCase):
    """Issue #54: Google quota is counted per minute, so second-scale retries keep hitting 429."""

    def _run(self, outcomes: list[object], *requests: dict[str, object]):
        clock = StepClock()
        transport = FakeTransport(outcomes)
        output, exit_code = google_routes.execute_batch(
            batch(*requests) if requests else batch(),
            api_key="test-key-not-a-real-secret",
            transport=transport,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
        )
        return output, exit_code, transport, clock

    def test_429_without_retry_after_waits_for_the_quota_window(self) -> None:
        output, exit_code, transport, clock = self._run(
            [
                google_routes.HttpResponse(429, {"error": {}}, {}),
                google_routes.HttpResponse(429, {"error": {}}, {}),
                google_routes.HttpResponse(200, provider_success(), {}),
            ]
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(clock.sleeps, [30.0, 60.0])

    def test_5xx_keeps_short_backoff(self) -> None:
        _, _, transport, clock = self._run(
            [google_routes.HttpResponse(503, {}, {}) for _ in range(3)]
        )

        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(clock.sleeps, [1.0, 2.0])

    def test_retry_after_above_cap_is_not_slept_or_retried(self) -> None:
        for value in ("3600", "inf", "nan", "1e400"):
            with self.subTest(retry_after=value):
                output, exit_code, transport, clock = self._run(
                    [google_routes.HttpResponse(429, {"error": {}}, {"Retry-After": value})]
                )

                self.assertEqual(exit_code, 4)
                self.assertEqual(len(transport.calls), 1)
                self.assertEqual(clock.sleeps, [])
                error = output["results"][0]["error"]
                self.assertEqual(error["http_status"], 429)
                self.assertTrue(error["retryable"])

    def test_retry_after_http_date_is_capped_too(self) -> None:
        from email.utils import format_datetime

        later = format_datetime(datetime.now(timezone.utc) + timedelta(hours=2), usegmt=True)
        _, _, transport, clock = self._run(
            [google_routes.HttpResponse(429, {"error": {}}, {"Retry-After": later})]
        )

        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(clock.sleeps, [])

    def test_negative_retry_after_retries_without_waiting(self) -> None:
        _, exit_code, transport, clock = self._run(
            [
                google_routes.HttpResponse(429, {"error": {}}, {"Retry-After": "-5"}),
                google_routes.HttpResponse(200, provider_success(), {}),
            ]
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(transport.calls), 2)
        # The retry itself waits 0 s; the 60 QPM limiter then spaces the second call.
        self.assertEqual(clock.sleeps, [0.0, 1.0])

    def test_after_one_request_exhausts_429_retries_later_requests_do_not_retry_429(self) -> None:
        output, exit_code, transport, clock = self._run(
            [
                google_routes.HttpResponse(429, {"error": {}}, {}),
                google_routes.HttpResponse(429, {"error": {}}, {}),
                google_routes.HttpResponse(429, {"error": {}}, {}),
                google_routes.HttpResponse(429, {"error": {}}, {}),
                google_routes.HttpResponse(200, provider_success(), {}),
            ],
            route_request("first"),
            route_request("second"),
            route_request("third"),
        )

        self.assertEqual(exit_code, 3)
        self.assertEqual(len(transport.calls), 5)
        self.assertEqual(
            [item["attempts"] for item in output["results"]], [3, 1, 1]
        )
        self.assertEqual(
            [item["status"] for item in output["results"]], ["error", "error", "success"]
        )
        self.assertEqual(clock.sleeps[:2], [30.0, 60.0])
        self.assertNotIn(30.0, clock.sleeps[2:])


class TransportTests(unittest.TestCase):
    def test_incomplete_http_body_becomes_a_retryable_network_error(self) -> None:
        # Issue #56: an uncaught http.client error would crash and drop paid results.
        import http.client
        from unittest import mock

        class BrokenOpener:
            def open(self, request: object, timeout: float) -> object:
                raise http.client.IncompleteRead(b"partial")

        clock = StepClock()
        with mock.patch.object(google_routes, "build_opener", return_value=BrokenOpener()):
            output, exit_code = google_routes.execute_batch(
                batch(),
                api_key="test-key-not-a-real-secret",
                transport=google_routes.UrllibTransport(),
                sleep=clock.sleep,
                monotonic=clock.monotonic,
            )

        self.assertEqual(exit_code, 4)
        self.assertEqual(output["results"][0]["error"]["code"], "network_error")
        self.assertEqual(output["results"][0]["attempts"], 3)


class StdinEncodingTests(unittest.TestCase):
    """Issue #53: Windows pipes default to the ANSI code page (cp950 on zh-TW)."""

    ADDRESS = "台北市信義區市府路 1 號"

    def _query(self, raw: bytes, text_encoding: str = "cp950"):
        payload_transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(), {})]
        )
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            credential_path = Path(directory) / "google-routes.toml"
            credential_path.write_text(
                'schema_version = "1"\napi_key = "test-key-not-a-real-secret"\n',
                encoding="utf-8",
            )
            if os.name != "nt":
                credential_path.chmod(0o600)
            exit_code = google_routes.run(
                ["query"],
                stdin=io.TextIOWrapper(io.BytesIO(raw), encoding=text_encoding),
                stdout=stdout,
                stderr=io.StringIO(),
                environ={},
                transport=payload_transport,
                credential_path=credential_path,
            )
        return exit_code, stdout.getvalue(), payload_transport

    def _payload(self) -> dict[str, object]:
        request = route_request()
        request["origin"] = {"address": self.ADDRESS}
        return batch(request)

    def test_utf8_stdin_reaches_google_unchanged_under_cp950_text_layer(self) -> None:
        raw = json.dumps(self._payload(), ensure_ascii=False).encode("utf-8")

        exit_code, _, transport = self._query(raw)

        self.assertEqual(exit_code, 0)
        self.assertEqual(transport.calls[0]["body"]["origin"]["address"], self.ADDRESS)

    def test_utf8_bom_is_accepted(self) -> None:
        raw = b"\xef\xbb\xbf" + json.dumps(self._payload(), ensure_ascii=False).encode("utf-8")

        exit_code, _, transport = self._query(raw)

        self.assertEqual(exit_code, 0)
        self.assertEqual(transport.calls[0]["body"]["origin"]["address"], self.ADDRESS)

    def test_non_utf8_stdin_is_invalid_input_without_any_call(self) -> None:
        raw = json.dumps(self._payload(), ensure_ascii=False).encode("cp950")

        exit_code, stdout, transport = self._query(raw)

        self.assertEqual(exit_code, 2)
        error = json.loads(stdout)["error"]
        self.assertEqual(error["code"], "invalid_input")
        self.assertEqual(error["path"], "$")
        self.assertIn("UTF-8", error["message"])
        self.assertEqual(transport.calls, [])

    def test_smoke_input_that_is_not_utf8_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "smoke.json"
            path.write_bytes(json.dumps(self._payload(), ensure_ascii=False).encode("cp950"))
            stderr = io.StringIO()

            exit_code = google_routes_smoke.run(
                [str(path), "--confirm-billable-smoke"],
                credential_path=Path(directory) / "missing.toml",
                stdout=io.StringIO(),
                stderr=stderr,
            )

        self.assertEqual(exit_code, 2)
        self.assertIn("smoke input 無效", stderr.getvalue())


class RequestConfirmationTests(unittest.TestCase):
    """Batches above the unconfirmed limit need an explicit request count."""

    def large_batch(self, count: int) -> dict[str, object]:
        return batch(*(route_request(f"route-{index}") for index in range(count)))

    def test_capabilities_advertise_unconfirmed_request_limit(self) -> None:
        result = google_routes.capabilities()

        self.assertEqual(result["unconfirmed_request_limit"], 20)
        self.assertEqual(result["request_confirmation_field"], "confirmed_request_count")

    def test_twenty_requests_need_no_confirmation(self) -> None:
        validated = google_routes.validate_batch(self.large_batch(20))

        self.assertEqual(len(validated["requests"]), 20)

    def test_confirmed_count_equal_to_request_count_allows_large_batch(self) -> None:
        payload = self.large_batch(21)
        payload["confirmed_request_count"] = 21

        validated = google_routes.validate_batch(payload)

        self.assertEqual(len(validated["requests"]), 21)

    def test_unconfirmed_large_batch_exits_two_without_any_call(self) -> None:
        transport = FakeTransport([])
        stdout = io.StringIO()

        exit_code = google_routes.run(
            ["query"],
            stdin=io.StringIO(json.dumps(self.large_batch(21), ensure_ascii=False)),
            stdout=stdout,
            stderr=io.StringIO(),
            environ={"GOOGLE_MAPS_API_KEY": "test-key"},
            transport=transport,
        )

        self.assertEqual(exit_code, 2)
        error = json.loads(stdout.getvalue())["error"]
        self.assertEqual(error["code"], "invalid_input")
        self.assertEqual(error["path"], "$.confirmed_request_count")
        self.assertEqual(transport.calls, [])

    def test_confirmed_count_must_match_request_count(self) -> None:
        cases = [(21, 20), (21, 22), (1, 5)]
        for request_count, confirmed in cases:
            with self.subTest(request_count=request_count, confirmed=confirmed):
                payload = self.large_batch(request_count)
                payload["confirmed_request_count"] = confirmed

                with self.assertRaises(google_routes.InputError) as caught:
                    google_routes.validate_batch(payload)

                self.assertEqual(caught.exception.path, "$.confirmed_request_count")

    def test_confirmed_count_rejects_non_positive_integers(self) -> None:
        for value in (None, 0, -1, True, "21", 21.0):
            with self.subTest(value=value):
                payload = self.large_batch(21)
                payload["confirmed_request_count"] = value

                with self.assertRaises(google_routes.InputError) as caught:
                    google_routes.validate_batch(payload)

                self.assertEqual(caught.exception.path, "$.confirmed_request_count")


    def _run_query(self, payload, *, credential_path=None):
        """Run the CLI with a fake transport; a real-looking credential file only when given."""
        transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(), {}) for _ in payload["requests"]]
        )
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "google-routes.toml"
            if credential_path is None:
                path.write_text(
                    'schema_version = "1"\napi_key = "test-key-not-a-real-secret"\n',
                    encoding="utf-8",
                )
                if os.name != "nt":
                    path.chmod(0o600)
            exit_code = google_routes.run(
                ["query"],
                stdin=io.StringIO(json.dumps(payload, ensure_ascii=False)),
                stdout=stdout,
                stderr=io.StringIO(),
                environ={},
                transport=transport,
                credential_path=path if credential_path is None else credential_path,
            )
        return exit_code, stdout.getvalue(), transport

    def test_confirmed_large_batch_reaches_transport_through_cli(self) -> None:
        payload = self.large_batch(21)
        payload["rate_limit_qpm"] = 3000
        payload["confirmed_request_count"] = 21

        exit_code, stdout, transport = self._run_query(payload)

        self.assertEqual(exit_code, 0, stdout)
        self.assertEqual(len(transport.calls), 21)
        self.assertEqual(len(json.loads(stdout)["results"]), 21)

    def test_large_batch_without_matching_count_fails_before_credentials(self) -> None:
        for confirmed in (google_routes._ABSENT, 20, 22):
            with self.subTest(confirmed=confirmed):
                payload = self.large_batch(21)
                if confirmed is not google_routes._ABSENT:
                    payload["confirmed_request_count"] = confirmed

                # The credential file does not exist: reaching it would report a credential error.
                exit_code, stdout, transport = self._run_query(
                    payload, credential_path=Path("missing-credential.toml")
                )

                self.assertEqual(exit_code, 2)
                self.assertEqual(json.loads(stdout)["error"]["path"], "$.confirmed_request_count")
                self.assertEqual(transport.calls, [])

    def test_twenty_requests_without_count_run_through_cli(self) -> None:
        payload = self.large_batch(20)
        payload["rate_limit_qpm"] = 3000

        exit_code, stdout, transport = self._run_query(payload)

        self.assertEqual(exit_code, 0, stdout)
        self.assertEqual(len(transport.calls), 20)

    def test_execute_batch_still_guards_direct_callers(self) -> None:
        transport = FakeTransport([])
        for confirmed in (google_routes._ABSENT, 22):
            with self.subTest(confirmed=confirmed):
                payload = self.large_batch(21)
                if confirmed is not google_routes._ABSENT:
                    payload["confirmed_request_count"] = confirmed

                with self.assertRaises(google_routes.InputError) as caught:
                    google_routes.execute_batch(payload, api_key="test-key", transport=transport)

                self.assertEqual(caught.exception.path, "$.confirmed_request_count")
        self.assertEqual(transport.calls, [])

    def test_execute_batch_runs_confirmed_large_batch(self) -> None:
        payload = self.large_batch(21)
        payload["rate_limit_qpm"] = 3000
        payload["confirmed_request_count"] = 21
        transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(), {}) for _ in range(21)]
        )

        _, exit_code = google_routes.execute_batch(payload, api_key="test-key", transport=transport)

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(transport.calls), 21)

class ExampleTests(unittest.TestCase):
    def test_query_example_matches_runtime_contract(self) -> None:
        example_path = ROOT / "skills" / "google-routes" / "examples" / "query.json"
        payload = json.loads(example_path.read_text(encoding="utf-8"))

        validated = google_routes.validate_batch(payload)

        self.assertEqual(validated["schema_version"], "1")

    def test_result_example_has_only_summary_fields(self) -> None:
        example_path = ROOT / "skills" / "google-routes" / "examples" / "result.json"
        payload = json.loads(example_path.read_text(encoding="utf-8"))

        self.assertEqual(payload["schema_version"], "1")
        self.assertNotIn("routes", json.dumps(payload))
        self.assertNotIn("polyline", json.dumps(payload))

    def test_itinerary_examples_match_v2_contract_without_locations(self) -> None:
        examples = ROOT / "skills" / "google-routes" / "examples"
        query = json.loads(
            (examples / "itinerary-query.json").read_text(encoding="utf-8")
        )
        result = json.loads(
            (examples / "itinerary-result.json").read_text(encoding="utf-8")
        )

        validated = google_routes.validate_batch(query)

        self.assertEqual(validated["schema_version"], "2")
        self.assertEqual(validated["profile"], "itinerary_summary")
        self.assertEqual(result["schema_version"], "2")
        self.assertEqual(result["profile"], "itinerary_summary")
        self.assertEqual(len(result["results"][0]["legs"]), 2)
        serialized_result = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("示例市第", serialized_result)
        self.assertNotIn("address", serialized_result)

    def test_invalid_itinerary_stops_before_credential_lookup(self) -> None:
        payload = itinerary_batch(itinerary_request(1))
        stdout = io.StringIO()

        exit_code = google_routes.run(
            ["query"],
            stdin=io.StringIO(json.dumps(payload, ensure_ascii=False)),
            stdout=stdout,
            stderr=io.StringIO(),
            environ={},
            credential_path=Path("missing-credential.toml"),
        )

        self.assertEqual(exit_code, 2)
        error = json.loads(stdout.getvalue())["error"]
        self.assertEqual(error["code"], "invalid_input")
        self.assertEqual(error["path"], "$.requests[0].points")

    def test_smoke_runner_refuses_without_explicit_opt_in(self) -> None:
        script = ROOT / "skills" / "google-routes" / "scripts" / "smoke_test.py"
        example = ROOT / "skills" / "google-routes" / "examples" / "query.json"

        completed = subprocess.run(
            [sys.executable, str(script), str(example)],
            cwd=ROOT,
            env={key: value for key, value in os.environ.items() if key != "GOOGLE_MAPS_API_KEY"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

        self.assertEqual(completed.returncode, 2)
        self.assertIn("--confirm-billable-smoke", completed.stderr)

    def test_smoke_runner_uses_secret_file_and_never_legacy_environment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            query_path = root / "query.json"
            query_path.write_text(json.dumps(batch()), encoding="utf-8")
            credential_path = root / "google-routes.toml"
            credential_path.write_text(
                'schema_version = "1"\napi_key = "test-key-not-a-real-secret"\n',
                encoding="utf-8",
            )
            if os.name != "nt":
                credential_path.chmod(0o600)
            transport = FakeTransport(
                [google_routes.HttpResponse(200, provider_success(), {})]
            )
            stdout = io.StringIO()
            stderr = io.StringIO()

            exit_code = google_routes_smoke.run(
                ["--confirm-billable-smoke", str(query_path)],
                environ={},
                credential_path=credential_path,
                transport=transport,
                stdout=stdout,
                stderr=stderr,
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(
            transport.calls[0]["headers"]["X-Goog-Api-Key"],
            "test-key-not-a-real-secret",
        )
        self.assertNotIn(
            "test-key-not-a-real-secret", stdout.getvalue() + stderr.getvalue()
        )

    def test_smoke_runner_rejects_legacy_environment_before_transport(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            query_path = root / "query.json"
            query_path.write_text(json.dumps(batch()), encoding="utf-8")
            credential_path = root / "google-routes.toml"
            credential_path.write_text(
                'schema_version = "1"\napi_key = "test-key-not-a-real-secret"\n',
                encoding="utf-8",
            )
            if os.name != "nt":
                credential_path.chmod(0o600)
            transport = FakeTransport(
                [google_routes.HttpResponse(200, provider_success(), {})]
            )

            exit_code = google_routes_smoke.run(
                ["--confirm-billable-smoke", str(query_path)],
                environ={"GOOGLE_MAPS_API_KEY": "legacy-secret"},
                credential_path=credential_path,
                transport=transport,
                stdout=io.StringIO(),
                stderr=io.StringIO(),
            )

        self.assertEqual(exit_code, 2)
        self.assertEqual(transport.calls, [])


class ErrorAndCliTests(unittest.TestCase):

    def _write_credentials(self, root: Path, key: str = "test-key-not-a-real-secret") -> Path:
        path = root / "google-routes.toml"
        path.write_text(
            f'schema_version = "1"\napi_key = "{key}"\n',
            encoding="utf-8",
        )
        if os.name != "nt":
            path.chmod(0o600)
        return path

    def test_ordinary_4xx_is_not_retried(self) -> None:
        transport = FakeTransport(
            [google_routes.HttpResponse(400, {"error": {"status": "INVALID_ARGUMENT"}}, {})]
        )

        output, exit_code = google_routes.execute_batch(
            batch(), api_key="test-key-not-a-real-secret", transport=transport
        )

        self.assertEqual(exit_code, 4)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(output["results"][0]["error"]["code"], "INVALID_ARGUMENT")

    def test_batch_preserves_success_when_another_request_fails(self) -> None:
        clock = StepClock()
        transport = FakeTransport(
            [
                google_routes.HttpResponse(200, provider_success(), {}),
                google_routes.HttpResponse(404, {"error": {"status": "NOT_FOUND"}}, {}),
            ]
        )

        output, exit_code = google_routes.execute_batch(
            batch(route_request("ok"), route_request("bad")),
            api_key="test-key-not-a-real-secret",
            transport=transport,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
        )

        self.assertEqual(exit_code, 3)
        self.assertEqual(output["status"], "partial_success")
        self.assertEqual([item["request_id"] for item in output["results"]], ["ok", "bad"])
        self.assertEqual([item["status"] for item in output["results"]], ["success", "error"])

    def test_query_requires_secret_file_without_echoing_private_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing_path = Path(directory) / "missing.toml"
            stdout = io.StringIO()
            stderr = io.StringIO()

            exit_code = google_routes.run(
                ["query"],
                stdin=io.StringIO(json.dumps(batch())),
                stdout=stdout,
                stderr=stderr,
                environ={},
                credential_path=missing_path,
            )

        self.assertEqual(exit_code, 2)
        self.assertEqual(
            json.loads(stdout.getvalue())["error"]["code"],
            "credential_file_not_found",
        )
        self.assertNotIn(str(missing_path), stdout.getvalue() + stderr.getvalue())

    def test_query_rejects_legacy_environment_variable_without_using_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            credential_path = self._write_credentials(Path(directory))
            stdout = io.StringIO()
            stderr = io.StringIO()
            transport = FakeTransport(
                [google_routes.HttpResponse(200, provider_success(), {})]
            )

            exit_code = google_routes.run(
                ["query"],
                stdin=io.StringIO(json.dumps(batch())),
                stdout=stdout,
                stderr=stderr,
                environ={"GOOGLE_MAPS_API_KEY": "legacy-secret"},
                transport=transport,
                credential_path=credential_path,
            )

        self.assertEqual(exit_code, 2)
        self.assertEqual(
            json.loads(stdout.getvalue())["error"]["code"],
            "legacy_api_key_environment_variable",
        )
        self.assertEqual(transport.calls, [])
        self.assertNotIn("legacy-secret", stdout.getvalue() + stderr.getvalue())

    def test_query_writes_only_json_to_stdout_and_diagnostics_to_stderr(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(), {})]
        )

        with tempfile.TemporaryDirectory() as directory:
            credential_path = self._write_credentials(Path(directory))
            exit_code = google_routes.run(
                ["query"],
                stdin=io.StringIO(json.dumps(batch())),
                stdout=stdout,
                stderr=stderr,
                environ={},
                transport=transport,
                credential_path=credential_path,
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(stdout.getvalue())["status"], "success")
        self.assertNotIn("完成", stdout.getvalue())
        self.assertIn("路線批次完成", stderr.getvalue())

    def _query_stderr(self, payload: dict[str, object], *, succeeds: bool = True) -> str:
        stdout = io.StringIO()
        stderr = io.StringIO()
        transport = FakeTransport(
            [google_routes.HttpResponse(200, provider_success(), {})]
        )
        with tempfile.TemporaryDirectory() as directory:
            credential_path = self._write_credentials(Path(directory))
            exit_code = google_routes.run(
                ["query"],
                stdin=io.StringIO(json.dumps(payload)),
                stdout=stdout,
                stderr=stderr,
                environ={},
                transport=transport,
                credential_path=credential_path,
            )
        if succeeds:
            self.assertEqual(exit_code, 0, stderr.getvalue())
            self.assertEqual(json.loads(stdout.getvalue())["status"], "success")
        return stderr.getvalue()

    def test_query_v1_warns_that_it_is_deprecated_and_still_runs(self) -> None:
        stderr = self._query_stderr(batch())
        self.assertIn("query v1", stderr)
        self.assertIn("query v2", stderr)
        self.assertEqual(google_routes.QUERY_V1_REMOVAL_NOT_BEFORE, "2027-02-02")

    def test_query_v2_has_no_deprecation_warning(self) -> None:
        stderr = self._query_stderr(itinerary_batch(), succeeds=False)
        self.assertIn("路線批次完成", stderr)
        self.assertNotIn("query v1", stderr)

    def test_credential_management_commands_are_non_billable_and_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            credential_path = Path(directory) / "google-routes.toml"
            transport = FakeTransport([])

            set_stdout = io.StringIO()
            set_exit = google_routes.run(
                ["credentials", "set"],
                stdout=set_stdout,
                stderr=io.StringIO(),
                environ={"GOOGLE_MAPS_API_KEY": "legacy-secret"},
                transport=transport,
                credential_path=credential_path,
                credential_reader=lambda _: "replacement-test-key",
            )
            check_stdout = io.StringIO()
            check_exit = google_routes.run(
                ["credentials", "check"],
                stdout=check_stdout,
                stderr=io.StringIO(),
                environ={},
                transport=transport,
                credential_path=credential_path,
            )
            path_stdout = io.StringIO()
            path_exit = google_routes.run(
                ["credentials", "path"],
                stdout=path_stdout,
                stderr=io.StringIO(),
                environ={},
                transport=transport,
                credential_path=credential_path,
            )

        self.assertEqual((set_exit, check_exit, path_exit), (0, 0, 0))
        self.assertEqual(transport.calls, [])
        self.assertTrue(json.loads(check_stdout.getvalue())["credential"]["configured"])
        self.assertEqual(
            json.loads(path_stdout.getvalue())["credential"]["path"],
            str(credential_path),
        )
        combined = set_stdout.getvalue() + check_stdout.getvalue() + path_stdout.getvalue()
        self.assertNotIn("replacement-test-key", combined)
        self.assertNotIn("legacy-secret", combined)

    def test_credentials_set_requires_interactive_input_without_test_injection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            credential_path = Path(directory) / "google-routes.toml"
            stdout = io.StringIO()

            exit_code = google_routes.run(
                ["credentials", "set"],
                stdin=io.StringIO("secret-must-not-be-read"),
                stdout=stdout,
                stderr=io.StringIO(),
                environ={},
                credential_path=credential_path,
            )

        self.assertEqual(exit_code, 2)
        self.assertEqual(
            json.loads(stdout.getvalue())["error"]["code"],
            "credential_interactive_required",
        )
        self.assertFalse(credential_path.exists())

    def test_windows_check_reports_acl_verification_warning(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            credential_path = self._write_credentials(Path(directory))
            stdout = io.StringIO()

            exit_code = google_routes.run(
                ["credentials", "check"],
                stdout=stdout,
                stderr=io.StringIO(),
                environ={},
                platform_name="win32",
                home=Path(r"C:\Users\example"),
                credential_path=credential_path,
            )

        self.assertEqual(exit_code, 0)
        warning_codes = {
            warning["code"]
            for warning in json.loads(stdout.getvalue())["credential"]["warnings"]
        }
        self.assertEqual(warning_codes, {"windows_acl_not_verified"})

    def test_credentials_check_reports_legacy_environment_after_validating_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            credential_path = self._write_credentials(Path(directory))
            stdout = io.StringIO()

            exit_code = google_routes.run(
                ["credentials", "check"],
                stdout=stdout,
                stderr=io.StringIO(),
                environ={"GOOGLE_MAPS_API_KEY": "legacy-secret"},
                credential_path=credential_path,
            )

        self.assertEqual(exit_code, 2)
        self.assertEqual(
            json.loads(stdout.getvalue())["error"]["code"],
            "legacy_api_key_environment_variable",
        )
        self.assertNotIn("legacy-secret", stdout.getvalue())


class Issue71CorrectnessTests(unittest.TestCase):
    def _departure_error(self, value: object) -> str:
        request = route_request()
        request["departure_time"] = value
        with self.assertRaises(google_routes.InputError) as context:
            google_routes.validate_batch(batch(request))
        self.assertEqual(context.exception.path, "$.requests[0].departure_time")
        return context.exception.message

    def test_departure_time_is_sent_as_normalized_utc(self) -> None:
        cases = {
            "2099-01-07T08:00:00+08:00": "2099-01-07T00:00:00Z",
            "2099-01-07T00:00:00Z": "2099-01-07T00:00:00Z",
            "2099-01-06t20:30:00-03:30": "2099-01-07T00:00:00Z",
            "2099-01-07T08:00:00.123456789+08:00": "2099-01-07T00:00:00.123456789Z",
        }
        for given, sent in cases.items():
            with self.subTest(given=given):
                request = route_request()
                request["departure_time"] = given
                transport = FakeTransport(
                    [google_routes.HttpResponse(200, provider_success(), {})]
                )
                google_routes.execute_batch(
                    batch(request), api_key="test-key", transport=transport
                )
                self.assertEqual(transport.calls[0]["body"]["departureTime"], sent)

    def test_departure_time_rejects_non_rfc3339_forms(self) -> None:
        for value in (
            "2099-01-07 08:00:00+08:00",  # space separator
            "20990107T080000+0800",  # ISO basic format
            "2099-01-07T08:00+08:00",  # no seconds
            "2099-01-07",  # date only
            "2099-W02-1T08:00:00+08:00",  # week date
            "2099-01-07T08:00:00+0800",  # offset without colon
        ):
            with self.subTest(value=value):
                self.assertIn("RFC 3339", self._departure_error(value))

    def test_departure_time_requires_offset_future_and_real_date(self) -> None:
        self.assertIn("UTC offset", self._departure_error("2099-01-07T08:00:00"))
        self.assertIn("未來", self._departure_error("2000-01-07T08:00:00+08:00"))
        self.assertIn("不存在", self._departure_error("2099-02-30T08:00:00+08:00"))

    def test_missing_distance_means_zero_meters(self) -> None:
        response = provider_success()
        del response["routes"][0]["distanceMeters"]
        transport = FakeTransport([google_routes.HttpResponse(200, response, {})])

        result, exit_code = google_routes.execute_batch(
            batch(), api_key="test-key", transport=transport
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(result["results"][0]["distance_meters"], 0)

    def test_missing_leg_distance_means_zero_but_invalid_distance_still_fails(self) -> None:
        def response(leg_distance: object) -> dict[str, object]:
            leg = {"duration": "0s", "staticDuration": "0s"}
            if leg_distance is not None:
                leg["distanceMeters"] = leg_distance
            return {
                "routes": [
                    {
                        "distanceMeters": 500,
                        "duration": "60s",
                        "staticDuration": "60s",
                        "legs": [
                            leg,
                            {"distanceMeters": 500, "duration": "60s", "staticDuration": "60s"},
                        ],
                    }
                ]
            }

        transport = FakeTransport(
            [
                google_routes.HttpResponse(200, response(None), {}),
                google_routes.HttpResponse(200, response(-1), {}),
            ]
        )
        first = itinerary_request()
        second = itinerary_request()
        second["request_id"] = "itinerary-2"

        result, _ = google_routes.execute_batch(
            itinerary_batch(first, second), api_key="test-key", transport=transport
        )

        self.assertEqual(result["results"][0]["status"], "success")
        self.assertEqual(result["results"][0]["legs"][0]["distance_meters"], 0)
        self.assertEqual(result["results"][1]["error"]["code"], "invalid_provider_response")

    def test_old_python_gets_an_actionable_message(self) -> None:
        message = google_routes._unsupported_python_message((3, 10, 12, "final", 0))

        self.assertIsNotNone(message)
        self.assertIn("python_version_unsupported", message)
        self.assertIn("3.10.12", message)
        self.assertIsNone(google_routes._unsupported_python_message((3, 11, 0)))
        self.assertIsNone(google_routes._unsupported_python_message((4, 0, 0)))

    def test_credentials_check_and_set_share_one_output_shape(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "google-routes.toml"
            outputs = []
            for argv in (["credentials", "set"], ["credentials", "check"]):
                stdout = io.StringIO()
                exit_code = google_routes.run(
                    argv,
                    stdout=stdout,
                    stderr=io.StringIO(),
                    environ={},
                    platform_name="linux",
                    credential_path=path,
                    credential_reader=lambda _: "test-key-not-a-real-secret",
                )
                self.assertEqual(exit_code, 0)
                outputs.append(json.loads(stdout.getvalue()))

        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(
            set(outputs[0]["credential"]),
            {"configured", "schema_version", "path", "warnings"},
        )

    def test_smoke_announces_request_count_and_keeps_error_code(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            query_path = root / "query.json"
            query_path.write_text(
                json.dumps(batch(route_request("drive"), route_request("moto", "TWO_WHEELER"))),
                encoding="utf-8",
            )
            credential_path = root / "google-routes.toml"
            credential_path.write_text(
                'schema_version = "1"\napi_key = "test-key-not-a-real-secret"\n',
                encoding="utf-8",
            )
            if os.name != "nt":
                credential_path.chmod(0o600)
            transport = FakeTransport(
                [
                    google_routes.HttpResponse(200, provider_success(), {}),
                    google_routes.HttpResponse(
                        403,
                        {"error": {"status": "PERMISSION_DENIED", "message": "示例市起點路"}},
                        {},
                    ),
                ]
            )
            stdout = io.StringIO()
            stderr = io.StringIO()

            google_routes_smoke.run(
                ["--confirm-billable-smoke", str(query_path)],
                environ={},
                credential_path=credential_path,
                transport=transport,
                stdout=stdout,
                stderr=stderr,
            )

        self.assertIn("2 筆付費", stderr.getvalue())
        results = json.loads(stdout.getvalue())["smoke_test"]["results"]
        self.assertNotIn("error_code", results[0])
        self.assertEqual(results[1]["error_code"], "PERMISSION_DENIED")
        self.assertEqual(results[1]["http_status"], 403)
        self.assertNotIn("示例市", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
