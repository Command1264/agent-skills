"""Compatibility Adapter that turns v1 config and plan requests into v2 Journeys."""

from __future__ import annotations

from typing import Mapping
from commute_messages import _t

from commute_common import (
    InputError,
    SAFE_ID,
    _label,
    _local_time,
    _nonempty_string,
    _parse_utc_offset,
    _reject_unknown,
    _require_return_after_outbound,
    _require_object,
    _validate_location,
)


def _normalize_v1_inputs(
    request: Mapping[str, object], config_value: Mapping[str, object]
) -> dict[str, object]:
    _reject_unknown(
        request,
        {
            "schema_version",
            "start_date",
            "weeks",
            "weekdays",
            "morning_departure_time",
            "evening_departure_time",
            "travel_modes",
            "rate_limit_qpm",
            "confirmation_threshold",
            "additional_companies",
            "schedule_mode",
        },
        "$",
    )
    if request.get("schedule_mode", "fixed_departure") != "fixed_departure":
        raise InputError(
            "UNSUPPORTED_SCHEDULE_MODE",
            _t("input.v1_fixed_departure"),
            "$.schedule_mode",
        )
    # Imported here: commute_inputs imports this module to dispatch v1 inputs.
    from commute_inputs import _validate_config

    config = _validate_config(config_value)
    home = config["home"]
    assert isinstance(home, dict)
    home_label = _label(
        home["label"], "$config.home.label", "LEGACY_POINT_LABEL_INCOMPATIBLE"
    )
    companies = list(config["companies"])
    company_paths = [
        f"$config.companies[{index}]" for index in range(len(companies))
    ]
    additional = request.get("additional_companies", [])
    if not isinstance(additional, list):
        raise InputError("INVALID_INPUT", _t("input.array"), "$.additional_companies")
    for index, company_value in enumerate(additional):
        path = f"$.additional_companies[{index}]"
        companies.append(_validate_company(company_value, path))
        company_paths.append(path)
    seen_company_ids: set[str] = set()
    journeys: list[dict[str, object]] = []
    for company, path in zip(companies, company_paths):
        assert isinstance(company, dict)
        company_id = str(company["id"])
        if company_id in seen_company_ids:
            raise InputError(
                "INVALID_INPUT", _t("input.company_id_duplicate"), f"{path}.id"
            )
        seen_company_ids.add(company_id)
        company_label = _label(
            company["name"],
            f"{path}.name",
            "LEGACY_POINT_LABEL_INCOMPATIBLE",
        )
        if company_label == home_label:
            raise InputError(
                "DUPLICATE_POINT_LABEL",
                _t("input.point_label_duplicate"),
                f"{path}.name",
            )
        outbound = [
            {"label": home_label, "location": dict(home["location"])},
            {"label": company_label, "location": dict(company["location"])},
        ]
        journeys.append(
            {
                "id": company_id,
                "label": company_label,
                "outbound": outbound,
                "return": [
                    {"label": point["label"], "location": dict(point["location"])}
                    for point in reversed(outbound)
                ],
            }
        )
    return {
        "config_schema_version": "1",
        "plan_request_schema_version": "1",
        "adapter": "v1_to_v2",
        "start_date": request.get("start_date"),
        "weeks": request.get("weeks", 1),
        "weekdays": request.get("weekdays", [1, 2, 3, 4, 5]),
        "outbound_departure_time": request.get(
            "morning_departure_time", config["morning_departure_time"]
        ),
        "return_departure_time": request.get(
            "evening_departure_time", config["evening_departure_time"]
        ),
        "travel_modes": request.get("travel_modes", ["TWO_WHEELER", "DRIVE"]),
        "rate_limit_qpm": request.get("rate_limit_qpm", 60),
        "confirmation_threshold": request.get("confirmation_threshold", 20),
        "utc_offset": config["utc_offset"],
        "journeys": journeys,
    }


def _validate_v1_config(config: Mapping[str, object]) -> dict[str, object]:
    _reject_unknown(
        config,
        {
            "schema_version",
            "home",
            "companies",
            "utc_offset",
            "morning_departure_time",
            "evening_departure_time",
        },
        "$config",
    )
    required = {
        "schema_version",
        "home",
        "companies",
        "utc_offset",
        "morning_departure_time",
        "evening_departure_time",
    }
    missing = sorted(required - config.keys())
    if missing:
        raise InputError("INVALID_CONFIG", _t("input.missing_field"), f"$config.{missing[0]}")
    if config["schema_version"] != "1":
        raise InputError("INVALID_CONFIG", _t("input.schema_version_1"), "$config.schema_version")
    home = _validate_endpoint(config["home"], "$config.home")
    companies_value = config["companies"]
    if not isinstance(companies_value, list) or not companies_value:
        raise InputError("INVALID_CONFIG", _t("input.companies_empty"), "$config.companies")
    companies = [
        _validate_company(item, f"$config.companies[{index}]")
        for index, item in enumerate(companies_value)
    ]
    _reject_duplicate_company_ids(companies)
    # The adapter turns these into Point labels; check them here so config check
    # and plan agree on what is valid.
    home_label = _label(
        home["label"], "$config.home.label", "LEGACY_POINT_LABEL_INCOMPATIBLE"
    )
    for index, company in enumerate(companies):
        name_path = f"$config.companies[{index}].name"
        if _label(company["name"], name_path, "LEGACY_POINT_LABEL_INCOMPATIBLE") == home_label:
            raise InputError(
                "DUPLICATE_POINT_LABEL",
                _t("input.point_label_duplicate"),
                name_path,
            )
    _parse_utc_offset(config["utc_offset"], "$config.utc_offset")
    _require_return_after_outbound(
        _local_time(config["morning_departure_time"], "$config.morning_departure_time"),
        _local_time(config["evening_departure_time"], "$config.evening_departure_time"),
        "$config.evening_departure_time",
        "INVALID_CONFIG",
    )
    return {
        **config,
        "home": home,
        "companies": companies,
    }


def _validate_endpoint(value: object, path: str) -> dict[str, object]:
    endpoint = _require_object(value, path)
    _reject_unknown(endpoint, {"label", "location"}, path)
    label = _nonempty_string(endpoint.get("label"), f"{path}.label")
    return {"label": label, "location": _validate_location(endpoint.get("location"), f"{path}.location")}


def _validate_company(value: object, path: str) -> dict[str, object]:
    company = _require_object(value, path)
    _reject_unknown(company, {"id", "name", "location"}, path)
    company_id = _nonempty_string(company.get("id"), f"{path}.id")
    if not SAFE_ID.fullmatch(company_id):
        raise InputError("INVALID_INPUT", _t("input.unsafe_id"), f"{path}.id")
    return {
        "id": company_id,
        "name": _nonempty_string(company.get("name"), f"{path}.name"),
        "label": company_id,
        "location": _validate_location(company.get("location"), f"{path}.location"),
    }


def _reject_duplicate_company_ids(companies: list[dict[str, object]]) -> None:
    seen: set[str] = set()
    for index, company in enumerate(companies):
        company_id = str(company["id"])
        if company_id in seen:
            raise InputError(
                "INVALID_CONFIG", _t("input.company_id_duplicate"), f"$config.companies[{index}].id"
            )
        seen.add(company_id)
