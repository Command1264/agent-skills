#!/usr/bin/env python3
"""Stable JSON CLI for Google Routes API Compute Routes."""

from __future__ import annotations

import http.client
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, TextIO
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

# Let sibling modules import when this file is loaded by path or run with
# python -I, which leaves the script directory off sys.path.
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import skill_i18n
from google_routes_messages import DEFAULT_LOCALE, MESSAGES, _t


MINIMUM_PYTHON = (3, 11)


def _unsupported_python_message(
    version_info: tuple[int, ...],
    argv: list[str] | tuple[str, ...] = (),
    environ: Mapping[str, str] | None = None,
) -> str | None:
    """Explain an old interpreter before a later import fails with a bare traceback."""
    if tuple(version_info[:2]) >= MINIMUM_PYTHON:
        return None
    found = ".".join(str(part) for part in version_info[:3])
    _, option, _ = skill_i18n.split_locale_option(argv)
    MESSAGES.select(skill_i18n.requested_locale(option, environ or {}))
    try:
        return _t("python.unsupported", found=found)
    finally:
        MESSAGES.select(None)


_PYTHON_PROBLEM = _unsupported_python_message(
    tuple(sys.version_info), sys.argv[1:], os.environ
)
if _PYTHON_PROBLEM is not None:
    print(_PYTHON_PROBLEM, file=sys.stderr)
    raise SystemExit(2)

import google_routes_credentials  # noqa: E402  (needs tomllib from Python 3.11)


