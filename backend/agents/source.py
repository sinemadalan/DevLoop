import re
from pathlib import Path, PurePosixPath
from unicodedata import normalize

from .errors import SchemaError
from .schemas import CodeOutput


TEMPLATE_ROOT = Path(__file__).resolve().parents[2] / "templates" / "react-app"
ENTRY_PATH = "src/main.tsx"
FIXED_PATHS = ("README.md", "index.html", "package.json", "package-lock.json", "tsconfig.json", "vite.config.ts")
FIXED_NAMES = {path.casefold() for path in FIXED_PATHS}
TOOLING_NAMES = {"package.json", "package-lock.json", "tsconfig.json", "vite.config.ts"}
SOURCE_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".html", ".css", ".json", ".svg", ".md", ".txt"}
ASSET_EXTENSIONS = {".css", ".json", ".svg", ".md", ".txt"}
MAX_FILES = 200
MAX_FILE_BYTES = 512 * 1024
MAX_SOURCE_BYTES = 5 * 1024 * 1024
INVALID_PATH_CHARS = re.compile(r'[\x00-\x1f<>:"\\|?*]')
DEVICE_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])", re.IGNORECASE)
MODULE_IMPORT_RE = re.compile(
    r"""(?m)^\s*(?:import\s+(?:type\s+)?(?:[\w$*{},\s]+?\s+from\s+)?|export\s+(?:type\s+)?[\w$*{},\s]+?\s+from\s+)['\"]([^'\"]+)['\"]"""
)
DYNAMIC_IMPORT_RE = re.compile(r"\bimport\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")
REQUIRE_IMPORT_RE = re.compile(r"\brequire\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")
CSS_IMPORT_RE = re.compile(
    r"@import\s+(?:url\(\s*)?(?P<quote>['\"]?)(?P<specifier>[^'\"()\s;]+)(?P=quote)\s*\)?",
    re.IGNORECASE,
)
EXTERNAL_URL_RE = re.compile(r"https?://", re.IGNORECASE)
SVG_XMLNS_URL_RE = re.compile(
    r"""\bxmlns(?::[\w.-]+)?\s*=\s*(['"])https?://www\.w3\.org(?:/[^'"\s<>]*)?\1""",
    re.IGNORECASE,
)
ALLOWED_PACKAGES = {"react", "react-dom", "react-dom/client", "react/jsx-runtime"}


def _source_path(path: str, *, previous: bool = False) -> PurePosixPath:
    parts = path.split("/")
    if INVALID_PATH_CHARS.search(path) or any(
        not part or part.startswith(".") or part.endswith(".") or part != part.strip()
        or part.casefold() == "node_modules" or DEVICE_NAME.fullmatch(part.partition(".")[0].rstrip())
        for part in parts
    ):
        raise SchemaError("Source paths must be portable relative paths.")

    source = PurePosixPath(path)
    if path.casefold() in FIXED_NAMES or source.name.casefold() in TOOLING_NAMES:
        raise SchemaError("The React template's fixed files cannot be changed by the model.")
    if parts[0] == "src" and len(parts) > 1 and source.suffix.lower() in SOURCE_EXTENSIONS:
        return source
    if path.startswith("public/assets/") and source.suffix.lower() in ASSET_EXTENSIONS:
        return source
    if previous and parts[0] == "public" and len(parts) > 1 and source.suffix.lower() in ASSET_EXTENSIONS | {".png"}:
        return source
    raise SchemaError("Source file must use an allowed file type under src or public/assets.")


def previous_source(files: dict[str, str]) -> dict[str, str]:
    """Retain prior application files. Use the current template for its fixed files."""
    source = {}
    for path, content in files.items():
        if path.casefold() not in FIXED_NAMES:
            source[_source_path(path, previous=True).as_posix()] = content
    return source


def template_files() -> dict[str, str]:
    return {path: (TEMPLATE_ROOT / path).read_bytes().decode("utf-8") for path in FIXED_PATHS}


def apply_code_output(output: CodeOutput, previous_files: dict[str, str], fixed_files: dict[str, str]) -> dict[str, str]:
    if output.entry != ENTRY_PATH:
        raise SchemaError(f"CodeOutput.entry must be {ENTRY_PATH}.")
    for path in output.files:
        _source_path(path)
    for path in output.deleted_paths:
        _source_path(path, previous=path in previous_files)
        if path not in previous_files or path in output.files:
            raise SchemaError("A deleted path must exist in the previous version and cannot also be written.")

    files = dict(previous_files)
    for path in output.deleted_paths:
        del files[path]
    files.update(output.files)
    files.update(fixed_files)
    validate_snapshot(files)
    return files


def validate_snapshot(files: dict[str, str]) -> None:
    if not files.get(ENTRY_PATH, "").strip():
        raise SchemaError("The resulting source must contain a non-empty entry file.")
    if len(files) > MAX_FILES:
        raise SchemaError("A version can contain at most 200 source files.")
    names: dict[str, PurePosixPath] = {}
    total = 0
    for path, content in files.items():
        source = PurePosixPath(path)
        for name in (source, *source.parents):
            key = normalize("NFC", name.as_posix()).casefold()
            if names.setdefault(key, name) != name:
                raise SchemaError("Source paths collide on a case-insensitive filesystem.")
        if any(parent.as_posix() in files for parent in source.parents):
            raise SchemaError("A source file overlaps a directory.")
        try:
            size = len(content.encode("utf-8"))
        except UnicodeEncodeError:
            raise SchemaError("Source content must be valid UTF-8 text.") from None
        total += size
        if size > MAX_FILE_BYTES or total > MAX_SOURCE_BYTES:
            raise SchemaError("Source files exceed the per-file or version size limit.")


def validate_application_imports(files: dict[str, str]) -> None:
    """Reject non-template packages before a generated version is saved."""
    for path, content in files.items():
        source_path = PurePosixPath(path)
        suffix = source_path.suffix.lower()
        if source_path.parts[0] in {"src", "public"}:
            searchable_content = SVG_XMLNS_URL_RE.sub("", content) if suffix == ".svg" else content
            if EXTERNAL_URL_RE.search(searchable_content):
                raise SchemaError(f"External URLs are not allowed in generated source ({path}).")
        if source_path.parts[0] == "src" and suffix in {".js", ".jsx", ".ts", ".tsx"}:
            _validate_module_imports(path, content)
        elif suffix == ".css" and source_path.parts[0] in {"src", "public"}:
            _validate_css_imports(path, content)


def _validate_module_imports(path: str, content: str) -> None:
    specifiers = (
        specifier
        for pattern in (MODULE_IMPORT_RE, DYNAMIC_IMPORT_RE, REQUIRE_IMPORT_RE)
        for specifier in pattern.findall(content)
    )
    for specifier in specifiers:
        if specifier.startswith(("./", "../")) or specifier in ALLOWED_PACKAGES:
            continue
        raise SchemaError(
            f"Unsupported external import '{specifier}' in {path}; use relative imports and the provided React packages only."
        )


def _validate_css_imports(path: str, content: str) -> None:
    for match in CSS_IMPORT_RE.finditer(content):
        specifier = match.group("specifier")
        if specifier.startswith(("./", "../", "/", "http://", "https://", "data:")):
            continue
        raise SchemaError(
            f"Unsupported CSS package import '{specifier}' in {path}; use plain CSS and relative local imports only."
        )
