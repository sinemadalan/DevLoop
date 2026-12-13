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