SKILL_VERSION = "2.5.1"
# Earliest date a major version may switch the default locale to en (#108, docs/agents/release.md).
DEFAULT_LOCALE_CHANGE_NOT_BEFORE = "2027-02-02"
# Earliest date query v1 may be removed: 8 weeks after the first release that warns (docs/agents/release.md).
QUERY_V1_REMOVAL_NOT_BEFORE = "2027-02-02"
UNCONFIRMED_REQUEST_LIMIT = 20
_ABSENT = object()
CLI_CONTRACT_VERSION = "2.0.0"
SCHEMA_VERSION = "1"
SUPPORTED_SCHEMA_VERSIONS = ("1", "2")
ROUTES_ENDPOINT = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = ",".join(
    (
        "routes.distanceMeters",
        "routes.duration",
        "routes.staticDuration",
        "routes.warnings",
        "fallbackInfo.routingMode",
        "fallbackInfo.reason",
        "geocodingResults.origin.placeId",
        "geocodingResults.destination.placeId",
    )
)
ITINERARY_FIELD_MASK = ",".join(
    (
        FIELD_MASK,
        "routes.legs.distanceMeters",
        "routes.legs.duration",
        "routes.legs.staticDuration",
        "geocodingResults.intermediates.intermediateWaypointRequestIndex",
        "geocodingResults.intermediates.placeId",
    )
)
MAX_RETRIES = 2
RATE_LIMIT_BACKOFF_SECONDS = 30.0
MAX_RETRY_DELAY_SECONDS = 60.0
DEFAULT_TIMEOUT_SECONDS = 30.0
SUPPORTED_TRAVEL_MODES = ("DRIVE", "TWO_WHEELER")
REQUEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class InputError(ValueError):
    """A strict input-envelope validation failure."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


class NetworkTransportError(RuntimeError):
    """A retryable network failure without an HTTP response."""


class HttpResponse:
    """Small transport response that is easy to replace in tests."""

    def __init__(
        self, status: int, body: Mapping[str, Any], headers: Mapping[str, str]
    ) -> None:
        self.status = status
        self.body = dict(body)
        self.headers = dict(headers)


class Transport(Protocol):
    def send(
        self,
        url: str,
        headers: dict[str, str],
        body: dict[str, object],
        timeout_seconds: float,
    ) -> HttpResponse: ...


class UrllibTransport:
    """HTTPS adapter kept behind the stable route-result contract."""

    def send(
        self,
        url: str,
        headers: dict[str, str],
        body: dict[str, object],
        timeout_seconds: float,
    ) -> HttpResponse:
        request = Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        opener = build_opener(_NoRedirectHandler())
        try:
            with opener.open(request, timeout=timeout_seconds) as response:
                return HttpResponse(
                    response.status,
                    _decode_json_object(response.read(), tolerate_invalid=True),
                    dict(response.headers.items()),
                )
        except HTTPError as error:
            with error:  # HTTPError holds the open response; close it after reading.
                return HttpResponse(
                    error.code,
                    _decode_json_object(error.read(), tolerate_invalid=True),
                    dict(error.headers.items()) if error.headers else {},
                )
        except (URLError, TimeoutError, OSError, http.client.HTTPException) as error:
            # HTTPException covers truncated bodies (IncompleteRead) and bad status lines.
            raise NetworkTransportError("Google Routes 網路請求失敗") from error


class _NoRedirectHandler(HTTPRedirectHandler):
    """Keep the API key on the fixed Google endpoint instead of following redirects."""

    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> None:
        return None


class RateLimiter:
    """Serial, process-local proactive request throttling."""

    def __init__(
        self,
        qpm: int,
        *,
        sleep: Callable[[float], None],
        monotonic: Callable[[], float],
    ) -> None:
        self._interval = 60.0 / qpm
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request_at: float | None = None

    def wait(self) -> None:
        now = self._monotonic()
        if self._last_request_at is not None:
            remaining = self._interval - (now - self._last_request_at)
            if remaining > 0:
                self._sleep(remaining)
                now = self._monotonic()
        self._last_request_at = now


def capabilities() -> dict[str, object]:
    return {
        "skill_name": "google-routes",
        "skill_version": SKILL_VERSION,
        "cli_contract_version": CLI_CONTRACT_VERSION,
        "schema_versions": list(SUPPORTED_SCHEMA_VERSIONS),
        "commands": [
            "capabilities",
            "credentials path",
            "credentials check",
            "credentials set",
            "query",
        ],
        "travel_modes": list(SUPPORTED_TRAVEL_MODES),
        "output_profiles": ["summary", "itinerary_summary"],
        "locales": MESSAGES.available(),
        "default_locale": DEFAULT_LOCALE,
        "itinerary_limits": {
            "minimum_points": 2,
            "maximum_points": 12,
            "maximum_intermediate_waypoints": 10,
            "waypoint_order": "fixed",
            "intermediate_type": "stopover",
            "optimization_supported": False,
        },
        "estimated_sku_by_travel_mode": {
            "DRIVE": "Routes: Compute Routes Pro",
            "TWO_WHEELER": "Routes: Compute Routes Enterprise",
        },
        "default_rate_limit_qpm": 60,
        "rate_limit_qpm_range": {"minimum": 1, "maximum": 3000},
        "max_retries": MAX_RETRIES,
        "unconfirmed_request_limit": UNCONFIRMED_REQUEST_LIMIT,
        "request_confirmation_field": "confirmed_request_count",
    }


def validate_batch(value: object) -> dict[str, object]:
    payload = _require_object(value, "$")
    _reject_unknown(
        payload,
        {
            "schema_version",
            "profile",
            "rate_limit_qpm",
            "confirmed_request_count",
            "requests",
        },
        "$",
    )
    _require_fields(payload, {"schema_version", "profile", "requests"}, "$")
    schema_version = payload["schema_version"]
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise InputError(
            "$.schema_version",
            _t("input.schema_version", versions=_t("list.separator").join(SUPPORTED_SCHEMA_VERSIONS)),
        )
    expected_profile = "summary" if schema_version == "1" else "itinerary_summary"
    if payload["profile"] != expected_profile:
        raise InputError("$.profile", _t("input.profile", schema_version=schema_version, profile=expected_profile))
    qpm = payload.get("rate_limit_qpm", 60)
    if isinstance(qpm, bool) or not isinstance(qpm, int) or not 1 <= qpm <= 3000:
        raise InputError("$.rate_limit_qpm", _t("input.rate_limit_qpm"))
    requests = payload["requests"]
    if not isinstance(requests, list) or not requests:
        raise InputError("$.requests", _t("input.requests_empty"))
    _validate_request_confirmation(
        payload.get("confirmed_request_count", _ABSENT), len(requests)
    )

    request_ids: set[str] = set()
    validated_requests: list[dict[str, object]] = []
    for index, item in enumerate(requests):
        path = f"$.requests[{index}]"
        request_item = _require_object(item, path)
        route_fields = (
            {"request_id", "origin", "destination", "travel_mode", "departure_time"}
            if schema_version == "1"
            else {"request_id", "points", "travel_mode", "departure_time"}
        )
        _reject_unknown(request_item, route_fields, path)
        _require_fields(request_item, route_fields, path)
        request_id = _require_nonempty_string(request_item["request_id"], f"{path}.request_id")
        if not REQUEST_ID.fullmatch(request_id):
            raise InputError(
                f"{path}.request_id",
                _t("input.request_id_format"),
            )
        if request_id in request_ids:
            raise InputError(f"{path}.request_id", _t("input.request_id_duplicate"))
        request_ids.add(request_id)
        route_locations: dict[str, object]
        if schema_version == "1":
            route_locations = {
                "origin": _validate_location(request_item["origin"], f"{path}.origin"),
                "destination": _validate_location(
                    request_item["destination"], f"{path}.destination"
                ),
            }
        else:
            points_value = request_item["points"]
            if not isinstance(points_value, list) or not 2 <= len(points_value) <= 12:
                raise InputError(f"{path}.points", _t("input.points_count"))
            points: list[dict[str, object]] = []
            for point_index, point_value in enumerate(points_value):
                point_path = f"{path}.points[{point_index}]"
                point = _require_object(point_value, point_path)
                _reject_unknown(point, {"label", "location"}, point_path)
                _require_fields(point, {"label", "location"}, point_path)
                label = _require_nonempty_string(point["label"], f"{point_path}.label")
                if len(label) > 80:
                    raise InputError(f"{point_path}.label", _t("input.label_too_long"))
                points.append(
                    {
                        "label": label,
                        "location": _validate_location(
                            point["location"], f"{point_path}.location"
                        ),
                    }
                )
            route_locations = {"points": points}
        travel_mode = request_item["travel_mode"]
        if travel_mode not in SUPPORTED_TRAVEL_MODES:
            raise InputError(
                f"{path}.travel_mode",
                _t("input.travel_mode", modes=_t("list.or").join(SUPPORTED_TRAVEL_MODES)),
            )
        departure_time = _validate_departure_time(
            request_item["departure_time"], f"{path}.departure_time"
        )
        validated_requests.append(
            {
                "request_id": request_id,
                **route_locations,
                "travel_mode": travel_mode,
                "departure_time": departure_time,
            }
        )
    return {
        "schema_version": schema_version,
        "profile": expected_profile,
        "rate_limit_qpm": qpm,
        "requests": validated_requests,
    }


def _validate_request_confirmation(confirmed: object, request_count: int) -> None:
    """Require an explicit, exact count before sending a large paid batch."""
    path = "$.confirmed_request_count"
    if confirmed is _ABSENT:
        if request_count > UNCONFIRMED_REQUEST_LIMIT:
            raise InputError(
                path,
                _t(
                    "input.confirmation_required",
                    limit=UNCONFIRMED_REQUEST_LIMIT,
                    count=request_count,
                ),
            )
        return
    if isinstance(confirmed, bool) or not isinstance(confirmed, int) or confirmed < 1:
        raise InputError(path, _t("input.positive_integer"))
    if confirmed != request_count:
        raise InputError(
            path,
            _t("input.confirmation_mismatch", confirmed=confirmed, count=request_count),
        )


def build_provider_request(item: Mapping[str, object]) -> dict[str, object]:
    travel_mode = str(item["travel_mode"])
    if "points" in item:
        points = item["points"]
        assert isinstance(points, list)
        locations = [point["location"] for point in points]
        origin = locations[0]
        destination = locations[-1]
        intermediates = [_provider_location(location) for location in locations[1:-1]]
    else:
        origin = item["origin"]
        destination = item["destination"]
        intermediates = []
    request: dict[str, object] = {
        "origin": _provider_location(origin),
        "destination": _provider_location(destination),
        "travelMode": travel_mode,
        "routingPreference": (
            "TRAFFIC_AWARE_OPTIMAL" if travel_mode == "DRIVE" else "TRAFFIC_AWARE"
        ),
        "departureTime": item["departure_time"],
        "computeAlternativeRoutes": False,
    }
    if intermediates:
        request["intermediates"] = intermediates
    if travel_mode == "DRIVE":
        request["trafficModel"] = "BEST_GUESS"
    return request


def execute_batch(
    payload: object,
    *,
    api_key: str,
    transport: Transport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    max_retries: int = MAX_RETRIES,
) -> tuple[dict[str, object], int]:
    """Validate the raw batch, including the paid-request confirmation, then run it."""
    return _execute_validated(
        validate_batch(payload),
        api_key=api_key,
        transport=transport,
        sleep=sleep,
        monotonic=monotonic,
        max_retries=max_retries,
    )


def _execute_validated(
    validated: Mapping[str, object],
    *,
    api_key: str,
    transport: Transport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    max_retries: int = MAX_RETRIES,
) -> tuple[dict[str, object], int]:
    # validate_batch drops confirmed_request_count after checking it, so its output
    # must not be validated again: a confirmed batch above the limit would fail.
    if not api_key:
        raise InputError("$credentials.api_key", _t("input.credential_unresolved"))
    if isinstance(max_retries, bool) or not isinstance(max_retries, int):
        raise ValueError("max_retries 必須是 0 到 2 的整數")
    if not 0 <= max_retries <= MAX_RETRIES:
        raise ValueError("max_retries 必須是 0 到 2 的整數")
    adapter = transport or UrllibTransport()
    limiter = RateLimiter(
        int(validated["rate_limit_qpm"]), sleep=sleep, monotonic=monotonic
    )
    results: list[dict[str, object]] = []
    quota_exhausted = False
    for item in validated["requests"]:
        result = _execute_one(
            item,
            api_key,
            adapter,
            limiter,
            sleep,
            max_retries,
            str(validated["profile"]),
            retry_rate_limit=not quota_exhausted,
        )
        results.append(result)
        error = result.get("error")
        if isinstance(error, dict) and error.get("http_status") == 429:
            # Retries already failed to outlast the quota; stop spending minutes per item.
            quota_exhausted = True
    statuses = {str(result["status"]) for result in results}
    if statuses == {"success"}:
        batch_status, exit_code = "success", 0
    elif "error" not in statuses:
        batch_status, exit_code = "degraded", 3
    elif statuses == {"error"}:
        batch_status, exit_code = "failure", 4
    else:
        batch_status, exit_code = "partial_success", 3
    return (
        {
            "schema_version": validated["schema_version"],
            "cli_contract_version": CLI_CONTRACT_VERSION,
            "profile": validated["profile"],
            "status": batch_status,
            "results": results,
        },
        exit_code,
    )


def _execute_one(
    item: Mapping[str, object],
    api_key: str,
    transport: Transport,
    limiter: RateLimiter,
    sleep: Callable[[float], None],
    max_retries: int,
    profile: str,
    *,
    retry_rate_limit: bool = True,
) -> dict[str, object]:
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": (
            ITINERARY_FIELD_MASK if profile == "itinerary_summary" else FIELD_MASK
        ),
    }
    provider_request = build_provider_request(item)
    attempts = 0
    last_error: dict[str, object] | None = None
    while attempts <= max_retries:
        attempts += 1
        limiter.wait()
        try:
            response = transport.send(
                ROUTES_ENDPOINT, headers, provider_request, DEFAULT_TIMEOUT_SECONDS
            )
        except NetworkTransportError:
            last_error = {
                "code": "network_error",
                "message": _t("provider.network_error"),
                "retryable": True,
            }
            if attempts <= max_retries:
                sleep(float(2 ** (attempts - 1)))
                continue
            break

        if 200 <= response.status < 300:
            try:
                return _normalize_response(item, response.body, attempts)
            except ValueError:
                return _error_result(
                    item,
                    attempts,
                    "invalid_provider_response",
                    _t("provider.invalid_response"),
                    False,
                )

        retryable = response.status == 429 or 500 <= response.status <= 599
        last_error = _provider_http_error(response, retryable)
        if not retryable or attempts > max_retries:
            break
        if response.status == 429 and not retry_rate_limit:
            break
        delay = _retry_delay(response.headers, attempts, response.status)
        if delay is None:
            break
        sleep(delay)

    assert last_error is not None
    return _error_result(
        item,
        attempts,
        str(last_error["code"]),
        str(last_error["message"]),
        bool(last_error["retryable"]),
        last_error.get("http_status"),
    )


def _normalize_response(
    item: Mapping[str, object], response: Mapping[str, Any], attempts: int
) -> dict[str, object]:
    routes = response.get("routes")
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        raise ValueError("missing route")
    route = routes[0]
    distance = _distance_meters(route)
    duration = _duration_seconds(route.get("duration"))
    static_duration = _duration_seconds(route.get("staticDuration"))
    warnings = route.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(value, str) for value in warnings):
        raise ValueError("invalid warnings")
    fallback_value = response.get("fallbackInfo")
    fallback: dict[str, str] | None = None
    if fallback_value is not None:
        if not isinstance(fallback_value, dict):
            raise ValueError("invalid fallback")
        routing_mode = fallback_value.get("routingMode")
        reason = fallback_value.get("reason")
        if not isinstance(routing_mode, str) or not isinstance(reason, str):
            raise ValueError("invalid fallback fields")
        fallback = {"routing_mode": routing_mode, "reason": reason}

    geocoding = response.get("geocodingResults", {})
    if not isinstance(geocoding, dict):
        raise ValueError("invalid geocoding results")
    if "points" in item:
        return _normalize_itinerary_result(
            item=item,
            route=route,
            geocoding=geocoding,
            attempts=attempts,
            distance=distance,
            duration=duration,
            static_duration=static_duration,
            warnings=warnings,
            fallback=fallback,
        )
    origin_place_id = _resolved_place_id(item["origin"], geocoding.get("origin"))
    destination_place_id = _resolved_place_id(
        item["destination"], geocoding.get("destination")
    )
    return {
        "request_id": item["request_id"],
        "status": "degraded" if fallback else "success",
        "travel_mode": item["travel_mode"],
        "distance_meters": distance,
        "duration_seconds": duration,
        "static_duration_seconds": static_duration,
        "warnings": warnings,
        "fallback": fallback,
        "origin_place_id": origin_place_id,
        "destination_place_id": destination_place_id,
        "attempts": attempts,
    }


def _normalize_itinerary_result(
    *,
    item: Mapping[str, object],
    route: Mapping[str, Any],
    geocoding: Mapping[str, Any],
    attempts: int,
    distance: int,
    duration: int | float,
    static_duration: int | float,
    warnings: list[str],
    fallback: dict[str, str] | None,
) -> dict[str, object]:
    raw_points = item["points"]
    assert isinstance(raw_points, list)
    raw_legs = route.get("legs")
    if not isinstance(raw_legs, list) or len(raw_legs) != len(raw_points) - 1:
        raise ValueError("invalid itinerary legs")

    intermediate_place_ids: dict[int, str] = {}
    raw_intermediates = geocoding.get("intermediates", [])
    if not isinstance(raw_intermediates, list):
        raise ValueError("invalid intermediate geocoding results")
    for value in raw_intermediates:
        if not isinstance(value, dict):
            raise ValueError("invalid intermediate geocoding result")
        index = value.get("intermediateWaypointRequestIndex")
        place_id = value.get("placeId")
        if (
            isinstance(index, bool)
            or not isinstance(index, int)
            or not 0 <= index < len(raw_points) - 2
            or not isinstance(place_id, str)
        ):
            raise ValueError("invalid intermediate geocoding fields")
        intermediate_place_ids[index] = place_id

    normalized_points: list[dict[str, object]] = []
    for index, raw_point in enumerate(raw_points):
        assert isinstance(raw_point, dict)
        location = raw_point["location"]
        if index == 0:
            place_id = _resolved_place_id(location, geocoding.get("origin"))
        elif index == len(raw_points) - 1:
            place_id = _resolved_place_id(location, geocoding.get("destination"))
        else:
            place_id = _resolved_place_id(location, None) or intermediate_place_ids.get(
                index - 1
            )
        normalized_points.append(
            {"label": raw_point["label"], "place_id": place_id}
        )

    normalized_legs: list[dict[str, object]] = []
    for index, raw_leg in enumerate(raw_legs):
        if not isinstance(raw_leg, dict):
            raise ValueError("invalid itinerary leg")
        leg_distance = _distance_meters(raw_leg)
        normalized_legs.append(
            {
                "from_label": normalized_points[index]["label"],
                "to_label": normalized_points[index + 1]["label"],
                "distance_meters": leg_distance,
                "duration_seconds": _duration_seconds(raw_leg.get("duration")),
                "static_duration_seconds": _duration_seconds(
                    raw_leg.get("staticDuration")
                ),
            }
        )

    return {
        "request_id": item["request_id"],
        "status": "degraded" if fallback else "success",
        "travel_mode": item["travel_mode"],
        "distance_meters": distance,
        "duration_seconds": duration,
        "static_duration_seconds": static_duration,
        "warnings": warnings,
        "fallback": fallback,
        "points": normalized_points,
        "legs": normalized_legs,
        "attempts": attempts,
    }


def _provider_http_error(
    response: HttpResponse, retryable: bool
) -> dict[str, object]:
    provider_error = response.body.get("error", {})
    status_name = provider_error.get("status") if isinstance(provider_error, dict) else None
    code = status_name if isinstance(status_name, str) else f"http_{response.status}"
    return {
        "code": code,
        "message": _t("provider.http_error", status=response.status),
        "retryable": retryable,
        "http_status": response.status,
    }


def _error_result(
    item: Mapping[str, object],
    attempts: int,
    code: str,
    message: str,
    retryable: bool,
    http_status: object = None,
) -> dict[str, object]:
    error: dict[str, object] = {
        "code": code,
        "message": message,
        "retryable": retryable,
    }
    if isinstance(http_status, int):
        error["http_status"] = http_status
    return {
        "request_id": item["request_id"],
        "status": "error",
        "travel_mode": item["travel_mode"],
        "error": error,
        "attempts": attempts,
    }


def _retry_delay(
    headers: Mapping[str, str], attempts: int, status: int
) -> float | None:
    """Seconds to wait before the next attempt, or None when waiting is not worth it."""
    retry_after = next(
        (value for key, value in headers.items() if key.lower() == "retry-after"), None
    )
    requested = _parse_retry_after(retry_after) if retry_after is not None else None
    if requested is not None:
        if not math.isfinite(requested) or requested > MAX_RETRY_DELAY_SECONDS:
            # A long wait would look like a hung CLI; report a retryable error instead.
            return None
        return max(0.0, requested)
    if status == 429:
        # Routes quota is counted per minute, so second-scale retries keep failing.
        return min(
            MAX_RETRY_DELAY_SECONDS, RATE_LIMIT_BACKOFF_SECONDS * 2 ** (attempts - 1)
        )
    return float(2 ** (attempts - 1))


def _parse_retry_after(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(value)
        return (parsed - datetime.now(timezone.utc)).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return None


def _validate_location(value: object, path: str) -> dict[str, str]:
    location = _require_object(value, path)
    if set(location) not in ({"address"}, {"place_id"}):
        raise InputError(path, _t("input.location_one_of"))
    key = next(iter(location))
    return {key: _require_nonempty_string(location[key], f"{path}.{key}")}


_RFC3339 = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2})[Tt](?P<time>\d{2}:\d{2}:\d{2})"
    r"(?:\.(?P<fraction>\d{1,9}))?(?P<offset>[Zz]|[+-]\d{2}:\d{2})?"
)


def _validate_departure_time(value: object, path: str) -> str:
    """Return the time as a UTC `Z` string, the exact text sent to Google."""
    text = _require_nonempty_string(value, path)
    match = _RFC3339.fullmatch(text)
    if match is None:
        raise InputError(
            path, _t("input.departure_format")
        )
    if match["offset"] is None:
        raise InputError(path, _t("input.departure_offset"))
    fraction = match["fraction"] or ""
    offset = "+00:00" if match["offset"] in ("Z", "z") else match["offset"]
    # fromisoformat keeps at most microseconds; the full fraction is sent as given.
    microseconds = f".{fraction[:6]}" if fraction else ""
    try:
        parsed = datetime.fromisoformat(
            f"{match['date']}T{match['time']}{microseconds}{offset}"
        )
    except ValueError as error:
        raise InputError(path, _t("input.departure_invalid")) from error
    utc = parsed.astimezone(timezone.utc)
    if utc <= datetime.now(timezone.utc):
        raise InputError(path, _t("input.departure_past"))
    suffix = f".{fraction}" if fraction else ""
    return utc.strftime("%Y-%m-%dT%H:%M:%S") + suffix + "Z"


def _provider_location(value: object) -> dict[str, str]:
    assert isinstance(value, dict)
    if "address" in value:
        return {"address": str(value["address"])}
    return {"placeId": str(value["place_id"])}


def _resolved_place_id(request_location: object, geocoded: object) -> str | None:
    assert isinstance(request_location, dict)
    if "place_id" in request_location:
        return str(request_location["place_id"])
    if isinstance(geocoded, dict) and isinstance(geocoded.get("placeId"), str):
        return geocoded["placeId"]
    return None


def _distance_meters(value: Mapping[str, Any]) -> int:
    # proto3 JSON omits zero-valued fields, so a missing distance means 0 meters.
    distance = value.get("distanceMeters", 0)
    if isinstance(distance, bool) or not isinstance(distance, int) or distance < 0:
        raise ValueError("invalid distance")
    return distance


def _duration_seconds(value: object) -> int | float:
    if not isinstance(value, str) or not value.endswith("s"):
        raise ValueError("invalid duration")
    seconds = float(value[:-1])
    if seconds < 0:
        raise ValueError("negative duration")
    return int(seconds) if seconds.is_integer() else seconds


def _decode_json_object(raw: bytes, *, tolerate_invalid: bool = False) -> dict[str, Any]:
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        if tolerate_invalid:
            return {}
        raise ValueError("provider response is not JSON") from None
    if not isinstance(decoded, dict):
        if tolerate_invalid:
            return {}
        raise ValueError("provider response is not an object")
    return decoded


def _require_object(value: object, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError(path, _t("input.object"))
    return value


def _require_nonempty_string(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError(path, _t("input.nonempty_string"))
    return value


def _reject_unknown(value: Mapping[str, object], allowed: set[str], path: str) -> None:
    for key in value:
        if key not in allowed:
            raise InputError(f"{path}.{key}", _t("input.unknown_field"))


def _require_fields(value: Mapping[str, object], required: set[str], path: str) -> None:
    for key in sorted(required):
        if key not in value:
            raise InputError(f"{path}.{key}", _t("input.missing_field"))


def _write_json(stream: TextIO, value: object) -> None:
    json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
    stream.write("\n")


def run(
    argv: list[str] | None = None,
    *,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    stderr: TextIO = sys.stderr,
    environ: Mapping[str, str] = os.environ,
    **options: Any,
) -> int:
    arguments, locale_option, locale_error = skill_i18n.split_locale_option(
        sys.argv[1:] if argv is None else argv
    )
    requested = skill_i18n.requested_locale(locale_option, environ)
    MESSAGES.select(requested, lambda message: print(message, file=stderr))
    if not requested:
        print(_t("locale.default_changing", date=DEFAULT_LOCALE_CHANGE_NOT_BEFORE), file=stderr)
    try:
        if locale_error is not None:
            message = _t("cli.locale_missing_value")
            return _write_usage_error(message, message, stdout, stderr)
        return _run_command(
            arguments, stdin=stdin, stdout=stdout, stderr=stderr, environ=environ, **options
        )
    finally:
        # Functions called directly after run() (tests, commute-analyzer) get the default.
        MESSAGES.select(None)


def _run_command(
    arguments: list[str],
    *,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    stderr: TextIO = sys.stderr,
    environ: Mapping[str, str] = os.environ,
    transport: Transport | None = None,
    platform_name: str | None = None,
    home: Path | None = None,
    credential_path: Path | None = None,
    credential_reader: Callable[[str], str] | None = None,
) -> int:
    if arguments == ["capabilities"]:
        _write_json(stdout, capabilities())
        return 0
    resolved_credential_path = credential_path or google_routes_credentials.default_credentials_path(
        platform_name=sys.platform if platform_name is None else platform_name,
        environ=environ,
        home=Path.home() if home is None else home,
    )
    if arguments == ["credentials", "path"]:
        _write_json(
            stdout,
            {
                "schema_version": SCHEMA_VERSION,
                "credential": {"path": str(resolved_credential_path)},
            },
        )
        return 0
    if arguments == ["credentials", "set"]:
        try:
            if credential_reader is None:
                if not stdin.isatty():
                    raise google_routes_credentials.CredentialError(
                        "credential_interactive_required",
                        "$credential_file.api_key",
                        _t("cli.credentials_set_interactive"),
                    )
                stored = google_routes_credentials.write_credentials(
                    path=resolved_credential_path
                )
            else:
                stored = google_routes_credentials.write_credentials(
                    path=resolved_credential_path,
                    api_key_reader=credential_reader,
                )
        except google_routes_credentials.CredentialError as error:
            return _write_credential_error(error, stdout, stderr)
        _write_credential_status(stored, platform_name, stdout)
        print(_t("cli.credentials_updated"), file=stderr)
        return 0
    if arguments == ["credentials", "check"]:
        try:
            stored = google_routes_credentials.load_credentials(
                path=resolved_credential_path,
                environ=environ,
                reject_legacy_environment=False,
            )
            if google_routes_credentials.legacy_environment_variable_is_set(environ):
                raise google_routes_credentials.CredentialError(
                    "legacy_api_key_environment_variable",
                    "$environment.GOOGLE_MAPS_API_KEY",
                    _t("cli.legacy_variable_still_set"),
                )
        except google_routes_credentials.CredentialError as error:
            return _write_credential_error(error, stdout, stderr)
        _write_credential_status(stored, platform_name, stdout)
        return 0
    if arguments != ["query"]:
        return _write_usage_error(_t("cli.usage"), _t("cli.usage_hint"), stdout, stderr)
    try:
        payload = json.loads(_read_utf8_stdin(stdin))
    except UnicodeDecodeError:
        input_error = InputError(
            "$", _t("input.stdin_not_utf8")
        )
        return _write_input_error(input_error, stdout, stderr)
    except json.JSONDecodeError as error:
        input_error = InputError(
            "$", _t("input.invalid_json", line=error.lineno, column=error.colno)
        )
        return _write_input_error(input_error, stdout, stderr)
    try:
        validated = validate_batch(payload)
        if payload["schema_version"] == "1":
            print(_t("cli.query_v1_deprecated", date=QUERY_V1_REMOVAL_NOT_BEFORE), file=stderr)
        stored = google_routes_credentials.load_credentials(
            path=resolved_credential_path,
            environ=environ,
        )
        result, exit_code = _execute_validated(
            validated, api_key=stored.api_key, transport=transport
        )
    except google_routes_credentials.CredentialError as error:
        return _write_credential_error(error, stdout, stderr)
    except InputError as error:
        return _write_input_error(error, stdout, stderr)
    _write_json(stdout, result)
    counts = {
        status: sum(1 for item in result["results"] if item["status"] == status)
        for status in ("success", "degraded", "error")
    }
    print(
        _t(
            "cli.batch_summary",
            success=counts["success"],
            degraded=counts["degraded"],
            error=counts["error"],
        ),
        file=stderr,
    )
    return exit_code


def _write_usage_error(message: str, hint: str, stdout: TextIO, stderr: TextIO) -> int:
    _write_json(
        stdout,
        {
            "schema_version": SCHEMA_VERSION,
            "error": {"code": "usage_error", "message": message},
        },
    )
    print(hint, file=stderr)
    return 2


def _read_utf8_stdin(stdin: TextIO) -> str:
    """Decode stdin bytes as UTF-8; the Windows pipe default is the ANSI code page."""
    buffer = getattr(stdin, "buffer", None)
    if buffer is None:
        return stdin.read()
    return buffer.read().decode("utf-8-sig")


def _write_credential_status(
    stored: google_routes_credentials.GoogleRoutesCredentials,
    platform_name: str | None,
    stdout: TextIO,
) -> None:
    _write_json(
        stdout,
        {
            "schema_version": SCHEMA_VERSION,
            "credential": {
                "configured": True,
                "schema_version": stored.schema_version,
                "path": str(stored.path),
                "warnings": _credential_warnings(
                    sys.platform if platform_name is None else platform_name
                ),
            },
        },
    )


def _credential_warnings(platform_name: str) -> list[dict[str, str]]:
    if platform_name != "win32":
        return []
    return [
        {
            "code": "windows_acl_not_verified",
            "message": _t("cli.windows_acl_not_verified"),
        }
    ]


def _write_credential_error(
    error: google_routes_credentials.CredentialError,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    _write_json(
        stdout,
        {
            "schema_version": SCHEMA_VERSION,
            "error": {
                "code": error.code,
                "path": error.path,
                "message": error.message,
            },
        },
    )
    print(_t("cli.credential_error", code=error.code, path=error.path), file=stderr)
    return 2


def _write_input_error(error: InputError, stdout: TextIO, stderr: TextIO) -> int:
    _write_json(
        stdout,
        {
            "schema_version": SCHEMA_VERSION,
            "error": {
                "code": "invalid_input",
                "path": error.path,
                "message": error.message,
            },
        },
    )
    print(_t("cli.input_error", path=error.path), file=stderr)
    return 2


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
