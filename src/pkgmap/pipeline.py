import io
import json
import logging
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import zstandard as zstd

from pkgmap.consumer import SQLiteConsumer, build_core_database
from pkgmap.downloader import download_file
from pkgmap.flathub import (
    FLATHUB_REPO_FAMILY,
    FLATHUB_REPO_NAME,
    FlathubApp,
    collect_target_urls,
    load_flathub_appstream,
    match_flathub_apps,
    normalize_url,
)
from pkgmap.logger import setup_logger
from pkgmap.schema import (
    PackageCategory,
    PackageRecord,
    ProjectCategoryMap,
    RepoFamilyMap,
    RepologyPackageRow,
)

REPOLOGY_LATEST_DUMP_URL = (
    "https://dumps.repology.org/repology-database-dump-latest.sql.zst"
)

EFFNAME_PREFIX_CATEGORIES: dict[str, PackageCategory] = {
    "fonts": PackageCategory.FONT,
    "python": PackageCategory.PYTHON,
    "rust": PackageCategory.RUST,
    "haskell": PackageCategory.HASKELL,
    "perl": PackageCategory.PERL,
    "ruby": PackageCategory.RUBY,
    "go": PackageCategory.GO,
    "node": PackageCategory.NODE,
    "php": PackageCategory.PHP,
    "java": PackageCategory.JAVA,
    "lua": PackageCategory.LUA,
    "r": PackageCategory.R,
    "ocaml": PackageCategory.OCAML,
    "lisp": PackageCategory.LISP,
    "scheme": PackageCategory.SCHEME,
    "chicken": PackageCategory.SCHEME,
    "emacs": PackageCategory.EMACS,
    "vim": PackageCategory.VIM,
    "texlive": PackageCategory.TEX,
    "typst": PackageCategory.TYPST,
    "vscode": PackageCategory.VSCODE,
    "android": PackageCategory.ANDROID,
    "gnome": PackageCategory.GNOME,
    "coq": PackageCategory.COQ,
    "octave": PackageCategory.OCTAVE,
}

FONT_CATEGORIES: frozenset[str] = frozenset(
    {
        "applications/fonts",
        "contrib/fonts",
        "cross/fonts",
        "data:font",
        "desktop.font",
        "extra/font",
        "font",
        "fonts",
        "fonts/adobe-fonts",
        "lohit-fonts",
        "media-fonts",
        "mplus-outline-fonts",
        "multiverse/fonts",
        "nerd-fonts",
        "non-free/fonts",
        "openlilylib-fonts",
        "pty/fonts",
        "system/fonts",
        "system/fonts/open type",
        "system/fonts/true type",
        "system/fonts/type1",
        "system/fonts/x11 bitmap",
        "system/x11/fonts",
        "universe/fonts",
        "x11-fonts",
        "x11_fonts",
        "xorg.fonts",
    }
)

NOISE_CATEGORIES: frozenset[str] = frozenset(
    {
        "unspecified",
        "misc",
        "universe/misc",
        "multiverse/misc",
        "contrib/misc",
        "system",
        "aux",
        "main",
        "extra",
        "x11",
        "user interface/x",
        "base/x11",
        "system/x11",
        "desktop",
        "other",
        "unknown",
        "debug",
        "multiverse",
        "universe",
        "contrib",
        "non-free",
        "community",
    }
)

NON_FONT_TOOL_CATEGORIES: frozenset[str] = frozenset(
    {
        "devel",
        "lib",
        "libs",
        "library",
        "libraries",
        "libdevel",
        "app:console",
        "app:gui",
    }
)

NON_FONT_TOOL_PREFIXES: tuple[str, ...] = (
    "dev-",
    "development",
    "programming",
)


def classify_effname_prefix(effname: str) -> PackageCategory | None:
    """Return a PackageCategory if effname has a recognized ecosystem prefix."""
    if ":" not in effname:
        return None
    prefix = effname.split(":", 1)[0].lower()
    return EFFNAME_PREFIX_CATEGORIES.get(prefix)


def classify_project_category(
    effname: str,
    raw_categories: Iterable[str] = (),
) -> PackageCategory | None:
    """Classify a project from its effname prefix and raw Repology categories."""
    prefix_cat = classify_effname_prefix(effname)
    if prefix_cat is not None:
        return prefix_cat

    normalized = {c.strip().lower() for c in raw_categories if c}
    if not normalized:
        return None

    font_matches = normalized & FONT_CATEGORIES
    if not font_matches:
        return None

    if normalized & NON_FONT_TOOL_CATEGORIES:
        return None
    if any(cat.startswith(NON_FONT_TOOL_PREFIXES) for cat in normalized):
        return None

    other_meaningful = normalized - FONT_CATEGORIES - NOISE_CATEGORIES
    if len(font_matches) > len(other_meaningful):
        return PackageCategory.FONT

    return None


