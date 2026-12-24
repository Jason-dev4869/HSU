"""Conservative receipt crop and light denoise; no additional ML model."""
import io
import math
from dataclasses import dataclass

from PIL import Image
from .orientation import encode_image


@dataclass
class PreparedImage:
    content: bytes
    mime: str
    cropped: bool = False
    denoised: bool = False
    crop_box: tuple | None = None


def word_bounds(annotation, source_size, target_size, angle):
    """Map OCR word vertices to the corrected image, including encoder resize."""
    w, h = source_size
    tw, th = target_size
    points = []
    count = 0
    for page in annotation.pages:
        for block in page.blocks:
            for paragraph in block.paragraphs:
                for word in paragraph.words:
                    vertices = word.bounding_box.vertices
                    if len(vertices) != 4:
                        continue
                    if max(v.x for v in vertices) == min(v.x for v in vertices) or max(v.y for v in vertices) == min(v.y for v in vertices):
                        continue
                    count += 1
                    for v in vertices:
                        x, y = v.x / w, v.y / h
                        if angle == 90:
                            x, y = y, 1-x
                        elif angle == 180:
                            x, y = 1-x, 1-y
                        elif angle == 270:
                            x, y = 1-y, x
                        points.append((x*tw, y*th))
    if count < 3:
        return None
    return (max(0, math.floor(min(p[0] for p in points))), max(0, math.floor(min(p[1] for p in points))),
            min(tw, math.ceil(max(p[0] for p in points))), min(th, math.ceil(max(p[1] for p in points))))


def receipt_box(image, bounds):
    """Find a visible paper outline; never crop solely to recognized text."""
    import cv2
    import numpy as np
    w, h = image.size
    if bounds is None or min(w, h) < 200:
        return None
    scale = min(1., 1200/max(w, h))
    sw, sh = max(1, round(w*scale)), max(1, round(h*scale))
    small = image.resize((sw, sh), Image.Resampling.BILINEAR)
    gray = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 40, 120)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    _, bright = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, kernel)
    candidates = []
    for mask in (edges, bright):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:12]:
            area = cv2.contourArea(contour)
            x, y, bw, bh = cv2.boundingRect(contour)
            fraction = area / (sw*sh)
            if not .15 <= fraction <= .92 or bw < 80 or bh < 80 or area/(bw*bh) < .72:
                continue
            # Accept only reasonably quadrilateral outlines. Bounding rectangle,
            # not a perspective warp, so slanted paper margins remain intact.
            hull = cv2.convexHull(contour)
            poly = cv2.approxPolyDP(hull, .035*cv2.arcLength(hull, True), True)
            if len(poly) != 4 or area / max(1, cv2.contourArea(hull)) < .88:
                continue
            pad = max(10, round(.025*min(bw, bh)))
            left = max(0, math.floor((x-pad)*w/sw))
            top = max(0, math.floor((y-pad)*h/sh))
            right = min(w, math.ceil((x+bw+pad)*w/sw))
            bottom = min(h, math.ceil((y+bh+pad)*h/sh))
            if (right-left)*(bottom-top) > .93*w*h:
                continue
            # All detected text must stay inside the padded rectangle.
            if not (left <= bounds[0] and top <= bounds[1] and right >= bounds[2] and bottom >= bounds[3]):
                continue
            candidates.append((area, (left, top, right, bottom)))
    return max(candidates)[1] if candidates else None


def denoise_image(image):
    """Filter luminance only when flat regions exhibit substantial noise."""
    import cv2
    import numpy as np
    w, h = image.size
    if min(w,h) < 200 or w*h > 8_000_000:
        return image, False
    arr = np.asarray(image)
    ycc = cv2.cvtColor(arr, cv2.COLOR_RGB2YCrCb)
    lum = ycc[:, :, 0].copy()
    # Sample the native-resolution centre for noise estimation. Exclude text
    # edges using the local variation of a median-filtered image.
    sy, sx = max(0, (h-1000)//2), max(0, (w-1000)//2)
    sample = lum[sy:sy+1000, sx:sx+1000].copy()
    med = cv2.medianBlur(sample, 3)
    kernel = np.ones((5,5), np.uint8)
    flat = (cv2.dilate(med,kernel).astype('int16')-cv2.erode(med,kernel)) <= 14
    residual = cv2.absdiff(sample,med)[flat]
    if residual.size < 1000 or (np.median(residual) < 3 and np.mean(residual > 12) < .025):
        return image, False
    # Bilateral filtering preserves high-contrast character edges. A median
    # replacement is limited to isolated, strong outliers in flat areas.
    if np.mean(residual > 24) >= .025:
        median = cv2.medianBlur(lum,3)
        flat_full = (cv2.dilate(median,kernel).astype('int16')-cv2.erode(median,kernel)) <= 14
        outliers = flat_full & (cv2.absdiff(lum,median) > 24)
        lum[outliers] = median[outliers]
    ycc[:,:,0] = cv2.bilateralFilter(lum, 5, 18, 3)
    return Image.fromarray(cv2.cvtColor(ycc, cv2.COLOR_YCrCb2RGB)), True


def prepare_image(content, mime, annotation, source_size, angle=0):
    with Image.open(io.BytesIO(content)) as original:
        if 'A' in original.getbands() or 'transparency' in original.info:
            rgba = original.convert('RGBA')
            image = Image.new('RGB', rgba.size, 'white')
            image.paste(rgba, mask=rgba.getchannel('A'))
        else:
            image = original.convert('RGB')
    box = receipt_box(image, word_bounds(annotation, source_size, image.size, angle))
    if box:
        image = image.crop(box)
    image, denoised = denoise_image(image)
    if not box and not denoised:
        return PreparedImage(content, mime)
    content, mime = encode_image(image, mime)
    return PreparedImage(content, mime, bool(box), denoised, box)
