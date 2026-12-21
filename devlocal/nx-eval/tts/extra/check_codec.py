"""Check the S5 crop's temporal dependencies, output offsets and streaming graph keys."""
import numpy as np


def bounds(samples):
    # Inclusive earliest and latest S5 inputs of every absolute output sample.
    left, right = samples - 6, samples
    for stride in (3, 4, 5, 8):
        for dilation in (9, 3, 1):
            left = left - 6 * dilation
        # x[k] contributes to y[k*s ... k*s+2*s-1].
        left, right = (left - 2 * stride + 1 + stride - 1) // stride, right // stride
    return left, right


def check():
    all_left, all_right = bounds(np.arange(48*1920))
    seen = set()
    for length in range(1, 301):
        start = 0
        while start < length:
            emit = min(length - start, 2 if start == 0 else 3)
            context = min(start, 25)
            seen.add((emit + context, context))
            start += emit
    hits = 0
    for width in (0, 8, 16, 24, 32):
        keys = set()
        for frames in range(1, 49):
            bucket = next(n for n in (4, 16, 48) if n >= frames)
            for context in range(frames):
                selected = width if 17 <= frames <= 28 and context >= 14 and frames-context <= 3 else 0
                if (frames, context) in seen:
                    keys.add((bucket, selected))
                offset = max(0, frames-selected) if selected else 0
                rows = 4*(selected or bucket)
                assert 0 <= offset <= context < frames <= offset + rows//4 <= bucket
                if not selected:
                    continue
                # Verify every emitted sample, including 1/2-frame tails.
                absolute = np.arange(context * 1920, frames * 1920)
                local = absolute - offset * 1920
                a,b = bounds(local)
                assert a.min() >= 0 and b.max() < rows
                assert np.array_equal(a+offset*4, all_left[absolute])
                assert np.array_equal(b+offset*4, all_right[absolute])
                hits += 1
        assert keys == {(4, 0), (16, 0), (48, width)}, keys
    print(f'PASS widths 0/8/16/24/32, {hits} crops, B utterances 1-300 frames, 3 graph keys each')


if __name__ == '__main__':
    check()
