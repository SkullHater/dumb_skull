import os
import queue
import tempfile
import threading
import time
import tkinter as tk
from collections import deque
from pathlib import Path
from tkinter import ttk

import cv2
import pyvirtualcam


CLIP = Path(__file__).with_name("skull.avi")
SIZE = (640, 480)
FPS = 20
TRIM = 2


class Recording:
    def __init__(self, now):
        self.folder = tempfile.TemporaryDirectory(dir=CLIP.parent)
        self.path = Path(self.folder.name) / "capture.avi"
        self.writer = cv2.VideoWriter(
            str(self.path), cv2.VideoWriter_fourcc(*"MJPG"), FPS, SIZE
        )
        if not self.writer.isOpened():
            self.close()
            raise RuntimeError("Не удалось создать файл записи.")
        self.start = now
        self.latest = None
        self.tail = deque()
        self.slots = 0
        self.saved = 0

    def advance(self, now):
        # Only emit complete frame intervals. Keep the trailing two seconds pending.
        target = max(0, int((now - self.start - TRIM) * FPS))
        while self.latest is not None and self.slots < target:
            self.tail.append(self.latest)
            if len(self.tail) > TRIM * FPS:
                self.writer.write(self.tail.popleft())
                self.saved += 1
            self.slots += 1

    def add(self, now, frame):
        if now >= self.start + TRIM:
            if self.latest is None:
                self.latest = frame
            self.advance(now)
            self.latest = frame

    def close(self):
        self.writer.release()
        self.folder.cleanup()


def run_camera(commands, events, stop):
    source = cv2.VideoCapture(0)
    recording = playback = None
    note = "Готово к записи."
    running = False

    def report():
        events.put((running, recording is not None, playback is not None, note))

    try:
        if not source.isOpened():
            raise RuntimeError("Не удалось открыть веб-камеру.")
        source.set(cv2.CAP_PROP_FRAME_WIDTH, SIZE[0])
        source.set(cv2.CAP_PROP_FRAME_HEIGHT, SIZE[1])
        with pyvirtualcam.Camera(width=SIZE[0], height=SIZE[1], fps=FPS,
                                 fmt=pyvirtualcam.PixelFormat.BGR, backend="unitycapture") as output:
            while not stop.is_set():
                ok, frame = source.read()
                if not ok:
                    raise RuntimeError("Веб-камера перестала передавать кадры.")
                frame = cv2.resize(frame, SIZE)
                now = time.monotonic()
                try:
                    command = commands.get_nowait()
                except queue.Empty:
                    command = None
                if not running:
                    running = True
                    report()
                if command == "grab" and recording is None:
                    try:
                        recording = Recording(now)
                        note = "Идёт запись. Нажмите Cut Skull для завершения."
                    except (OSError, RuntimeError, cv2.error) as exc:
                        note = str(exc)
                elif command == "cut" and recording is not None:
                    try:
                        recording.advance(now)
                        if recording.saved:
                            recording.writer.release()
                            looping = playback is not None
                            if looping:
                                playback.release()
                                playback = None
                            try:
                                os.replace(recording.path, CLIP)
                            finally:
                                if looping:
                                    playback = cv2.VideoCapture(str(CLIP))
                            note = f"Сохранено · {recording.saved / FPS:.2f} с"
                        else:
                            note = "Слишком коротко. Записывайте дольше 4 секунд."
                    except (OSError, cv2.error) as exc:
                        note = str(exc)
                    finally:
                        recording.close()
                        recording = None
                elif command == "dump":
                    if playback is None:
                        playback = cv2.VideoCapture(str(CLIP))
                    else:
                        playback.release()
                        playback = None
                if recording is not None:
                    recording.add(now, frame)
                outgoing = frame
                if playback is not None:
                    ok, image = playback.read()
                    if not ok:
                        playback.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ok, image = playback.read()
                    if ok:
                        outgoing = image
                    else:
                        playback.release()
                        playback = None
                        note = "Не удалось прочитать ролик. Включён прямой эфир."
                        report()
                output.send(outgoing)
                if command:
                    report()
                output.sleep_until_next_frame()
    except Exception as exc:
        events.put((False, False, False, f"Ошибка камеры: {exc}"))
    finally:
        if recording is not None:
            recording.close()
        if playback is not None:
            playback.release()
        source.release()


def main():
    root = tk.Tk()
    root.title("Dumb Skull Live")
    panel = ttk.Frame(root, padding=16)
    panel.grid()
    commands = queue.Queue()
    events = queue.Queue()
    stop = threading.Event()
    buttons = []

    def request(command):
        for button in buttons:
            button.state(["disabled"])
        commands.put(command)

    for col, (title, command) in enumerate((
        ("Grab Skull", "grab"), ("Cut Skull", "cut"), ("Dump Skull", "dump")
    )):
        button = ttk.Button(panel, text=title, command=lambda c=command: request(c))
        button.grid(row=0, column=col, padx=3)
        button.state(["disabled"])
        buttons.append(button)
    stream = ttk.Label(panel, text="Подключение к Unity Video Capture…")
    stream.grid(row=1, columnspan=3, sticky="w", pady=(10, 0))
    status = ttk.Label(panel, wraplength=360)
    status.grid(row=2, columnspan=3, sticky="w")

    def poll():
        while not events.empty():
            ready, recording, looping, note = events.get_nowait()
            mode = "Зацикленный ролик" if looping else "Прямой эфир"
            stream.configure(text=f"Unity Video Capture · {mode}" if ready else "Эфир остановлен.")
            status.configure(text=note)
            for button, enabled in zip(buttons, (not recording, recording, CLIP.is_file())):
                button.state(["!disabled"] if ready and enabled else ["disabled"])
        root.after(50, poll)

    worker = threading.Thread(target=run_camera, args=(commands, events, stop))
    worker.start()
    root.after(50, poll)
    try:
        root.mainloop()
    finally:
        stop.set()
        worker.join()


if __name__ == "__main__":
    main()