logger = setup_logger("pkgmap-pipeline", logging.DEBUG, file=True)

OutputConsumer = Callable[..., None]


def fetch_latest_database_dump_link(
    url: str = REPOLOGY_LATEST_DUMP_URL,
) -> tuple[str, str]:
    """Inspect latest dump URL and return (url, date) based on HTTP Last-Modified header."""
    req = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "pkgmap/0.1.0 (https://github.com/Levizor/pkgmap)"},
    )
    with urllib.request.urlopen(req) as resp:
        last_modified = resp.headers.get("Last-Modified")
        if last_modified:
            dump_date = parsedate_to_datetime(last_modified).strftime("%Y-%m-%d")
        else:
            dump_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    logger.info(f"Targeting latest dump from {dump_date}: {url}")
    return url, dump_date


def download_dump_file(
    dump_link: str | None = None,
    dest_dir: Path | None = None,
    show_progress: bool = True,
) -> tuple[Path, str]:
    """Download the Repology dump file and return (dump_path, dump_date)."""
    if not dump_link:
        dump_link, dump_date = fetch_latest_database_dump_link()
    else:
        match = re.search(r"(\d{4}-\d{2}-\d{2})", dump_link)
        dump_date = (
            match.group(1) if match else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        )

    target_dir = dest_dir or Path.cwd()
    parsed_path = urllib.parse.urlparse(dump_link).path
    filename = Path(urllib.parse.unquote(parsed_path)).name or "repology_dump.sql.zst"
    dest_path = target_dir / filename

    dump_path = download_file(
        url=dump_link,
        dest_path=dest_path,
        show_progress=show_progress,
        label="Downloading Repology dump",
    )
    return dump_path, dump_date


