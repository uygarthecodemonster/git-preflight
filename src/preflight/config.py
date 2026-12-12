"""User configuration for a preflight run."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from preflight.findings import Severity
from preflight.rules import rule_ids

DEFAULT_MAX_FILE_SIZE_KB = 500
CONFIG_FILE_NAME = ".preflight.toml"
PYPROJECT_FILE_NAME = "pyproject.toml"
_KNOWN_KEYS = frozenset({"ignore", "disable", "severity", "max_file_size_kb"})


class ConfigError(Exception):
    """The configuration is missing, unreadable or invalid."""


@dataclass(frozen=True)
class Config:
    """Settings for one run. The defaults apply when no config file exists."""

    ignore: tuple[str, ...] = ()
    disable: frozenset[str] = frozenset()
    severity: Mapping[str, Severity] = field(default_factory=dict)
    max_file_size_kb: int = DEFAULT_MAX_FILE_SIZE_KB
    source: Path | None = None

    @property
    def max_file_size(self) -> int:
        """The size limit in bytes."""
        return self.max_file_size_kb * 1024

    def is_enabled(self, rule_id: str) -> bool:
        return rule_id not in self.disable

    def severity_for(self, rule_id: str, default: Severity) -> Severity:
        """The severity to report a rule at, honouring any override."""
        return self.severity.get(rule_id, default)


def load_config(root: Path, explicit: Path | None = None) -> Config:
    """Load the configuration for the repository at ``root``.

    ``explicit`` is a path the user asked for and must exist. Without it,
    the first of these wins: ``.preflight.toml`` in ``root``, then a
    ``[tool.preflight]`` table in ``pyproject.toml``, then the defaults.
    """
    if explicit is not None:
        if not explicit.is_file():
            raise ConfigError(f"config file not found: {explicit}")
        return _from_file(explicit) or Config(source=explicit)
    for candidate in (root / CONFIG_FILE_NAME, root / PYPROJECT_FILE_NAME):
        if candidate.is_file():
            config = _from_file(candidate)
            if config is not None:
                return config
    return Config()


def _from_file(path: Path) -> Config | None:
    """Load one file. ``None`` means a pyproject.toml without our table."""
    data = _read_toml(path)
    if path.name != PYPROJECT_FILE_NAME:
        return parse_config(data, path)
    tool = data.get("tool", {})
    table = tool.get("preflight") if isinstance(tool, dict) else None
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError(f"{path}: [tool.preflight] must be a table")
    return parse_config(table, path)


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path}: invalid TOML: {error}") from error
    except OSError as error:
        raise ConfigError(f"{path}: cannot read file: {error.strerror}") from error


def parse_config(data: Mapping[str, Any], source: Path) -> Config:
    """Validate raw settings and build a :class:`Config`.

    Every problem is reported with the file it came from and the offending
    key, so a typo fails loudly instead of silently disabling a check.
    """
    unknown = sorted(set(data) - _KNOWN_KEYS)
    if unknown:
        allowed = ", ".join(sorted(_KNOWN_KEYS))
        raise ConfigError(f"{source}: unknown setting {unknown[0]!r} (allowed: {allowed})")
    return Config(
        ignore=tuple(_string_list(data, "ignore", source)),
        disable=frozenset(
            _rule_id(item, "disable", source) for item in _string_list(data, "disable", source)
        ),
        severity=_severities(data.get("severity", {}), source),
        max_file_size_kb=_max_file_size(
            data.get("max_file_size_kb", DEFAULT_MAX_FILE_SIZE_KB), source
        ),
        source=source,
    )


def _string_list(data: Mapping[str, Any], key: str, source: Path) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ConfigError(f"{source}: {key!r} must be a list of non-empty strings")
    return value


def _rule_id(value: str, key: str, source: Path) -> str:
    rule_id = value.upper()
    if rule_id not in rule_ids():
        known = ", ".join(sorted(rule_ids()))
        raise ConfigError(f"{source}: unknown rule ID {value!r} in {key!r} (known: {known})")
    return rule_id


def _severities(value: object, source: Path) -> dict[str, Severity]:
    if not isinstance(value, dict):
        raise ConfigError(f"{source}: 'severity' must be a table of rule ID = level")
    levels = ", ".join(severity.value for severity in Severity)
    result = {}
    for rule, level in value.items():
        if level not in tuple(Severity):
            raise ConfigError(f"{source}: severity for {rule} must be one of: {levels}")
        result[_rule_id(rule, "severity", source)] = Severity(level)
    return result


def _max_file_size(value: object, source: Path) -> int:
    # bool is a subclass of int, and "max_file_size_kb = true" is a mistake.
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{source}: 'max_file_size_kb' must be a positive integer")
    return value
