"""Build the google-routes query from a plan and analyze its route results."""

from __future__ import annotations

import copy
import statistics
from datetime import datetime
from pathlib import Path
from typing import Mapping
from commute_messages import _t

from commute_common import (
    InputError,
    _bounded_int,
    _nonempty_string,
    _require_object,
)
from commute_dependency import (
    GOOGLE_ROUTES_UNCONFIRMED_REQUEST_LIMIT,
)


# Google computes the route totals and each leg separately; they are not promised
# to match. Allow rounding (1 per leg) plus 0.5% of the route total. On 2026-12-10
# real TWO_WHEELER routes differed by up to 2 m or 2 s (about 0.05%), while a
# missing or foreign leg moves the sum far more.
LEG_TOTAL_TOLERANCE_PER_LEG = 1.0
LEG_TOTAL_TOLERANCE_RATIO = 0.005


def _route_query_from_plan(plan: Mapping[str, object]) -> dict[str, object]:
    preview = _require_object(plan.get("preview"), "$.preview")
    samples = plan.get("samples")
    assert isinstance(samples, list)
    requests: list[dict[str, object]] = []
    for sample_value in samples:
        sample = _require_object(sample_value, "$.samples[]")
        requests.append(
            {
                "request_id": sample["request_id"],
                "points": copy.deepcopy(sample["points"]),
                "travel_mode": sample["travel_mode"],
                "departure_time": sample["departure_time"],
            }
        )
    query: dict[str, object] = {
        "schema_version": "2",
        "profile": "itinerary_summary",
        "rate_limit_qpm": preview["rate_limit_qpm"],
        "requests": requests,
    }
    if len(requests) > GOOGLE_ROUTES_UNCONFIRMED_REQUEST_LIMIT:
        # Only reached after run checked --confirm-plan-id: the threshold is at
        # most 20, so any plan above this limit required that confirmation.
        query["confirmed_request_count"] = len(requests)
    return query


