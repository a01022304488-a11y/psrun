"""Verify lossless before/after images changed only inside fixed window bounds."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw


def check(before_path, after_path, windows):
    with Image.open(before_path) as source:
        before = source.convert('RGB')
    with Image.open(after_path) as source:
        after = source.convert('RGB')
    if before.size != after.size:
        raise ValueError('Before/after dimensions differ')
    width, height = before.size
    outside = Image.new('L', before.size, 255)
    draw = ImageDraw.Draw(outside)
    for x0, y0, x1, y1 in windows:
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise ValueError('Window bounds must be non-empty and within the canvas')
        draw.rectangle((x0, y0, x1-1, y1-1), fill=0)
    bands = ImageChops.difference(before, after).split()
    maximum = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
    outside_difference = ImageChops.multiply(maximum, outside)
    changes = sum(outside_difference.histogram()[1:])
    inside_difference = ImageChops.multiply(maximum, ImageChops.invert(outside))
    inside_changed = inside_difference.getbbox() is not None
    return {'passed': changes == 0 and inside_changed, 'outside_window_changed_pixels': changes, 'maximum_outside_difference': outside_difference.getextrema()[1], 'inside_changed': inside_changed, 'scope': 'outside supplied rectangular window bounds'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--window', nargs=4, type=int, action='append', required=True, metavar=('LEFT', 'TOP', 'RIGHT', 'BOTTOM'))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        result = check(args.before, args.after, args.window)
    except ValueError as exc:
        parser.error(str(exc))
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output+'\n', encoding='utf-8')
    print(output)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
