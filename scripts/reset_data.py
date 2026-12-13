import argparse
import os
from pathlib import Path
from shutil import rmtree
import subprocess
import sys

from sqlalchemy.engine import make_url


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.config import REPO_ROOT, Settings


def protect_path(path: Path) -> None:
    if REPO_ROOT.is_relative_to(path) or Path.home().resolve().is_relative_to(path):
        raise SystemExit(f"Korunan dizin: {path}")
    if path.is_relative_to(REPO_ROOT):
        relative = path.relative_to(REPO_ROOT)
        if relative.parts[0] == ".git" or subprocess.check_output(
            ["git", "ls-files", "-z", "--", str(relative)], cwd=REPO_ROOT,
        ):
            raise SystemExit(f"Git çalışma alanında korunan dosya veya dizin: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="DevLoop yerel verisini sıfırla.")
    parser.add_argument("--yes", action="store_true", help="Onay istemeden sıfırla.")
    args = parser.parse_args()
    settings = Settings()
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite" or url.query.get("uri") == "true":
        raise SystemExit("Sıfırlama yerel dosya tabanlı SQLite ile kullanılabilir.")
    data = settings.data_dir.resolve()
    database = (REPO_ROOT / url.database).resolve() if url.database not in (None, "", ":memory:") else None
    protect_path(data)
    if database is not None:
        protect_path(database)
    print(f"Silinecek veri dizini: {data}")
    if database is not None:
        print(f"Silinecek SQLite: {database}")
    if not args.yes and input("Onaylıyor musun? [e/H] ").strip().casefold() != "e":
        print("Sıfırlama iptal edildi.")
        return

    if data.is_dir():
        for root, _, _ in os.walk(data, followlinks=False):
            directory = Path(root)
            directory.chmod(directory.stat().st_mode | 0o700)
        rmtree(data)
    if database is not None:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(f"{database}{suffix}").unlink(missing_ok=True)
    print("DevLoop yerel verisi sıfırlandı.")


if __name__ == "__main__":
    main()
