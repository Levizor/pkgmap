import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Literal

import zstandard as zstd

from pkgmap.downloader import download_file
from pkgmap.logger import setup_logger

logger = setup_logger("pkgmap-db")

DatabaseVariant = Literal["full", "core"]

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "pkgmap"
DEFAULT_DB_PATH = DEFAULT_CACHE_DIR / "pkgmap.db"
DEFAULT_CORE_DB_PATH = DEFAULT_CACHE_DIR / "pkgmap-core.db"
DEFAULT_MAX_AGE_DAYS = 7

GITHUB_REPO = "Levizor/pkgmap"
GITHUB_RELEASES_API_URL = (
    f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=30"
)
GITHUB_RELEASES_ATOM_URL = f"https://github.com/{GITHUB_REPO}/releases.atom"
GITHUB_RELEASE_DOWNLOAD_URL = (
    f"https://github.com/{GITHUB_REPO}/releases/download/{{tag}}/{{filename}}"
)
DB_RELEASE_TAG_PREFIX = "db-"

_ATOM_TAG_RE = re.compile(
    rf'/releases/tag/({re.escape(DB_RELEASE_TAG_PREFIX)}[^"/\s<>]+)'
)

_default_variant: DatabaseVariant = "full"


def set_default_variant(variant: DatabaseVariant) -> None:
    """Set the default database variant ('full' or 'core') for library calls."""
    global _default_variant
    if variant not in ("full", "core"):
        raise ValueError(
            f"Invalid database variant: {variant!r}. Expected 'full' or 'core'."
        )
    _default_variant = variant


def get_default_variant() -> DatabaseVariant:
    """Return the active default database variant ('full' or 'core')."""
    env_variant = os.environ.get("PKGMAP_DB_VARIANT", "").strip().lower()
    if env_variant in ("full", "core"):
        return env_variant  # type: ignore[return-value]
    return _default_variant


def resolve_cli_variant(full: bool = False, core: bool = False) -> DatabaseVariant:
    """Determine the database variant for CLI commands.

    Defaults to 'core' unless the full database is already downloaded locally
    or explicitly requested via --full or PKGMAP_DB_VARIANT=full.
    """
    if full:
        return "full"
    if core:
        return "core"
    env_variant = os.environ.get("PKGMAP_DB_VARIANT", "").strip().lower()
    if env_variant in ("full", "core"):
        return env_variant  # type: ignore[return-value]
    if DEFAULT_DB_PATH.expanduser().resolve().exists():
        return "full"
    return "core"


def get_database_filename(variant: DatabaseVariant | None = None) -> str:
    """Return the compressed release asset filename for the given database variant."""
    effective = variant or get_default_variant()
    return "pkgmap-core.db.zst" if effective == "core" else "pkgmap.db.zst"


def _resolve_db_release_from_api(filename: str) -> tuple[str, str] | None:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "pkgmap",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(GITHUB_RELEASES_API_URL, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        releases = json.loads(resp.read().decode("utf-8"))

    if not isinstance(releases, list):
        return None

    candidates: list[tuple[str, str]] = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        tag = str(release.get("tag_name") or "")
        if not tag.startswith(DB_RELEASE_TAG_PREFIX):
            continue
        for asset in release.get("assets") or []:
            if (
                isinstance(asset, dict)
                and asset.get("name") == filename
                and asset.get("browser_download_url")
            ):
                candidates.append((tag, str(asset["browser_download_url"])))
                break

    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])


