"""Narration Studio - turns the pages of an uploaded PDF into PNG images. The PDF is somebody else's file, so this runs
as its own short process (python -I, from server side) and does nothing but render: pdf_render.py <pdf> <out_dir> [pages]"""
import os
import sys

import pymupdf


def main():
    pdf, out, limit = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 4
    doc = pymupdf.open(pdf)
    n = 0
    for i, page in enumerate(doc):
        if i >= limit:
            break
        side = max(page.rect.width, page.rect.height) or 1
        zoom = min(3.0, 2600 / side)                    # long side about 2,600 px: small print stays readable
        page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(os.path.join(out, f'page-{i + 1}.png'))
        n += 1
    print(n, len(doc))


if __name__ == '__main__':
    main()
