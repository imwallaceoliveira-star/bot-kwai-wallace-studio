"""Regression tests for the opt-in Reel style presets (no production data)."""
import tempfile
import unittest
from pathlib import Path

from wallace_editor import Editor, overlay, video_slot, viral_header_config, viral_headline_layout


def profile(style="standard"):
    return {
        "name": "Perfil de teste", "handle": "@perfilteste", "theme": "white",
        "phrase_enabled": True, "verified": False, "watermark": False,
        "reel_style": style, "headlines": ["Parabéns você encontrou uma página feita para viralizar"],
    }


class ReelStylesTests(unittest.TestCase):
    def test_legacy_style_is_default(self):
        p = profile()
        p.pop("reel_style")
        top, height = video_slot(p, "Texto padrão")
        self.assertGreaterEqual(top, 370)
        self.assertEqual(height + top, 1920)
        image = overlay(p, "Texto padrão")
        self.assertEqual(image.size, (1080, 1920))
        self.assertEqual(image.getpixel((0, 0))[3], 255)

    def test_viral_layout_keeps_headline_above_video(self):
        p = profile("viral")
        headline = "Parabéns você encontrou uma página dedicada aos melhores vídeos"
        face, wrapped, gap, top = viral_headline_layout(headline)
        self.assertTrue(1 <= len(wrapped) <= 6)
        self.assertTrue(420 <= top <= 860)
        self.assertGreater(gap, 30)
        image = overlay(p, headline)
        self.assertEqual(image.getpixel((20, 30)), (0, 0, 0, 255))
        self.assertEqual(image.getpixel((20, top + 20))[3], 0)
        self.assertEqual(video_slot(p, headline), (top, 1920 - top))

    def test_original_has_no_graphic_layer(self):
        p = profile("original")
        self.assertEqual(video_slot(p, "Mesmo com headline salva"), (0, 1920))
        image = overlay(p, "Texto ignorado")
        self.assertEqual(image.getpixel((500, 500))[3], 0)
        self.assertEqual(image.getpixel((100, 1700))[3], 0)

    def test_viral_header_matches_reference_geometry_and_keeps_video_area_clear(self):
        p = profile("viral_header")
        headline = "Meu maior arrependimento foi não ter seguido essa página antes."
        top, height = video_slot(p, headline)
        self.assertEqual((top, height), (602, 1318))
        image = overlay(p, headline)
        self.assertEqual(image.size, (1080, 1920))
        self.assertEqual(image.getpixel((0, 0)), (0, 0, 0, 255))
        self.assertEqual(image.getpixel((0, top))[3], 0)
        self.assertEqual(viral_header_config(p)["logo_diameter"], 190)
        self.assertEqual(viral_header_config(p)["headline_y"], 434)

    def test_viral_header_geometry_is_saved_and_isolated_per_profile(self):
        with tempfile.TemporaryDirectory() as root:
            editor = Editor(root)
            p = profile("viral_header")
            p.update(platform="instagram", name="Perfil novo", handle="@perfilnovo",
                     headlines=["Headline própria"],
                     viral_header_settings={"logo_diameter": 220, "header_height": 640,
                                            "font_family": "inter"})
            saved = editor.save(p)
            persisted = editor.profile(saved["id"])
            self.assertEqual(persisted["reel_style"], "viral_header")
            self.assertEqual(persisted["viral_header_settings"]["logo_diameter"], 220)
            self.assertEqual(persisted["viral_header_settings"]["font_family"], "inter")
            self.assertEqual(video_slot(persisted, "Headline própria"), (640, 1280))
            duplicate = editor.manage_profile(saved["id"], "duplicate-profile")
            self.assertEqual(duplicate["viral_header_settings"], persisted["viral_header_settings"])

    def test_video_dark_header_opacity_is_part_of_the_same_overlay_layer(self):
        p = profile("viral_header")
        p["viral_header_settings"] = {"background_mode": "video_dark", "background_opacity": 93}
        image = overlay(p, "Headline no vídeo")
        self.assertEqual(image.getpixel((0, 0))[3], round(255 * 0.93))
        self.assertEqual(image.getpixel((0, 602))[3], 0)

    def test_styles_are_saved_per_profile_and_kept_when_duplicated(self):
        with tempfile.TemporaryDirectory() as root:
            editor = Editor(root)
            p = profile("viral")
            p["platform"] = "instagram"
            p["headlines"] = ["Headline escolhida para o perfil"]
            saved = editor.save(p)
            self.assertEqual(editor.profile(saved["id"])["reel_style"], "viral")
            copy = editor.manage_profile(saved["id"], "duplicate-profile")
            self.assertEqual(copy["reel_style"], "viral")
            # Switching mode must not overwrite another account's settings.
            original = profile("original")
            original["name"] = "Outro perfil"
            original["handle"] = "@outroperfil"
            original["headlines"] = []
            original["platform"] = "instagram"
            other = editor.save(original)
            self.assertEqual(editor.profile(other["id"])["reel_style"], "original")
            self.assertEqual(editor.profile(saved["id"])["reel_style"], "viral")

    def test_long_headline_never_overlaps_video(self):
        p = profile("viral")
        candidates = ["Parabéns você encontrou uma página que publica vídeos incríveis"] * 3
        try:
            top, height = video_slot(p, " ".join(candidates))
        except ValueError as exc:
            self.assertIn("Reduza", str(exc))
        else:
            self.assertLessEqual(top, 860)
            self.assertGreaterEqual(height, 1060)


if __name__ == "__main__":
    unittest.main()
