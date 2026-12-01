"""
image_io.py - Image loading / saving.
Internal format: RGBA float32 [H, W, 4], values 0..1.
"""
import os
import numpy as np
from PIL import Image, ImageOps

from core.i18n import tr

Image.MAX_IMAGE_PIXELS = None  # large print files


class ImageError(Exception):
    pass


def load_image(path: str) -> np.ndarray:
    if not path or not os.path.exists(path):
        raise ImageError(tr("File not found: {path}", path=path))
    try:
        img = Image.open(path)
        img.load()
    except Exception as ex:
        raise ImageError(tr("Cannot open image {name}: {err}", name=os.path.basename(path), err=ex))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
        arr = np.asarray(img, dtype=np.float32)
        mx = float(arr.max()) if arr.size else 1.0
        arr = arr / (65535.0 if mx > 255 else 255.0)
        arr = np.clip(arr, 0, 1)
        rgba = np.dstack([arr, arr, arr, np.ones_like(arr)]).astype(np.float32)
        return rgba
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    return np.asarray(img, dtype=np.float32) / 255.0


def to_u8(arr: np.ndarray) -> np.ndarray:
    if arr.dtype == np.uint8:
        return arr
    if arr.dtype == bool:
        return arr.astype(np.uint8) * 255
    return (np.clip(arr, 0, 1) * 255.0 + 0.5).astype(np.uint8)


def save_rgba(arr: np.ndarray, path: str, dpi: int = 300) -> str:
    out = to_u8(arr)
    mode = "RGBA" if out.ndim == 3 and out.shape[2] == 4 else ("RGB" if out.ndim == 3 else "L")
    Image.fromarray(out, mode).save(path, dpi=(dpi, dpi), compress_level=6)
    return path


def save_gray(arr: np.ndarray, path: str, dpi: int = 300) -> str:
    if arr.ndim == 3:
        arr = arr[..., 0]
    Image.fromarray(to_u8(arr), "L").save(path, dpi=(dpi, dpi), compress_level=6)
    return path


def save_gray16(arr: np.ndarray, path: str, dpi: int = 300) -> str:
    """16-bit grayscale PNG (white = high). For height maps."""
    out = (np.clip(arr, 0, 1) * 65535.0 + 0.5).astype(np.uint16)
    Image.fromarray(out).save(path, dpi=(dpi, dpi))
    return path


def save_mask_binary(mask: np.ndarray, path: str, dpi: int = 300, black_is_ink: bool = True) -> str:
    """1-bit PNG. black_is_ink=True: black = ink (RIP convention)."""
    m = mask > 0.5 if mask.dtype != bool else mask
    out = (~m if black_is_ink else m).astype(np.uint8) * 255
    Image.fromarray(out, "L").convert("1").save(path, dpi=(dpi, dpi))
    return path


def load_gray(path: str, size: tuple = None) -> np.ndarray:
    """Loads grayscale (8 or 16 bit) as float32 0..1. size=(w, h)."""
    img = Image.open(path)
    if img.mode in ("I;16", "I;16B", "I;16L", "I"):
        arr = np.asarray(img, dtype=np.float32)
        arr = arr / (65535.0 if arr.max() > 255 else 255.0)
        img = Image.fromarray(arr.astype(np.float32), "F")
    elif img.mode != "F":
        img = img.convert("L")
    if size and img.size != tuple(size):
        img = img.resize(tuple(size), Image.LANCZOS)
    arr = np.asarray(img, dtype=np.float32)
    if arr.max() > 1.0:
        arr = arr / 255.0
    return np.clip(arr, 0, 1)
