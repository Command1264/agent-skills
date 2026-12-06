"""Normalize v2 config and plan requests and dispatch v1 inputs to the legacy adapter."""

from __future__ import annotations

from typing import Mapping

from commute_common import (
    InputError,
    _label,
    _local_time,
    _nonempty_string,
    _parse_utc_offset,
    _reject_unknown,
    _require_fields,
    _require_object,
    _require_return_after_outbound,
    _safe_id,
    _validate_location,
)
from commute_legacy_v1 import (
    _normalize_v1_inputs,
    _validate_v1_config,
)


def _normalize_planning_inputs(
    request_value: object, config_value: object
) -> dict[str, object]:
    request = _require_object(request_value, "$")
    config = _require_object(config_value, "$config")
    request_version = request.get("schema_version")
    config_version = config.get("schema_version")
    if request_version != config_version:
        raise InputError(
            "INCOMPATIBLE_INPUT_SCHEMA_VERSIONS",
            "config 與 plan request 必須同為 schema version 1 或 2",
            "$.schema_version",
        )
    if request_version == "1":
        return _normalize_v1_inputs(request, config)
    if request_version == "2":
        return _normalize_v2_inputs(request, config)
    raise InputError(
        "INVALID_INPUT",
        "schema_version 必須是 1 或 2",
        "$.schema_version",
    )


def _normalize_v2_inputs(
    request: Mapping[str, object], config: Mapping[str, object]
) -> dict[str, object]:
    validated_config = _validate_v2_config(config)
    locations = validated_config["location_catalog"]
    assert isinstance(locations, dict)
    utc_offset = str(validated_config["utc_offset"])
    config_outbound_time = str(validated_config["outbound_departure_time"])
    config_return_time = str(validated_config["return_departure_time"])

    _reject_unknown(
        request,
        {
            "schema_version",
            "start_date",
            "weeks",
            "weekdays",
            "outbound_departure_time",
            "return_departure_time",
            "travel_modes",
            "rate_limit_qpm",
            "confirmation_threshold",
            "schedule_mode",
            "journeys",
        },
        "$",
    )
    _require_fields(request, {"schema_version", "journeys"}, "$", "INVALID_INPUT")
    if request.get("schedule_mode", "fixed_departure") != "fixed_departure":
        raise InputError(
            "UNSUPPORTED_SCHEDULE_MODE",
            "v2 只支援 fixed_departure；target_arrival 尚未支援",
            "$.schedule_mode",
        )
    journeys_value = request["journeys"]
    if not isinstance(journeys_value, list) or not journeys_value:
        raise InputError("INVALID_INPUT", "journeys 必須是非空 array", "$.journeys")
    journeys: list[dict[str, object]] = []
    journey_ids: set[str] = set()
    for index, item in enumerate(journeys_value):
        path = f"$.journeys[{index}]"
        journey = _require_object(item, path)
        _reject_unknown(journey, {"id", "label", "outbound", "return"}, path)
        _require_fields(
            journey,
            {"id", "label", "outbound", "return"},
            path,
            "INVALID_INPUT",
        )
        journey_id = _safe_id(journey["id"], f"{path}.id", "INVALID_INPUT")
        if journey_id in journey_ids:
            raise InputError(
                "DUPLICATE_JOURNEY_ID",
                "Commute Journey id 不得重複",
                f"{path}.id",
            )
        journey_ids.add(journey_id)
        outbound = _resolve_direction(
            journey["outbound"], f"{path}.outbound", locations
        )
        return_value = _require_object(journey["return"], f"{path}.return")
        if set(return_value) == {"reverse_outbound"}:
            if return_value["reverse_outbound"] is not True:
                raise InputError(
                    "INVALID_RETURN_DEFINITION",
                    "reverse_outbound 必須是 true",
                    f"{path}.return.reverse_outbound",
                )
            return_points = [
                {"label": point["label"], "location": dict(point["location"])}
                for point in reversed(outbound)
            ]
        elif set(return_value) == {"points"}:
            return_points = _resolve_points(
                return_value["points"], f"{path}.return.points", locations
            )
        else:
            raise InputError(
                "INVALID_RETURN_DEFINITION",
                "return 必須且只能提供 points 或 reverse_outbound: true",
                f"{path}.return",
            )
        journeys.append(
            {
                "id": journey_id,
                "label": _label(journey["label"], f"{path}.label", "INVALID_INPUT"),
                "outbound": outbound,
                "return": return_points,
            }
        )
    return {
        "config_schema_version": "2",
        "plan_request_schema_version": "2",
        "adapter": None,
        "start_date": request.get("start_date"),
        "weeks": request.get("weeks", 1),
        "weekdays": request.get("weekdays", [1, 2, 3, 4, 5]),
        "outbound_departure_time": request.get(
            "outbound_departure_time", config_outbound_time
        ),
        "return_departure_time": request.get(
            "return_departure_time", config_return_time
        ),
        "travel_modes": request.get("travel_modes", ["TWO_WHEELER", "DRIVE"]),
        "rate_limit_qpm": request.get("rate_limit_qpm", 60),
        "confirmation_threshold": request.get("confirmation_threshold", 20),
        "utc_offset": utc_offset,
        "journeys": journeys,
    }


