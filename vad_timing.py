"""Small, hardware-independent helpers for streaming speech segmentation."""

import math


def release_threshold(start_threshold: float) -> float:
    """Keep quiet syllable endings while retaining the configured start threshold."""
    return max(min(0.10, start_threshold), start_threshold - 0.15)


def silence_frame_limit(seconds: float, sample_rate: int, block: int) -> int:
    """Wait at least the requested time before ending a segment."""
    return max(1, math.ceil(seconds * sample_rate / block))


def trailing_frames_to_keep(silent_frames: int, sample_rate: int, block: int) -> int:
    """Keep up to 120 ms of trailing silence for the recognizer."""
    return max(0, min(silent_frames, silence_frame_limit(0.12, sample_rate, block)))
