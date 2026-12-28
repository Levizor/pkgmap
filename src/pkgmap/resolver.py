import sqlite3
from collections.abc import Sequence
from pathlib import Path

from pkgmap.db import DatabaseVariant, ensure_database
from pkgmap.schema import (
    PackageCategory,
    PackageResolution,
    Repository,
    nix_unversioned_like_pattern,
    normalize_nix_package_name,
)


def _parse_category(raw: str | None) -> PackageCategory | None:
    if not raw:
        return None
    try:
        return PackageCategory(raw)
    except ValueError:
        return None


DEFAULT_ALIASES: dict[str, str] = {
    "debian": "debian_12",
    "debian_stable": "debian_12",
    "ubuntu": "ubuntu_24_04",
    "ubuntu_lts": "ubuntu_24_04",
    "nix": "nix_unstable",
    "nixpkgs": "nix_unstable",
    "alpine": "alpine_3_20",
    "fedora": "fedora_rawhide",
    "arch": "arch",
    "archlinux": "arch",
    "void": "void_packages",
    "freebsd": "freebsd",
    "gentoo": "gentoo",
    "macports": "macports",
    "opensuse": "opensuse_tumbleweed",
}


def _find_repo_name_direct(conn: sqlite3.Connection, normalized: str) -> str | None:
    cursor = conn.cursor()

    # 1. Exact match in repositories
    cursor.execute("SELECT name FROM repositories WHERE name = ?", (normalized,))
    row = cursor.fetchone()
    if row:
        return str(row[0])

    # 2. Check repository_aliases table in the database
    cursor.execute(
        "SELECT target_repo FROM repository_aliases WHERE alias = ?", (normalized,)
    )
    row = cursor.fetchone()
    if row:
        return str(row[0])

    # 3. Check fallback DEFAULT_ALIASES if target exists in repositories
    if normalized in DEFAULT_ALIASES:
        fallback = DEFAULT_ALIASES[normalized]
        cursor.execute("SELECT name FROM repositories WHERE name = ?", (fallback,))
        row = cursor.fetchone()
        if row:
            return str(row[0])

    # 4. Prefix matching (e.g. 'debian' -> highest package_count debian_* repo)
    cursor.execute(
        "SELECT name FROM repositories WHERE name LIKE ? ORDER BY package_count DESC LIMIT 1",
        (f"{normalized}%",),
    )
    row = cursor.fetchone()
    if row:
        return str(row[0])

    # 5. Family matching (e.g. 'debuntu' or family name)
    cursor.execute(
        "SELECT name FROM repositories WHERE family = ? ORDER BY package_count DESC LIMIT 1",
        (normalized,),
    )
    row = cursor.fetchone()
    if row:
        return str(row[0])

    return None


def find_repo_name(
    conn: sqlite3.Connection,
    repo_input: str,
    fallback: bool = False,
) -> str | None:
    """Find the canonical repository slug in the database, or None if not found."""
    normalized = repo_input.strip().lower().replace("-", "_")

    direct_match = _find_repo_name_direct(conn, normalized)
    if direct_match:
        return direct_match

    if not fallback:
        return None

    # Progressive suffix stripping fallback (e.g. 'fedora_41' -> 'fedora', 'centos_stream_10' -> 'centos_stream')
    parts = normalized.split("_")
    for i in range(len(parts) - 1, 0, -1):
        prefix = "_".join(parts[:i])
        match = _find_repo_name_direct(conn, prefix)
        if match:
            return match

    return None


def resolve_repo_name(
    conn: sqlite3.Connection,
    repo_input: str,
    fallback: bool = False,
) -> str:
    """Resolve a user-supplied repository alias or name to its canonical slug."""
    return find_repo_name(conn, repo_input, fallback=fallback) or repo_input