def stream_dump_lines(dump: Path) -> Iterator[str]:
    """Stream lines from a dump file (.sql.zst or plain .sql)."""
    if str(dump).endswith(".zst"):
        dctx = zstd.ZstdDecompressor()
        with open(dump, "rb") as fh:
            with dctx.stream_reader(fh) as reader:
                text_stream = io.TextIOWrapper(
                    reader, encoding="utf-8", errors="replace"
                )
                for line in text_stream:
                    yield line
    else:
        with open(dump, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                yield line


def _parse_package_row(columns: list[str], line: str) -> RepologyPackageRow | None:
    parts = line.rstrip("\r\n").split("\t")
    row = dict(zip(columns, parts, strict=False))

    repo = row.get("repo", "")
    visiblename = row.get("visiblename", "")
    effname = row.get("effname", "")
    if not repo or not visiblename or not effname:
        return None

    return RepologyPackageRow(
        repo=repo,
        family=row.get("family", ""),
        visiblename=visiblename,
        effname=effname,
        srcname=None if row.get("srcname") in (None, r"\N") else row.get("srcname"),
        version=None if row.get("version") in (None, r"\N") else row.get("version"),
        category=None if row.get("category") in (None, r"\N") else row.get("category"),
        subrepo=None if row.get("subrepo") in (None, r"\N") else row.get("subrepo"),
        origversion=None
        if row.get("origversion") in (None, r"\N")
        else row.get("origversion"),
        flags=int(row["flags"]) if row.get("flags", "").isdigit() else 0,
        shadow=row.get("shadow") in ("t", "true", "1"),
    )


def parse_repology_records(lines: Iterable[str]) -> Iterator[RepologyPackageRow]:
    """Parse tab-separated package rows from PostgreSQL COPY stream."""
    in_packages = False
    columns: list[str] = []

    for line in lines:
        if line.startswith("COPY "):
            table_part = line[5 : line.find("(")].strip()
            table_name = table_part.split(".")[-1]
            if table_name == "packages":
                in_packages = True
                col_str = line[line.find("(") + 1 : line.rfind(")")]
                columns = [c.strip().strip('"') for c in col_str.split(",")]
                continue

        if in_packages:
            if line.startswith(r"\.") or line.startswith("\\."):
                in_packages = False
                continue

            parsed = _parse_package_row(columns, line)
            if parsed is not None:
                yield parsed


# Repology LinkType enum values for upstream homepage and upstream repository.
_UPSTREAM_LINK_TYPES = frozenset({0, 2})


class RepologyUrlIndex:
    """Indexes Repology projects referencing an allowlist of normalized upstream URLs."""

    def __init__(self, target_urls: Iterable[str]) -> None:
        self.target_urls = frozenset(target_urls)
        self._link_id_to_url: dict[int, str] = {}
        self.url_projects: dict[str, set[str]] = {}
        self.nix_projects: set[str] = set()

    def record_link(self, link_id_raw: str, url_raw: str) -> None:
        normalized = normalize_url(url_raw)
        if normalized not in self.target_urls:
            return
        if link_id_raw.isdigit():
            self._link_id_to_url[int(link_id_raw)] = normalized

    def record_package_links(
        self, effname: str, family: str, links_raw: str | None
    ) -> None:
        if family == "nix":
            self.nix_projects.add(effname)
        if not self._link_id_to_url or not links_raw or links_raw == r"\N":
            return
        try:
            entries = json.loads(links_raw)
        except json.JSONDecodeError:
            return
        if not isinstance(entries, list):
            return
        for entry in entries:
            if not isinstance(entry, list) or len(entry) < 2:
                continue
            link_type, link_id = entry[0], entry[1]
            if link_type not in _UPSTREAM_LINK_TYPES or not isinstance(link_id, int):
                continue
            url = self._link_id_to_url.get(link_id)
            if url is not None:
                self.url_projects.setdefault(url, set()).add(effname)


def parse_repology_dump(
    lines: Iterable[str],
    project_categories: ProjectCategoryMap,
    url_index: RepologyUrlIndex | None = None,
) -> Iterator[RepologyPackageRow]:
    """Stream package rows while populating project_categories and optional url_index."""
    section: str | None = None
    columns: list[str] = []
    raw_categories: dict[str, set[str]] = {}
    cat_idx = 0
    eff_idx = 1
    link_id_idx = 0
    link_url_idx = 1
    pkg_links_idx = -1

    for line in lines:
        if line.startswith("COPY "):
            table_part = line[5 : line.find("(")].strip()
            table_name = table_part.split(".")[-1]
            if table_name in ("category_metapackages", "links", "packages"):
                if table_name == "links" and url_index is None:
                    section = None
                    continue
                section = table_name
                col_str = line[line.find("(") + 1 : line.rfind(")")]
                columns = [c.strip().strip('"') for c in col_str.split(",")]
                if table_name == "category_metapackages":
                    cat_idx = columns.index("category") if "category" in columns else 0
                    eff_idx = columns.index("effname") if "effname" in columns else 1
                elif table_name == "links":
                    link_id_idx = columns.index("id") if "id" in columns else 0
                    link_url_idx = columns.index("url") if "url" in columns else 1
                elif table_name == "packages":
                    pkg_links_idx = columns.index("links") if "links" in columns else -1
                continue

        if section == "category_metapackages":
            if line.startswith(r"\.") or line.startswith("\\."):
                for effname, cats in raw_categories.items():
                    classified = classify_project_category(effname, cats)
                    if classified is not None:
                        project_categories[effname] = classified
                raw_categories.clear()
                section = None
                continue

            parts = line.rstrip("\r\n").split("\t")
            if len(parts) > max(cat_idx, eff_idx):
                raw_categories.setdefault(parts[eff_idx], set()).add(parts[cat_idx])
            continue

        if section == "links":
            if line.startswith(r"\.") or line.startswith("\\."):
                section = None
                continue
            if url_index is not None:
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) > max(link_id_idx, link_url_idx):
                    url_index.record_link(parts[link_id_idx], parts[link_url_idx])
            continue

        if section == "packages":
            if line.startswith(r"\.") or line.startswith("\\."):
                section = None
                continue

            parsed = _parse_package_row(columns, line)
            if parsed is not None:
                if url_index is not None and not parsed.shadow:
                    raw_links = None
                    if pkg_links_idx >= 0:
                        parts = line.rstrip("\r\n").split("\t")
                        if pkg_links_idx < len(parts):
                            raw_links = parts[pkg_links_idx]
                    url_index.record_package_links(
                        parsed.effname, parsed.family, raw_links
                    )
                if parsed.effname not in project_categories:
                    prefix_cat = classify_effname_prefix(parsed.effname)
                    if prefix_cat is not None:
                        project_categories[parsed.effname] = prefix_cat
                yield parsed


def do_fn(
    records: Iterable[RepologyPackageRow], repo_families: RepoFamilyMap
) -> Iterator[PackageRecord]:
    for row in records:
        if row.shadow:
            continue
        repo_families[row.repo] = row.family
        yield row.to_package_record()


