"""Build execution plans and validate them before any billable request."""

from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta, timezone
from typing import Mapping

from commute_dependency import REQUIRED_GOOGLE_ROUTES, check_dependency_record
from commute_common import (
    InputError,
    _bounded_int,
    _content_id,
    _label,
    _local_time,
    _nonempty_string,
    _parse_utc_offset,
    _reject_unknown,
    _require_fields,
    _require_object,
    _require_return_after_outbound,
    _safe_id,
    _travel_modes,
    _validate_location,
    _weekdays,
    _weekdays_at_path,
)
from commute_inputs import (
    _normalize_planning_inputs,
)


MAXIMUM_CONFIRMATION_THRESHOLD = 20
MAXIMUM_PLAN_REQUESTS = 1000
# google-routes waits 30 s then 60 s before retrying a 429 without Retry-After.
RATE_LIMIT_RETRY_WAIT_SECONDS = 90
BACKGROUND_RECOMMENDED_AFTER_SECONDS = 60
# Preview counts assume google-routes retries each request at most this many times.
MAX_RETRIES = int(REQUIRED_GOOGLE_ROUTES["max_retries"])


def build_plan(
    request_value: object,
    config_value: object,
    dependency_value: Mapping[str, object],
    *,
    now: datetime,
) -> dict[str, object]:
    normalized = _normalize_planning_inputs(request_value, config_value)
    offset = _parse_utc_offset(normalized["utc_offset"], "$config.utc_offset")
    local_now = now.astimezone(offset)
    start = _plan_start_date(normalized.get("start_date"), local_now.date())
    weeks = _bounded_int(normalized["weeks"], "$.weeks", 1, 4)
    weekdays = _weekdays(normalized["weekdays"])
    outbound_time = _local_time(
        normalized["outbound_departure_time"],
        "$.outbound_departure_time",
    )
    return_time = _local_time(
        normalized["return_departure_time"],
        "$.return_departure_time",
    )
    _require_return_after_outbound(
        outbound_time, return_time, "$.return_departure_time", "INVALID_INPUT"
    )
    modes = _travel_modes(normalized["travel_modes"], "$.travel_modes")
    rate_limit_qpm = _bounded_int(
        normalized["rate_limit_qpm"], "$.rate_limit_qpm", 1, 3000
    )
    confirmation_threshold = _confirmation_threshold(
        normalized["confirmation_threshold"], "$.confirmation_threshold"
    )

    selected_dates = _selected_dates(start, weeks, weekdays)
    if not selected_dates:
        raise InputError("INVALID_INPUT", "沒有符合 weekdays 的取樣日期", "$.weekdays")
    journeys = normalized["journeys"]
    assert isinstance(journeys, list)
    samples = _expand_samples(
        journeys, selected_dates, outbound_time, return_time, offset, modes
    )
    if any(
        datetime.fromisoformat(str(sample["departure_time"])) <= now.astimezone(offset)
        for sample in samples
    ):
        raise InputError(
            "DEPARTURE_NOT_FUTURE",
            "所有 departure_time 都必須晚於目前時間",
            "$.start_date",
        )
    _require_plan_size(len(samples))
    plan_without_id: dict[str, object] = {
        "schema_version": "2",
        "plan_contract_version": "2.0.0",
        "created_at": now.isoformat(),
        "input_compatibility": {
            "config_schema_version": normalized["config_schema_version"],
            "plan_request_schema_version": normalized[
                "plan_request_schema_version"
            ],
            "adapter": normalized["adapter"],
        },
        "dependency": copy.deepcopy(dict(dependency_value)),
        "schedule": _build_schedule(
            start,
            weeks,
            weekdays,
            selected_dates,
            str(normalized["utc_offset"]),
            outbound_time,
            return_time,
            modes,
        ),
        "preview": _build_preview(
            journeys, samples, rate_limit_qpm, confirmation_threshold
        ),
        "samples": samples,
    }
    return {
        **plan_without_id,
        "plan_id": _content_id(plan_without_id),
    }


def _selected_dates(start: date, weeks: int, weekdays: list[int]) -> list[date]:
    return [
        start + timedelta(days=day_index)
        for day_index in range(weeks * 7)
        if (start + timedelta(days=day_index)).isoweekday() in weekdays
    ]


