from pkgmap.schema import (
    PackageRecord,
    RepologyPackageRow,
    Repository,
    normalize_nix_package_name,
)


def test_repository_model() -> None:
    repo = Repository(name="debian_12", family="debian", package_count=42)
    assert repo.name == "debian_12"
    assert repo.family == "debian"
    assert repo.package_count == 42


def test_package_record_model() -> None:
    pkg = PackageRecord(
        repo="debian_12",
        package_name="batcat",
        effname="bat",
        version="0.24.0",
    )
    assert pkg.repo == "debian_12"
    assert pkg.package_name == "batcat"
    assert pkg.effname == "bat"
    assert pkg.version == "0.24.0"


def test_repology_row_conversion_to_package_record() -> None:
    row = RepologyPackageRow(
        repo="nix_unstable",
        family="nix",
        visiblename="bat",
        effname="bat",
        srcname="bat",
        version="0.24.0",
        category="tools",
        subrepo="nixpkgs",
        origversion="0.24.0",
        flags=0,
        shadow=False,
    )
    pkg = row.to_package_record()
    assert isinstance(pkg, PackageRecord)
    assert pkg.repo == "nix_unstable"
    assert pkg.package_name == "bat"
    assert pkg.effname == "bat"
    assert pkg.version == "0.24.0"


def test_repology_row_nix_attribute_resolution() -> None:
    # 1. Nix package with srcname (e.g. haskellPackages.typst)
    haskell_row = RepologyPackageRow(
        repo="nix_unstable",
        family="nix",
        visiblename="typst",
        effname="haskell:typst",
        srcname="haskellPackages.typst",
        category="haskellPackages",
    )
    assert haskell_row.to_package_record().package_name == "haskellPackages.typst"

    # 2. Nix package top-level (srcname is typst)
    top_row = RepologyPackageRow(
        repo="nix_unstable",
        family="nix",
        visiblename="typst",
        effname="typst",
        srcname="typst",
        category=None,
    )
    assert top_row.to_package_record().package_name == "typst"

    # 3. Nix package with category but missing srcname
    fallback_row = RepologyPackageRow(
        repo="nix_unstable",
        family="nix",
        visiblename="magit",
        effname="emacs-magit",
        srcname=None,
        category="emacsPackages",
    )
    assert fallback_row.to_package_record().package_name == "emacsPackages.magit"

    # 4. Non-nix package: category is NOT prepended
    debian_row = RepologyPackageRow(
        repo="debian_12",
        family="debian",
        visiblename="batcat",
        effname="bat",
        srcname=None,
        category="utils",
    )
    assert debian_row.to_package_record().package_name == "batcat"

    # 5. Nix package with -unwrapped suffix
    unwrapped_row = RepologyPackageRow(
        repo="nix_unstable",
        family="nix",
        visiblename="kakoune-unwrapped",
        effname="kakoune",
        srcname="kakoune-unwrapped",
        category=None,
    )
    assert unwrapped_row.to_package_record().package_name == "kakoune"

    # 6. Nix package namespaced with -unwrapped
    sddm_row = RepologyPackageRow(
        repo="nix_unstable",
        family="nix",
        visiblename="sddm-unwrapped",
        effname="sddm",
        srcname="kdePackages.sddm-unwrapped",
        category="kdePackages",
    )
    assert sddm_row.to_package_record().package_name == "kdePackages.sddm"


def test_normalize_nix_package_name() -> None:
    assert normalize_nix_package_name("kakoune-unwrapped") == "kakoune"
    assert normalize_nix_package_name("mold-unwrapped") == "mold"
    assert (
        normalize_nix_package_name('aroccPackages."0-unstable-2026-04-02-unwrapped"')
        == 'aroccPackages."0-unstable-2026-04-02"'
    )
    assert (
        normalize_nix_package_name("rxvt-unicode-unwrapped-emoji")
        == "rxvt-unicode-emoji"
    )
    assert normalize_nix_package_name("lxd-unwrapped-lts") == "lxd-lts"
    assert (
        normalize_nix_package_name("binutils-unwrapped-all-targets")
        == "binutils-all-targets"
    )
    assert normalize_nix_package_name("binutils-unwrapped_2_38") == "binutils_2_38"
    assert (
        normalize_nix_package_name("haskellPackages.unwrapped-functors")
        == "haskellPackages.unwrapped-functors"
    )
    assert normalize_nix_package_name("bat") == "bat"

    # Versioned interpreter package-set prefixes collapse to unversioned aliases
    assert (
        normalize_nix_package_name("python311Packages.qtile") == "python3Packages.qtile"
    )
    assert (
        normalize_nix_package_name("python313Packages.qtile") == "python3Packages.qtile"
    )
    assert (
        normalize_nix_package_name("python314Packages.qtile") == "python3Packages.qtile"
    )
    assert (
        normalize_nix_package_name("python314Packages.foo-unwrapped")
        == "python3Packages.foo"
    )
    assert normalize_nix_package_name("perl538Packages.DBI") == "perlPackages.DBI"
    assert normalize_nix_package_name("perl5Packages.DBI") == "perlPackages.DBI"
    assert normalize_nix_package_name("php84Extensions.redis") == "phpExtensions.redis"
    assert (
        normalize_nix_package_name("rubyPackages_3_4.rubocop") == "rubyPackages.rubocop"
    )
    assert (
        normalize_nix_package_name("rubyPackages_4_0.rubocop") == "rubyPackages.rubocop"
    )

    # Standalone versioned runtimes, incompatible Lua sets, and major toolkit splits stay as-is
    for unchanged in (
        "python314",
        "python314FreeThreading",
        "lua51Packages.lpeg",
        "lua54Packages.lgi",
        "openjdk21",
        "postgresql_16",
        "qt6.qtbase",
        "php84",
        "ruby_3_4",
    ):
        assert normalize_nix_package_name(unchanged) == unchanged

    python_row = RepologyPackageRow(
        repo="nix_unstable",
        family="nix",
        visiblename="qtile",
        effname="qtile",
        srcname="python314Packages.qtile",
        category="python314Packages",
    )
    assert python_row.to_package_record().package_name == "python3Packages.qtile"
