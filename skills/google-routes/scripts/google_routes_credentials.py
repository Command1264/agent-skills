#!/usr/bin/env python3
"""Provider-owned credential storage for google-routes."""

from __future__ import annotations

import getpass
import json
import os
import stat
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from typing import Callable, Mapping

from google_routes_messages import _t


CREDENTIAL_SCHEMA_VERSION = "1"
MAX_CREDENTIAL_FILE_BYTES = 8 * 1024
LEGACY_ENVIRONMENT_VARIABLE = "GOOGLE_MAPS_API_KEY"
_EXPECTED_FIELDS = {"schema_version", "api_key"}
_PLACEHOLDERS = {
    "<google maps platform api key>",
    "<api key>",
    "your-api-key",
    "replace-me",
    "changeme",
}


class CredentialError(ValueError):
    """A credential failure whose message never contains credential material."""

    def __init__(self, code: str, path: str, message: str) -> None:
        super().__init__(f"{code}（{path}）：{message}")
        self.code = code
        self.path = path
        self.message = message


class GoogleRoutesCredentials:
    """Resolved credential material with a deliberately redacted representation."""

    __slots__ = ("api_key", "path", "schema_version")

    def __init__(self, *, api_key: str, path: Path, schema_version: str) -> None:
        self.api_key = api_key
        self.path = path
        self.schema_version = schema_version

    def __repr__(self) -> str:
        return (
            "GoogleRoutesCredentials("
            f"path={self.path!r}, schema_version={self.schema_version!r}, "
            "api_key=<redacted>)"
        )


def default_credentials_path(
    *, platform_name: str, environ: Mapping[str, str], home: Path
) -> Path:
    """Return one deterministic user-level path without credential path overrides."""
    if platform_name == "win32":
        # Microsoft Store Python virtualizes AppData per package. A home-level
        # dot-config path stays visible to packaged and unpackaged runtimes.
        config_base = home / ".config"
    elif platform_name == "darwin":
        config_base = home / "Library" / "Application Support"
    else:
        configured_base = environ.get("XDG_CONFIG_HOME", "").strip()
        candidate = Path(configured_base) if configured_base else None
        config_base = (
            candidate
            if candidate is not None and PurePosixPath(configured_base).is_absolute()
            else home / ".config"
        )
    return (
        config_base
        / "command1264-skills"
        / "credentials"
        / "google-routes.toml"
    )


def legacy_environment_variable_is_set(environ: Mapping[str, str]) -> bool:
    value = environ.get(LEGACY_ENVIRONMENT_VARIABLE, "")
    return bool(value.strip())


def load_credentials(
    *,
    path: Path,
    environ: Mapping[str, str],
    reject_legacy_environment: bool = True,
) -> GoogleRoutesCredentials:
    """Read and validate a strict TOML credential file."""
    if reject_legacy_environment and legacy_environment_variable_is_set(environ):
        raise CredentialError(
            "legacy_api_key_environment_variable",
            "$environment.GOOGLE_MAPS_API_KEY",
            _t("credential.legacy_variable"),
        )
    raw = _read_regular_private_file(path)
    try:
        value = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file",
            _t("credential.invalid_toml"),
        ) from error
    if set(value) != _EXPECTED_FIELDS:
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file",
            _t("credential.unexpected_fields"),
        )
    if value.get("schema_version") != CREDENTIAL_SCHEMA_VERSION:
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file.schema_version",
            _t("credential.schema_version"),
        )
    api_key = _validate_api_key(value.get("api_key"))
    return GoogleRoutesCredentials(
        api_key=api_key,
        path=path,
        schema_version=CREDENTIAL_SCHEMA_VERSION,
    )


