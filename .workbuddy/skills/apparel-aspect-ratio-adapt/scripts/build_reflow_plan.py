"""Compute uniform reflow geometry from an inspected PSD layout; never edit images."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def numbers(values, count, label):
    if not isinstance(values, list) or len(values) != count:
        raise ValueError(f'{label}: expected {count} numbers')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
        raise ValueError(f'{label}: values must be finite numbers')
    return values


def rectangle(values, label):
    x0, y0, x1, y1 = numbers(values, 4, label)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f'{label}: width and height must be positive')
    return values


def scale(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f'{label}: scale must be a finite positive number')
    return value


def affine(scale_factor, offset):
    return [scale_factor, 0, 0, scale_factor, *offset]


def map_rect(rect, matrix):
    s, _, _, _, tx, ty = matrix
    x0, y0, x1, y1 = rect
    return [s*x0+tx, s*y0+ty, s*x1+tx, s*y1+ty]


def positioned(rect, options, label):
    factor = scale(options['scale'], label)
    x, y = numbers(options['top_left'], 2, label+'.top_left')
    return affine(factor, [x-factor*rect[0], y-factor*rect[1]])


def build(config):
    source = numbers(config['source_canvas'], 2, 'source_canvas')
    if source[0] <= 0 or source[0] != source[1]:
        raise ValueError('source_canvas must be a positive 1:1 canvas')
    main = rectangle(config['main_rect'], 'main_rect')
    title = rectangle(config['title_bounds'], 'title_bounds')
    component = rectangle(config['component_bounds'], 'component_bounds')
    windows = {k: rectangle(v, 'component_windows.'+k) for k, v in config.get('component_windows', {}).items()}
    result = {'plan_only': True, 'actual_psd_modified': False, 'source_canvas': source, 'matrix_order': '[a,b,c,d,tx,ty]; x=ax+cy+tx; y=bx+dy+ty', 'variants': []}
    variants = config['variants']
    if not isinstance(variants, list) or not variants:
        raise ValueError('variants must be a non-empty list')
    for item in variants:
        ratio = item['ratio']
        if ratio not in ('2:3', '3:4'):
            raise ValueError(f'Unsupported target ratio: {ratio}')
        width, height = numbers(item['canvas'], 2, 'canvas')
        if any(v <= 0 or int(v) != v for v in (width, height)):
            raise ValueError('Target canvas must contain positive integer pixels')
        rw, rh = map(int, ratio.split(':'))
        if width*rh != height*rw:
            raise ValueError(f'Canvas {width}x{height} is not exactly {ratio}')
        scene = affine(scale(item['scene']['scale'], 'scene'), numbers(item['scene']['offset'], 2, 'scene.offset'))
        title_matrix = positioned(title, item['title'], 'title')
        component_matrix = positioned(component, item['component'], 'component')
        target_main = map_rect(main, scene)
        result['variants'].append({
            'ratio': ratio, 'canvas': [int(width), int(height)],
            'scene_matrix': scene, 'main_rect': target_main,
            'main_covers_canvas': target_main[0] <= 0 and target_main[1] <= 0 and target_main[2] >= width and target_main[3] >= height,
            'title_matrix': title_matrix, 'title_bounds_estimate': map_rect(title, title_matrix),
            'component_matrix': component_matrix, 'component_bounds': map_rect(component, component_matrix),
            'component_windows': {k: map_rect(v, component_matrix) for k, v in windows.items()},
        })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        result = build(json.loads(args.config.read_text(encoding='utf-8-sig')))
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output+'\n', encoding='utf-8')
    else:
        print(output)


if __name__ == '__main__':
    main()
