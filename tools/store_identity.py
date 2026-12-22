# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Release-gate Store identity contract (A2/A18/A32/A43).

Committed repository templates contain schema placeholders only. At release
time the real Microsoft Store publisher/identity values are supplied through
environment variables or GitHub Actions secrets and injected into a staging
manifest; they are never written back into tracked files.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass

STORE_ENV_VARS: dict[str, str] = {
    "identity_name": "SOLIDWRITING_STORE_IDENTITY_NAME",
    "publisher": "SOLIDWRITING_STORE_PUBLISHER",
    "publisher_display_name": "SOLIDWRITING_STORE_PUBLISHER_DISPLAY_NAME",
    "package_family_name": "SOLIDWRITING_STORE_PFN",
    "store_id": "SOLIDWRITING_STORE_ID",
}

PLACEHOLDER_VALUES: dict[str, str] = {
    "identity_name": "YourPublisher.YourApp",
    "publisher": "CN=YOUR-PUBLISHER-ID",
    "publisher_display_name": "Your Publisher",
    "package_family_name": "YourPublisher.YourApp_0000000000000",
    "store_id": "YOUR-STORE-ID",
}

_IDENTITY_NAME_RE = re.compile(r"^[A-Za-z0-9.-]{3,50}$")


class StoreIdentityError(ValueError):
    """Raised when release Store identity inputs are missing or invalid."""


@dataclass(frozen=True, slots=True)
class StoreIdentity:
    identity_name: str
    publisher: str
    publisher_display_name: str
    package_family_name: str
    store_id: str

    def as_dict(self) -> dict[str, str]:
        return {
            "identity_name": self.identity_name,
            "publisher": self.publisher,
            "publisher_display_name": self.publisher_display_name,
            "package_family_name": self.package_family_name,
            "store_id": self.store_id,
        }

    def is_placeholder(self) -> bool:
        return all(
            getattr(self, field) == PLACEHOLDER_VALUES[field]
            for field in STORE_ENV_VARS
        )

    def validate(self, *, require_release: bool = False) -> None:
        for field, value in self.as_dict().items():
            if not isinstance(value, str) or not value.strip():
                raise StoreIdentityError(f"Store identity field {field!r} must be non-empty")
            if "\n" in value or "\r" in value:
                raise StoreIdentityError(
                    f"Store identity field {field!r} must be a single line"
                )
        if not _IDENTITY_NAME_RE.fullmatch(self.identity_name):
            raise StoreIdentityError(
                "Store identity_name must be 3-50 characters of letters, digits, '.' or '-'"
            )
        if require_release:
            placeholder_fields = [
                field
                for field in STORE_ENV_VARS
                if getattr(self, field) == PLACEHOLDER_VALUES[field]
            ]
            if placeholder_fields:
                raise StoreIdentityError(
                    "Store identity still contains placeholder values for: "
                    + ", ".join(placeholder_fields)
                )


def placeholder_store_identity() -> StoreIdentity:
    """Return the committed schema/template identity used in tracked files."""
    return StoreIdentity(**PLACEHOLDER_VALUES)


def read_environment_store_identity(
    environ: Mapping[str, str] | None = None,
) -> StoreIdentity | None:
    """Read Store identity from the release environment.

    Returns ``None`` when no Store identity variables are present. Partial
    environments raise ``StoreIdentityError`` naming only missing variable
    names (never values).
    """
    source = os.environ if environ is None else environ
    present: dict[str, str] = {}
    for field, env_name in STORE_ENV_VARS.items():
        raw = source.get(env_name)
        if raw is not None and raw.strip():
            present[field] = raw.strip()
    if not present:
        return None
    missing = [
        env_name for field, env_name in STORE_ENV_VARS.items() if field not in present
    ]
    if missing:
        raise StoreIdentityError(
            "incomplete Microsoft Store identity environment; missing: "
            + ", ".join(missing)
        )
    identity = StoreIdentity(**present)
    identity.validate()
    return identity