def _resolve_db_release_from_atom(filename: str) -> tuple[str, str] | None:
    req = urllib.request.Request(
        GITHUB_RELEASES_ATOM_URL,
        headers={"User-Agent": "pkgmap"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        feed = resp.read().decode("utf-8", errors="replace")

    tags = _ATOM_TAG_RE.findall(feed)
    if not tags:
        return None
    latest_tag = max(tags)
    return (
        latest_tag,
        GITHUB_RELEASE_DOWNLOAD_URL.format(tag=latest_tag, filename=filename),
    )


def get_latest_database_release(
    variant: DatabaseVariant | None = None,
) -> tuple[str, str]:
    """Return `(tag, url)` for the latest `db-*` release matching the given variant."""
    filename = get_database_filename(variant)

    try:
        api_release = _resolve_db_release_from_api(filename)
        if api_release:
            return api_release
    except (urllib.error.URLError, OSError, json.JSONDecodeError, ValueError) as exc:
        logger.debug(
            f"GitHub API lookup for {DB_RELEASE_TAG_PREFIX}* releases failed: {exc}"
        )

    try:
        atom_release = _resolve_db_release_from_atom(filename)
        if atom_release:
            return atom_release
    except (urllib.error.URLError, OSError) as exc:
        logger.debug(
            f"GitHub Atom feed lookup for {DB_RELEASE_TAG_PREFIX}* releases failed: {exc}"
        )

    raise RuntimeError(
        f"Could not find a '{DB_RELEASE_TAG_PREFIX}*' release containing '{filename}'."
    )


def get_database_url(variant: DatabaseVariant | None = None) -> str:
    """Resolve the download URL for the latest `db-*` release matching the given variant."""
    return get_latest_database_release(variant=variant)[1]


def _meta_path(db_path: Path) -> Path:
    return db_path.with_name(f"{db_path.name}.meta.json")


def _read_db_meta(db_path: Path) -> dict[str, object]:
    meta_file = _meta_path(db_path)
    if not meta_file.is_file():
        return {}
    try:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_db_meta(db_path: Path, *, tag: str | None, checked_at: float) -> None:
    meta_file = _meta_path(db_path)
    payload: dict[str, object] = {"checked_at": checked_at}
    if tag is not None:
        payload["tag"] = tag
    try:
        meta_file.write_text(json.dumps(payload), encoding="utf-8")
    except OSError as exc:
        logger.debug(f"Failed to write database metadata {meta_file}: {exc}")


def _is_db_stale(db_path: Path, max_age_days: float) -> bool:
    meta = _read_db_meta(db_path)
    checked_at = meta.get("checked_at")
    last_ts = float(checked_at) if isinstance(checked_at, (int, float)) else 0.0
    try:
        mtime = db_path.stat().st_mtime
    except OSError:
        mtime = 0.0
    reference_ts = max(last_ts, mtime)
    return (time.time() - reference_ts) >= (max_age_days * 86400)


def get_database_path(
    db_path: Path | str | None = None,
    variant: DatabaseVariant | None = None,
) -> Path:
    """Resolve the path to the local package map SQLite database.

    Precedence:
    1. Explicit db_path argument
    2. PKGMAP_DB_PATH environment variable
    3. Default cache location for the selected variant:
       - 'full': ~/.cache/pkgmap/pkgmap.db
       - 'core': ~/.cache/pkgmap/pkgmap-core.db
    """
    if db_path is not None:
        return Path(db_path).expanduser().resolve()
    env_path = os.environ.get("PKGMAP_DB_PATH")
    if env_path:
        return Path(env_path).expanduser().resolve()
    effective = variant or get_default_variant()
    default_path = DEFAULT_CORE_DB_PATH if effective == "core" else DEFAULT_DB_PATH
    return default_path.expanduser().resolve()


def decompress_zstd_file(src_path: Path, dest_path: Path) -> None:
    """Stream decompress a .zst file to destination using chunked streaming."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dctx = zstd.ZstdDecompressor()
    with open(src_path, "rb") as in_fh, open(dest_path, "wb") as out_fh:
        dctx.copy_stream(in_fh, out_fh)


def update_database(
    db_path: Path | str | None = None,
    url: str | None = None,
    show_progress: bool = True,
    variant: DatabaseVariant | None = None,
    release_tag: str | None = None,
) -> Path:
    """Download the latest database release from GitHub and decompress it locally."""
    target_path = get_database_path(db_path, variant=variant)
    if url is not None:
        resolved_url = url
        resolved_tag = release_tag
    else:
        resolved_tag, resolved_url = get_latest_database_release(variant=variant)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    compressed_tmp = target_path.with_name(f"{target_path.name}.zst.tmp")
    decompressed_tmp = target_path.with_name(f"{target_path.name}.decompressed.tmp")

    try:
        logger.info(f"Downloading latest database release from {resolved_url}")
        download_file(
            url=resolved_url,
            dest_path=compressed_tmp,
            show_progress=show_progress,
            label="Downloading package database",
        )

        logger.info("Decompressing package database...")
        decompress_zstd_file(compressed_tmp, decompressed_tmp)

        # Atomic replacement of final database file
        decompressed_tmp.replace(target_path)
        _write_db_meta(target_path, tag=resolved_tag, checked_at=time.time())
        logger.info(f"Database successfully saved to {target_path}")
        return target_path
    finally:
        if compressed_tmp.exists():
            compressed_tmp.unlink(missing_ok=True)
        if decompressed_tmp.exists():
            decompressed_tmp.unlink(missing_ok=True)


def ensure_database(
    db_path: Path | str | None = None,
    url: str | None = None,
    show_progress: bool = True,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> Path:
    """Ensure the package database exists locally, downloading or refreshing if needed.

    When `max_age_days` is set and no explicit `db_path` / `PKGMAP_DB_PATH` is given,
    checks GitHub for a newer `db-*` release if the local cache is older than
    `max_age_days`. Failures while refreshing an existing cache fail open with a warning.
    """
    resolved_path = get_database_path(db_path, variant=variant)
    is_custom_path = db_path is not None or bool(os.environ.get("PKGMAP_DB_PATH"))

    if resolved_path.exists():
        if (
            max_age_days is None
            or is_custom_path
            or not _is_db_stale(resolved_path, max_age_days)
        ):
            return resolved_path

        meta = _read_db_meta(resolved_path)
        current_tag = meta.get("tag")
        try:
            latest_tag, latest_url = get_latest_database_release(variant=variant)
            if isinstance(current_tag, str) and latest_tag == current_tag:
                _write_db_meta(resolved_path, tag=current_tag, checked_at=time.time())
                return resolved_path
            logger.info(
                f"Local package map database is older than {max_age_days:g} day(s); "
                f"updating to {latest_tag}..."
            )
            return update_database(
                db_path=resolved_path,
                url=url or latest_url,
                show_progress=show_progress,
                variant=variant,
                release_tag=latest_tag,
            )
        except Exception as exc:
            logger.warning(
                f"Failed to check/update stale package database at {resolved_path}; "
                f"continuing with cached copy: {exc}"
            )
            return resolved_path

    logger.info(
        f"Local package map database not found at {resolved_path}. Fetching release..."
    )
    return update_database(
        db_path=resolved_path,
        url=url,
        show_progress=show_progress,
        variant=variant,
    )