def _expand_samples(
    journeys: list[object],
    selected_dates: list[date],
    outbound_time: time,
    return_time: time,
    offset: timezone,
    modes: list[str],
) -> list[dict[str, object]]:
    """Expand dates x Journeys x directions x modes into ordered samples."""
    samples: list[dict[str, object]] = []
    for sample_date in selected_dates:
        for journey in journeys:
            assert isinstance(journey, dict)
            for direction, departure_clock in (
                ("outbound", outbound_time),
                ("return", return_time),
            ):
                points = journey[direction]
                assert isinstance(points, list)
                departure = datetime.combine(sample_date, departure_clock, tzinfo=offset)
                for mode in modes:
                    request_id = ".".join(
                        [
                            str(journey["id"]),
                            sample_date.strftime("%Y%m%d"),
                            direction,
                            mode.lower().replace("_", "-"),
                        ]
                    )
                    samples.append(
                        {
                            "request_id": request_id,
                            "journey_id": journey["id"],
                            "journey_label": journey["label"],
                            "date": sample_date.isoformat(),
                            "direction": direction,
                            "points": points,
                            "travel_mode": mode,
                            "departure_time": departure.isoformat(),
                            "expected_leg_count": len(points) - 1,
                        }
                    )
    return samples


def _build_schedule(
    start: date,
    weeks: int,
    weekdays: list[int],
    selected_dates: list[date],
    utc_offset: str,
    outbound_time: time,
    return_time: time,
    modes: list[str],
) -> dict[str, object]:
    return {
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=weeks * 7 - 1)).isoformat(),
        "weeks": weeks,
        "weekdays": weekdays,
        "dates": [item.isoformat() for item in selected_dates],
        "utc_offset": utc_offset,
        "outbound_departure_time": outbound_time.strftime("%H:%M"),
        "return_departure_time": return_time.strftime("%H:%M"),
        "travel_modes": modes,
    }


def _build_preview(
    journeys: list[object],
    samples: list[dict[str, object]],
    rate_limit_qpm: int,
    confirmation_threshold: int,
) -> dict[str, object]:
    request_count = len(samples)
    enterprise = sum(
        1 for sample in samples if sample["travel_mode"] == "TWO_WHEELER"
    )
    journey_previews = []
    for journey in journeys:
        assert isinstance(journey, dict)
        directions = []
        for direction in ("outbound", "return"):
            points = journey[direction]
            assert isinstance(points, list)
            directions.append(
                {
                    "direction": direction,
                    "point_labels": [point["label"] for point in points],
                    "point_count": len(points),
                    "intermediate_count": len(points) - 2,
                    "leg_count": len(points) - 1,
                }
            )
        journey_previews.append(
            {
                "journey_id": journey["id"],
                "journey_label": journey["label"],
                "directions": directions,
            }
        )
    return {
        "journey_count": len(journeys),
        "request_count": request_count,
        "planned_leg_count": sum(int(sample["expected_leg_count"]) for sample in samples),
        "retry_limit": MAX_RETRIES,
        "maximum_http_requests": request_count * (MAX_RETRIES + 1),
        "rate_limit_qpm": rate_limit_qpm,
        "local_rate_limit_only": True,
        "confirmation_threshold": confirmation_threshold,
        "confirmation_required": request_count > confirmation_threshold,
        "estimated_sku_requests": {
            "routes_compute_pro": request_count - enterprise,
            "routes_compute_enterprise": enterprise,
        },
        "estimated_duration": _estimated_duration(request_count, rate_limit_qpm),
        "journeys": journey_previews,
    }


def validate_execution_plan(value: object, *, now: datetime) -> dict[str, object]:
    plan = _require_object(value, "$")
    if plan.get("schema_version") == "1":
        raise InputError(
            "LEGACY_PLAN_REQUIRES_REGENERATION",
            "commute-analyzer v2 不執行 plan v1；請以原始 config 與 request 重新執行 plan",
            "$.schema_version",
        )
    return _validate_execution_plan_v2(plan, now=now)