def analyze_route_results(
    plan: Mapping[str, object],
    route_value: object,
    *,
    now: datetime,
    home: Path | None = None,
) -> dict[str, object]:
    schedule = _require_object(plan.get("schedule"), "$.schedule")
    weeks = _bounded_int(schedule.get("weeks"), "$.schedule.weeks", 1, 4)
    route = _require_object(route_value, "$route_result")
    if (
        route.get("schema_version") != "2"
        or route.get("cli_contract_version") != "2.0.0"
        or route.get("profile") != "itinerary_summary"
    ):
        raise InputError(
            "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
            _t("result.itinerary_incompatible"),
            "$route_result",
        )
    if route.get("status") not in {
        "success",
        "degraded",
        "partial_success",
        "failure",
    }:
        raise InputError(
            "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
            _t("result.status_incompatible"),
            "$route_result.status",
        )
    results_value = route.get("results")
    if not isinstance(results_value, list):
        raise InputError(
            "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
            _t("result.results_array"),
            "$route_result.results",
        )
    result_by_id: dict[str, tuple[int, dict[str, object]]] = {}
    for index, result_value in enumerate(results_value):
        path = f"$route_result.results[{index}]"
        result = _require_object(result_value, path)
        request_id = _nonempty_string(result.get("request_id"), f"{path}.request_id")
        if request_id in result_by_id:
            raise InputError(
                "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
                _t("result.request_id_duplicate"),
                f"{path}.request_id",
            )
        result_by_id[request_id] = (index, result)

    samples_value = plan.get("samples")
    assert isinstance(samples_value, list)
    expected_ids = {
        str(sample["request_id"])
        for sample in samples_value
        if isinstance(sample, dict)
    }
    if set(result_by_id) != expected_ids:
        raise InputError(
            "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
            _t("result.request_ids_mismatch"),
            "$route_result.results",
        )

    normalized_samples: list[dict[str, object]] = []
    for sample_index, sample_value in enumerate(samples_value):
        sample = _require_object(sample_value, f"$.samples[{sample_index}]")
        result_index, provider = result_by_id[str(sample["request_id"])]
        result_path = f"$route_result.results[{result_index}]"
        status = provider.get("status")
        if provider.get("travel_mode") != sample.get("travel_mode"):
            raise InputError(
                "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
                _t("result.travel_mode_mismatch"),
                f"{result_path}.travel_mode",
            )
        attempts = provider.get("attempts")
        if type(attempts) is not int or not 1 <= attempts <= 3:
            raise InputError(
                "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
                _t("result.attempts_range"),
                f"{result_path}.attempts",
            )
        normalized: dict[str, object] = {
            "request_id": sample["request_id"],
            "journey_id": sample["journey_id"],
            "journey_label": sample["journey_label"],
            "date": sample["date"],
            "direction": sample["direction"],
            "travel_mode": sample["travel_mode"],
            "status": status,
            "attempts": attempts,
        }
        if status not in {"success", "degraded", "error"}:
            # Issue #56: a paid sample with an unknown status is lost alone, not the run.
            normalized.update(
                status="error",
                error={"code": "UNKNOWN_ROUTE_STATUS", "retryable": False},
            )
        elif status in {"success", "degraded"}:
            try:
                normalized.update(_normalize_route_sample(provider, sample, result_path))
            except InputError as error:
                details = dict(error.details)
                prefix = f"{result_path}."
                if "field" not in details and error.path.startswith(prefix):
                    details["field"] = error.path[len(prefix):]
                normalized.update(
                    status="error",
                    error={"code": error.code, "retryable": False, **details},
                )
        else:
            provider_error = provider.get("error")
            error_value = provider_error if isinstance(provider_error, dict) else {}
            safe_error: dict[str, object] = {
                "code": error_value.get("code")
                if isinstance(error_value.get("code"), str)
                and str(error_value.get("code")).strip()
                else "UNKNOWN",
                "retryable": error_value.get("retryable") is True,
            }
            http_status = error_value.get("http_status")
            if type(http_status) is int and 300 <= http_status <= 599:
                safe_error["http_status"] = http_status
            normalized["error"] = safe_error
        normalized_samples.append(normalized)

    journeys: list[dict[str, object]] = []
    journey_order: list[tuple[str, str]] = []
    for sample in normalized_samples:
        identity = (str(sample["journey_id"]), str(sample["journey_label"]))
        if identity not in journey_order:
            journey_order.append(identity)
    for journey_id, journey_label in journey_order:
        journey_samples = [
            item for item in normalized_samples if item["journey_id"] == journey_id
        ]
        modes: dict[str, object] = {}
        for mode in ("TWO_WHEELER", "DRIVE"):
            mode_samples = [
                item for item in journey_samples if item["travel_mode"] == mode
            ]
            if not mode_samples:
                continue
            successes = [item for item in mode_samples if item["status"] == "success"]
            outbound = [
                float(item["duration_seconds"])
                for item in successes
                if item["direction"] == "outbound"
            ]
            returns = [
                float(item["duration_seconds"])
                for item in successes
                if item["direction"] == "return"
            ]
            by_date: dict[str, dict[str, float]] = {}
            for item in successes:
                by_date.setdefault(str(item["date"]), {})[
                    str(item["direction"])
                ] = float(item["duration_seconds"])
            round_trips = [
                directions["outbound"] + directions["return"]
                for directions in by_date.values()
                if {"outbound", "return"}.issubset(directions)
            ]
            complete = len(successes) == len(mode_samples)
            weekly_total = sum(round_trips) / weeks
            modes[mode] = {
                "required_sample_count": len(mode_samples),
                "successful_sample_count": len(successes),
                "complete": complete,
                "statistics": {
                    "outbound": _statistics(outbound),
                    "return": _statistics(returns),
                    "daily_round_trip": _statistics(round_trips),
                },
                "weekly_total_seconds": (
                    _clean_number(weekly_total) if complete else None
                ),
                "four_week_month_estimate_seconds": (
                    _clean_number(weekly_total * 4) if complete else None
                ),
                "samples": [
                    {
                        key: value
                        for key, value in item.items()
                        if key not in {"journey_id", "journey_label"}
                    }
                    for item in mode_samples
                ],
            }
        motorcycle = modes.get("TWO_WHEELER")
        eligible = isinstance(motorcycle, dict) and motorcycle["complete"] is True
        if eligible:
            reasons: list[str] = []
        elif motorcycle is None:
            reasons = ["未要求機車模式"]
        else:
            reasons = ["機車必要樣本不完整"]
        journeys.append(
            {
                "journey_id": journey_id,
                "journey_label": journey_label,
                "ranking_eligible": eligible,
                "ranking_exclusion_reasons": reasons,
                "modes": modes,
            }
        )

    ranked = [journey for journey in journeys if journey["ranking_eligible"]]
    ranked.sort(
        key=lambda journey: journey["modes"]["TWO_WHEELER"]["statistics"][
            "daily_round_trip"
        ]["average_seconds"]
    )
    ranking = [
        {
            "rank": index,
            "journey_id": journey["journey_id"],
            "journey_label": journey["journey_label"],
            "daily_round_trip_average_seconds": journey["modes"][
                "TWO_WHEELER"
            ]["statistics"]["daily_round_trip"]["average_seconds"],
        }
        for index, journey in enumerate(ranked, start=1)
    ]
    status_counts = {
        status: sum(1 for item in normalized_samples if item["status"] == status)
        for status in ("success", "degraded", "error")
    }
    if status_counts["success"] == len(normalized_samples):
        overall_status = "success"
    elif status_counts["success"] + status_counts["degraded"] > 0:
        overall_status = "partial_success"
    else:
        overall_status = "failure"
    attempts = sum(int(item["attempts"]) for item in normalized_samples)
    return {
        "schema_version": "2",
        "analysis_contract_version": "2.0.0",
        "plan_id": plan["plan_id"],
        "generated_at": now.isoformat(),
        "status": overall_status,
        "dependency_path": _without_home(str(plan["dependency"]["path"]), home),
        "request_summary": {
            "planned": len(normalized_samples),
            "actual_http_requests": attempts,
            "retries": max(0, attempts - len(normalized_samples)),
            "success": status_counts["success"],
            "degraded": status_counts["degraded"],
            "failed": status_counts["error"],
        },
        "journeys": journeys,
        "ranking": ranking,
    }


