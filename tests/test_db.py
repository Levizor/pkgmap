import io
import json
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest
import zstandard as zstd

from pkgmap.db import (
    DEFAULT_CORE_DB_PATH,
    DEFAULT_DB_PATH,
    decompress_zstd_file,
    ensure_database,
    get_database_filename,
    get_database_path,
    get_database_url,
    get_default_variant,
    resolve_cli_variant,
    set_default_variant,
    update_database,
)


def test_get_database_path_explicit() -> None:
    path = Path("/custom/path/db.sqlite")
    assert get_database_path(path) == path.resolve()


def test_get_database_path_env_var(monkeypatch) -> None:
    monkeypatch.setenv("PKGMAP_DB_PATH", "/env/path/pkg.sqlite")
    assert get_database_path() == Path("/env/path/pkg.sqlite").resolve()


def test_get_database_path_default(monkeypatch) -> None:
    monkeypatch.delenv("PKGMAP_DB_PATH", raising=False)
    monkeypatch.delenv("PKGMAP_DB_VARIANT", raising=False)
    set_default_variant("full")
    assert get_database_path() == DEFAULT_DB_PATH.expanduser().resolve()
    assert (
        get_database_path(variant="core") == DEFAULT_CORE_DB_PATH.expanduser().resolve()
    )


def test_set_default_variant_and_urls(monkeypatch) -> None:
    monkeypatch.delenv("PKGMAP_DB_PATH", raising=False)
    monkeypatch.delenv("PKGMAP_DB_VARIANT", raising=False)
    try:
        set_default_variant("core")
        assert get_default_variant() == "core"
        assert get_database_path() == DEFAULT_CORE_DB_PATH.expanduser().resolve()
        assert get_database_filename() == "pkgmap-core.db.zst"
        assert get_database_filename(variant="full") == "pkgmap.db.zst"

        with pytest.raises(ValueError):
            set_default_variant("invalid")  # type: ignore[arg-type]
    finally:
        set_default_variant("full")


class _FakeHttpResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_get_database_url_filters_db_releases_from_api() -> None:
    releases = [
        {
            "tag_name": "v0.5.0",
            "draft": False,
            "assets": [],
        },
        {
            "tag_name": "db-2026-12-26",
            "draft": True,
            "assets": [
                {
                    "name": "pkgmap-core.db.zst",
                    "browser_download_url": "https://example.invalid/draft/pkgmap-core.db.zst",
                }
            ],
        },
        {
            "tag_name": "db-2026-12-24",
            "draft": False,
            "assets": [
                {
                    "name": "pkgmap-core.db.zst",
                    "browser_download_url": "https://example.invalid/db-2026-12-24/pkgmap-core.db.zst",
                },
                {
                    "name": "pkgmap.db.zst",
                    "browser_download_url": "https://example.invalid/db-2026-12-24/pkgmap.db.zst",
                },
            ],
        },
        {
            "tag_name": "db-2026-12-25",
            "draft": False,
            "assets": [
                {
                    "name": "pkgmap-core.db.zst",
                    "browser_download_url": "https://example.invalid/db-2026-12-25/pkgmap-core.db.zst",
                },
                {
                    "name": "pkgmap.db.zst",
                    "browser_download_url": "https://example.invalid/db-2026-12-25/pkgmap.db.zst",
                },
            ],
        },
    ]
    payload = json.dumps(releases).encode("utf-8")

    with patch(
        "urllib.request.urlopen",
        side_effect=lambda *a, **kw: _FakeHttpResponse(payload),
    ):
        assert (
            get_database_url("core")
            == "https://example.invalid/db-2026-12-25/pkgmap-core.db.zst"
        )
        assert (
            get_database_url("full")
            == "https://example.invalid/db-2026-12-25/pkgmap.db.zst"
        )


