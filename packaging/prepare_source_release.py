"""Prepare allowlisted desktop/optional Android sources or public documents.

Full exports require a new directory. Documentation modes update an existing
destination. No mode stages files, deletes files or copies user images/settings.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil


PUBLIC_DOCS = (
    "README.md", "README.en.md",
    "DESKTOP_GUIDE.md", "DESKTOP_GUIDE.en.md",
    "REFERENCE.md", "REFERENCE.en.md",
    "SHOWCASE.md", "SHOWCASE.en.md",
    "CHANGELOG.md", "CHANGELOG.en.md",
    "MOBILE_GUIDE.md", "MOBILE_GUIDE.en.md",
    "MOBILE_SHOWCASE.md", "MOBILE_SHOWCASE.en.md",
    "DEVELOPMENT_SNAPSHOT.md", "DEVELOPMENT_SNAPSHOT.en.md",
    "TRANSLATING.md", "TRANSLATING.en.md",
)
ROOT_FILES = (
    ".gitignore", ".gitattributes", "README.md", "README.en.md", "LICENSE", "COPYING",
    "THIRD_PARTY_NOTICES.md", "pyproject.toml", "requirements.txt",
    "environment.yml", "run_film_foundry_launcher.py", "run_material_windows.py",
)
PORTABLE_GUIDES = ("Quickstart.zh.pdf", "Quickstart.en.pdf")
PUBLIC_BUILD_FILES = (
    "README.md", "build_windows_exe.ps1", "FilmFoundry.spec",
    "collect_windows_licenses.ps1", "collect_native_notices.py",
    "PORTABLE_README.txt", "CUDA_README.txt", "cuda_component.py", "prepare_source_release.py",
    "requirements-build.txt", "environment-build.yml",
    "build_quickstart.py", *PORTABLE_GUIDES,
)


def copy_source_file(source: Path, target: Path) -> None:
    if source.suffix.lower() in {".png",".jpg",".webp",".ico",".npz",".bin",".jar",".dng",".sqlite3",".pdf"}:
        shutil.copy2(source,target)
    else:
        # Stable text diffs across Windows and Unix; no code reformatting.
        text = source.read_text(encoding="utf-8-sig")
        if source.name == ".gitignore":
            common, marker, local = text.partition("\n# BEGIN LOCAL ONLY\n")
            if marker:
                _, end, rest = local.partition("# END LOCAL ONLY\n")
                if not end:
                    raise ValueError("Unterminated local ignore block")
                text = common + rest
        target.write_text(text, encoding="utf-8", newline="\n")


def public_links(content: str) -> str:
    content=content.replace("docs/public/","docs/")
    content=content.replace("(../images/","(images/")
    content=content.replace('src="../images/', 'src="images/')
    content=content.replace("(../../THIRD_PARTY_NOTICES.md)","(../THIRD_PARTY_NOTICES.md)")
    content=content.replace("(../../third_party_licenses/", "(../third_party_licenses/")
    content=content.replace("(../../android/", "(../android/")
    content=content.replace("(../../packaging/", "(../packaging/")
    content=content.replace("(../../film_foundry/", "(../film_foundry/")
    for name in PUBLIC_DOCS:
        if name in {"README.md", "README.en.md"}:
            continue  # ../README*.md is the project homepage, not the docs index.
        content=content.replace(f"(../{name})",f"({name})")
    for name in ("README.md", "README.en.md"):
        content=content.replace(f"(../../{name})",f"(../{name})")
    return content


def copy_document(source: Path, target: Path, *, nested: bool, in_docs: bool = False) -> int:
    if not source.is_file():
        return 0
    text = public_links(source.read_text(encoding="utf-8-sig"))
    if nested and in_docs:
        # Only the public Markdown directory moves. The image directory stays put.
        for prefix in ("android/", "film_foundry/", "packaging/", "third_party_licenses/",
                       "THIRD_PARTY_NOTICES.md", "README.md", "README.en.md"):
            text = text.replace(f"(../{prefix}", f"(../../{prefix}")
        text = text.replace("(images/", "(../images/").replace('src="images/', 'src="../images/')
    elif nested:
        for name in PUBLIC_DOCS:
            text = text.replace(f"(docs/{name}", f"(docs/public/{name}")
            text = text.replace(f"(../docs/{name}", f"(../docs/public/{name}")
    target.write_text(text, encoding="utf-8", newline="\n")
    return 1


def copy_public_docs(source: Path, target: Path, *, nested: bool = False,
                     include_notices: bool = True) -> int:
    destination = target / "docs"
    pages = destination / "public" if nested else destination
    pages.mkdir(parents=True, exist_ok=True)
    count = 0
    for name in PUBLIC_DOCS:
        path = source / "docs" / "public" / name
        if not path.is_file():
            path = source / "docs" / name
        count += copy_document(path, pages / name, nested=nested, in_docs=True)
    root_docs = ("README.md", "README.en.md")
    if include_notices:
        root_docs += ("THIRD_PARTY_NOTICES.md",)
    for name in root_docs:
        count += copy_document(source / name, target / name, nested=nested)
    for image_folder in ("desktop-0.4.0", "mobile-0.1.0", "desktop-dev-2026-11-10",
                         "desktop-0.5.0", "desktop-0.5.2", "desktop-0.5.3", "mobile-0.2.0", "examples-en"):
        image_source=source/"docs"/"images"/image_folder
        if not image_source.is_dir():
            continue
        image_target=destination/"images"/image_folder
        image_target.mkdir(parents=True,exist_ok=True)
        for image in sorted(path for path in image_source.iterdir() if path.suffix.lower() in {".png", ".jpg", ".svg"} and path.is_file()):
            shutil.copy2(image,image_target/image.name);count+=1
    # Project overview pictures have stable names independent of a release.
    for name in ("darkroom-cover.jpg", "showcase.jpg", "shared-process.jpg", "material-details.jpg",
                 "fruit-and-leaves.jpg", "film-stocks.jpg", "seven-materials.jpg",
                 "color-film-filters.jpg", "reversal-filters.jpg", "silver-film-filters.jpg",
                 "coating-workspace.png", "coating-experiment.jpg", "coating-grain.png"):
        image=source/"docs"/"images"/name
        if image.is_file():
            (destination/"images").mkdir(parents=True,exist_ok=True)
            shutil.copy2(image,destination/"images"/name);count+=1
    return count


def sync_docs(source: Path, target: Path) -> int:
    """Copy the public guides into the destination's existing layout."""
    nested = (target / "docs" / "public").is_dir()

    def photos(root: Path) -> set[str]:
        return {p.name for p in (root / "film_foundry/assets").glob("*")
                if p.suffix.lower() in {".jpg", ".png"}}

    # The notices describe the bundled files, which a docs update cannot change.
    keep_credits = ((target / "THIRD_PARTY_NOTICES.md").is_file()
                    and (target / "film_foundry/assets").is_dir()
                    and photos(source) != photos(target))
    count = copy_public_docs(source, target, nested=nested, include_notices=not keep_credits)
    if keep_credits:
        print("Kept existing photo credits for the destination assets.")
    for name in ("android/README.md", "android/TRANSLATING.md",
                 "languages/README.md", "packaging/README.md"):
        if (target / name).is_file():
            count += copy_document(source / name, target / name, nested=nested)
    if (target / "packaging").is_dir():
        for name in PORTABLE_GUIDES:
            src = source / "packaging" / name
            if src.is_file():
                shutil.copy2(src, target / "packaging" / name)
                count += 1
    return count