def _validate_v2_config(config: Mapping[str, object]) -> dict[str, object]:
    _reject_unknown(
        config,
        {
            "schema_version",
            "locations",
            "utc_offset",
            "outbound_departure_time",
            "return_departure_time",
        },
        "$config",
    )
    _require_fields(
        config,
        {
            "schema_version",
            "locations",
            "utc_offset",
            "outbound_departure_time",
            "return_departure_time",
        },
        "$config",
        "INVALID_CONFIG",
    )
    if config["schema_version"] != "2":
        raise InputError(
            "INVALID_CONFIG", "schema_version 必須是 2", "$config.schema_version"
        )
    locations_value = config["locations"]
    if not isinstance(locations_value, list):
        raise InputError("INVALID_CONFIG", "必須是 array", "$config.locations")
    locations: dict[str, dict[str, object]] = {}
    for index, item in enumerate(locations_value):
        path = f"$config.locations[{index}]"
        location_item = _require_object(item, path)
        _reject_unknown(location_item, {"id", "label", "location"}, path)
        _require_fields(
            location_item,
            {"id", "label", "location"},
            path,
            "INVALID_CONFIG",
        )
        location_id = _safe_id(location_item["id"], f"{path}.id", "INVALID_CONFIG")
        if location_id in locations:
            raise InputError(
                "DUPLICATE_LOCATION_ID",
                "Named Location id 不得重複",
                f"{path}.id",
            )
        locations[location_id] = {
            "label": _label(location_item["label"], f"{path}.label", "INVALID_CONFIG"),
            "location": _validate_location(
                location_item["location"], f"{path}.location"
            ),
        }
    utc_offset = _nonempty_string(config["utc_offset"], "$config.utc_offset")
    _parse_utc_offset(utc_offset, "$config.utc_offset")
    config_outbound_time = _nonempty_string(
        config["outbound_departure_time"], "$config.outbound_departure_time"
    )
    config_return_time = _nonempty_string(
        config["return_departure_time"], "$config.return_departure_time"
    )
    _require_return_after_outbound(
        _local_time(config_outbound_time, "$config.outbound_departure_time"),
        _local_time(config_return_time, "$config.return_departure_time"),
        "$config.return_departure_time",
        "INVALID_CONFIG",
    )
    return {
        "schema_version": "2",
        "utc_offset": utc_offset,
        "outbound_departure_time": config_outbound_time,
        "return_departure_time": config_return_time,
        "location_catalog": locations,
    }


def _resolve_direction(
    value: object, path: str, locations: Mapping[str, dict[str, object]]
) -> list[dict[str, object]]:
    direction = _require_object(value, path)
    _reject_unknown(direction, {"points"}, path)
    _require_fields(direction, {"points"}, path, "INVALID_INPUT")
    return _resolve_points(direction["points"], f"{path}.points", locations)


def _resolve_points(
    value: object, path: str, locations: Mapping[str, dict[str, object]]
) -> list[dict[str, object]]:
    if not isinstance(value, list) or not 2 <= len(value) <= 12:
        raise InputError("INVALID_INPUT", "points 必須包含 2 到 12 個項目", path)
    points: list[dict[str, object]] = []
    labels: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        point = _require_object(item, item_path)
        if set(point) == {"location_id"}:
            location_id = _safe_id(
                point["location_id"], f"{item_path}.location_id", "INVALID_INPUT"
            )
            if location_id not in locations:
                raise InputError(
                    "UNKNOWN_LOCATION_ID",
                    "找不到 Named Location id",
                    f"{item_path}.location_id",
                )
            source = locations[location_id]
            resolved = {
                "label": source["label"],
                "location": dict(source["location"]),
            }
        elif set(point) == {"label", "location"}:
            resolved = {
                "label": _label(point["label"], f"{item_path}.label", "INVALID_INPUT"),
                "location": _validate_location(
                    point["location"], f"{item_path}.location"
                ),
            }
        else:
            raise InputError(
                "INVALID_INPUT",
                "Point 必須且只能使用 location_id，或 label 與 location",
                item_path,
            )
        label = str(resolved["label"])
        if label in labels:
            raise InputError(
                "DUPLICATE_POINT_LABEL",
                "同一 direction 的 Point label 不得重複",
                f"{item_path}.label",
            )
        labels.add(label)
        points.append(resolved)
    return points


def _validate_config(value: object) -> dict[str, object]:
    try:
        config = _require_object(value, "$config")
        if config.get("schema_version") == "1":
            return _validate_v1_config(config)
        if config.get("schema_version") == "2":
            return _validate_v2_config(config)
    except InputError as error:
        # Shared field parsers only know INVALID_INPUT; inside config it is a config error.
        if error.code == "INVALID_INPUT" and error.path.startswith("$config"):
            raise InputError("INVALID_CONFIG", error.message, error.path) from error
        raise
    raise InputError(
        "INVALID_CONFIG",
        "schema_version 必須是 1 或 2",
        "$config.schema_version",
    )
