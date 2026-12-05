"""Hands-free recording: waits for speech, records it, stops after a pause.

Put this file in app/speech/auto_recorder.py.
Test it on its own:  python -m app.speech.auto_recorder
"""
import queue
import time
from collections import deque

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000          # what Whisper expects
FRAME_MS = 30                # size of one analysed chunk
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000

CALIBRATION_SECONDS = 0.5    # measure room noise before listening
MIN_THRESHOLD = 0.01         # never go below this volume (RMS)
MAX_THRESHOLD = 0.05         # never go above this volume (RMS)
NOISE_FACTOR = 3.0           # speech must be this many times louder than noise
START_SPEECH_MS = 150        # this much loud sound in a row = speech started
PRE_ROLL_MS = 300            # keep this much audio from before speech started
MIN_UTTERANCE_SECONDS = 0.4  # shorter sounds (clicks, coughs) are ignored


def _rms(frame: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(frame))))


def record_utterance(
    silence_seconds: float = 1.2,
    max_seconds: float = 30.0,
    start_timeout: float | None = None,
    on_state=None,
) -> np.ndarray | None:
    """Wait for the user to speak, record until a pause, return mono float32 audio.

    silence_seconds: pause length that ends the phrase (learners need ~1.2 s).
    start_timeout:   give up and return None if nobody speaks for this long.
    on_state:        optional callback, called with "listening", "speech", "done".
    """
    notify = on_state or (lambda state: None)
    frames: queue.Queue = queue.Queue()

    def callback(indata, frame_count, time_info, status):
        frames.put(indata[:, 0].copy())

    # The stream is opened only now, so sound played earlier (the tutor's
    # voice) is never recorded.
    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=FRAME_SAMPLES,
        callback=callback,
    ):
        # 1. Calibrate to the room noise.
        noise = []
        calibration_frames = int(CALIBRATION_SECONDS * 1000 / FRAME_MS)
        for _ in range(calibration_frames):
            noise.append(_rms(frames.get()))
        threshold = min(max(float(np.mean(noise)) * NOISE_FACTOR, MIN_THRESHOLD), MAX_THRESHOLD)

        notify("listening")
        pre_roll = deque(maxlen=PRE_ROLL_MS // FRAME_MS)
        need_loud = START_SPEECH_MS // FRAME_MS
        loud_in_row = 0
        recorded: list[np.ndarray] = []
        speaking = False
        last_loud = 0.0
        started_at = time.monotonic()
        speech_started_at = 0.0

        while True:
            frame = frames.get()
            loud = _rms(frame) > threshold
            now = time.monotonic()

            if not speaking:
                if start_timeout is not None and now - started_at > start_timeout:
                    return None
                pre_roll.append(frame)
                loud_in_row = loud_in_row + 1 if loud else 0
                if loud_in_row >= need_loud:
                    speaking = True
                    speech_started_at = now
                    last_loud = now
                    recorded = list(pre_roll)
                    notify("speech")
                continue

            recorded.append(frame)
            if loud:
                last_loud = now

            paused = now - last_loud > silence_seconds
            too_long = now - speech_started_at > max_seconds
            if paused or too_long:
                audio = np.concatenate(recorded)
                if len(audio) / SAMPLE_RATE < MIN_UTTERANCE_SECONDS:
                    # just a click or cough: go back to waiting
                    speaking = False
                    loud_in_row = 0
                    pre_roll.clear()
                    recorded = []
                    notify("listening")
                    continue
                notify("done")
                return audio


if __name__ == "__main__":
    print("Say something three times. Stop talking for ~1 second after each phrase.")
    for i in range(3):
        audio = record_utterance(
            on_state=lambda s: print(f"  [{s}]"),
        )
        seconds = len(audio) / SAMPLE_RATE
        print(f"#{i + 1}: {seconds:.1f} s, peak {float(np.abs(audio).max()):.2f}")