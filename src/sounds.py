"""Soft chimes made on the fly, so no sound files ship with the app."""
import io
import math
import struct
import threading
import wave

RATE = 44100
# (frequency, start, length) in seconds; "ok" rises like a pickup, "no" is one low muted tap
NOTES = {
    "ok": ((880.0, 0.0, 0.32), (1318.5, 0.09, 0.4)),
    "no": ((392.0, 0.0, 0.22),),
}
DECAY = {"ok": 9.0, "no": 16.0}
ATTACK = 0.006
cache = {}


def render(kind, volume):
    """A sine with a quiet octave on top and an exponential fade, as 16-bit mono WAV bytes."""
    notes = NOTES[kind]
    total = max(start + length for _, start, length in notes)
    samples = [0.0] * int(total * RATE)
    for frequency, start, length in notes:
        first = int(start * RATE)
        for i in range(int(length * RATE)):
            t = i / RATE
            envelope = min(1.0, t / ATTACK) * math.exp(-DECAY[kind] * t)
            tone = math.sin(2 * math.pi * frequency * t) + 0.18 * math.sin(4 * math.pi * frequency * t)
            samples[first + i] += tone * envelope
    peak = max(abs(s) for s in samples) or 1.0
    scale = 32767 * volume / 100 / peak
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(struct.pack(f"<{len(samples)}h", *(int(s * scale) for s in samples)))
    return buffer.getvalue()


def play(kind, volume):
    if volume <= 0:
        return
    if (kind, volume) not in cache:
        cache[kind, volume] = render(kind, volume)
    data = cache[kind, volume]

    def run():
        import winsound
        try:
            winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass
    threading.Thread(target=run, daemon=True).start()