def copy_languages(source: Path, target: Path, *, portable: bool = False) -> int:
    destination = target / "languages"
    destination.mkdir(exist_ok=True)
    guide = public_links((source / "languages/README.md").read_text(encoding="utf-8"))
    if portable:
        for section in ("docs", "android"):
            guide = guide.replace(f"(../{section}/", f"(https://github.com/soundsec/Film-Foundry/blob/main/{section}/")
    (destination / "README.md").write_text(guide, encoding="utf-8", newline="\n")
    names = ("ja_JP.json", "fr_FR.json", "de_DE.json")
    for name in names:
        copy_source_file(source / "languages" / name, destination / name)
    return 1 + len(names)


def copy_portable_guides(source: Path, target: Path) -> int:
    destination = target / "docs"
    destination.mkdir(exist_ok=True)
    for name in PORTABLE_GUIDES:
        shutil.copy2(source / "packaging" / name, destination / name)
    return len(PORTABLE_GUIDES)


def copy_android_sources(source: Path, target: Path) -> int:
    android = source / "android"
    files = [android / name for name in (
        "README.md", "TRANSLATING.md", "build.gradle.kts", "settings.gradle.kts", "gradle.properties",
        "gradlew.bat", "gradle/libs.versions.toml", "gradle/wrapper/gradle-wrapper.jar",
        "gradle/wrapper/gradle-wrapper.properties",
    )]
    suffixes = {".kt", ".java", ".xml", ".json", ".png", ".webp", ".npz", ".dng", ".txt", ".bin", ".ffc2", ".py"}
    for module in ("app", "platform", "workflow", "kernel", "interchange"):
        files.append(android / module / "build.gradle.kts")
        files.extend(path for path in (android / module / "src").rglob("*")
                     if path.is_file() and path.suffix in suffixes
                     and not path.is_relative_to(android / "app/src/debug/assets/languages")
                     and not any(part.startswith(".") or part == "__pycache__"
                                 for part in path.relative_to(android).parts))
    # Reproducible presets and isolated tests, not local one-off review probes.
    files.extend(android / "tools" / name for name in (
        "sync_phone_presets.py", "sync_creative_presets.py", "sync_sheet_presets.py", "phone_preset_fields.py",
        "sync_seasonal_collection.py", "run_device_tests.py", "collect_runtime_notices.py", "mobile_language.py",
    ))
    for path in sorted(files):
        destination = target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        copy_source_file(path, destination)
        if path.name == "README.md":
            destination.write_text(public_links(path.read_text(encoding="utf-8-sig")),
                                   encoding="utf-8", newline="\n")
    return len(files)