def _validate_execution_plan_v2(
    plan: Mapping[str, object], *, now: datetime
) -> dict[str, object]:
    """Check the envelope, then rebuild schedule, samples and preview and compare."""
    fields = {
        "schema_version",
        "plan_contract_version",
        "created_at",
        "input_compatibility",
        "dependency",
        "schedule",
        "preview",
        "samples",
        "plan_id",
    }
    _reject_unknown(plan, fields, "$")
    _require_fields(plan, fields, "$", "INVALID_PLAN")
    if plan["schema_version"] != "2":
        raise InputError("INVALID_PLAN", "schema_version 必須是 2", "$.schema_version")
    if plan["plan_contract_version"] != "2.0.0":
        raise InputError(
            "INVALID_PLAN",
            "plan_contract_version 必須是 2.0.0",
            "$.plan_contract_version",
        )
    created_at = _nonempty_string(plan["created_at"], "$.created_at")
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError as exc:
        raise InputError(
            "INVALID_PLAN", "created_at 必須是 ISO 8601 date-time", "$.created_at"
        ) from exc
    if created.tzinfo is None or created.utcoffset() is None:
        raise InputError(
            "INVALID_PLAN", "created_at 必須包含 UTC offset", "$.created_at"
        )
    plan_id = _nonempty_string(plan["plan_id"], "$.plan_id")
    content = {key: item for key, item in plan.items() if key != "plan_id"}
    if plan_id != _content_id(content):
        raise InputError(
            "PLAN_ID_MISMATCH",
            "plan 內容已改變；請重新執行 plan，並使用新的 plan_id",
            "$.plan_id",
        )
    _validate_input_compatibility(plan["input_compatibility"])
    _validate_plan_dependency(plan["dependency"])

    samples = plan["samples"]
    if not isinstance(samples, list) or not samples:
        raise InputError("INVALID_PLAN", "samples 必須是非空 array", "$.samples")
    _require_plan_size(len(samples))
    journeys = _journeys_from_samples(samples)

    schedule = _require_object(plan["schedule"], "$.schedule")
    start_text = _nonempty_string(schedule.get("start_date"), "$.schedule.start_date")
    try:
        start = date.fromisoformat(start_text)
    except ValueError as exc:
        raise InputError(
            "INVALID_PLAN", "start_date 必須是 YYYY-MM-DD", "$.schedule.start_date"
        ) from exc
    weeks = _bounded_int(schedule.get("weeks"), "$.schedule.weeks", 1, 4)
    weekdays = _weekdays_at_path(schedule.get("weekdays"), "$.schedule.weekdays")
    utc_offset = _nonempty_string(schedule.get("utc_offset"), "$.schedule.utc_offset")
    offset = _parse_utc_offset(utc_offset, "$.schedule.utc_offset")
    outbound_time = _local_time(
        schedule.get("outbound_departure_time"), "$.schedule.outbound_departure_time"
    )
    return_time = _local_time(
        schedule.get("return_departure_time"), "$.schedule.return_departure_time"
    )
    modes = _travel_modes(schedule.get("travel_modes"), "$.schedule.travel_modes")
    sample_modes = {
        sample.get("travel_mode") for sample in samples if isinstance(sample, dict)
    }
    if set(modes) != sample_modes:
        raise InputError(
            "INVALID_PLAN", "travel_modes 與 samples 不一致", "$.schedule.travel_modes"
        )
    selected_dates = _selected_dates(start, weeks, weekdays)
    _require_same(
        schedule,
        _build_schedule(
            start,
            weeks,
            weekdays,
            selected_dates,
            utc_offset,
            outbound_time,
            return_time,
            modes,
        ),
        "$.schedule",
    )
    expected_samples = _expand_samples(
        journeys, selected_dates, outbound_time, return_time, offset, modes
    )
    if len(samples) != len(expected_samples):
        raise InputError(
            "INVALID_PLAN", "samples 未完整涵蓋 schedule 與 Journeys", "$.samples"
        )
    for index, (actual, expected) in enumerate(zip(samples, expected_samples)):
        _require_same(
            _require_object(actual, f"$.samples[{index}]"),
            expected,
            f"$.samples[{index}]",
        )

    preview = _require_object(plan["preview"], "$.preview")
    if "estimated_duration" not in preview:
        raise InputError(
            "INVALID_PLAN",
            "plan 缺少預估執行時間，可能由舊版產生；請重新執行 plan",
            "$.preview.estimated_duration",
        )
    rate_limit_qpm = _bounded_int(
        preview.get("rate_limit_qpm"), "$.preview.rate_limit_qpm", 1, 3000
    )
    threshold = _confirmation_threshold(
        preview.get("confirmation_threshold"), "$.preview.confirmation_threshold"
    )
    _require_same(
        preview,
        _build_preview(journeys, expected_samples, rate_limit_qpm, threshold),
        "$.preview",
    )

    for index, sample in enumerate(expected_samples):
        departure = datetime.fromisoformat(str(sample["departure_time"]))
        if departure <= now.astimezone(departure.tzinfo):
            raise InputError(
                "PLAN_EXPIRED",
                "plan 含有已到期的 departure_time；請重新執行 plan",
                f"$.samples[{index}].departure_time",
            )
    return dict(plan)


def _journeys_from_samples(samples: list[object]) -> list[dict[str, object]]:
    """Recover Journeys (in plan order) and their resolved Points from samples."""
    journeys: dict[str, dict[str, object]] = {}
    for index, value in enumerate(samples):
        path = f"$.samples[{index}]"
        sample = _require_object(value, path)
        journey_id = _safe_id(sample.get("journey_id"), f"{path}.journey_id", "INVALID_PLAN")
        label = _label(sample.get("journey_label"), f"{path}.journey_label", "INVALID_PLAN")
        direction = sample.get("direction")
        if direction not in {"outbound", "return"}:
            raise InputError(
                "INVALID_PLAN", "direction 必須是 outbound 或 return", f"{path}.direction"
            )
        journey = journeys.setdefault(
            journey_id, {"id": journey_id, "label": label, "outbound": None, "return": None}
        )
        if journey[direction] is None:
            journey[direction] = _validate_resolved_points(
                sample.get("points"), f"{path}.points"
            )
    for journey in journeys.values():
        if journey["outbound"] is None or journey["return"] is None:
            raise InputError(
                "INVALID_PLAN",
                "每個 Journey 必須同時包含 outbound 與 return",
                "$.samples",
            )
    return list(journeys.values())


