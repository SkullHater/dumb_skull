import os
import queue
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import cv2
import pyvirtualcam


CLIP = Path(__file__).resolve().with_name("skull.avi")
SIZE = (640, 480)
FPS = 20
SECONDS = 10


def record_clip(destination, stop):
    camera = cv2.VideoCapture(0)
    writer = None
    try:
        if not camera.isOpened():
            raise RuntimeError("Не удалось открыть камеру ноутбука.")
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, SIZE[0])
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, SIZE[1])
        writer = cv2.VideoWriter(
            str(destination), cv2.VideoWriter_fourcc(*"MJPG"), FPS, SIZE
        )
        if not writer.isOpened():
            raise RuntimeError("Не удалось создать видеофайл.")
        ok, frame = camera.read()
        if not ok:
            raise RuntimeError("Камера не передала изображение.")
        frame = cv2.resize(frame, SIZE)
        start = time.monotonic()
        total_frames = SECONDS * FPS
        index = 0
        while index < total_frames:
            if stop.is_set():
                return False
            writer.write(frame)
            index += 1
            if index == total_frames:
                break
            if stop.wait(max(0, start + index / FPS - time.monotonic())):
                return False
            ok, image = camera.read()
            if not ok:
                raise RuntimeError("Камера перестала передавать изображение.")
            elapsed_slots = min(total_frames, int((time.monotonic() - start) * FPS))
            while index < elapsed_slots:
                writer.write(frame)
                index += 1
            frame = cv2.resize(image, SIZE)
        return not stop.wait(max(0, start + SECONDS - time.monotonic()))
    finally:
        camera.release()
        if writer is not None:
            writer.release()


def read_clip(path):
    capture = cv2.VideoCapture(str(path))
    frames = []
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            frames.append(frame)
    finally:
        capture.release()
    if len(frames) != SECONDS * FPS:
        raise RuntimeError("Не удалось прочитать десятисекундный ролик.")
    return frames


