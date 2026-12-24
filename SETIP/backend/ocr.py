import os
import io
import re
from collections import Counter
from PIL import Image
import logging
from dataclasses import dataclass
from functools import lru_cache
from .orientation import normalize_exif, rotation_from_annotation, rotate_image
from .preprocessing import prepare_image, PreparedImage

log = logging.getLogger(__name__)

@lru_cache(maxsize=1)
def get_client():
    from google.api_core.client_options import ClientOptions
    from google.cloud import vision
    project = os.getenv('GOOGLE_CLOUD_PROJECT', 'aidtnp-w10')
    return vision.ImageAnnotatorClient(client_options=ClientOptions(quota_project_id=project))


def annotate(content: bytes):
    from google.cloud import vision
    response = get_client().document_text_detection(image=vision.Image(content=content), timeout=45)
    if response.error.message:
        raise RuntimeError(response.error.message)
    return response.full_text_annotation


def extract_text(content: bytes) -> str:
    return annotate(content).text


@dataclass
class ReceiptOCR:
    text: str
    content: bytes
    mime: str
    rotation: int = 0
    exif_corrected: bool = False
    reocr: bool = False
    cropped: bool = False
    denoised: bool = False
    crop_box: tuple | None = None
    preprocessing_reverted: bool = False

    @property
    def changed(self):
        return bool(self.rotation or self.exif_corrected or self.cropped or self.denoised)


def preserves_text(initial, processed):
    # Conservative guard; not a guarantee of semantic or extraction accuracy.
    old = Counter(re.findall(r"\w+", initial.casefold()))
    new = Counter(re.findall(r"\w+", processed.casefold()))
    total = sum(old.values())
    if not processed.strip():
        return False
    if not total:
        return True
    # Also guard every numeric token (amount, date, receipt number).
    numbers = Counter({token: n for token, n in old.items() if token.isdecimal()})
    return sum((old & new).values()) >= .85 * total and not (numbers - new)


def extract_receipt(content: bytes, mime: str) -> ReceiptOCR:
    content, mime, exif = normalize_exif(content, mime)
    with Image.open(io.BytesIO(content)) as source:
        source_size = source.size
    annotation = annotate(content)
    angle = rotation_from_annotation(annotation)
    corrected, corrected_mime = rotate_image(content, mime, angle)
    prepared = PreparedImage(corrected, corrected_mime)
    if os.getenv('PREPROCESS_ENABLED', 'true').lower() in {'true', '1', 'yes'}:
        try:
            prepared = prepare_image(corrected, corrected_mime, annotation, source_size, angle)
        except Exception:
            log.warning('Optional crop/denoise failed; keeping oriented image', exc_info=True)
    enhanced = prepared.cropped or prepared.denoised
    if not angle and not enhanced:
        return ReceiptOCR(annotation.text, corrected, corrected_mime, exif_corrected=exif)
    # At most one extra OCR call for all changes combined.
    try:
        text = annotate(prepared.content).text
        if text.strip() and (not enhanced or preserves_text(annotation.text, text)):
            return ReceiptOCR(text, prepared.content, prepared.mime, angle, exif, True,
                              prepared.cropped, prepared.denoised, prepared.crop_box)
        if enhanced:
            log.info('Crop/denoise rejected by OCR text retention guard')
    except Exception:
        log.warning('OCR after rotation/preprocessing failed; using initial text', exc_info=True)
    return ReceiptOCR(annotation.text, corrected, corrected_mime, angle, exif,
                      preprocessing_reverted=enhanced)