def _require_same(
    actual: Mapping[str, object], expected: Mapping[str, object], path: str
) -> None:
    """Raise INVALID_PLAN at the first key whose value differs from the rebuild."""
    for key in sorted(set(actual) | set(expected)):
        if key not in expected:
            raise InputError("INVALID_PLAN", "包含未知欄位", f"{path}.{key}")
        if key not in actual:
            raise InputError("INVALID_PLAN", "缺少必要欄位", f"{path}.{key}")
        if actual[key] != expected[key] or type(actual[key]) is not type(expected[key]):
            raise InputError(
                "INVALID_PLAN", f"{key} 與 plan 的其他內容不一致", f"{path}.{key}"
            )


def _validate_input_compatibility(value: object) -> None:
    compatibility = _require_object(value, "$.input_compatibility")
    _reject_unknown(
        compatibility,
        {"config_schema_version", "plan_request_schema_version", "adapter"},
        "$.input_compatibility",
    )
    _require_fields(
        compatibility,
        {"config_schema_version", "plan_request_schema_version", "adapter"},
        "$.input_compatibility",
        "INVALID_PLAN",
    )
    pair = (
        compatibility["config_schema_version"],
        compatibility["plan_request_schema_version"],
        compatibility["adapter"],
    )
    if pair not in {("1", "1", "v1_to_v2"), ("2", "2", None)}:
        raise InputError(
            "INVALID_PLAN",
            "input_compatibility 與 adapter 不一致",
            "$.input_compatibility",
        )


def _validate_plan_dependency(value: object) -> None:
    check_dependency_record(value)


def _validate_resolved_points(value: object, path: str) -> list[dict[str, object]]:
    if not isinstance(value, list) or not 2 <= len(value) <= 12:
        raise InputError("INVALID_PLAN", "points 必須包含 2 到 12 個項目", path)
    points: list[dict[str, object]] = []
    labels: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        point = _require_object(item, item_path)
        _reject_unknown(point, {"label", "location"}, item_path)
        _require_fields(
            point, {"label", "location"}, item_path, "INVALID_PLAN"
        )
        label = _label(point["label"], f"{item_path}.label", "INVALID_PLAN")
        if label in labels:
            raise InputError(
                "INVALID_PLAN", "Point label 不得重複", f"{item_path}.label"
            )
        labels.add(label)
        points.append(
            {
                "label": label,
                "location": _validate_location(
                    point["location"], f"{item_path}.location"
                ),
            }
        )
    return points


def _plan_start_date(value: object, today: date) -> date:
    if value is None:
        days_until_next_monday = (7 - today.weekday()) % 7
        if days_until_next_monday == 0:
            days_until_next_monday = 7
        return today + timedelta(days=days_until_next_monday)
    text = _nonempty_string(value, "$.start_date")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise InputError("INVALID_INPUT", "必須是 YYYY-MM-DD", "$.start_date") from exc


def _confirmation_threshold(value: object, path: str) -> int:
    """Callers may lower the confirmation threshold, never raise it."""
    if type(value) is not int or not 1 <= value <= MAXIMUM_CONFIRMATION_THRESHOLD:
        raise InputError(
            "INVALID_INPUT",
            f"必須是 1 到 {MAXIMUM_CONFIRMATION_THRESHOLD} 的整數；門檻只能調低，不能提高",
            path,
        )
    return value


def _estimated_duration(request_count: int, rate_limit_qpm: int) -> dict[str, object]:
    """Lower bound from local throttling; upper bound adds 429 waits, not HTTP timeouts."""
    minimum = -(-request_count * 60 // rate_limit_qpm)
    return {
        "minimum_seconds": minimum,
        "maximum_seconds": minimum + request_count * RATE_LIMIT_RETRY_WAIT_SECONDS,
        "background_recommended": minimum > BACKGROUND_RECOMMENDED_AFTER_SECONDS,
    }


def _require_plan_size(request_count: int) -> None:
    if request_count > MAXIMUM_PLAN_REQUESTS:
        raise InputError(
            "PLAN_TOO_LARGE",
            f"這個 plan 有 {request_count} 筆付費請求，超過上限 {MAXIMUM_PLAN_REQUESTS} 筆；"
            "請減少行程、週數、星期或交通方式",
            "$.preview.request_count",
        )
