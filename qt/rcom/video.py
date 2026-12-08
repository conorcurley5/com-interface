"""Bounded full-resolution recipe video encoding, isolated from camera acquisition."""
from __future__ import annotations

import shutil
import subprocess
import threading
import time


class VideoRecorder:
    fps = 10

    def __init__(self, path, width, height):
        executable = shutil.which("ffmpeg")
        if not executable:
            raise ValueError("Recipe imaging requires FFmpeg. Install it with: sudo apt install ffmpeg")
        self.path, self.width, self.height = path, width, height
        self.partial = path.with_name("."+path.stem+".partial.mp4")
        self.log = path.with_name("."+path.stem+".encoder.log")
        self.latest = bytes(width*height*3)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.frames = self.captured = 0
        self.error = ""
        self.started = time.monotonic()
        self.logfile = self.log.open("wb")
        try:
            self.process = subprocess.Popen([
                executable, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-use_wallclock_as_timestamps", "1", "-f", "rawvideo", "-pixel_format", "rgb24",
                "-video_size", f"{width}x{height}", "-framerate", str(self.fps), "-i", "pipe:0",
                "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-threads", "2",
                "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
                "-fps_mode", "vfr", "-movflags", "+faststart", str(self.partial)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.logfile)
        except BaseException:
            self.logfile.close()
            self.log.unlink(missing_ok=True)
            raise
        self.thread = threading.Thread(target=self.run, name="recipe-video", daemon=True)
        self.thread.start()

    def offer(self, pixels, width, height):
        if (width, height) != (self.width, self.height) or len(pixels) != width*height*3:
            raise ValueError("Camera resolution changed during recipe recording")
        with self.lock:
            self.latest = pixels
            self.captured += 1

    def run(self):
        deadline = self.started
        try:
            while not self.stop.is_set():
                with self.lock:
                    pixels = self.latest
                self.process.stdin.write(pixels)
                self.process.stdin.flush()
                self.frames += 1
                deadline = max(deadline+1/self.fps, time.monotonic())
                self.stop.wait(max(0, deadline-time.monotonic()))
        except (OSError, ValueError) as exc:
            self.error = f"Video encoder failed: {exc}"
        finally:
            try:
                self.process.stdin.close()
            except OSError:
                pass

    def close(self):
        self.stop.set()
        self.thread.join(3)
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=2)
            self.error = "Video encoder did not finish in time"
        self.thread.join(1)
        self.logfile.close()
        if self.process.returncode or self.error:
            detail = self.log.read_text(errors="replace")[-1000:]
            self.partial.unlink(missing_ok=True)
            raise ValueError(self.error or "Video encoding failed: "+detail)
        self.partial.replace(self.path)
        self.log.unlink(missing_ok=True)
        return dict(file=self.path.name, frames=self.frames, capturedFrames=self.captured,
                    width=self.width, height=self.height, targetFps=self.fps,
                    duration=round(time.monotonic()-self.started, 3))