def resolve_store_identity(
    environ: Mapping[str, str] | None = None,
    *,
    overrides: Mapping[str, str] | None = None,
    require_release: bool = False,
) -> StoreIdentity:
    """Resolve a Store identity from overrides, environment or placeholders.

    Missing release inputs fail clearly when ``require_release`` is true.
    """
    override_values = {
        field: value.strip()
        for field, value in (overrides or {}).items()
        if isinstance(value, str) and value.strip()
    }
    unknown = sorted(set(override_values) - set(STORE_ENV_VARS))
    if unknown:
        raise StoreIdentityError(f"unknown Store identity fields: {unknown}")
    env_identity = read_environment_store_identity(environ)
    if env_identity is None and not override_values:
        if require_release:
            raise StoreIdentityError(
                "missing Microsoft Store identity environment variables: "
                + ", ".join(STORE_ENV_VARS.values())
            )
        identity = placeholder_store_identity()
        identity.validate()
        return identity
    base = (
        env_identity.as_dict()
        if env_identity is not None
        else dict(PLACEHOLDER_VALUES)
    )
    base.update(override_values)
    if require_release:
        missing_fields = [
            field
            for field in STORE_ENV_VARS
            if env_identity is None and field not in override_values
        ]
        if missing_fields:
            raise StoreIdentityError(
                "missing Microsoft Store identity inputs: "
                + ", ".join(STORE_ENV_VARS[field] for field in missing_fields)
            )
    identity = StoreIdentity(**{field: base[field] for field in STORE_ENV_VARS})
    identity.validate(require_release=require_release)
    return identity


def render_appx_manifest(
    template: str,
    *,
    version: str,
    identity: StoreIdentity,
) -> str:
    """Inject version and identity values into an AppxManifest template."""
    from xml.sax.saxutils import escape, quoteattr

    identity.validate()
    msix_version = version if version.count(".") == 3 else f"{version}.0"
    name_attr = quoteattr(identity.identity_name)
    publisher_attr = quoteattr(identity.publisher)
    version_attr = quoteattr(msix_version)

    def replace_identity(match: re.Match[str]) -> str:
        block = match.group(0)
        block = re.sub(r'\bName="[^"]*"', f"Name={name_attr}", block, count=1)
        block = re.sub(
            r'\bPublisher="[^"]*"', f"Publisher={publisher_attr}", block, count=1
        )
        block = re.sub(r'\bVersion="[^"]*"', f"Version={version_attr}", block, count=1)
        return block

    rendered, identity_count = re.subn(
        r"<Identity\b[^>]*>", replace_identity, template, count=1, flags=re.DOTALL
    )
    if identity_count != 1:
        raise StoreIdentityError("AppxManifest template must contain one <Identity> element")
    rendered, display_count = re.subn(
        r"<PublisherDisplayName>.*?</PublisherDisplayName>",
        f"<PublisherDisplayName>{escape(identity.publisher_display_name)}"
        "</PublisherDisplayName>",
        rendered,
        count=1,
        flags=re.DOTALL,
    )
    if display_count != 1:
        raise StoreIdentityError(
            "AppxManifest template must contain one PublisherDisplayName"
        )
    return rendered


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-release",
        action="store_true",
        help="fail unless all real Store identity variables are supplied",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print only field names and placeholder status (never values)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        env_identity = read_environment_store_identity(os.environ)
        if args.require_release:
            identity = resolve_store_identity(require_release=True)
        else:
            identity = env_identity or placeholder_store_identity()
            identity.validate()
    except StoreIdentityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        status = {
            "mode": "environment" if env_identity is not None else "placeholder",
            "fields": {
                field: {
                    "env": STORE_ENV_VARS[field],
                    "placeholder": getattr(identity, field)
                    == PLACEHOLDER_VALUES[field],
                }
                for field in STORE_ENV_VARS
            },
        }
        print(json.dumps(status, indent=2, sort_keys=True))
    else:
        print(
            "Store identity inputs ready ("
            + ("environment" if env_identity is not None else "placeholder template")
            + ")"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
