import sqlite3
from pathlib import Path

import pytest

from pkgmap.resolver import (
    list_repositories,
    resolve,
    resolve_all,
    resolve_batch,
    resolve_batch_all,
    resolve_project,
    resolve_repo_name,
)
from pkgmap.schema import PackageCategory


@pytest.fixture
def mock_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "test_package_map.sqlite"
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.executescript("""
    CREATE TABLE projects (
        id INTEGER PRIMARY KEY,
        name TEXT UNIQUE NOT NULL,
        category TEXT
    );

    CREATE TABLE repositories (
        id INTEGER PRIMARY KEY,
        name TEXT UNIQUE NOT NULL,
        family TEXT NOT NULL,
        package_count INTEGER DEFAULT 0
    );

    CREATE TABLE repository_aliases (
        alias TEXT PRIMARY KEY,
        target_repo TEXT NOT NULL REFERENCES repositories(name)
    );

    CREATE TABLE packages (
        project_id INTEGER NOT NULL REFERENCES projects(id),
        repo_id INTEGER NOT NULL REFERENCES repositories(id),
        package_name TEXT NOT NULL,
        version TEXT,
        PRIMARY KEY (project_id, repo_id, package_name)
    ) WITHOUT ROWID;

    CREATE INDEX idx_package_name ON packages (package_name);

    INSERT INTO projects (id, name, category) VALUES
        (1, 'bat', NULL),
        (2, 'ripgrep', NULL),
        (3, 'emacs-magit', 'emacs'),
        (4, 'typst', NULL),
        (5, 'haskell:typst', 'haskell'),
        (6, 'fonts:roboto', 'font');

    INSERT INTO repositories (id, name, family, package_count) VALUES
        (1, 'debian_12', 'debian', 100),
        (2, 'arch', 'arch', 90),
        (3, 'nix_unstable', 'nix', 150),
        (4, 'fedora_rawhide', 'fedora', 80);

    INSERT INTO repository_aliases (alias, target_repo) VALUES
        ('deb', 'debian_12');

    INSERT INTO packages (project_id, repo_id, package_name, version) VALUES
        (1, 1, 'batcat', '0.24.0'),
        (1, 2, 'bat', '0.24.0'),
        (1, 3, 'bat', '0.24.0'),
        (2, 1, 'ripgrep', '14.1.0'),
        (2, 2, 'ripgrep', '14.1.0'),
        (3, 3, 'emacsPackages.magit', '4.0.0'),
        (4, 2, 'typst', '0.15.1'),
        (5, 2, 'haskell-typst', '0.12'),
        (4, 3, 'typst', '0.15.1'),
        (5, 3, 'haskellPackages.typst', '0.12'),
        (6, 3, 'roboto', '3.016');
    """)
    conn.commit()
    conn.close()
    return db_path


def test_resolve_repo_name(mock_db: Path) -> None:
    conn = sqlite3.connect(mock_db)
    try:
        assert resolve_repo_name(conn, "debian") == "debian_12"
        assert resolve_repo_name(conn, "deb") == "debian_12"
        assert resolve_repo_name(conn, "arch") == "arch"
        assert resolve_repo_name(conn, "nixpkgs") == "nix_unstable"
        assert resolve_repo_name(conn, "fedora") == "fedora_rawhide"
        assert resolve_repo_name(conn, "debian_12") == "debian_12"
        # Strict by default: unlisted versioned repo is not found
        assert resolve_repo_name(conn, "fedora_41") == "fedora_41"
        assert resolve_repo_name(conn, "debian_11") == "debian_11"
        # Opt-in fallback
        assert resolve_repo_name(conn, "fedora_41", fallback=True) == "fedora_rawhide"
        assert resolve_repo_name(conn, "fedora-41", fallback=True) == "fedora_rawhide"
        assert resolve_repo_name(conn, "debian_11", fallback=True) == "debian_12"
        assert resolve_repo_name(conn, "unknown_repo", fallback=True) == "unknown_repo"
    finally:
        conn.close()


def test_resolve_package_version_fallback(mock_db: Path) -> None:
    # Strict by default: debian_11 is not in mock_db
    strict_res = resolve(
        "batcat", from_repo="debian_11", to_repo="arch", db_path=mock_db
    )
    assert strict_res is None

    # Opt-in fallback enabled
    res = resolve(
        "batcat",
        from_repo="debian_11",
        to_repo="arch",
        db_path=mock_db,
        fallback=True,
    )
    assert res is not None
    assert res.name == "bat"
    assert res.version == "0.24.0"
    assert res.repo == "arch"