def run_pipeline(
    dump: Path,
    consumer: OutputConsumer,
    *,
    flathub_apps: list[FlathubApp] | None = None,
    flathub_appstream: Path | None = None,
    include_flathub: bool = False,
) -> None:
    if flathub_apps is None and (include_flathub or flathub_appstream is not None):
        flathub_apps = load_flathub_appstream(flathub_appstream)

    url_index = (
        RepologyUrlIndex(collect_target_urls(flathub_apps)) if flathub_apps else None
    )
    lines = stream_dump_lines(dump)
    project_categories: ProjectCategoryMap = {}
    raw_records = parse_repology_dump(lines, project_categories, url_index=url_index)
    repo_families: RepoFamilyMap = {}
    repology_packages = do_fn(raw_records, repo_families)

    def _combined_records() -> Iterator[PackageRecord]:
        yield from repology_packages
        if flathub_apps and url_index is not None:
            matched = match_flathub_apps(
                flathub_apps, url_index.url_projects, url_index.nix_projects
            )
            if matched:
                repo_families[FLATHUB_REPO_NAME] = FLATHUB_REPO_FAMILY
                yield from matched

    consumer(_combined_records(), repo_families, project_categories)


def set_github_output(**kwargs: str) -> None:
    """Append key-value pairs to GITHUB_OUTPUT environment file if present."""
    gh_output = os.environ.get("GITHUB_OUTPUT")
    if not gh_output:
        return
    with open(gh_output, "a", encoding="utf-8") as f:
        for key, value in kwargs.items():
            f.write(f"{key}={value}\n")


def generate_release_notes(
    dump_date: str,
    total_packages: int,
    total_repos: int,
    output_path: Path,
    core_packages: int | None = None,
    core_repos: int | None = None,
) -> str:
    """Generate compact markdown release notes for GitHub Releases."""
    core_info = (
        f" · Core: {core_packages:,} packages ({core_repos} repositories)"
        if core_packages is not None and core_repos is not None
        else ""
    )
    content = (
        f"> **{dump_date} snapshot**: {total_packages:,} packages · {total_repos} repositories"
        f"{core_info}"
        f" · Sourced from [Repology](https://repology.org) ([CC-BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/))\n"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    logger.info(f"Generated release notes at {output_path}")
    return content


def main(
    dump_file: Path | None = None,
    dump_link: str | None = None,
    output_file: Path = Path("pkgmap.db"),
    core_output_file: Path | None = None,
    repos_config: Path | None = None,
    batch_size: int = 50_000,
    release_notes: Path | None = None,
    dump_date: str | None = None,
) -> SQLiteConsumer:
    logger.debug(
        f"input arguments: {
            dict(
                {
                    'dump_file': dump_file,
                    'dump_link': dump_link,
                    'output_file': output_file,
                    'core_output_file': core_output_file,
                }
            )
        }"
    )

    if not dump_file:
        dump_file, detected_date = download_dump_file(dump_link=dump_link)
        if not dump_date:
            dump_date = detected_date
    elif not dump_date:
        match = re.search(r"(\d{4}-\d{2}-\d{2})", dump_file.name)
        dump_date = (
            match.group(1) if match else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        )

    if not dump_file.exists():
        raise FileNotFoundError(f"Dump file does not exist: {dump_file}")

    logger.info("Starting the pipeline!")
    consumer = SQLiteConsumer(output_file, batch_size, repos_config=repos_config)
    run_pipeline(dump_file, consumer, include_flathub=True)

    core_packages: int | None = None
    core_repos: int | None = None
    if core_output_file:
        core_packages, core_repos = build_core_database(
            full_db_path=output_file,
            core_db_path=core_output_file,
            config_path=repos_config,
        )

    logger.info("Finished!")

    if release_notes:
        generate_release_notes(
            dump_date=dump_date,
            total_packages=consumer.total_records,
            total_repos=len(consumer.repo_ids),
            output_path=release_notes,
            core_packages=core_packages,
            core_repos=core_repos,
        )

    outputs = {
        "packages": str(consumer.total_records),
        "repos": str(len(consumer.repo_ids)),
        "date": dump_date,
        "tag": f"db-{dump_date}",
    }
    if core_packages is not None and core_repos is not None:
        outputs["core_packages"] = str(core_packages)
        outputs["core_repos"] = str(core_repos)

    set_github_output(**outputs)

    return consumer


if __name__ == "__main__":
    main()
