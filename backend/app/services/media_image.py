"""Decode and re-encode supported raster uploads in a time-limited child process."""

import io
import multiprocessing
import warnings
from dataclasses import dataclass
from multiprocessing.connection import Connection

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 5_242_880
MAX_OUTPUT_BYTES = 5_242_880
MAX_DIMENSION = 4096
MAX_PIXELS = 16_000_000

_FORMATS = {
    "jpg": ("JPEG", "image/jpeg"),
    "jpeg": ("JPEG", "image/jpeg"),
    "png": ("PNG", "image/png"),
    "webp": ("WEBP", "image/webp"),
}
_OUTPUT_EXTENSIONS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


class MediaValidationError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__("Media upload was rejected")
        self.code = code


@dataclass(frozen=True)
class SanitizedImage:
    content: bytes
    mime_type: str
    extension: str
    width: int
    height: int


def sanitize_image(
    content: bytes, filename: str, content_type: str, max_bytes: int = MAX_UPLOAD_BYTES
) -> SanitizedImage:
    limit = min(max_bytes, MAX_UPLOAD_BYTES)
    if not content or len(content) > limit:
        raise MediaValidationError("too_large")
    if (
        not filename
        or len(filename) > 255
        or "/" in filename
        or "\\" in filename
        or "\x00" in filename
        or "." not in filename
    ):
        raise MediaValidationError("unsupported_format")
    extension = filename.rsplit(".", 1)[1].casefold()
    expected = _FORMATS.get(extension)
    if expected is None or content_type != expected[1]:
        raise MediaValidationError("unsupported_format")
    signatures = {
        "JPEG": content.startswith(b"\xff\xd8\xff"),
        "PNG": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "WEBP": content.startswith(b"RIFF") and content[8:12] == b"WEBP",
    }
    if not signatures[expected[0]]:
        raise MediaValidationError("unsupported_format")
    previous_max_pixels = Image.MAX_IMAGE_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            Image.MAX_IMAGE_PIXELS = MAX_PIXELS
            with Image.open(io.BytesIO(content)) as probe:
                if (
                    probe.format != expected[0]
                    or getattr(probe, "n_frames", 1) != 1
                    or getattr(probe, "is_animated", False)
                ):
                    raise MediaValidationError("unsupported_format")
                width, height = probe.size
                if (
                    width < 1
                    or height < 1
                    or width > MAX_DIMENSION
                    or height > MAX_DIMENSION
                    or width * height > MAX_PIXELS
                ):
                    raise MediaValidationError("too_large")
                probe.verify()
            with Image.open(io.BytesIO(content)) as decoded:
                if (
                    decoded.format != expected[0]
                    or getattr(decoded, "n_frames", 1) != 1
                    or getattr(decoded, "is_animated", False)
                ):
                    raise MediaValidationError("unsupported_format")
                decoded.load()
                oriented = ImageOps.exif_transpose(decoded)
                mode = (
                    "RGB"
                    if expected[0] == "JPEG"
                    else (
                        "RGBA"
                        if "A" in oriented.getbands() or "transparency" in oriented.info
                        else "RGB"
                    )
                )
                pixels = oriented.convert(mode)
                clean = Image.new(mode, pixels.size)
                clean.paste(pixels)
                output = io.BytesIO()
                if expected[0] == "JPEG":
                    clean.save(output, format="JPEG", quality=85, optimize=True)
                elif expected[0] == "WEBP":
                    clean.save(output, format="WEBP", quality=85, method=4)
                else:
                    clean.save(output, format="PNG", optimize=True)
                result = output.getvalue()
                if not result or len(result) > min(limit, MAX_OUTPUT_BYTES):
                    raise MediaValidationError("too_large")
                return SanitizedImage(
                    result, expected[1], _OUTPUT_EXTENSIONS[expected[0]], *clean.size
                )
    except MediaValidationError:
        raise
    except (
        OSError,
        ValueError,
        SyntaxError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise MediaValidationError("invalid_image") from None
    finally:
        Image.MAX_IMAGE_PIXELS = previous_max_pixels


def _worker(
    connection: Connection, content: bytes, filename: str, content_type: str, max_bytes: int
) -> None:
    try:
        result = sanitize_image(content, filename, content_type, max_bytes)
        connection.send((result, None))
    except MediaValidationError as error:
        connection.send((None, error.code))
    except Exception:
        connection.send((None, "invalid_image"))
    finally:
        connection.close()


def sanitize_with_timeout(
    content: bytes,
    filename: str,
    content_type: str,
    timeout_seconds: int,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> SanitizedImage:
    if not content or len(content) > min(max_bytes, MAX_UPLOAD_BYTES):
        raise MediaValidationError("too_large")
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(
        target=_worker, args=(child, content, filename, content_type, max_bytes)
    )
    started = False
    try:
        try:
            process.start()
            started = True
            child.close()
            if not parent.poll(timeout_seconds):
                raise MediaValidationError("processing_timeout")
            try:
                image, code = parent.recv()
            except EOFError:
                raise MediaValidationError("invalid_image") from None
        except (OSError, ValueError):
            raise MediaValidationError("invalid_image") from None
        if code is not None:
            raise MediaValidationError(code)
        if not isinstance(image, SanitizedImage):
            raise MediaValidationError("invalid_image")
        return image
    finally:
        if started:
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join(timeout=1)
            process.close()
        parent.close()
        child.close()