def test_resolve_package(mock_db: Path) -> None:
    # batcat in debian -> bat in arch
    res = resolve("batcat", from_repo="debian", to_repo="arch", db_path=mock_db)
    assert res is not None
    assert res.name == "bat"
    assert res.version == "0.24.0"
    assert res.repo == "arch"
    assert res.repo_family == "arch"


def test_resolve_nix_package_name(mock_db: Path) -> None:
    res = resolve_project("emacs-magit", to_repo="nixpkgs", db_path=mock_db)
    assert len(res) == 1
    assert res[0].name == "emacsPackages.magit"
    assert res[0].repo_family == "nix"


def test_resolve_nix_typst_exact_match(mock_db: Path) -> None:
    # Exact top-level match: typst -> typst (NOT haskell-typst)
    res_top = resolve("typst", from_repo="nixpkgs", to_repo="arch", db_path=mock_db)
    assert res_top is not None
    assert res_top.name == "typst"
    assert res_top.version == "0.15.1"

    # Exact namespaced match: haskellPackages.typst -> haskell-typst
    res_haskell = resolve(
        "haskellPackages.typst",
        from_repo="nixpkgs",
        to_repo="arch",
        db_path=mock_db,
    )
    assert res_haskell is not None
    assert res_haskell.name == "haskell-typst"
    assert res_haskell.version == "0.12"
    assert res_haskell.category is PackageCategory.HASKELL

    # Reverse resolution from Arch to Nixpkgs
    res_arch_to_nix = resolve(
        "typst", from_repo="arch", to_repo="nixpkgs", db_path=mock_db
    )
    assert res_arch_to_nix is not None
    assert res_arch_to_nix.name == "typst"

    res_haskell_to_nix = resolve(
        "haskell-typst", from_repo="arch", to_repo="nixpkgs", db_path=mock_db
    )
    assert res_haskell_to_nix is not None
    assert res_haskell_to_nix.name == "haskellPackages.typst"


def test_resolve_not_found(mock_db: Path) -> None:
    res = resolve("nonexistent", from_repo="debian", to_repo="arch", db_path=mock_db)
    assert res is None

    res_all = resolve_all(
        "nonexistent", from_repo="debian", to_repo="arch", db_path=mock_db
    )
    assert res_all == []


def test_resolve_project(mock_db: Path) -> None:
    res = resolve_project("bat", to_repo="debian", db_path=mock_db)
    assert len(res) == 1
    assert res[0].name == "batcat"
    assert res[0].version == "0.24.0"


def test_resolve_all_across_all_repos(mock_db: Path) -> None:
    res = resolve_all("batcat", from_repo="debian", to_repo=None, db_path=mock_db)
    assert len(res) == 3
    repo_names = [r.repo for r in res]
    assert repo_names == ["arch", "debian_12", "nix_unstable"]


def test_resolve_project_across_all_repos(mock_db: Path) -> None:
    res = resolve_project("bat", to_repo=None, db_path=mock_db)
    assert len(res) == 3
    repo_names = [r.repo for r in res]
    assert repo_names == ["arch", "debian_12", "nix_unstable"]


def test_resolve_without_repos(mock_db: Path) -> None:
    res = resolve("bat", db_path=mock_db)
    assert res is not None
    assert res.name == "bat"
    assert res.repo == "arch"


def test_list_repositories(mock_db: Path) -> None:
    repos = list_repositories(db_path=mock_db)
    repo_names = [r.name for r in repos]
    assert "debian_12" in repo_names
    assert "arch" in repo_names
    assert "nix_unstable" in repo_names
    assert "fedora_rawhide" in repo_names
    assert len(repos) == 4


def test_resolve_batch_single_match(mock_db: Path) -> None:
    res = resolve_batch(
        ["batcat", "ripgrep", "nonexistent"],
        from_repo="debian",
        to_repo="arch",
        db_path=mock_db,
    )
    assert len(res) == 3
    assert res["batcat"] is not None
    assert res["batcat"].name == "bat"
    assert res["ripgrep"] is not None
    assert res["ripgrep"].name == "ripgrep"
    assert res["nonexistent"] is None


