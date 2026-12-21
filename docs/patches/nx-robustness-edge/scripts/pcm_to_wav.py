#!/usr/bin/env python3
"""Wrap raw s16le 24 kHz mono TTS PCM in a RIFF WAV (stdlib only)."""
import os
import sys
import wave


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: pcm_to_wav.py out.wav in.pcm [more.pcm ...]")
        return 2
    out = sys.argv[1]
    data = b""
    for p in sys.argv[2:]:
        data += open(p, "rb").read()
    if len(data) % 2:
        data = data[:-1]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(data)
    print(out, len(data) + 44, "bytes", round(len(data) / 2 / 24000, 2), "s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
