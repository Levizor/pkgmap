import gzip
import sqlite3
from pathlib import Path

from pkgmap.consumer import SQLiteConsumer
from pkgmap.flathub import (
    FlathubApp,
    match_flathub_apps,
    normalize_url,
    parse_flathub_appstream,
)
from pkgmap.pipeline import run_pipeline
from pkgmap.schema import PackageRecord

SAMPLE_APPSTREAM_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<components version="0.12">
  <component type="desktop-application">
    <id>com.obsproject.Studio</id>
    <name>OBS Studio</name>
    <url type="homepage">https://www.obsproject.com/</url>
    <url type="vcs-browser">https://github.com/obsproject/obs-studio/releases/tag/31.0</url>
    <releases>
      <release version="31.0.0" timestamp="1700000000"/>
      <release version="30.2.0" timestamp="1690000000"/>
    </releases>
  </component>
  <component type="desktop">
    <id>org.prismlauncher.PrismLauncher</id>
    <name>Prism Launcher</name>
    <url type="homepage">https://prismlauncher.org</url>
    <releases>
      <release version="9.4"/>
    </releases>
  </component>
  <component type="runtime">
    <id>org.freedesktop.Platform</id>
    <url type="homepage">https://freedesktop.org</url>
  </component>
</components>
""".encode()


def test_normalize_url() -> None:
    assert normalize_url("https://www.obsproject.com/") == "obsproject.com"
    assert (
        normalize_url("https://github.com/obsproject/obs-studio.git")
        == "github.com/obsproject/obs-studio"
    )
    assert (
        normalize_url("https://github.com/obsproject/obs-studio/releases/tag/31.0")
        == "github.com/obsproject/obs-studio"
    )
    assert normalize_url("https://github.com/") is None
    assert normalize_url("not-a-url") is None


def test_parse_flathub_appstream_plain_and_gzipped() -> None:
    for payload in (SAMPLE_APPSTREAM_XML, gzip.compress(SAMPLE_APPSTREAM_XML)):
        apps = parse_flathub_appstream(payload)
        assert apps == [
            FlathubApp(
                app_id="com.obsproject.Studio",
                version="31.0.0",
                urls=("obsproject.com", "github.com/obsproject/obs-studio"),
                name="OBS Studio",
            ),
            FlathubApp(
                app_id="org.prismlauncher.PrismLauncher",
                version="9.4",
                urls=("prismlauncher.org",),
                name="Prism Launcher",
            ),
        ]


def test_match_flathub_apps_prefers_nix_and_skips_ambiguous() -> None:
    apps = [
        FlathubApp(
            app_id="com.obsproject.Studio",
            version="31.0.0",
            urls=("obsproject.com",),
        ),
        FlathubApp(
            app_id="org.example.Shared",
            version="1.0",
            urls=("shared.example",),
        ),
        FlathubApp(
            app_id="org.example.Ambiguous",
            version="2.0",
            urls=("ambiguous.example",),
            name="Unmatched Name",
        ),
        FlathubApp(
            app_id="org.mozilla.firefox",
            version="135.0",
            urls=("mozilla.org/firefox",),
            name="Firefox",
        ),
        FlathubApp(
            app_id="com.google.AndroidStudio",
            version="2026.1",
            urls=("developer.android.com/studio",),
            name="Android Studio",
        ),
    ]
    url_projects = {
        "obsproject.com": {"obs-studio"},
        "shared.example": {"app-nix", "unrelated-other"},
        "ambiguous.example": {"dup-a", "dup-b"},
        "mozilla.org/firefox": {"firefox", "firefox-esr", "firefox-beta"},
        "developer.android.com/studio": {"android-studio", "android-studio-canary"},
    }
    nix_projects = {
        "obs-studio",
        "app-nix",
        "dup-a",
        "dup-b",
        "firefox",
        "firefox-esr",
        "firefox-beta",
        "android-studio",
        "android-studio-canary",
    }

    matched = match_flathub_apps(apps, url_projects, nix_projects)
    assert matched == [
        PackageRecord(
            repo="flathub",
            package_name="com.obsproject.Studio",
            effname="obs-studio",
            version="31.0.0",
        ),
        PackageRecord(
            repo="flathub",
            package_name="org.example.Shared",
            effname="app-nix",
            version="1.0",
        ),
        PackageRecord(
            repo="flathub",
            package_name="org.mozilla.firefox",
            effname="firefox",
            version="135.0",
        ),
        PackageRecord(
            repo="flathub",
            package_name="com.google.AndroidStudio",
            effname="android-studio",
            version="2026.1",
        ),
    ]


def test_run_pipeline_indexes_flathub_apps_end_to_end(tmp_path: Path) -> None:
    dump_path = tmp_path / "repology.sql"
    dump_path.write_text(
        "COPY repology.links (id, url) FROM stdin;\n"
        "101\thttps://obsproject.com/\n"
        "102\thttps://unrelated.example/\n"
        "\\.\n"
        "COPY repology.packages (repo, family, visiblename, effname, version, shadow, links) FROM stdin;\n"
        "nix_unstable\tnix\tobs-studio\tobs-studio\t31.0.0\tf\t[[0, 101]]\n"
        "arch\tarch\tother\tother\t1.0\tf\t[[0, 102]]\n"
        "\\.\n",
        encoding="utf-8",
    )
    appstream_path = tmp_path / "appstream.xml.gz"
    appstream_path.write_bytes(gzip.compress(SAMPLE_APPSTREAM_XML))

    db_path = tmp_path / "pkgmap.db"
    consumer = SQLiteConsumer(db_path)
    run_pipeline(dump_path, consumer, flathub_appstream=appstream_path)

    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        """
        SELECT r.name, p.package_name, pr.name, p.version
        FROM packages p
        JOIN repositories r ON p.repo_id = r.id
        JOIN projects pr ON p.project_id = pr.id
        WHERE r.name = 'flathub'
        """
    ).fetchall()
    conn.close()

    assert rows == [("flathub", "com.obsproject.Studio", "obs-studio", "31.0.0")]
