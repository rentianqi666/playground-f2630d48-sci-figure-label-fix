"""Cut a figure into viewable pieces so a vision model can locate labels.

Two modes:

    --grid N                 split into an N x N grid with overlap
    --box x0,y0,x1,y1 ...    zoom specific regions (repeatable)

Each piece is written as a PNG whose filename carries the pixel offset, so a
box read off a zoomed piece converts back to full-image coordinates:

    prev/r0c1_x300-600_y0-206.png      -> column starts at x=300, row at y=0

Use this when the case describes a label position in words instead of giving a
bounding box: view the pieces, note the coordinates, write overrides.json.
"""

from __future__ import annotations

import argparse
import os

try:
    from common import require_pillow
except ImportError:  # pragma: no cover
    from .common import require_pillow


def _crop(image, box, scale):
    patch = image.crop(box)
    if scale and scale > 1:
        patch = patch.resize((patch.width * scale, patch.height * scale))
    return patch


def grid(image, out_dir, rows, cols, scale, overlap=0.08):
    width, height = image.size
    step_w = width / float(cols)
    step_h = height / float(rows)
    pad_w = int(step_w * overlap)
    pad_h = int(step_h * overlap)
    written = []
    for row in range(rows):
        for col in range(cols):
            x0 = max(0, int(col * step_w) - pad_w)
            y0 = max(0, int(row * step_h) - pad_h)
            x1 = min(width, int((col + 1) * step_w) + pad_w)
            y1 = min(height, int((row + 1) * step_h) + pad_h)
            patch = _crop(image, (x0, y0, x1, y1), scale)
            path = os.path.join(
                out_dir, "r%dc%d_x%d-%d_y%d-%d.png" % (row, col, x0, x1, y0, y1))
            patch.save(path)
            written.append({"path": path, "box": [x0, y0, x1, y1]})
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description="Cut a figure into viewable pieces.")
    parser.add_argument("image")
    parser.add_argument("out_dir")
    parser.add_argument("--grid", type=int, default=0, help="split into N x N pieces")
    parser.add_argument("--box", action="append", default=[],
                        help="x0,y0,x1,y1 region to zoom (repeatable)")
    parser.add_argument("--scale", type=int, default=2, help="upscale factor (default 2)")
    args = parser.parse_args(argv)

    Image, _, _ = require_pillow()
    os.makedirs(args.out_dir, exist_ok=True)
    with Image.open(args.image) as handle:
        image = handle.convert("RGB")
        size = list(image.size)
        if args.box:
            written = []
            for index, raw in enumerate(args.box):
                parts = [int(float(piece)) for piece in raw.replace(" ", "").split(",")]
                if len(parts) != 4:
                    raise SystemExit("--box needs x0,y0,x1,y1, got %r" % raw)
                patch = _crop(image, parts, args.scale)
                path = os.path.join(args.out_dir, "box%d_%d-%d_%d-%d.png"
                                    % (index, parts[0], parts[2], parts[1], parts[3]))
                patch.save(path)
                written.append({"path": path, "box": parts})
        elif args.grid:
            written = grid(image, args.out_dir, args.grid, args.grid, args.scale)
        else:
            written = []

    print("image size: %dx%d" % (size[0], size[1]))
    for item in written:
        print("%s  box=%s" % (item["path"], item["box"]))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