def test_resolve_batch_all_matches(mock_db: Path) -> None:
    res = resolve_batch_all(
        ["batcat", "nonexistent"],
        from_repo="debian",
        to_repo=None,
        db_path=mock_db,
    )
    assert len(res) == 2
    assert len(res["batcat"]) == 3
    assert [r.repo for r in res["batcat"]] == ["arch", "debian_12", "nix_unstable"]
    assert res["nonexistent"] == []


def test_resolve_batch_projects(mock_db: Path) -> None:
    res = resolve_batch(
        ["bat", "emacs-magit"],
        to_repo="nixpkgs",
        db_path=mock_db,
    )
    assert len(res) == 2
    assert res["bat"] is not None
    assert res["bat"].name == "bat"
    assert res["emacs-magit"] is not None
    assert res["emacs-magit"].name == "emacsPackages.magit"


def test_resolve_batch_empty(mock_db: Path) -> None:
    res = resolve_batch([], db_path=mock_db)
    assert res == {}


def test_resolve_fallback_to_source_project_name_and_ranking(tmp_path: Path) -> None:
    db_path = tmp_path / "gcc_test.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
    CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT UNIQUE, category TEXT);
    CREATE TABLE repositories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, family TEXT, package_count INTEGER);
    CREATE TABLE repository_aliases (alias TEXT PRIMARY KEY, target_repo TEXT);
    CREATE TABLE packages (project_id INTEGER, repo_id INTEGER, package_name TEXT, version TEXT, PRIMARY KEY (project_id, repo_id, package_name)) WITHOUT ROWID;
    CREATE INDEX idx_package_name ON packages (package_name);

    INSERT INTO projects VALUES (1, 'gcc-wrapper', NULL), (2, 'gcc', NULL);
    INSERT INTO repositories VALUES (1, 'nix_unstable', 'nix', 100), (2, 'gnuguix', 'gnuguix', 100);
    INSERT INTO packages VALUES
        (1, 1, 'gcc', '15.2.0'),
        (2, 1, 'gcc-unwrapped', '15.2.0'),
        (2, 2, 'gcc-bootstrap', '15.2.0'),
        (2, 2, 'gcc', '15.2.0');
    """)
    conn.commit()
    conn.close()

    res = resolve("gcc", from_repo="nix_unstable", to_repo="gnuguix", db_path=db_path)
    assert res is not None
    assert res.name == "gcc"
    assert res.version == "15.2.0"

    # Resolving from gnuguix to nix should resolve to 'gcc' instead of 'gcc-unwrapped'
    res_to_nix = resolve(
        "gcc", from_repo="gnuguix", to_repo="nix_unstable", db_path=db_path
    )
    assert res_to_nix is not None
    assert res_to_nix.name == "gcc"


def test_resolve_font_category(mock_db: Path) -> None:
    res = resolve("roboto", from_repo="nixpkgs", to_repo="nixpkgs", db_path=mock_db)
    assert res is not None
    assert res.name == "roboto"
    assert res.category is PackageCategory.FONT

    res_bat = resolve("bat", from_repo="nixpkgs", to_repo="arch", db_path=mock_db)
    assert res_bat is not None
    assert res_bat.category is None


def test_resolve_nix_unwrapped_packages(tmp_path: Path) -> None:
    db_path = tmp_path / "nix_unwrap_test.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
    CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT UNIQUE, category TEXT);
    CREATE TABLE repositories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, family TEXT, package_count INTEGER);
    CREATE TABLE repository_aliases (alias TEXT PRIMARY KEY, target_repo TEXT);
    CREATE TABLE packages (project_id INTEGER, repo_id INTEGER, package_name TEXT, version TEXT, PRIMARY KEY (project_id, repo_id, package_name)) WITHOUT ROWID;
    CREATE INDEX idx_package_name ON packages (package_name);

    INSERT INTO projects VALUES (1, 'kakoune', NULL), (2, 'firefox', NULL);
    INSERT INTO repositories VALUES (1, 'debian_12', 'debian', 100), (2, 'nix_unstable', 'nix', 100);
    INSERT INTO repository_aliases VALUES ('nix', 'nix_unstable'), ('debian', 'debian_12');
    INSERT INTO packages VALUES
        (1, 1, 'kakoune', '2026.05.21'),
        (1, 2, 'kakoune-unwrapped', '2026.05.21'),
        (2, 1, 'firefox', '133.0.3'),
        (2, 2, 'firefox', '133.0.3'),
        (2, 2, 'firefox-unwrapped', '133.0.3');
    """)
    conn.commit()
    conn.close()

    # 1. kakoune only has kakoune-unwrapped in nix -> resolves to 'kakoune'
    res_kak = resolve("kakoune", from_repo="debian", to_repo="nix", db_path=db_path)
    assert res_kak is not None
    assert res_kak.name == "kakoune"

    # 2. Querying kakoune-unwrapped from nix to debian resolves to debian's 'kakoune'
    res_from_nix = resolve(
        "kakoune-unwrapped", from_repo="nix", to_repo="debian", db_path=db_path
    )
    assert res_from_nix is not None
    assert res_from_nix.name == "kakoune"

    # 3. firefox has both wrapped and unwrapped -> resolves to 'firefox' and dedupes
    all_res = resolve_all("firefox", from_repo="debian", to_repo="nix", db_path=db_path)
    assert len(all_res) == 1
    assert all_res[0].name == "firefox"