def get_missing_repositories(
    repos: Sequence[str],
    db_path: Path | str | None = None,
    fallback: bool = False,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> list[str]:
    """Return any repository names from `repos` that cannot be resolved in the database."""
    if not repos:
        return []
    conn = sqlite3.connect(
        ensure_database(db_path, variant=variant, max_age_days=max_age_days)
    )
    try:
        return [r for r in repos if find_repo_name(conn, r, fallback=fallback) is None]
    finally:
        conn.close()


BATCH_CHUNK_SIZE = 500


def _rank_match(
    query_pkg: str, res: PackageResolution
) -> tuple[str, int, int, int, int, int, str]:
    lower_q = query_pkg.lower()
    lower_name = res.name.lower()
    return (
        res.repo,
        0 if lower_name == lower_q else 1,
        1 if lower_name.endswith(("-git", "-bin")) else 0,
        1 if "-unwrapped" in lower_name else 0,
        1 if ("." in res.name or "/" in res.name) else 0,
        len(res.name),
        res.name,
    )


def resolve_batch_all(
    packages: Sequence[str],
    from_repo: str | None = None,
    to_repo: str | None = None,
    db_path: Path | str | None = None,
    fallback: bool = False,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> dict[str, list[PackageResolution]]:
    """Resolve a batch of packages or projects, returning all matches for each package."""
    if not packages:
        return {}

    results: dict[str, list[PackageResolution]] = {pkg: [] for pkg in packages}
    unique_pkgs = list(dict.fromkeys(packages))
    conn = sqlite3.connect(
        ensure_database(db_path, variant=variant, max_age_days=max_age_days)
    )

    try:
        cursor = conn.cursor()
        src_repo = (
            resolve_repo_name(conn, from_repo, fallback=fallback) if from_repo else None
        )
        dst_repo = (
            resolve_repo_name(conn, to_repo, fallback=fallback) if to_repo else None
        )
        src_family: str | None = None
        if src_repo:
            cursor.execute(
                "SELECT family FROM repositories WHERE name = ?", (src_repo,)
            )
            fam_row = cursor.fetchone()
            src_family = str(fam_row[0]) if fam_row else None

        for i in range(0, len(unique_pkgs), BATCH_CHUNK_SIZE):
            chunk = unique_pkgs[i : i + BATCH_CHUNK_SIZE]
            lookup_to_inputs: dict[str, list[str]] = {}

            if src_repo:
                for pkg in chunk:
                    lookup_to_inputs.setdefault(pkg, []).append(pkg)
                    if src_family == "nix":
                        norm = normalize_nix_package_name(pkg)
                        if norm != pkg:
                            lookup_to_inputs.setdefault(norm, []).append(pkg)
                query_keys = list(lookup_to_inputs.keys())
                placeholders = ",".join("?" for _ in query_keys)
                sql = f"""
                SELECT src.package_name, dst.package_name, dst.version, dst_repo.name, dst_repo.family, pr.category
                FROM packages src
                JOIN projects pr ON src.project_id = pr.id
                JOIN repositories src_repo ON src.repo_id = src_repo.id
                JOIN packages dst ON src.project_id = dst.project_id
                JOIN repositories dst_repo ON dst.repo_id = dst_repo.id
                WHERE src_repo.name = ? AND src.package_name IN ({placeholders})
                """
                params: list[str] = [src_repo, *query_keys]
            else:
                placeholders = ",".join("?" for _ in chunk)
                sql = f"""
                SELECT pr.name, dst.package_name, dst.version, dst_repo.name, dst_repo.family, pr.category
                FROM projects pr
                JOIN packages dst ON pr.id = dst.project_id
                JOIN repositories dst_repo ON dst.repo_id = dst_repo.id
                WHERE pr.name IN ({placeholders})
                """
                params = list(chunk)

            if dst_repo:
                sql += " AND dst_repo.name = ?"
                params.append(dst_repo)

            sql += " ORDER BY 1, dst_repo.name, dst.package_name;"

            cursor.execute(sql, params)
            for row in cursor.fetchall():
                key = row[0]
                target_keys = (
                    lookup_to_inputs.get(key, [])
                    if src_repo
                    else ([key] if key in results else [])
                )
                if target_keys:
                    name = row[1]
                    repo_family = row[4]
                    if repo_family == "nix":
                        name = normalize_nix_package_name(name)
                    resolution = PackageResolution(
                        name=name,
                        version=row[2],
                        repo=row[3],
                        repo_family=repo_family,
                        category=_parse_category(row[5]),
                    )
                    for input_key in target_keys:
                        results[input_key].append(resolution)

            if src_repo and src_family == "nix":
                still_unmatched = [pkg for pkg in chunk if not results[pkg]]
                for pkg in still_unmatched:
                    norm = normalize_nix_package_name(pkg)
                    pattern = nix_unversioned_like_pattern(norm)
                    if pattern is None:
                        continue
                    like_sql = """
                    SELECT src.package_name, dst.package_name, dst.version, dst_repo.name, dst_repo.family, pr.category
                    FROM packages src
                    JOIN projects pr ON src.project_id = pr.id
                    JOIN repositories src_repo ON src.repo_id = src_repo.id
                    JOIN packages dst ON src.project_id = dst.project_id
                    JOIN repositories dst_repo ON dst.repo_id = dst_repo.id
                    WHERE src_repo.name = ? AND src.package_name LIKE ? ESCAPE '\\'
                    """
                    like_params: list[str] = [src_repo, pattern]
                    if dst_repo:
                        like_sql += " AND dst_repo.name = ?"
                        like_params.append(dst_repo)
                    like_sql += " ORDER BY 1, dst_repo.name, dst.package_name;"
                    cursor.execute(like_sql, like_params)
                    for row in cursor.fetchall():
                        if normalize_nix_package_name(row[0]) != norm:
                            continue
                        name = row[1]
                        repo_family = row[4]
                        if repo_family == "nix":
                            name = normalize_nix_package_name(name)
                        results[pkg].append(
                            PackageResolution(
                                name=name,
                                version=row[2],
                                repo=row[3],
                                repo_family=repo_family,
                                category=_parse_category(row[5]),
                            )
                        )

            if src_repo:
                unmatched = [pkg for pkg in chunk if not results[pkg]]
                if unmatched:
                    proj_to_pkgs: dict[str, list[str]] = {}
                    for pkg in unmatched:
                        proj_to_pkgs.setdefault(pkg, []).append(pkg)
                        norm = normalize_nix_package_name(pkg)
                        if norm != pkg:
                            proj_to_pkgs.setdefault(norm, []).append(pkg)

                    u_placeholders = ",".join("?" for _ in proj_to_pkgs)
                    fallback_sql = f"""
                    SELECT DISTINCT pr.name, dst.package_name, dst.version, dst_repo.name, dst_repo.family, pr.category
                    FROM projects pr
                    JOIN packages src ON pr.id = src.project_id
                    JOIN repositories src_repo ON src.repo_id = src_repo.id
                    JOIN packages dst ON pr.id = dst.project_id
                    JOIN repositories dst_repo ON dst.repo_id = dst_repo.id
                    WHERE src_repo.name = ? AND pr.name IN ({u_placeholders})
                    """
                    fallback_params: list[str] = [src_repo, *proj_to_pkgs.keys()]
                    if dst_repo:
                        fallback_sql += " AND dst_repo.name = ?"
                        fallback_params.append(dst_repo)
                    fallback_sql += " ORDER BY 1, dst_repo.name, dst.package_name;"

                    cursor.execute(fallback_sql, fallback_params)
                    for row in cursor.fetchall():
                        pr_name = row[0]
                        for input_key in proj_to_pkgs.get(pr_name, []):
                            if input_key in results:
                                name = row[1]
                                repo_family = row[4]
                                if repo_family == "nix":
                                    name = normalize_nix_package_name(name)
                                results[input_key].append(
                                    PackageResolution(
                                        name=name,
                                        version=row[2],
                                        repo=row[3],
                                        repo_family=repo_family,
                                        category=_parse_category(row[5]),
                                    )
                                )

        for pkg, matches in results.items():
            seen: set[tuple[str, str, str | None]] = set()
            deduped: list[PackageResolution] = []
            for m in matches:
                dedup_key = (m.repo, m.name, m.version)
                if dedup_key not in seen:
                    seen.add(dedup_key)
                    deduped.append(m)
            if len(deduped) > 1:
                deduped.sort(key=lambda r: _rank_match(pkg, r))
            results[pkg] = deduped

        return results

    finally:
        conn.close()


def resolve_batch(
    packages: Sequence[str],
    from_repo: str | None = None,
    to_repo: str | None = None,
    db_path: Path | str | None = None,
    fallback: bool = False,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> dict[str, PackageResolution | None]:
    """Resolve a batch of packages or projects, returning the first match for each package."""
    all_res = resolve_batch_all(
        packages,
        from_repo=from_repo,
        to_repo=to_repo,
        db_path=db_path,
        fallback=fallback,
        variant=variant,
        max_age_days=max_age_days,
    )
    return {pkg: matches[0] if matches else None for pkg, matches in all_res.items()}


def resolve_all(
    package: str,
    from_repo: str | None = None,
    to_repo: str | None = None,
    db_path: Path | str | None = None,
    fallback: bool = False,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> list[PackageResolution]:
    """Resolve all equivalent packages across target repository or all repositories."""
    return resolve_batch_all(
        [package],
        from_repo=from_repo,
        to_repo=to_repo,
        db_path=db_path,
        fallback=fallback,
        variant=variant,
        max_age_days=max_age_days,
    ).get(package, [])


def resolve(
    package: str,
    from_repo: str | None = None,
    to_repo: str | None = None,
    db_path: Path | str | None = None,
    fallback: bool = False,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> PackageResolution | None:
    """Resolve a package or project to its primary equivalent."""
    return resolve_batch(
        [package],
        from_repo=from_repo,
        to_repo=to_repo,
        db_path=db_path,
        fallback=fallback,
        variant=variant,
        max_age_days=max_age_days,
    ).get(package)


def resolve_project(
    effname: str,
    to_repo: str | None = None,
    db_path: Path | str | None = None,
    fallback: bool = False,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> list[PackageResolution]:
    """Resolve packages matching the canonical upstream project name."""
    return resolve_all(
        effname,
        from_repo=None,
        to_repo=to_repo,
        db_path=db_path,
        fallback=fallback,
        variant=variant,
        max_age_days=max_age_days,
    )


def list_repositories(
    db_path: Path | str | None = None,
    variant: DatabaseVariant | None = None,
    max_age_days: float | None = None,
) -> list[Repository]:
    """Return all repositories registered in the package database."""
    resolved_db = ensure_database(db_path, variant=variant, max_age_days=max_age_days)
    conn = sqlite3.connect(resolved_db)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT name, family, package_count, id FROM repositories ORDER BY name"
        )
        return [
            Repository(
                name=row[0],
                family=row[1],
                package_count=row[2],
                id=row[3],
            )
            for row in cursor.fetchall()
        ]
    finally:
        conn.close()
