"""Build execution plans and validate them before any billable request."""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
from typing import Mapping

from commute_common import (
    InputError,
    SAFE_REQUEST_ID,
    _bounded_int,
    _content_id,
    _label,
    _local_time,
    _nonempty_string,
    _parse_utc_offset,
    _reject_unknown,
    _require_fields,
    _require_object,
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
    modes = _travel_modes(normalized["travel_modes"], "$.travel_modes")
    rate_limit_qpm = _bounded_int(
        normalized["rate_limit_qpm"], "$.rate_limit_qpm", 1, 3000
    )
    confirmation_threshold = _confirmation_threshold(
        normalized["confirmation_threshold"], "$.confirmation_threshold"
    )

    selected_dates = [
        start + timedelta(days=day_index)
        for day_index in range(weeks * 7)
        if (start + timedelta(days=day_index)).isoweekday() in weekdays
    ]
    if not selected_dates:
        raise InputError("INVALID_INPUT", "沒有符合 weekdays 的取樣日期", "$.weekdays")

    samples: list[dict[str, object]] = []
    journeys = normalized["journeys"]
    assert isinstance(journeys, list)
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
                if departure <= now.astimezone(offset):
                    raise InputError(
                        "DEPARTURE_NOT_FUTURE",
                        "所有 departure_time 都必須晚於目前時間",
                        "$.start_date",
                    )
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

    request_count = len(samples)
    _require_plan_size(request_count)
    enterprise = sum(
        1 for sample in samples if sample["travel_mode"] == "TWO_WHEELER"
    )
    pro = request_count - enterprise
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
        "schedule": {
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=weeks * 7 - 1)).isoformat(),
            "weeks": weeks,
            "weekdays": weekdays,
            "dates": [item.isoformat() for item in selected_dates],
            "utc_offset": normalized["utc_offset"],
            "outbound_departure_time": outbound_time.strftime("%H:%M"),
            "return_departure_time": return_time.strftime("%H:%M"),
            "travel_modes": modes,
        },
        "preview": {
            "journey_count": len(journeys),
            "request_count": request_count,
            "planned_leg_count": sum(
                int(sample["expected_leg_count"]) for sample in samples
            ),
            "retry_limit": 2,
            "maximum_http_requests": request_count * 3,
            "rate_limit_qpm": rate_limit_qpm,
            "local_rate_limit_only": True,
            "confirmation_threshold": confirmation_threshold,
            "confirmation_required": request_count > confirmation_threshold,
            "estimated_sku_requests": {
                "routes_compute_pro": pro,
                "routes_compute_enterprise": enterprise,
            },
            "estimated_duration": _estimated_duration(request_count, rate_limit_qpm),
            "journeys": journey_previews,
        },
        "samples": samples,
    }
    return {
        **plan_without_id,
        "plan_id": _content_id(plan_without_id),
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
    _reject_unknown(
        plan,
        {
            "schema_version",
            "plan_contract_version",
            "created_at",
            "input_compatibility",
            "dependency",
            "schedule",
            "preview",
            "samples",
            "plan_id",
        },
        "$",
    )
    _require_fields(
        plan,
        {
            "schema_version",
            "plan_contract_version",
            "created_at",
            "input_compatibility",
            "dependency",
            "schedule",
            "preview",
            "samples",
            "plan_id",
        },
        "$",
        "INVALID_PLAN",
    )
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
    request_ids: set[str] = set()
    mode_counts = {"DRIVE": 0, "TWO_WHEELER": 0}
    journey_definitions: dict[str, dict[str, object]] = {}
    sample_dates: set[str] = set()
    planned_leg_count = 0
    for index, sample_value in enumerate(samples):
        path = f"$.samples[{index}]"
        sample = _require_object(sample_value, path)
        _reject_unknown(
            sample,
            {
                "request_id",
                "journey_id",
                "journey_label",
                "date",
                "direction",
                "points",
                "travel_mode",
                "departure_time",
                "expected_leg_count",
            },
            path,
        )
        _require_fields(
            sample,
            {
                "request_id",
                "journey_id",
                "journey_label",
                "date",
                "direction",
                "points",
                "travel_mode",
                "departure_time",
                "expected_leg_count",
            },
            path,
            "INVALID_PLAN",
        )
        request_id = _nonempty_string(sample["request_id"], f"{path}.request_id")
        if not SAFE_REQUEST_ID.fullmatch(request_id):
            raise InputError(
                "INVALID_PLAN", "request_id 必須是安全識別符", f"{path}.request_id"
            )
        if request_id in request_ids:
            raise InputError(
                "INVALID_PLAN", "request_id 不得重複", f"{path}.request_id"
            )
        request_ids.add(request_id)
        journey_id = _safe_id(sample["journey_id"], f"{path}.journey_id", "INVALID_PLAN")
        journey_label = _label(
            sample["journey_label"], f"{path}.journey_label", "INVALID_PLAN"
        )
        direction = sample["direction"]
        if direction not in {"outbound", "return"}:
            raise InputError(
                "INVALID_PLAN",
                "direction 必須是 outbound 或 return",
                f"{path}.direction",
            )
        points = _validate_resolved_points(sample["points"], f"{path}.points")
        expected_leg_count = sample["expected_leg_count"]
        if expected_leg_count != len(points) - 1:
            raise InputError(
                "INVALID_PLAN",
                "expected_leg_count 必須等於 points 數量減一",
                f"{path}.expected_leg_count",
            )
        planned_leg_count += int(expected_leg_count)
        mode = sample["travel_mode"]
        if mode not in mode_counts:
            raise InputError(
                "INVALID_PLAN",
                "travel_mode 必須是 DRIVE 或 TWO_WHEELER",
                f"{path}.travel_mode",
            )
        mode_counts[str(mode)] += 1
        sample_date = _nonempty_string(sample["date"], f"{path}.date")
        try:
            parsed_sample_date = date.fromisoformat(sample_date)
        except ValueError as exc:
            raise InputError(
                "INVALID_PLAN", "date 必須是 YYYY-MM-DD", f"{path}.date"
            ) from exc
        sample_dates.add(sample_date)
        departure_text = _nonempty_string(
            sample["departure_time"], f"{path}.departure_time"
        )
        try:
            departure = datetime.fromisoformat(departure_text)
        except ValueError as exc:
            raise InputError(
                "INVALID_PLAN",
                "departure_time 必須是 ISO 8601 date-time",
                f"{path}.departure_time",
            ) from exc
        if departure.tzinfo is None or departure.utcoffset() is None:
            raise InputError(
                "INVALID_PLAN",
                "departure_time 必須包含 UTC offset",
                f"{path}.departure_time",
            )
        if departure <= now.astimezone(departure.tzinfo):
            raise InputError(
                "PLAN_EXPIRED",
                "plan 含有已到期的 departure_time；請重新執行 plan",
                f"{path}.departure_time",
            )
        if departure.date() != parsed_sample_date:
            raise InputError(
                "INVALID_PLAN",
                "date 必須與 departure_time 的本地日期一致",
                f"{path}.date",
            )
        definition = journey_definitions.setdefault(
            journey_id,
            {"label": journey_label, "directions": {}},
        )
        if definition["label"] != journey_label:
            raise InputError(
                "INVALID_PLAN",
                "同一 journey_id 的 label 必須一致",
                f"{path}.journey_label",
            )
        directions = definition["directions"]
        assert isinstance(directions, dict)
        point_labels = [point["label"] for point in points]
        if direction in directions and directions[direction] != point_labels:
            raise InputError(
                "INVALID_PLAN",
                "同一 Journey direction 的 Points 必須一致",
                f"{path}.points",
            )
        directions[direction] = point_labels

    preview = _require_object(plan["preview"], "$.preview")
    _validate_v2_preview(
        preview,
        samples=samples,
        planned_leg_count=planned_leg_count,
        mode_counts=mode_counts,
        journey_definitions=journey_definitions,
    )
    _validate_v2_schedule(
        plan["schedule"],
        sample_dates=sample_dates,
        mode_counts=mode_counts,
        samples=samples,
        journey_ids=set(journey_definitions),
    )
    return dict(plan)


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
    dependency = _require_object(value, "$.dependency")
    _reject_unknown(
        dependency,
        {
            "path",
            "skill_version",
            "cli_contract_version",
            "schema_version",
            "travel_modes",
            "output_profile",
            "itinerary_limits",
        },
        "$.dependency",
    )
    _require_fields(
        dependency,
        {
            "path",
            "skill_version",
            "cli_contract_version",
            "schema_version",
            "travel_modes",
            "output_profile",
            "itinerary_limits",
        },
        "$.dependency",
        "INVALID_PLAN",
    )
    _nonempty_string(dependency["path"], "$.dependency.path")
    version = _nonempty_string(dependency["skill_version"], "$.dependency.skill_version")
    if version.split(".", 1)[0] != "2":
        raise InputError(
            "INVALID_PLAN", "skill_version major 必須是 2", "$.dependency.skill_version"
        )
    expected = {
        "cli_contract_version": "2.0.0",
        "schema_version": "2",
        "travel_modes": ["DRIVE", "TWO_WHEELER"],
        "output_profile": "itinerary_summary",
    }
    for key, expected_value in expected.items():
        if dependency[key] != expected_value:
            raise InputError(
                "INVALID_PLAN", f"{key} 不相容", f"$.dependency.{key}"
            )
    limits = _require_object(dependency["itinerary_limits"], "$.dependency.itinerary_limits")
    required_limits = {
        "minimum_points": 2,
        "maximum_points": 12,
        "maximum_intermediate_waypoints": 10,
        "waypoint_order": "fixed",
    }
    if limits != required_limits:
        raise InputError(
            "INVALID_PLAN",
            "itinerary_limits 不相容",
            "$.dependency.itinerary_limits",
        )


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


def _validate_v2_preview(
    preview: Mapping[str, object],
    *,
    samples: list[object],
    planned_leg_count: int,
    mode_counts: Mapping[str, int],
    journey_definitions: Mapping[str, dict[str, object]],
) -> None:
    allowed = {
        "journey_count",
        "request_count",
        "planned_leg_count",
        "retry_limit",
        "maximum_http_requests",
        "rate_limit_qpm",
        "local_rate_limit_only",
        "confirmation_threshold",
        "confirmation_required",
        "estimated_sku_requests",
        "estimated_duration",
        "journeys",
    }
    _reject_unknown(preview, allowed, "$.preview")
    if "estimated_duration" not in preview:
        raise InputError(
            "INVALID_PLAN",
            "plan 缺少預估執行時間，可能由舊版產生；請重新執行 plan",
            "$.preview.estimated_duration",
        )
    _require_fields(preview, allowed, "$.preview", "INVALID_PLAN")
    request_count = len(samples)
    _require_plan_size(request_count)
    checks = {
        "journey_count": len(journey_definitions),
        "request_count": request_count,
        "planned_leg_count": planned_leg_count,
        "retry_limit": 2,
        "maximum_http_requests": request_count * 3,
        "local_rate_limit_only": True,
    }
    for key, expected in checks.items():
        if preview[key] != expected:
            raise InputError(
                "INVALID_PLAN", f"{key} 與 samples 不一致", f"$.preview.{key}"
            )
    rate_limit_qpm = _bounded_int(
        preview["rate_limit_qpm"], "$.preview.rate_limit_qpm", 1, 3000
    )
    if preview["estimated_duration"] != _estimated_duration(request_count, rate_limit_qpm):
        raise InputError(
            "INVALID_PLAN",
            "estimated_duration 與 request_count、rate_limit_qpm 不一致",
            "$.preview.estimated_duration",
        )
    threshold = _confirmation_threshold(
        preview["confirmation_threshold"], "$.preview.confirmation_threshold"
    )
    if preview["confirmation_required"] is not (request_count > threshold):
        raise InputError(
            "INVALID_PLAN",
            "confirmation_required 與 request_count 不一致",
            "$.preview.confirmation_required",
        )
    expected_sku = {
        "routes_compute_pro": mode_counts["DRIVE"],
        "routes_compute_enterprise": mode_counts["TWO_WHEELER"],
    }
    if preview["estimated_sku_requests"] != expected_sku:
        raise InputError(
            "INVALID_PLAN",
            "estimated_sku_requests 與 samples 不一致",
            "$.preview.estimated_sku_requests",
        )
    expected_journeys = []
    for journey_id, definition in journey_definitions.items():
        directions = definition["directions"]
        assert isinstance(directions, dict)
        if set(directions) != {"outbound", "return"}:
            raise InputError(
                "INVALID_PLAN",
                "每個 Journey 必須同時包含 outbound 與 return",
                "$.samples",
            )
        expected_directions = []
        for direction in ("outbound", "return"):
            labels = directions[direction]
            assert isinstance(labels, list)
            expected_directions.append(
                {
                    "direction": direction,
                    "point_labels": labels,
                    "point_count": len(labels),
                    "intermediate_count": len(labels) - 2,
                    "leg_count": len(labels) - 1,
                }
            )
        expected_journeys.append(
            {
                "journey_id": journey_id,
                "journey_label": definition["label"],
                "directions": expected_directions,
            }
        )
    if preview["journeys"] != expected_journeys:
        raise InputError(
            "INVALID_PLAN", "journeys preview 與 samples 不一致", "$.preview.journeys"
        )


def _validate_v2_schedule(
    value: object,
    *,
    sample_dates: set[str],
    mode_counts: Mapping[str, int],
    samples: list[object],
    journey_ids: set[str],
) -> None:
    schedule = _require_object(value, "$.schedule")
    allowed = {
        "start_date",
        "end_date",
        "weeks",
        "weekdays",
        "dates",
        "utc_offset",
        "outbound_departure_time",
        "return_departure_time",
        "travel_modes",
    }
    _reject_unknown(schedule, allowed, "$.schedule")
    _require_fields(schedule, allowed, "$.schedule", "INVALID_PLAN")
    weeks = _bounded_int(schedule["weeks"], "$.schedule.weeks", 1, 4)
    weekdays = _weekdays_at_path(schedule["weekdays"], "$.schedule.weekdays")
    offset = _parse_utc_offset(schedule["utc_offset"], "$.schedule.utc_offset")
    outbound_time = _local_time(
        schedule["outbound_departure_time"],
        "$.schedule.outbound_departure_time",
    )
    return_time = _local_time(
        schedule["return_departure_time"], "$.schedule.return_departure_time"
    )
    modes = _travel_modes(schedule["travel_modes"], "$.schedule.travel_modes")
    actual_modes = {mode for mode, count in mode_counts.items() if count}
    if set(modes) != actual_modes:
        raise InputError(
            "INVALID_PLAN",
            "travel_modes 與 samples 不一致",
            "$.schedule.travel_modes",
        )
    dates_value = schedule["dates"]
    if (
        not isinstance(dates_value, list)
        or any(not isinstance(item, str) for item in dates_value)
        or dates_value != sorted(sample_dates)
    ):
        raise InputError("INVALID_PLAN", "dates 與 samples 不一致", "$.schedule.dates")
    try:
        schedule_start = date.fromisoformat(
            _nonempty_string(schedule["start_date"], "$.schedule.start_date")
        )
        schedule_end = date.fromisoformat(
            _nonempty_string(schedule["end_date"], "$.schedule.end_date")
        )
    except ValueError as exc:
        raise InputError(
            "INVALID_PLAN", "start_date 與 end_date 必須是 YYYY-MM-DD", "$.schedule"
        ) from exc
    if schedule_end != schedule_start + timedelta(days=weeks * 7 - 1):
        raise InputError(
            "INVALID_PLAN", "end_date 與 weeks 不一致", "$.schedule.end_date"
        )
    if any(
        not schedule_start <= date.fromisoformat(item) <= schedule_end
        for item in dates_value
    ):
        raise InputError("INVALID_PLAN", "dates 超出 schedule 範圍", "$.schedule.dates")
    parsed_dates = {date.fromisoformat(item) for item in dates_value}
    if any(item.isoweekday() not in weekdays for item in parsed_dates):
        raise InputError(
            "INVALID_PLAN", "dates 與 weekdays 不一致", "$.schedule.dates"
        )

    actual_combinations: set[tuple[str, str, str, str]] = set()
    expected_offset = offset.utcoffset(None)
    for index, sample_value in enumerate(samples):
        sample = _require_object(sample_value, f"$.samples[{index}]")
        direction = str(sample["direction"])
        departure = datetime.fromisoformat(str(sample["departure_time"]))
        expected_time = outbound_time if direction == "outbound" else return_time
        if departure.utcoffset() != expected_offset or departure.time().replace(
            tzinfo=None
        ) != expected_time:
            raise InputError(
                "INVALID_PLAN",
                "departure_time 與 schedule 不一致",
                f"$.samples[{index}].departure_time",
            )
        combination = (
            str(sample["date"]),
            str(sample["journey_id"]),
            direction,
            str(sample["travel_mode"]),
        )
        if combination in actual_combinations:
            raise InputError(
                "INVALID_PLAN",
                "Journey/date/direction/mode 組合不得重複",
                f"$.samples[{index}]",
            )
        actual_combinations.add(combination)
    expected_combinations = {
        (sample_date, journey_id, direction, mode)
        for sample_date in dates_value
        for journey_id in journey_ids
        for direction in ("outbound", "return")
        for mode in modes
    }
    if actual_combinations != expected_combinations:
        raise InputError(
            "INVALID_PLAN",
            "samples 未完整涵蓋 schedule 與 Journeys",
            "$.samples",
        )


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