def _normalize_route_sample(
    provider: Mapping[str, object], sample: Mapping[str, object], result_path: str
) -> dict[str, object]:
    distance = _provider_number(
        provider.get("distance_meters"), f"{result_path}.distance_meters"
    )
    duration = _provider_number(
        provider.get("duration_seconds"), f"{result_path}.duration_seconds"
    )
    static_duration = _provider_number(
        provider.get("static_duration_seconds"),
        f"{result_path}.static_duration_seconds",
    )
    warnings = provider.get("warnings")
    if not isinstance(warnings, list) or any(
        not isinstance(item, str) for item in warnings
    ):
        raise InputError(
            "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
            _t("result.warnings_array"),
            f"{result_path}.warnings",
        )
    fallback = _safe_fallback(provider.get("fallback"), result_path)
    planned_points = sample["points"]
    assert isinstance(planned_points, list)
    expected_labels = [str(point["label"]) for point in planned_points]
    _validate_provider_points(provider.get("points"), expected_labels, result_path)
    legs = _normalize_provider_legs(provider.get("legs"), expected_labels, result_path)
    totals = (
        sum(float(leg["distance_meters"]) for leg in legs),
        sum(float(leg["duration_seconds"]) for leg in legs),
        sum(float(leg["static_duration_seconds"]) for leg in legs),
    )
    for field, legs_sum, route_total in zip(
        ("distance_meters", "duration_seconds", "static_duration_seconds"),
        totals,
        (distance, duration, static_duration),
        strict=True,
    ):
        tolerance = (
            LEG_TOTAL_TOLERANCE_PER_LEG * len(legs)
            + LEG_TOTAL_TOLERANCE_RATIO * float(route_total)
        )
        if abs(legs_sum - float(route_total)) > tolerance:
            raise InputError(
                "DEPENDENCY_LEG_MISMATCH",
                _t("result.totals_mismatch"),
                f"{result_path}.{field}",
                {
                    "check": "totals",
                    "field": field,
                    "route_total": route_total,
                    "legs_sum": _clean_number(legs_sum),
                    "tolerance": _clean_number(round(tolerance, 3)),
                },
            )
    return {
        "distance_meters": distance,
        "duration_seconds": duration,
        "static_duration_seconds": static_duration,
        "legs": legs,
        "warnings": list(warnings),
        "fallback": fallback,
    }