def prepare(source: Path, target: Path, *, include_packaging: bool = True,
            include_android: bool = False) -> int:
    # Requiring a new directory makes accidental checkout or user-data
    # overwrites impossible. No recursive deletion or mirror operation.
    if source==target or source in target.parents and target.name in {"film_foundry","android"}:
        raise ValueError("Choose a new staging directory, not a source package")
    target.mkdir(parents=True,exist_ok=False)
    copied=0
    for name in ROOT_FILES:
        path=source/name
        if not path.is_file():raise FileNotFoundError(path)
        copy_source_file(path,target/name);copied+=1
    copied += copy_languages(source, target)
    source_folders = [
        ("film_foundry",{".py",".json",".svg",".png",".ico",".npz",".txt",".md"}),
        ("third_party_licenses",{".txt",".md",".json",".pom"}),
    ]
    for folder,suffixes in source_folders:
        for path in sorted((source/folder).rglob("*")):
            if not path.is_file():continue
            if path.suffix not in suffixes and not (
                folder == "third_party_licenses" and (
                    path.name in {"LICENSE", "COPYING", "NOTICE", "AUTHORS", "COPYRIGHT", "METADATA"}
                    or path.name.lower().startswith(("license.", "copying.", "notice."))
                )
            ):continue
            relative=path.relative_to(source)
            if any(part.startswith(".") or part.lower().endswith('.ffworkspace') or part in {"__pycache__","build","dist"} for part in relative.parts):continue
            destination=target/relative;destination.parent.mkdir(parents=True,exist_ok=True)
            copy_source_file(path,destination);copied+=1
    if include_packaging:
        (target/"packaging").mkdir(parents=True, exist_ok=True)
        for name in PUBLIC_BUILD_FILES:
            copy_source_file(source/"packaging"/name, target/"packaging"/name)
            if name.endswith('.md'):
                path=target/"packaging"/name
                path.write_text(public_links(path.read_text(encoding='utf-8')),encoding='utf-8',newline='\n')
            copied += 1
    copied+=copy_public_docs(source,target)
    if include_android:
        copied += copy_android_sources(source, target)
    for name in ("finder_resources.bin", "selection_examples.sqlite3", "selection_fruit.jpg", "selection_eaves.jpg", "selection_night.jpg"):
        resource = Path("film_foundry/assets") / name
        copy_source_file(source / resource, target / resource)
        copied += 1
    return copied


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path)
    docs_mode=parser.add_mutually_exclusive_group()
    docs_mode.add_argument("--docs-only", action="store_true",
                           help="Update public Markdown, screenshots and guides using the destination layout.")
    docs_mode.add_argument("--portable-docs",action="store_true",help="Copy the two offline PDF guides and portable language packs.")
    build_mode=parser.add_mutually_exclusive_group()
    build_mode.add_argument("--include-packaging",action="store_true",default=True,help="Include the small public build-file allowlist (default).")
    build_mode.add_argument("--exclude-packaging",action="store_false",dest="include_packaging",help="Omit public build files from a special-purpose staging copy.")
    parser.add_argument("--include-android",action="store_true",help="Include Android source, wrapper, synthetic fixtures and test tools; exclude local SDK paths, keys and build artifacts.")
    args=parser.parse_args()
    source=Path(__file__).resolve().parents[1];target=args.destination.resolve()
    if args.docs_only or args.portable_docs:
        if not target.is_dir():parser.error("The existing binary/source root is required")
        if args.portable_docs:
            count = copy_portable_guides(source, target)
            count += copy_languages(source, target, portable=True)
        else:
            if source == target:
                parser.error("Choose a separate destination for documentation")
            count = sync_docs(source, target)
    else:
        count=prepare(source,target,include_packaging=args.include_packaging,
                      include_android=args.include_android)
    print(f"Prepared {count} files in {target}")


if __name__=="__main__":main()