def test_get_database_url_falls_back_to_atom_on_api_error() -> None:
    atom_feed = """\
    <feed>
      <entry><link rel="alternate" href="https://github.com/Levizor/pkgmap/releases/tag/v0.5.0"/></entry>
      <entry><link rel="alternate" href="https://github.com/Levizor/pkgmap/releases/tag/v0.4.0"/></entry>
      <entry><link rel="alternate" href="https://github.com/Levizor/pkgmap/releases/tag/db-2026-12-25"/></entry>
      <entry><link rel="alternate" href="https://github.com/Levizor/pkgmap/releases/tag/db-2026-12-24"/></entry>
    </feed>
    """.encode("utf-8")

    def fake_urlopen(req, timeout=15):
        if "api.github.com" in req.full_url:
            raise urllib.error.HTTPError(
                req.full_url, 403, "rate limit exceeded", {}, None
            )
        return _FakeHttpResponse(atom_feed)

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        assert (
            get_database_url("core")
            == "https://github.com/Levizor/pkgmap/releases/download/db-2026-12-25/pkgmap-core.db.zst"
        )


def test_get_database_url_raises_when_no_db_release_found() -> None:
    only_code = json.dumps(
        [{"tag_name": "v0.5.0", "draft": False, "assets": []}]
    ).encode("utf-8")
    atom_only_code = b'<feed><entry><link href="https://github.com/Levizor/pkgmap/releases/tag/v0.5.0"/></entry></feed>'

    def fake_urlopen(req, timeout=15):
        if "api.github.com" in req.full_url:
            return _FakeHttpResponse(only_code)
        return _FakeHttpResponse(atom_only_code)

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        with pytest.raises(RuntimeError, match="db-"):
            get_database_url("core")


