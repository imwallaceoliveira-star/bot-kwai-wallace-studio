import tempfile
import threading
import time
import unittest
from pathlib import Path

from wallace_account_assembly import ProfileAssembly, normalize_handle, verification_required


PROFILE = "a" * 32


class FakeEditor:
    root = Path(".")

    def profile(self, profile_id):
        if profile_id != PROFILE:
            return None
        return dict(id=PROFILE, handle="@conta.atual", name="Conta", bio="Bio", platform="instagram")


class FakeMlabs:
    root = Path(".") / "studio_mlabs"
    calendar_sync_accounts = set()

    class Db:
        def __enter__(self): return self
        def __exit__(self, *args): return False

    def db(self): return self.Db()
    def binding(self, profile_id): return profile_id
    def account_running(self, db, account): return False


class FakeLocator:
    def __init__(self, text): self.text = text
    def inner_text(self, timeout=0): return self.text


class FakeSelectorLocator:
    def __init__(self, selector, visible, body="Editar perfil"):
        self.selector, self.visible, self.body = selector, visible, body
    @property
    def first(self): return self
    def is_visible(self, timeout=0): return self.selector in self.visible
    def inner_text(self, timeout=0): return self.body


class FakeProfileFormPage:
    def __init__(self, visible=()):
        self.visible = set(visible)
        self.url = "https://www.instagram.com/accounts/edit/"
    def locator(self, selector): return FakeSelectorLocator(selector, self.visible)
    def wait_for_timeout(self, milliseconds): time.sleep(min(milliseconds / 1000, 0.01))
    def goto(self, url, **kwargs): self.url = url


class FakeLoginLocator:
    def __init__(self, page, selector):
        self.page, self.selector = page, selector
        self.first = self
    def is_visible(self, timeout=0): return self.selector in self.page.visible
    def inner_text(self, timeout=0): return self.page.body
    def fill(self, value): self.page.filled[self.selector] = value
    def click(self):
        self.page.url = "https://www.instagram.com/"
        self.page.visible.clear()
    def press(self, key): self.click()


class FakeLoginPage:
    def __init__(self):
        self.url = "https://www.instagram.com/accounts/login/"
        self.body = "Entrar no Instagram"
        self.visible = {
            'input[placeholder*="nome de usuário" i]',
            'input[type="password"]',
            'button[type="submit"]',
        }
        self.filled = {}
    def locator(self, selector): return FakeLoginLocator(self, selector)
    def goto(self, url, **kwargs): self.url = url
    def wait_for_timeout(self, milliseconds): return None


class FakePage:
    def __init__(self, url="", text=""):
        self.url = url
        self.text = text
    def locator(self, selector): return FakeLocator(self.text)


class ProfileAssemblyTests(unittest.TestCase):
    def test_handle_validation_normalizes_at_but_rejects_invalid_characters(self):
        self.assertEqual(normalize_handle("@perfil.exemplo_2"), "perfil.exemplo_2")
        with self.assertRaises(ValueError): normalize_handle("perfil inválido")

    def test_verification_detection_uses_url_or_visible_page_text(self):
        self.assertTrue(verification_required(FakePage("https://www.instagram.com/challenge/123")))
        self.assertTrue(verification_required(FakePage("https://outlook.live.com/", "Enter the code we sent")))
        self.assertFalse(verification_required(FakePage("https://www.instagram.com/", "Perfil carregado")))

    def test_profile_form_detection_accepts_portuguese_accessible_labels(self):
        page = FakeProfileFormPage({
            'input[aria-label="Nome" i]',
            'input[aria-label="Username" i]',
            'textarea[aria-label="Biografia" i]',
        })
        fields = ProfileAssembly._instagram_profile_fields(page)
        self.assertTrue(all(fields))

    def test_login_redirect_is_detected_before_profile_edit(self):
        page = FakePage("https://www.instagram.com/accounts/login/?next=/accounts/edit/")
        self.assertTrue(ProfileAssembly._instagram_login_needed(page))

    def test_instagram_login_uses_localized_username_placeholder_and_fills_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            assembly = ProfileAssembly(directory, FakeEditor(), FakeMlabs())
            page = FakeLoginPage()
            assembly._login(page, "instagram", "", "secret-only-in-memory", "conta.teste",
                            PROFILE, threading.Event(), threading.Event())
            self.assertEqual(page.filled['input[placeholder*="nome de usuário" i]'], "conta.teste")
            self.assertEqual(page.filled['input[type="password"]'], "secret-only-in-memory")
            self.assertEqual(page.url, "https://www.instagram.com/")

    def test_login_without_detectable_fields_waits_instead_of_skipping(self):
        with tempfile.TemporaryDirectory() as directory:
            assembly = ProfileAssembly(directory, FakeEditor(), FakeMlabs())
            assembly.profile_form_wait_seconds = 0.01
            page = FakeProfileFormPage()
            page.url = "https://www.instagram.com/accounts/login/"
            resume = threading.Event()
            stop = threading.Event()
            errors = []
            worker = threading.Thread(target=lambda: self._capture_error(
                errors, lambda: assembly._wait_for_manual_login(page, "instagram", PROFILE, resume, stop)))
            worker.start()
            deadline = time.monotonic() + 2
            while assembly.state(PROFILE)["status"] != "waiting_verification" and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(assembly.state(PROFILE)["status"], "waiting_verification")
            self.assertTrue(worker.is_alive(), "The login step must wait for the user instead of continuing empty.")
            stop.set()
            resume.set()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertTrue(errors)

    def test_missing_profile_form_waits_for_user_and_retries_without_failing(self):
        with tempfile.TemporaryDirectory() as directory:
            assembly = ProfileAssembly(directory, FakeEditor(), FakeMlabs())
            assembly.profile_form_wait_seconds = 0.01
            page = FakeProfileFormPage()
            resume = threading.Event()
            stop = threading.Event()
            result = []
            worker = threading.Thread(target=lambda: result.extend(
                assembly._wait_for_instagram_profile_fields(page, PROFILE, resume, stop)))
            worker.start()
            deadline = time.monotonic() + 2
            while assembly.state(PROFILE)["status"] != "waiting_verification" and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(assembly.state(PROFILE)["status"], "waiting_verification")
            self.assertTrue(worker.is_alive(), "The browser workflow must remain open while the user intervenes.")
            page.visible.update({
                'input[aria-label="Nome" i]',
                'input[aria-label="Username" i]',
                'textarea[aria-label="Biografia" i]',
            })
            resume.set()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(result), 3)

    def test_state_persists_progress_without_any_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            assembly = ProfileAssembly(directory, FakeEditor(), FakeMlabs())
            assembly._save(PROFILE, "waiting_verification", "instagram", "Resolva o código", {
                "handle": "perfil", "name": "Conta", "bio": "Bio", "avatar": ""
            })
            state = assembly.state(PROFILE)
            self.assertEqual(state["status"], "waiting_verification")
            self.assertEqual(state["target"]["handle"], "perfil")
            self.assertNotIn("password", str(state).casefold())

    def test_start_rejects_missing_passwords_before_opening_a_browser(self):
        with tempfile.TemporaryDirectory() as directory:
            assembly = ProfileAssembly(directory, FakeEditor(), FakeMlabs())
            with self.assertRaisesRegex(ValueError, "usuário atual e a senha"):
                assembly.start(PROFILE, {"instagram_username": "conta"})
            self.assertEqual(assembly.state(PROFILE)["status"], "idle")

    @staticmethod
    def _capture_error(errors, callback):
        try:
            callback()
        except Exception as error:
            errors.append(error)


if __name__ == "__main__":
    unittest.main()