def test_resolve_nix_versioned_package_sets(tmp_path: Path) -> None:
    db_path = tmp_path / "nix_py_sets.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
    CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT UNIQUE, category TEXT);
    CREATE TABLE repositories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, family TEXT, package_count INTEGER);
    CREATE TABLE repository_aliases (alias TEXT PRIMARY KEY, target_repo TEXT);
    CREATE TABLE packages (project_id INTEGER, repo_id INTEGER, package_name TEXT, version TEXT, PRIMARY KEY (project_id, repo_id, package_name)) WITHOUT ROWID;
    CREATE INDEX idx_package_name ON packages (package_name);

    INSERT INTO projects VALUES
        (1, 'qtile', NULL),
        (2, 'qtile-extras', NULL),
        (3, 'top-qtile', NULL),
        (4, 'lua-lpeg', 'lua'),
        (5, 'qtile-norm', NULL);
    INSERT INTO repositories VALUES
        (1, 'arch', 'arch', 100),
        (2, 'nix_unstable', 'nix', 100);
    INSERT INTO repository_aliases VALUES ('nixpkgs', 'nix_unstable');
    INSERT INTO packages VALUES
        (1, 1, 'qtile', '0.37.1'),
        (1, 2, 'python313Packages.qtile', '0.37.1'),
        (1, 2, 'python314Packages.qtile', '0.37.1'),
        (2, 1, 'qtile-extras', '0.37.1'),
        (2, 2, 'python313Packages.qtile-extras', '0.37.1'),
        (3, 1, 'top-qtile', '0.25.0'),
        (3, 2, 'top-qtile', '0.25.0'),
        (3, 2, 'python314Packages.top-qtile', '0.25.0'),
        (4, 1, 'lua51-lpeg', '1.1.0'),
        (4, 2, 'lua51Packages.lpeg', '1.1.0'),
        (5, 1, 'qtile-norm', '0.37.1'),
        (5, 2, 'python3Packages.qtile-norm', '0.37.1');
    """)
    conn.commit()
    conn.close()

    # Forward resolution collapses 313/314 duplicates into a single unversioned alias
    qtile_all = resolve_all(
        "qtile", from_repo="arch", to_repo="nixpkgs", db_path=db_path
    )
    assert [r.name for r in qtile_all] == ["python3Packages.qtile"]

    # Top-level attr still outranks nested package-set attr
    top_res = resolve("top-qtile", from_repo="arch", to_repo="nixpkgs", db_path=db_path)
    assert top_res is not None
    assert top_res.name == "top-qtile"

    # Reverse lookups against a normalized DB accept versioned and unversioned names
    for attr in (
        "python314Packages.qtile-norm",
        "python313Packages.qtile-norm",
        "python3Packages.qtile-norm",
    ):
        rev = resolve(attr, from_repo="nixpkgs", to_repo="arch", db_path=db_path)
        assert rev is not None
        assert rev.name == "qtile-norm"

    # Reverse lookup against a legacy DB matches exact package only (not qtile-extras)
    legacy_rev = resolve(
        "python3Packages.qtile", from_repo="nixpkgs", to_repo="arch", db_path=db_path
    )
    assert legacy_rev is not None
    assert legacy_rev.name == "qtile"

    # Incompatible Lua package sets remain versioned
    lua_res = resolve(
        "lua51-lpeg", from_repo="arch", to_repo="nixpkgs", db_path=db_path
    )
    assert lua_res is not None
    assert lua_res.name == "lua51Packages.lpeg"