class SkullApp:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.clip_lock = threading.Lock()
        self.clip_revision = 0
        self.shutdown = threading.Event()
        self.stream_stop = None
        self.recording = False
        self.workers = []
        self.preview = None
        self.capture = None
        self.preview_timer = None
        self.record_status = tk.StringVar(
            value="Ролик готов." if CLIP.is_file() else "Запишите ролик с камеры."
        )
        self.stream_status = tk.StringVar(value="Трансляция выключена.")

        root.title("Dumb Skull")
        root.resizable(False, False)
        panel = ttk.Frame(root, padding=18)
        panel.grid()
        self.grab = ttk.Button(panel, text="Grab Skull", command=self.grab_clip)
        self.show = ttk.Button(panel, text="Show Skull", command=self.show_clip)
        self.dump = ttk.Button(panel, text="Dump Skull", command=self.toggle_stream)
        for column, button in enumerate((self.grab, self.show, self.dump)):
            button.grid(row=0, column=column, padx=4)
        ttk.Label(panel, textvariable=self.record_status).grid(
            row=1, columnspan=3, sticky="w", pady=(12, 0)
        )
        ttk.Label(panel, textvariable=self.stream_status).grid(
            row=2, columnspan=3, sticky="w"
        )
        self.refresh_buttons()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(50, self.poll)

    def refresh_buttons(self):
        ready = CLIP.is_file()
        self.grab.configure(state="disabled" if self.recording else "normal")
        self.show.configure(state="normal" if ready and not self.recording else "disabled")
        if self.stream_stop is not None:
            self.dump.configure(
                state="disabled" if self.stream_stop.is_set() else "normal"
            )
        else:
            self.dump.configure(state="normal" if ready else "disabled")

    def start_worker(self, kind, action):
        def run():
            error = None
            try:
                action()
            except Exception as exc:
                error = str(exc)
            self.events.put((kind, error))

        self.workers = [worker for worker in self.workers if worker.is_alive()]
        worker = threading.Thread(target=run)
        self.workers.append(worker)
        worker.start()

    def grab_clip(self):
        self.close_preview()
        self.recording = True
        self.record_status.set("Запись · 10 секунд")
        self.refresh_buttons()

        def save():
            with tempfile.TemporaryDirectory(dir=CLIP.parent) as folder:
                temporary = Path(folder) / CLIP.name
                if record_clip(temporary, self.shutdown):
                    with self.clip_lock:
                        os.replace(temporary, CLIP)
                        self.clip_revision += 1

        self.start_worker("recorded", save)

    def show_clip(self):
        if self.preview is not None:
            self.close_preview()
        self.capture = cv2.VideoCapture(str(CLIP))
        if not self.capture.isOpened():
            self.close_preview()
            messagebox.showerror("Show Skull", "Не удалось открыть ролик.")
            return
        self.preview = tk.Toplevel(self.root)
        self.preview.title("Show Skull")
        self.preview.protocol("WM_DELETE_WINDOW", self.close_preview)
        picture = ttk.Label(self.preview)
        picture.pack()
        start = time.monotonic()

        def play(index=0):
            self.preview_timer = None
            ok, frame = self.capture.read()
            if not ok:
                self.capture.release()
                self.capture = None
                return
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            height, width = rgb.shape[:2]
            ppm = f"P6\n{width} {height}\n255\n".encode() + rgb.tobytes()
            picture.image = tk.PhotoImage(data=ppm, format="PPM")
            picture.configure(image=picture.image)
            delay = max(1, round(1000 * (start + (index + 1) / FPS - time.monotonic())))
            self.preview_timer = self.root.after(delay, play, index + 1)

        play()

    def close_preview(self):
        if self.preview_timer is not None:
            self.root.after_cancel(self.preview_timer)
            self.preview_timer = None
        if self.capture is not None:
            self.capture.release()
            self.capture = None
        if self.preview is not None:
            self.preview.destroy()
            self.preview = None

    def toggle_stream(self):
        if self.stream_stop is not None:
            self.stream_stop.set()
            self.stream_status.set("Остановка трансляции…")
            self.refresh_buttons()
            return
        stop = self.stream_stop = threading.Event()
        self.stream_status.set("Запуск виртуальной камеры…")
        self.refresh_buttons()

        def stream():
            with self.clip_lock:
                frames = read_clip(CLIP)
                revision = self.clip_revision
            if stop.is_set():
                return
            try:
                camera = pyvirtualcam.Camera(
                    width=SIZE[0], height=SIZE[1], fps=FPS,
                    fmt=pyvirtualcam.PixelFormat.BGR, backend="unitycapture",
                )
            except RuntimeError as exc:
                raise RuntimeError(
                    "Для трансляции нужна камера Unity Video Capture.\n"
                    "Если она ещё не установлена, скачайте Unity Capture с\n"
                    "https://github.com/schellingb/UnityCapture и запустите Install/Install.bat.\n"
                    f"{exc}"
                ) from exc
            with camera:
                self.events.put(("streaming", camera.device))
                while not stop.is_set():
                    for frame in frames:
                        if stop.is_set():
                            return
                        camera.send(frame)
                        camera.sleep_until_next_frame()
                    if not stop.is_set():
                        with self.clip_lock:
                            if revision != self.clip_revision:
                                frames = read_clip(CLIP)
                                revision = self.clip_revision

        self.start_worker("stopped", stream)

    def poll(self):
        while not self.events.empty():
            event, detail = self.events.get_nowait()
            if event == "streaming":
                if self.stream_stop is not None and not self.stream_stop.is_set():
                    self.stream_status.set(f"Трансляция · {detail}")
                continue
            if event == "recorded":
                self.recording = False
                if detail:
                    self.record_status.set(
                        "Сохранён предыдущий ролик." if CLIP.is_file() else "Ролик не записан."
                    )
                else:
                    self.record_status.set("Ролик сохранён.")
            else:
                self.stream_stop = None
                self.stream_status.set("Трансляция выключена.")
            self.refresh_buttons()
            if detail:
                messagebox.showerror("Dumb Skull", detail, parent=self.root)
        if not self.shutdown.is_set():
            self.root.after(50, self.poll)

    def close(self):
        self.shutdown.set()
        if self.stream_stop is not None:
            self.stream_stop.set()
        self.close_preview()
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    SkullApp(window)
    window.mainloop()