def _provider_number(value: object, path: str) -> int | float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
        raise InputError(
            "GOOGLE_ROUTES_RESULT_INCOMPATIBLE",
            _t("result.negative_value"),
            path,
        )
    return value


def _safe_fallback(value: object, result_path: str) -> dict[str, str] | None:
    if value is None:
        return None
    fallback = _require_object(value, f"{result_path}.fallback")
    return {
        "routing_mode": _nonempty_string(
            fallback.get("routing_mode"), f"{result_path}.fallback.routing_mode"
        ),
        "reason": _nonempty_string(
            fallback.get("reason"), f"{result_path}.fallback.reason"
        ),
    }


def _validate_provider_points(
    value: object, expected_labels: list[str], result_path: str
) -> None:
    if not isinstance(value, list) or len(value) != len(expected_labels):
        raise InputError(
            "DEPENDENCY_LEG_MISMATCH",
            _t("result.points_count_mismatch"),
            f"{result_path}.points",
            _count_details("points_count", "points", value, len(expected_labels)),
        )
    for index, point_value in enumerate(value):
        point = _require_object(point_value, f"{result_path}.points[{index}]")
        if point.get("label") != expected_labels[index]:
            raise InputError(
                "DEPENDENCY_LEG_MISMATCH",
                _t("result.point_labels_mismatch"),
                f"{result_path}.points[{index}].label",
                {"check": "point_labels", "field": f"points[{index}].label"},
            )


def _count_details(
    check: str, field: str, value: object, expected: int
) -> dict[str, object]:
    details: dict[str, object] = {"check": check, "field": field, "expected": expected}
    if isinstance(value, list):
        details["actual"] = len(value)
    return details


def _normalize_provider_legs(
    value: object, expected_labels: list[str], result_path: str
) -> list[dict[str, object]]:
    if not isinstance(value, list) or len(value) != len(expected_labels) - 1:
        raise InputError(
            "DEPENDENCY_LEG_MISMATCH",
            _t("result.legs_count_mismatch"),
            f"{result_path}.legs",
            _count_details("legs_count", "legs", value, len(expected_labels) - 1),
        )
    legs: list[dict[str, object]] = []
    for index, leg_value in enumerate(value):
        path = f"{result_path}.legs[{index}]"
        leg = _require_object(leg_value, path)
        for key, expected in (
            ("from_label", expected_labels[index]),
            ("to_label", expected_labels[index + 1]),
        ):
            if leg.get(key) != expected:
                raise InputError(
                    "DEPENDENCY_LEG_MISMATCH",
                    _t("result.leg_labels_mismatch"),
                    f"{path}.{key}",
                    {"check": "leg_labels", "field": f"legs[{index}].{key}"},
                )
        legs.append(
            {
                "from_label": expected_labels[index],
                "to_label": expected_labels[index + 1],
                "distance_meters": _provider_number(
                    leg.get("distance_meters"), f"{path}.distance_meters"
                ),
                "duration_seconds": _provider_number(
                    leg.get("duration_seconds"), f"{path}.duration_seconds"
                ),
                "static_duration_seconds": _provider_number(
                    leg.get("static_duration_seconds"),
                    f"{path}.static_duration_seconds",
                ),
            }
        )
    return legs


def _statistics(values: list[float]) -> dict[str, int | float] | None:
    if not values:
        return None
    return {
        "average_seconds": _clean_number(statistics.fmean(values)),
        "median_seconds": _clean_number(statistics.median(values)),
        "minimum_seconds": _clean_number(min(values)),
        "maximum_seconds": _clean_number(max(values)),
    }


def _clean_number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _without_home(path: str, home: Path | None) -> str:
    """Show a path under the home folder as ~/..., so reports carry no OS user name."""
    home_dir = Path.home() if home is None else home
    try:
        relative = Path(path).relative_to(home_dir)
    except ValueError:
        return path
    return str(Path("~") / relative)
