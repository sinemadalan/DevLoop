from collections.abc import Callable, Iterator
from os import walk
from pathlib import Path


def ensure_directory(root: Path, relative_path: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    current = root
    for part in relative_path.parts:
        current /= part
        current.mkdir(exist_ok=True)
        if current.is_symlink() or not current.is_dir():
            raise ValueError("Storage directories must be real directories.")
    return current


def normalize_path(value: str) -> str | None:
    """Normalize a relative URL or archive path without allowing traversal."""
    if value.startswith("/") or any(character in value for character in "\\:\x00"):
        return None
    parts = value.split("/")
    if ".." in parts:
        return None
    return "/".join(part for part in parts if part not in ("", "."))


def stored_path(root: Path, relative: str) -> Path | None:
    normalized = normalize_path(relative)
    if normalized is None:
        return None
    current = root
    for part in normalized.split("/") if normalized else ():
        current /= part
        if current.is_symlink():
            return None
    return current


def source_directory(data_dir: Path, source_dir: str) -> Path | None:
    path = Path(source_dir)
    if path.is_absolute():
        try:
            path = path.relative_to(data_dir)
        except ValueError:
            return None
    source = stored_path(data_dir, path.as_posix())
    return source if source != data_dir and source is not None and source.is_dir() else None


def preview_directory(data_dir: Path, version_id: str) -> Path | None:
    index = stored_path(data_dir, f"versions/{version_id}/dist/index.html")
    return index.parent if index is not None and index.is_file() else None


def source_files(
    root: Path, excluded: Callable[[str], bool] | None = None
) -> Iterator[tuple[str, Path]]:
    for directory, children, files in walk(root):
        parent = Path(directory)
        children[:] = sorted(
            name for name in children
            if normalize_path(name) == name and not (parent / name).is_symlink()
            and (excluded is None or not excluded(name))
        )
        for name in sorted(files):
            path = parent / name
            if (
                normalize_path(name) == name
                and not path.is_symlink()
                and path.is_file()
                and (excluded is None or not excluded(name))
            ):
                yield path.relative_to(root).as_posix(), path


def decode_source(data: bytes) -> str | None:
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None
