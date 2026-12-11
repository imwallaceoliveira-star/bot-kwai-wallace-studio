"""Local FFmpeg smoke test for Viral and Original presets (temp files only)."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image
from wallace_editor import Editor, probe


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
class ReelStyleRenderTests(unittest.TestCase):
    def test_viral_preview_and_original_export(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "sample.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=red:s=320x240:r=5:d=1",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-shortest", "-c:v", "mpeg4", "-q:v", "4", "-c:a", "aac", str(file),
            ], check=True, timeout=30)
            source = dict(path=str(file), size=file.stat().st_size,
                          modified=file.stat().st_mtime_ns, duration=1.0,
                          width=320, height=240)
            editor = Editor(root)
            base = dict(name="Perfil de teste", handle="@perfilteste", theme="white",
                        phrase_enabled=True, verified=False, watermark=False,
                        headlines=["Parabéns você encontrou a nossa página"], video_tint_strength=0)
            crop = dict(left=0, right=0, top=0, bottom=0, x=50, y=50, fit="cover")
            preview = Path(root)/"viral.jpg"
            editor.render(dict(base, reel_style="viral"), source, crop,
                          base["headlines"][0], preview, threading.Event(), preview=True)
            with Image.open(preview) as image:
                self.assertEqual(image.size, (360, 640))
                r, g, b = image.convert("RGB").getpixel((10, 10))
                self.assertTrue(max(r,g,b) < 35, "Viral preview should have black header")
                r, g, b = image.convert("RGB").getpixel((180, 600))
                self.assertTrue(r > g*1.4, "Video should appear below the headline")
            target = Path(root)/"original.mp4"
            editor.render(dict(base, reel_style="original"), source, crop,
                          "", target, threading.Event(), preview=False)
            info = probe(target)
            self.assertEqual((info["width"], info["height"]), (1080, 1920))
            details = subprocess.check_output([
                "ffprobe","-v","error","-show_streams","-of","json",str(target)
            ], timeout=20)
            self.assertTrue(any(s.get("codec_type")=="audio"
                                for s in json.loads(details).get("streams", [])),
                            "Original mode must preserve original audio")

    def test_viral_header_video_dark_preview_and_render_share_the_same_geometry(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "sample.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=red:s=320x240:r=5:d=1",
                "-an", "-c:v", "mpeg4", "-q:v", "4", str(file),
            ], check=True, timeout=30)
            source = dict(path=str(file), size=file.stat().st_size,
                          modified=file.stat().st_mtime_ns, duration=1.0,
                          width=320, height=240)
            editor = Editor(root)
            settings = {"background_mode": "video_dark", "background_opacity": 93}
            profile = dict(name="Perfil", handle="@perfil", theme="black",
                           phrase_enabled=True, verified=False, watermark=False,
                           reel_style="viral_header", viral_header_settings=settings,
                           headlines=["Headline compartilhada pelo preview e render"])
            crop = dict(left=0, right=0, top=0, bottom=0, x=50, y=50, fit="cover")
            preview = Path(root)/"header-preview.jpg"
            editor.render(profile, source, crop, profile["headlines"][0], preview,
                          threading.Event(), preview=True)
            rendered = Path(root)/"header-render.mp4"
            editor.render(profile, source, crop, profile["headlines"][0], rendered,
                          threading.Event(), preview=False)
            rendered_frame = Path(root)/"rendered-frame.jpg"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(rendered),
                "-frames:v", "1", "-vf", "scale=360:640", str(rendered_frame),
            ], check=True, timeout=30)
            with Image.open(preview) as preview_image, Image.open(rendered_frame) as frame_image:
                self.assertEqual(preview_image.size, (360, 640))
                preview_rgb=preview_image.convert("RGB")
                frame_rgb=frame_image.convert("RGB")
                for y in (20, 120, 200, 240, 500):
                    expected=preview_rgb.getpixel((5,y))
                    actual=frame_rgb.getpixel((5,y))
                    self.assertLess(max(abs(a-b) for a,b in zip(expected,actual)), 35,
                                    f"Preview and render diverged at y={y}: {expected} vs {actual}")
                self.assertLess(max(preview_rgb.getpixel((5,20))), 50,
                                "The video-derived header must remain darkened")
                below=preview_rgb.getpixel((5,240))
                self.assertGreater(below[0], below[1]*1.5,
                                   "The source video should begin below the 602 px header")


if __name__ == "__main__":
    unittest.main()