def test_resolve_cli_variant(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("PKGMAP_DB_VARIANT", raising=False)
    fake_full = tmp_path / "pkgmap.db"
    monkeypatch.setattr("pkgmap.db.DEFAULT_DB_PATH", fake_full)

    # When full DB does not exist locally, CLI defaults to 'core'
    assert resolve_cli_variant() == "core"
    assert resolve_cli_variant(full=True) == "full"

    # Once full DB exists locally, CLI defaults to 'full' unless --core is passed
    fake_full.write_bytes(b"sqlite")
    assert resolve_cli_variant() == "full"
    assert resolve_cli_variant(core=True) == "core"


def test_decompress_zstd_file(tmp_path: Path) -> None:
    original_data = b"SQLite format 3\x00test-database-content"
    cctx = zstd.ZstdCompressor()
    compressed_data = cctx.compress(original_data)

    compressed_file = tmp_path / "test.sqlite.zst"
    compressed_file.write_bytes(compressed_data)

    decompressed_file = tmp_path / "test.sqlite"
    decompress_zstd_file(compressed_file, decompressed_file)

    assert decompressed_file.read_bytes() == original_data


def test_update_database(tmp_path: Path) -> None:
    target_db = tmp_path / "pkg.sqlite"
    original_content = b"fake sqlite content"
    compressed_content = zstd.ZstdCompressor().compress(original_content)

    def fake_download_file(
        url: str, dest_path: Path, show_progress: bool, label: str
    ) -> None:
        dest_path.write_bytes(compressed_content)

    with (
        patch(
            "pkgmap.db.get_database_url",
            return_value="https://example.invalid/db-2026-12-25/pkgmap.db.zst",
        ),
        patch("pkgmap.db.download_file", side_effect=fake_download_file),
    ):
        result_path = update_database(db_path=target_db, show_progress=False)
        assert result_path == target_db.resolve()
        assert target_db.read_bytes() == original_content


def test_ensure_database_already_exists(tmp_path: Path) -> None:
    existing_db = tmp_path / "existing.sqlite"
    existing_db.write_bytes(b"existing content")

    with patch("pkgmap.db.update_database") as mock_update:
        res = ensure_database(db_path=existing_db)
        assert res == existing_db.resolve()
        mock_update.assert_not_called()


def test_ensure_database_fetches_when_missing(tmp_path: Path) -> None:
    missing_db = tmp_path / "missing.sqlite"

    with patch(
        "pkgmap.db.update_database", return_value=missing_db.resolve()
    ) as mock_update:
        res = ensure_database(db_path=missing_db)
        assert res == missing_db.resolve()
        mock_update.assert_called_once()


def test_ensure_database_skips_refresh_for_explicit_db_path(
    tmp_path: Path, monkeypatch
) -> None:
    import os
    import time

    custom_db = tmp_path / "custom.sqlite"
    custom_db.write_bytes(b"custom")
    old = time.time() - 30 * 86400
    os.utime(custom_db, (old, old))

    with patch("pkgmap.db.get_latest_database_release") as mock_latest:
        res = ensure_database(db_path=custom_db, max_age_days=7)
        assert res == custom_db.resolve()
        mock_latest.assert_not_called()

    monkeypatch.setenv("PKGMAP_DB_PATH", str(custom_db))
    with patch("pkgmap.db.get_latest_database_release") as mock_latest:
        res = ensure_database(max_age_days=7)
        assert res == custom_db.resolve()
        mock_latest.assert_not_called()


def test_ensure_database_refreshes_stale_default_cache(
    tmp_path: Path, monkeypatch
) -> None:
    import os
    import time

    monkeypatch.delenv("PKGMAP_DB_PATH", raising=False)
    monkeypatch.delenv("PKGMAP_DB_VARIANT", raising=False)
    cached_db = tmp_path / "pkgmap-core.db"
    cached_db.write_bytes(b"old")
    old = time.time() - 10 * 86400
    os.utime(cached_db, (old, old))
    monkeypatch.setattr("pkgmap.db.DEFAULT_CORE_DB_PATH", cached_db)

    # Fresh cache skips network lookup.
    os.utime(cached_db, (time.time(), time.time()))
    with patch("pkgmap.db.get_latest_database_release") as mock_latest:
        assert ensure_database(variant="core", max_age_days=7) == cached_db.resolve()
        mock_latest.assert_not_called()

    # Stale cache with matching tag updates checked_at without downloading.
    os.utime(cached_db, (old, old))
    cached_db.with_name(f"{cached_db.name}.meta.json").write_text(
        json.dumps({"tag": "db-2026-12-20", "checked_at": old}), encoding="utf-8"
    )
    with (
        patch(
            "pkgmap.db.get_latest_database_release",
            return_value=("db-2026-12-20", "https://example.invalid/core.zst"),
        ),
        patch("pkgmap.db.update_database") as mock_update,
    ):
        assert ensure_database(variant="core", max_age_days=7) == cached_db.resolve()
        mock_update.assert_not_called()

    # Stale cache with newer tag updates database.
    cached_db.with_name(f"{cached_db.name}.meta.json").write_text(
        json.dumps({"tag": "db-2026-12-20", "checked_at": old}), encoding="utf-8"
    )
    with (
        patch(
            "pkgmap.db.get_latest_database_release",
            return_value=("db-2026-12-28", "https://example.invalid/new.zst"),
        ),
        patch(
            "pkgmap.db.update_database", return_value=cached_db.resolve()
        ) as mock_update,
    ):
        assert ensure_database(variant="core", max_age_days=7) == cached_db.resolve()
        mock_update.assert_called_once_with(
            db_path=cached_db.resolve(),
            url="https://example.invalid/new.zst",
            show_progress=True,
            variant="core",
            release_tag="db-2026-12-28",
        )


def test_ensure_database_stale_refresh_fails_open_when_offline(
    tmp_path: Path, monkeypatch
) -> None:
    import os
    import time

    monkeypatch.delenv("PKGMAP_DB_PATH", raising=False)
    monkeypatch.delenv("PKGMAP_DB_VARIANT", raising=False)
    cached_db = tmp_path / "pkgmap-core.db"
    cached_db.write_bytes(b"cached")
    old = time.time() - 10 * 86400
    os.utime(cached_db, (old, old))
    monkeypatch.setattr("pkgmap.db.DEFAULT_CORE_DB_PATH", cached_db)

    with patch(
        "pkgmap.db.get_latest_database_release",
        side_effect=RuntimeError("offline"),
    ):
        assert ensure_database(variant="core", max_age_days=7) == cached_db.resolve()
