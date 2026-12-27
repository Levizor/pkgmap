import gzip
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

from pkgmap.downloader import download_file
from pkgmap.logger import setup_logger
from pkgmap.schema import PackageRecord

logger = setup_logger("pkgmap-flathub")

FLATHUB_APPSTREAM_URL = "https://dl.flathub.org/repo/appstream/x86_64/appstream.xml.gz"
FLATHUB_REPO_NAME = "flathub"
FLATHUB_REPO_FAMILY = "flathub"

_DESKTOP_COMPONENT_TYPES = frozenset({"desktop-application", "desktop"})
_MATCH_URL_TYPES = frozenset({"homepage", "vcs-browser"})
_GITHUB_BLOB_RE = re.compile(r"^(/[^/]+/[^/]+)/(?:tree|blob|releases)/.*$")


class FlathubApp(NamedTuple):
    """Desktop application metadata extracted from Flathub AppStream XML."""

    app_id: str
    version: str | None
    urls: tuple[str, ...]


def normalize_url(raw_url: str) -> str | None:
    """Normalizes an upstream homepage or VCS URL for cross-source matching."""
    url = raw_url.strip()
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    if not host:
        return None
    if host.startswith("www."):
        host = host[4:]

    path = parsed.path.rstrip("/")
    if host in ("github.com", "gitlab.com", "codeberg.org"):
        path = _GITHUB_BLOB_RE.sub(r"\1", path)
    if path.endswith(".git"):
        path = path[:-4]

    if not path and host in (
        "github.com",
        "gitlab.com",
        "codeberg.org",
        "sourceforge.net",
    ):
        return None

    return f"{host}{path.lower()}"


def parse_flathub_appstream(raw_xml: bytes) -> list[FlathubApp]:
    """Parses Flathub AppStream XML (plain or gzip-compressed) into FlathubApp records."""
    data = gzip.decompress(raw_xml) if raw_xml[:2] == b"\x1f\x8b" else raw_xml
    root = ET.fromstring(data)
    apps: list[FlathubApp] = []

    for comp in root.findall("component"):
        if comp.get("type") not in _DESKTOP_COMPONENT_TYPES:
            continue

        id_el = comp.find("id")
        if id_el is None or not id_el.text:
            continue
        app_id = id_el.text.strip()
        if not app_id:
            continue

        version: str | None = None
        releases = comp.find("releases")
        if releases is not None:
            first_release = releases.find("release")
            if first_release is not None:
                ver = first_release.get("version")
                if ver:
                    version = ver.strip() or None

        urls: list[str] = []
        seen_urls: set[str] = set()
        for url_el in comp.findall("url"):
            if url_el.get("type") not in _MATCH_URL_TYPES or not url_el.text:
                continue
            normalized = normalize_url(url_el.text)
            if normalized and normalized not in seen_urls:
                seen_urls.add(normalized)
                urls.append(normalized)

        apps.append(FlathubApp(app_id=app_id, version=version, urls=tuple(urls)))

    return apps


def collect_target_urls(apps: Iterable[FlathubApp]) -> frozenset[str]:
    """Returns the set of normalized URLs referenced by Flathub apps."""
    return frozenset(url for app in apps for url in app.urls)


def load_flathub_appstream(
    appstream_path: Path | None = None,
    show_progress: bool = True,
) -> list[FlathubApp]:
    """Loads Flathub apps from a local AppStream file, downloading it if not supplied."""
    if appstream_path is None:
        appstream_path = download_file(
            url=FLATHUB_APPSTREAM_URL,
            dest_path=Path("flathub-appstream.xml.gz"),
            show_progress=show_progress,
            label="Downloading Flathub AppStream",
        )
    apps = parse_flathub_appstream(appstream_path.read_bytes())
    logger.info(f"Parsed {len(apps):,} desktop apps from Flathub AppStream")
    return apps


def match_flathub_apps(
    apps: Sequence[FlathubApp],
    url_projects: dict[str, set[str]],
    nix_projects: set[str],
) -> list[PackageRecord]:
    """Maps Flathub apps to Repology projects via unambiguous normalized URL matches."""
    records: list[PackageRecord] = []
    for app in apps:
        candidates: set[str] = set()
        for url in app.urls:
            candidates.update(url_projects.get(url, ()))

        if not candidates:
            continue

        # Prefer projects packaged in nixpkgs when multiple unrelated projects share a URL.
        nix_candidates = candidates & nix_projects
        chosen_pool = nix_candidates if nix_candidates else candidates
        if len(chosen_pool) != 1:
            continue

        effname = next(iter(chosen_pool))
        records.append(
            PackageRecord(
                repo=FLATHUB_REPO_NAME,
                package_name=app.app_id,
                effname=effname,
                version=app.version,
            )
        )

    logger.info(
        f"Matched {len(records):,}/{len(apps):,} Flathub apps to Repology projects"
    )
    return records
