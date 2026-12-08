"""Local media previews. FFmpeg decoding runs outside the GUI and motion services."""
from __future__ import annotations

import json
import math
from pathlib import Path
import shutil

from PySide6.QtCore import QObject, Property, QProcess, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImage, QImageReader

from .camera_gui import CameraImages
from .storage import media_kind


class MediaPreview(QObject):
    changed = Signal()
    fps = 15

    def __init__(self, images):
        super().__init__()
        self.images = images
        self.process = None
        self.sequence = 0
        self.path = None
        self.offset = 0
        self.frame_size = (0, 0)
        self.frame_count = 0
        self.buffer = bytearray()
        self.stderr = ""
        self.state = self.empty_state()
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.setInterval(10000)
        self.timeout.timeout.connect(lambda: self.fail("Media preview timed out. Check that the file is still available."))

    @staticmethod
    def empty_state():
        return dict(active=False, kind="", name="", url="", nativeImage=False, frameSource="", loading=False,
                    playing=False, ended=False, position=0.0, duration=0.0, width=0, height=0, error="")

    @Property("QVariantMap", notify=changed)
    def stateData(self):
        return self.state

    def update(self, **fields):
        self.state.update(fields)
        self.changed.emit()

    def stop_process(self):
        self.timeout.stop()
        process, self.process = self.process, None
        if process:
            process.kill()
        self.buffer.clear()

    @Slot()
    def close(self):
        self.stop_process()
        self.images.set_image(QImage())
        self.path = None
        self.state = self.empty_state()
        self.changed.emit()

    @Slot()
    def shutdown(self):
        self.close()
        for process in self.findChildren(QProcess):
            if process.state() != QProcess.NotRunning:
                process.kill()
                process.waitForFinished(500)

    def fail(self, text):
        self.stop_process()
        self.update(loading=False, playing=False, error=text)

    @Slot(str, str)
    def open(self, url, kind):
        self.close()
        self.update(active=True, loading=True, kind=kind)
        source = QUrl(url)
        path = Path(source.toLocalFile())
        if (not source.isLocalFile() or source.host() or not path.is_absolute()
                or path.is_symlink() or not path.is_file() or media_kind(path) != kind):
            self.fail("This media file is no longer available. Refresh Storage and select it again.")
            return
        self.path = path
        self.update(name=path.name, url=source.toString())
        if kind == "image":
            supported = {bytes(value).decode().lower() for value in QImageReader.supportedImageFormats()}
            if path.suffix[1:].lower() in supported:
                size = QImageReader(str(path)).size()
                self.update(nativeImage=True, loading=False, width=max(0, size.width()), height=max(0, size.height()))
            else:
                self.retryImage()
        elif kind == "video":
            executable = shutil.which("ffprobe")
            if not executable or not shutil.which("ffmpeg"):
                self.fail("Video previews require FFmpeg. Install it with: sudo apt install ffmpeg")
                return
            self.spawn(executable, ["-v", "error", "-protocol_whitelist", "file,pipe", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,duration:format=duration", "-of", "json", str(path)], "probe")

    @Slot()
    def retryImage(self):
        if not self.path or self.state["kind"] != "image":
            return
        executable = shutil.which("ffmpeg")
        if not executable:
            self.fail("This image format needs FFmpeg for preview. Install it with: sudo apt install ffmpeg")
            return
        self.update(nativeImage=False, loading=True, error="")
        self.spawn(executable, ["-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
            "-threads", "1", "-i", str(self.path), "-frames:v", "1", "-vf",
            "scale=w='min(4096,iw)':h='min(4096,ih)':force_original_aspect_ratio=decrease",
            "-threads", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"], "image")

    def spawn(self, executable, arguments, mode):
        self.stop_process()
        self.stderr = ""
        self.frame_count = 0
        process = QProcess(self)
        self.process = process
        process.setProgram(executable)
        process.setArguments(arguments)
        process.readyReadStandardOutput.connect(lambda: self.read(process, mode))
        process.readyReadStandardError.connect(lambda: self.read_error(process))
        process.finished.connect(lambda code, status: self.finished(process, mode, code))
        process.finished.connect(process.deleteLater)
        process.errorOccurred.connect(lambda error: self.process_error(process, error))
        self.timeout.start()
        process.start()

    def process_error(self, process, error):
        if process is self.process and error == QProcess.FailedToStart:
            self.fail("Could not start the media decoder: "+process.errorString())
            process.deleteLater()

    def read_error(self, process):
        if process is self.process:
            self.stderr = (self.stderr+bytes(process.readAllStandardError()).decode(errors="replace"))[-2000:]

    def read(self, process, mode):
        if process is not self.process:
            return
        self.buffer.extend(bytes(process.readAllStandardOutput()))
        if mode in ("probe", "image"):
            if len(self.buffer) > (65536 if mode == "probe" else 64*1024*1024):
                self.fail("Media preview exceeds the decoder's size limit")
            return
        width, height = self.frame_size
        length = width*height*3
        count = len(self.buffer)//length
        if not count:
            return
        pixels = bytes(self.buffer[(count-1)*length:count*length])
        del self.buffer[:count*length]
        self.frame_count += count
        self.publish(QImage(pixels, width, height, width*3, QImage.Format_RGB888).copy())
        position = self.offset+(self.frame_count-1)/self.fps
        self.update(position=min(position, self.state["duration"]) if self.state["duration"] else position)

    def publish(self, image):
        self.images.set_image(image)
        self.sequence += 1
        self.timeout.stop()
        self.update(frameSource="image://storageMedia/"+str(self.sequence), loading=False)

    def finished(self, process, mode, code):
        if process is not self.process:
            return
        self.read(process, mode)
        self.read_error(process)
        if process is not self.process:
            return
        self.process = None
        self.timeout.stop()
        if code:
            self.fail("Could not decode this file. "+self.stderr.strip())
            return
        if mode == "probe":
            try:
                metadata = json.loads(self.buffer)
                stream = metadata["streams"][0]
                width, height = int(stream["width"]), int(stream["height"])
                if not 1 <= width <= 32768 or not 1 <= height <= 32768:
                    raise ValueError("Invalid video dimensions")
                try:
                    duration = float(metadata.get("format", {}).get("duration", stream.get("duration", 0)))
                except (TypeError, ValueError):
                    duration = 0
                if not math.isfinite(duration) or duration < 0:
                    duration = 0
                scale = min(1, 1280/width, 800/height)
                self.frame_size = max(1, round(width*scale)), max(1, round(height*scale))
                self.update(width=width, height=height, duration=duration)
                self.decode_video(False)
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                self.fail("Cannot read the video's dimensions or duration: "+str(exc))
        elif mode == "image":
            image = QImage.fromData(bytes(self.buffer))
            self.buffer.clear()
            if image.isNull():
                self.fail("This image could not be decoded")
                return
            self.update(width=image.width(), height=image.height())
            self.publish(image)
        elif mode == "playing":
            self.update(playing=False, ended=True, loading=False,
                        position=self.state["duration"] or self.state["position"])
        elif not self.state["frameSource"]:
            self.fail("No image could be read from this video")

    def decode_video(self, playing):
        executable = shutil.which("ffmpeg")
        if not executable:
            self.fail("Video previews require FFmpeg. Install it with: sudo apt install ffmpeg")
            return
        self.offset = self.state["position"]
        if self.state["duration"]:
            self.offset = min(self.offset, max(0, self.state["duration"]-1/self.fps))
        width, height = self.frame_size
        arguments = ["-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-threads", "1"]
        if playing:
            arguments += ["-re"]
        arguments += ["-ss", str(self.offset), "-i", str(self.path), "-an", "-sn", "-dn", "-vf", f"scale={width}:{height},fps={self.fps}"]
        if not playing:
            arguments += ["-frames:v", "1"]
        arguments += ["-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        self.update(playing=playing, ended=False, loading=not bool(self.state["frameSource"]), error="")
        self.spawn(executable, arguments, "playing" if playing else "poster")

    @Slot()
    def togglePlayback(self):
        if self.state["kind"] != "video" or self.state["error"] or self.state["loading"]:
            return
        if self.state["playing"]:
            self.stop_process()
            self.update(playing=False)
        else:
            if self.state["ended"]:
                self.update(position=0)
            self.decode_video(True)

    @Slot(float)
    def seek(self, seconds):
        if self.state["kind"] != "video" or not math.isfinite(seconds):
            return
        position = max(0, min(seconds, self.state["duration"]))
        playing = self.state["playing"]
        self.update(position=position)
        self.decode_video(playing)
