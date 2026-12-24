"""Normalize camera EXIF and infer quarter-turn corrections from OCR word boxes."""
import io
import math
from collections import Counter
from PIL import Image, ImageOps

MAX_BYTES = 8 * 1024 * 1024


def encode_image(image, mime):
    """Preserve PNG where practical; keep corrected uploads within the API limit."""
    if mime == 'image/png':
        buf = io.BytesIO()
        image.save(buf, format='PNG')
        if buf.tell() <= MAX_BYTES:
            return buf.getvalue(), mime
    if 'A' in image.getbands() or 'transparency' in image.info:
        rgba = image.convert('RGBA')
        rgb = Image.new('RGB', rgba.size, 'white')
        rgb.paste(rgba, mask=rgba.getchannel('A'))
    else:
        rgb = image.convert('RGB')
    for scale in (1.0, 0.75, 0.5, 0.35, 0.2):
        candidate = rgb if scale == 1 else rgb.resize(tuple(max(1, round(n * scale)) for n in rgb.size), Image.Resampling.LANCZOS)
        for quality in (92, 80, 65):
            buf = io.BytesIO()
            candidate.save(buf, format='JPEG', quality=quality, optimize=True)
            if buf.tell() <= MAX_BYTES:
                return buf.getvalue(), 'image/jpeg'
    raise ValueError('Corrected image exceeds upload limit')


def normalize_exif(content, mime):
    with Image.open(io.BytesIO(content)) as image:
        orientation = image.getexif().get(274, 1)
        if orientation not in range(2, 9):
            return content, mime, False
        corrected = ImageOps.exif_transpose(image)
        content, mime = encode_image(corrected, mime)
        return content, mime, True


def rotation_from_annotation(annotation):
    """Positive angle is counter-clockwise correction in Pillow coordinates.

    Vision vertices 0->1 follow the natural text direction, even upside down.
    Require multiple words and broad agreement; do not guess on sparse/mixed text.
    """
    votes = Counter()
    words = 0
    total = 0
    for page in annotation.pages:
        for block in page.blocks:
            for paragraph in block.paragraphs:
                for word in paragraph.words:
                    symbols = getattr(word, 'symbols', ())
                    if len(symbols) < 2:
                        continue
                    vertices = word.bounding_box.vertices
                    if len(vertices) != 4:
                        continue
                    a, b, c, d = vertices
                    dx = (b.x - a.x) + (c.x - d.x)
                    dy = (b.y - a.y) + (c.y - d.y)
                    if math.hypot(dx, dy) < 4:
                        continue
                    weight = min(len(symbols), 12)
                    total += weight
                    words += 1
                    angle = math.degrees(math.atan2(dy, dx))
                    nearest = round(angle / 90) * 90
                    if abs(angle - nearest) <= 25:
                        votes[nearest % 360] += weight
    if words < 3 or not votes:
        return 0
    angle, weight = votes.most_common(1)[0]
    return angle if weight / total >= .7 else 0


def rotate_image(content, mime, angle):
    if angle not in (90, 180, 270):
        return content, mime
    with Image.open(io.BytesIO(content)) as image:
        corrected = image.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[angle])
        return encode_image(corrected, mime)
