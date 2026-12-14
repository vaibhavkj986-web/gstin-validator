"""GST portal captcha solver v3: grid removal + whole-strip recognition."""
import io
import numpy as np
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

_ocr = None


def _get_ocr():
    global _ocr
    if _ocr is None:
        _ocr = RapidOCR()
        _ocr.text_score = 0.0
    return _ocr

def load_gray(src):
    if isinstance(src, bytes):
        im = Image.open(io.BytesIO(src))
    else:
        im = Image.open(src)
    im = im.convert('RGB')
    a = np.array(im).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = (r > 110) & (r - g > 50) & (r - b > 50)
    gray = 0.299 * r + 0.587 * g + 0.114 * b
    gray = np.where(red, 255.0, gray)
    return gray

def _morph_open(binary):
    """3x3 binary opening — identical to scipy.ndimage.binary_opening."""
    p = np.pad(binary, 1, constant_values=False)
    er = (p[0:-2, 0:-2] & p[0:-2, 1:-1] & p[0:-2, 2:] &
          p[1:-1, 0:-2] & p[1:-1, 1:-1] & p[1:-1, 2:] &
          p[2:, 0:-2] & p[2:, 1:-1] & p[2:, 2:])
    pe = np.pad(er, 1, constant_values=False)
    return (pe[0:-2, 0:-2] | pe[0:-2, 1:-1] | pe[0:-2, 2:] |
            pe[1:-1, 0:-2] | pe[1:-1, 1:-1] | pe[1:-1, 2:] |
            pe[2:, 0:-2] | pe[2:, 1:-1] | pe[2:, 2:])


def strip_canvas(gray, x0=8, x1=145, y0=1, y1=48, thr=60):
    binary = gray < thr
    opened = _morph_open(binary)
    zone = np.zeros_like(opened)
    zone[y0:y1, x0:x1] = True
    m = opened & zone
    return np.where(m, 0, 255).astype(np.uint8)

def _rec(img_rgb, det=False):
    ocr = _get_ocr()
    ocr.use_text_det = det
    res, _ = ocr(img_rgb)
    if not res:
        return ""
    return "".join(t for _, t, _ in res)

def solve(src, debug=False):
    gray = load_gray(src)
    canvas = strip_canvas(gray)
    im = Image.fromarray(canvas)
    # variant A: x3 no pad
    a3 = np.array(im.resize((im.width * 3, im.height * 3), Image.LANCZOS).convert('RGB'))
    # variant B: x5 padded
    big = im.resize((im.width * 5, im.height * 5), Image.LANCZOS)
    padded = Image.new('L', (big.width + 40, big.height + 40), 255)
    padded.paste(big, (20, 20))
    b5 = np.array(padded.convert('RGB'))

    ra = _rec(a3, det=False).strip()
    rb = _rec(b5, det=False).strip()
    rc = _rec(b5, det=True).strip()

    def norm(s):
        return "".join(c for c in s.upper() if c.isalnum())

    na, nb, nc = norm(ra), norm(rb), norm(rc)
    if debug:
        print(f"    recs: A={ra!r} B={rb!r} C={rc!r}")
    # majority vote among variants
    from collections import Counter
    c = Counter([x for x in (na, nb, nc) if len(x) == 6])
    if c:
        guess, _ = c.most_common(1)[0]
    else:
        # prefer any 6-char result
        six = [x for x in (na, nb, nc) if len(x) == 6]
        guess = six[0] if six else (na or nb or nc)
    return guess, [ra, rb, rc]