def write_credentials(
    *,
    path: Path,
    api_key_reader: Callable[[str], str] = getpass.getpass,
    replace: Callable[[Path, Path], object] = os.replace,
) -> GoogleRoutesCredentials:
    """Interactively replace the credential file without exposing the key in argv."""
    try:
        api_key = _validate_api_key(api_key_reader("Google Maps Platform API key: "))
    except (EOFError, KeyboardInterrupt, OSError) as error:
        raise CredentialError(
            "credential_update_failed",
            "$credential_file",
            _t("credential.no_key_entered"),
        ) from error

    parent = path.parent
    try:
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as error:
        raise CredentialError(
            "credential_update_failed",
            "$credential_file",
            _t("credential.cannot_create_dir"),
        ) from error

    content = (
        f'schema_version = "{CREDENTIAL_SCHEMA_VERSION}"\n'
        f"api_key = {json.dumps(api_key, ensure_ascii=True)}\n"
    ).encode("utf-8")
    if len(content) > MAX_CREDENTIAL_FILE_BYTES:
        raise CredentialError(
            "credential_file_too_large",
            "$credential_file.api_key",
            _t("credential.too_large", limit=MAX_CREDENTIAL_FILE_BYTES),
        )
    temporary_path: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=parent,
            prefix=".google-routes-",
            suffix=".tmp",
        )
        temporary_path = Path(temporary_name)
        try:
            os.chmod(temporary_path, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            try:
                os.close(descriptor)
            except OSError:
                pass
            raise
        replace(temporary_path, path)
        temporary_path = None
        if os.name != "nt":
            path.chmod(0o600)
    except OSError as error:
        raise CredentialError(
            "credential_update_failed",
            "$credential_file",
            _t("credential.update_failed"),
        ) from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass

    return GoogleRoutesCredentials(
        api_key=api_key,
        path=path,
        schema_version=CREDENTIAL_SCHEMA_VERSION,
    )


def _read_regular_private_file(path: Path) -> bytes:
    try:
        metadata = path.stat(follow_symlinks=False)
    except FileNotFoundError as error:
        raise CredentialError(
            "credential_file_not_found",
            "$credential_file",
            _t("credential.not_found"),
        ) from error
    except OSError as error:
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file",
            _t("credential.cannot_inspect"),
        ) from error
    if not stat.S_ISREG(metadata.st_mode):
        raise CredentialError(
            "credential_file_not_regular",
            "$credential_file",
            _t("credential.not_regular"),
        )
    if metadata.st_size > MAX_CREDENTIAL_FILE_BYTES:
        raise CredentialError(
            "credential_file_too_large",
            "$credential_file",
            _t("credential.too_large", limit=MAX_CREDENTIAL_FILE_BYTES),
        )
    if os.name != "nt" and stat.S_IMODE(metadata.st_mode) & 0o077:
        raise CredentialError(
            "credential_file_permissions_unsafe",
            "$credential_file",
            _t("credential.permissions"),
        )
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_CREDENTIAL_FILE_BYTES + 1)
    except OSError as error:
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file",
            _t("credential.cannot_read"),
        ) from error
    if len(raw) > MAX_CREDENTIAL_FILE_BYTES:
        raise CredentialError(
            "credential_file_too_large",
            "$credential_file",
            _t("credential.too_large", limit=MAX_CREDENTIAL_FILE_BYTES),
        )
    return raw


def _validate_api_key(value: object) -> str:
    if not isinstance(value, str):
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file.api_key",
            _t("credential.api_key_type"),
        )
    if not value or value != value.strip() or any(character.isspace() for character in value):
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file.api_key",
            _t("credential.api_key_whitespace"),
        )
    if not all(33 <= ord(character) <= 126 for character in value):
        # HTTP headers are latin-1; a non-ASCII key would crash at send time.
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file.api_key",
            _t("credential.api_key_ascii"),
        )
    if value.casefold() in _PLACEHOLDERS:
        raise CredentialError(
            "credential_file_invalid",
            "$credential_file.api_key",
            _t("credential.api_key_placeholder"),
        )
    return value
