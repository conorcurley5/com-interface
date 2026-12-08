"""Small telemetry strip, rendered independently of camera acquisition and Qt."""
from __future__ import annotations

import math
import sys


class VideoOverlay:
    blue = (84, 88, 251)

    def __init__(self, width, height):
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError as exc:
            raise ValueError("Video telemetry requires Pillow; install the camera extra") from exc
        self.Image, self.Draw, self.Font = Image, ImageDraw, ImageFont
        self.width, self.height = width, height
        self.font_name = "Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans"
        paths = (["/System/Library/Fonts/HelveticaNeue.ttc"] if sys.platform == "darwin" else
                 ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"])
        for path in paths:
            try:
                self.Font.truetype(path, 12)
                self.font_path = path
                break
            except OSError:
                continue
        else:
            raise ValueError("Video telemetry needs the application font: "+self.font_name)
        self.cache_key = None

    @staticmethod
    def number(value):
        return str(int(value)) if type(value) in (int, float) and math.isfinite(value) else "—"

    def label(self, data, now):
        fresh = now-data.get("observedAt", 0) <= 1
        velocity = data.get("velocity") if fresh else None
        position = data.get("position") if fresh else None
        target_unit = {"Velocity": " RPM", "Position": " 10⁻³ rev"}.get(data.get("mode"), "")
        return (f"Step {data.get('step', 0)}/{data.get('total', 0)},  Mode: {data.get('mode', 'Preparing')},  "
                f"Target: {self.number(data.get('target'))}{target_unit},  Current Velocity: {self.number(velocity)} RPM,  "
                f"Current Position: {self.number(position)} 10⁻³ rev")

    def render(self, pixels, data, now):
        text = self.label(data, now)
        if text != self.cache_key:
            size = max(1, round(self.width/85))
            padding = max(2, round(self.width/160))
            font = self.Font.truetype(self.font_path, size)
            while size > 1 and font.getlength(text)+2*padding > self.width:
                size -= 1
                font = self.Font.truetype(self.font_path, size)
            box = font.getbbox(text)
            width = min(self.width, math.ceil(font.getlength(text))+2*padding)
            height = min(self.height, box[3]-box[1]+2*padding)
            radius = min(height//4, max(1, round(self.width/240)))
            image = self.Image.new("RGB", (width, height), self.blue)
            draw = self.Draw.Draw(image)
            draw.text((padding, padding-box[1]), text, font=font, fill="white")
            self.strip = image.tobytes()
            # Only the top-right corner is rounded. Keep original pixels there.
            self.rows = []
            for y in range(height):
                cut = math.ceil(radius-math.sqrt(max(0, radius*radius-(radius-y-0.5)**2))) if y < radius else 0
                self.rows.append((width-cut)*3)
            self.strip_width, self.strip_height = width, height
            self.cache_key = text
        output = bytearray(pixels)
        start = (self.height-self.strip_height)*self.width*3
        for y, length in enumerate(self.rows):
            offset = start+y*self.width*3
            source = y*self.strip_width*3
            output[offset:offset+length] = self.strip[source:source+length]
        return output, text
