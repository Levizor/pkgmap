"""Cross-distribution Linux package name resolution library."""

from pkgmap.db import (
    DEFAULT_MAX_AGE_DAYS,
    DatabaseVariant,
    ensure_database,
    get_database_path,
    get_default_variant,
    get_latest_database_release,
    set_default_variant,
    update_database,
)
from pkgmap.resolver import (
    PackageResolution,
    list_repositories,
    resolve,
    resolve_all,
    resolve_batch,
    resolve_batch_all,
    resolve_project,
)
from pkgmap.schema import PackageCategory, normalize_nix_package_name

__version__ = "0.4.0"
__all__ = [
    "DEFAULT_MAX_AGE_DAYS",
    "DatabaseVariant",
    "PackageCategory",
    "PackageResolution",
    "ensure_database",
    "get_database_path",
    "get_default_variant",
    "get_latest_database_release",
    "list_repositories",
    "normalize_nix_package_name",
    "resolve",
    "resolve_all",
    "resolve_batch",
    "resolve_batch_all",
    "resolve_project",
    "set_default_variant",
    "update_database",
]
