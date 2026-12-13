from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from struct import error as StructError

from fastapi import HTTPException
from PIL import Image, ImageOps
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser


MAX_IMAGE_BYTES = 5_242_880
ANALYSIS_EDGE = 1568
IMAGE_TYPES = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"), "WEBP": ("webp", "image/webp")}


class RunMultipartParser(MultiPartParser):
    def on_part_begin(self) -> None:
        super().on_part_begin()
        self._image_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current_part.file is not None:
            # Retain one excess byte for validation after the other fields.
            # Fields may follow the file in the multipart stream.
            end = min(end, start + MAX_IMAGE_BYTES + 1 - self._image_bytes)
            self._image_bytes += end - start
        if end > start:
            super().on_part_data(data, start, end)


@dataclass(frozen=True)
class PreparedImage:
    extension: str
    mime: str
    original: bytes
    analysis: bytes
    digest: str


def prepare_image(upload: UploadFile) -> PreparedImage:
    original = BytesIO()
    digest = sha256()
    for chunk in iter(lambda: upload.file.read(64 * 1024), b""):
        if original.tell() + len(chunk) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Image must be at most 5 MB.")
        original.write(chunk)
        digest.update(chunk)

    try:
        original.seek(0)
        with Image.open(original, formats=list(IMAGE_TYPES)) as image:
            extension, mime = IMAGE_TYPES[image.format]
            image.verify()
        original.seek(0)
        with Image.open(original, formats=list(IMAGE_TYPES)) as image:
            image.load()
            analysis = ImageOps.exif_transpose(image)
            analysis.thumbnail((ANALYSIS_EDGE, ANALYSIS_EDGE), Image.Resampling.LANCZOS)
            analysis = analysis.convert("RGBA" if analysis.has_transparency_data else "RGB")
            analysis.info.clear()
            result = BytesIO()
            analysis.save(result, format="PNG")
    except (OSError, ValueError, SyntaxError, EOFError, StructError, Image.DecompressionBombError) as exc:
        raise HTTPException(415, "Image must be a decodable PNG, JPEG, or WebP.") from exc

    return PreparedImage(extension, mime, original.getvalue(), result.getvalue(), digest.hexdigest())
