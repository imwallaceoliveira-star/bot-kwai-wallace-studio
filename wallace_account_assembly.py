"""Supervised setup of an existing Instagram profile and its mLabs session.

Passwords are accepted only in the start request and kept in worker memory; the
durable store contains progress and profile metadata, never credentials.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

PROFILE_ID = re.compile(r"^[0-9a-f]{32}$")
HANDLE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
ACTIVE_STATES = {"running", "waiting_verification", "waiting_ml_abs"}


def normalize_handle(value: str) -> str:
    value = str(value or "").strip().removeprefix("@").strip()
    if not HANDLE.fullmatch(value):
        raise ValueError("O @ deve ter de 1 a 30 letras, números, pontos ou sublinhados.")
    return value


def verification_required(page) -> bool:
    """Conservative challenge detection; never attempts to bypass a challenge."""
    url = str(getattr(page, "url", "") or "").casefold()
    if any(part in url for part in ("challenge", "two_factor", "checkpoint", "verify", "proofs")):
        return True
    try:
        text = page.locator("body").inner_text(timeout=1200).casefold()
    except Exception:
        return False
    signals = (
        "enter the code", "security code", "verification code", "two-factor",
        "two factor", "confirm your identity", "confirme sua identidade",
        "código de segurança", "codigo de segurança", "código de verificação",
        "verificação em duas etapas", "aprovar solicitação", "approve sign-in",
        "enter the 6-digit code", "we sent a code", "confirm it's you",
        "verify your identity", "digite o código", "digite o codigo",
        "confirme seu e-mail", "confirme seu email", "confirme seu número",
        "confirme seu numero", "código enviado", "codigo enviado",
    )
    return any(signal in text for signal in signals)


class ProfileAssembly:
    def __init__(self, root, editor, mlabs):
        self.root = Path(root) / "studio_editor"
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "profile_assembly.sqlite3"
        self.editor = editor
        self.mlabs = mlabs
        self.lock = threading.RLock()
        self.workers = {}
        self.resume_events = {}
        self.stop_events = {}
        self.profile_form_wait_seconds = 15
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS profile_assembly (
                profile TEXT PRIMARY KEY, status TEXT NOT NULL, stage TEXT NOT NULL,
                message TEXT NOT NULL, target TEXT NOT NULL, updated TEXT NOT NULL)""")
            db.execute("""UPDATE profile_assembly SET status='interrupted',
                message='O Studio foi fechado durante a montagem. Reabra a conta e retome o fluxo.',
                updated=? WHERE status IN ('running','waiting_verification','waiting_ml_abs')""",
                (datetime.now().isoformat(timespec="seconds"),))

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def state(self, profile_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM profile_assembly WHERE profile=?", (profile_id,)).fetchone()
        if not row:
            return dict(profile=profile_id, status="idle", stage="", message="", target={}, updated="")
        try:
            target = json.loads(row["target"] or "{}")
        except (TypeError, ValueError):
            target = {}
        return dict(profile=profile_id, status=row["status"], stage=row["stage"],
                    message=row["message"], target=target, updated=row["updated"])

    def _save(self, profile_id, status, stage, message, target=None):
        now = datetime.now().isoformat(timespec="seconds")
        with self.db() as db:
            if target is None:
                row = db.execute("SELECT target FROM profile_assembly WHERE profile=?", (profile_id,)).fetchone()
                target = json.loads(row["target"] or "{}") if row else {}
            db.execute("""INSERT INTO profile_assembly(profile,status,stage,message,target,updated)
                VALUES(?,?,?,?,?,?) ON CONFLICT(profile) DO UPDATE SET
                status=excluded.status,stage=excluded.stage,message=excluded.message,
                target=excluded.target,updated=excluded.updated""",
                (profile_id, status, stage, str(message)[:500],
                 json.dumps(target, ensure_ascii=False), now))

    def start(self, profile_id, secrets):
        if not PROFILE_ID.fullmatch(str(profile_id or "")):
            raise ValueError("Perfil inválido.")
        profile = self.editor.profile(profile_id)
        if not profile or profile.get("archived"):
            raise ValueError("Selecione um perfil ativo já cadastrado no Studio.")
        if profile.get("platform", "instagram") != "instagram":
            raise ValueError("A montagem automática está disponível para perfis existentes do Instagram.")
        handle = normalize_handle(profile.get("handle", ""))
        if not isinstance(secrets, dict):
            raise ValueError("Preencha os acessos para iniciar a montagem.")
        credentials = {key: str(secrets.get(key, "")).strip() for key in (
            "instagram_username", "instagram_password", "outlook_email", "outlook_password", "mlabs_email", "mlabs_password")}
        if not credentials["instagram_username"] or not credentials["instagram_password"]:
            raise ValueError("Informe o usuário atual e a senha da conta Instagram existente.")
        if not credentials["outlook_email"] or not credentials["outlook_password"]:
            raise ValueError("Informe o e-mail Outlook e a senha para receber códigos de verificação.")
        if not credentials["mlabs_email"] or not credentials["mlabs_password"]:
            raise ValueError("Informe o acesso da conta mLabs existente.")
        if any(len(value) > 500 for value in credentials.values()):
            raise ValueError("Um dos campos de acesso ultrapassa o tamanho permitido.")
        target = {"handle": handle, "name": str(profile.get("name") or "").strip()[:60],
                  "bio": str(profile.get("bio") or "")[:150],
                  "avatar": str(profile.get("avatar") or "")}
        with self.lock:
            worker = self.workers.get(profile_id)
            if worker and worker.is_alive():
                raise ValueError("A montagem deste perfil já está ativa.")
            if self.mlabs:
                with self.mlabs.db() as db:
                    account = self.mlabs.binding(profile_id)
                    if self.mlabs.account_running(db, account):
                        raise ValueError("Aguarde o envio atual deste perfil terminar antes de montar a conta.")
                if account in self.mlabs.calendar_sync_accounts:
                    raise ValueError("A sincronização do calendário deste perfil está ativa. Tente novamente depois.")
            resume_event = threading.Event()
            stop_event = threading.Event()
            self.resume_events[profile_id] = resume_event
            self.stop_events[profile_id] = stop_event
            self._save(profile_id, "running", "outlook", "Conferindo a sessão do Outlook…", target)
            worker = threading.Thread(target=self._run,
                args=(profile_id, target, credentials, resume_event, stop_event),
                name="profile-assembly-" + profile_id[:8], daemon=True)
            self.workers[profile_id] = worker
            worker.start()
        return self.state(profile_id)

    def resume(self, profile_id):
        state = self.state(profile_id)
        if state["status"] not in ("waiting_verification", "waiting_ml_abs", "interrupted"):
            raise ValueError("Esta montagem não está aguardando uma etapa para continuar.")
        with self.lock:
            event = self.resume_events.get(profile_id)
            if event:
                event.set()
                return self.state(profile_id)
        raise ValueError("A montagem foi interrompida com o Studio fechado. Inicie novamente e entre com os acessos para retomar.")

    def stop(self, profile_id):
        with self.lock:
            event = self.stop_events.get(profile_id)
            if event:
                event.set()
            resume = self.resume_events.get(profile_id)
            if resume:
                resume.set()
        self._save(profile_id, "stopped", "", "Montagem parada por você.")
        return self.state(profile_id)

    def _wait_user(self, profile_id, stage, message, page, resume_event, stop_event, require_challenge=False):
        self._save(profile_id, "waiting_verification", stage, message)
        while True:
            if stop_event.is_set():
                raise InterruptedError("Montagem parada por você.")
            if require_challenge and not verification_required(page):
                return
            if resume_event.wait(.5):
                resume_event.clear()
                if stop_event.is_set():
                    raise InterruptedError("Montagem parada por você.")
                if require_challenge and verification_required(page):
                    self._save(profile_id, "waiting_verification", stage,
                               "A verificação ainda aparece. Resolva-a na janela oficial e clique em Continuar.")
                    continue
                return

    @staticmethod
    def _first_visible(page, selectors):
        for selector in selectors:
            try:
                item = page.locator(selector).first
                if item.is_visible(timeout=250):
                    return item
            except Exception:
                pass
        return None

    @staticmethod
    def _login_selectors(kind, field):
        """Accessible and DOM fallbacks for the current localized sign-in forms."""
        selectors = {
            "instagram": {
                "user": [
                    'input[name="username"]', 'input[autocomplete="username"]',
                    'input[placeholder*="nome de usuário" i]',
                    'input[placeholder*="celular" i]', 'input[placeholder*="email" i]',
                    'input[aria-label*="nome de usuário" i]',
                    'input[aria-label*="celular" i]', 'input[aria-label*="email" i]',
                    'input[type="email"]',
                    'input:not([type="password"]):not([type="hidden"]):not([type="submit"]):not([type="button"])',
                ],
                "password": [
                    'input[name="password"]', 'input[autocomplete="current-password"]',
                    'input[placeholder*="senha" i]', 'input[placeholder*="password" i]',
                    'input[aria-label*="senha" i]', 'input[type="password"]',
                ],
            },
            "outlook": {
                "user": [
                    'input[name="loginfmt"]', 'input[autocomplete="username"]',
                    'input[type="email"]', 'input[placeholder*="email" i]',
                    'input[aria-label*="email" i]', 'input[type="text"]',
                ],
                "password": [
                    'input[name="passwd"]', 'input[autocomplete="current-password"]',
                    'input[name="password"]', 'input[type="password"]',
                ],
            },
            "mlabs": {
                "user": [
                    'input[type="email"]', 'input[name="email"]', 'input[name="username"]',
                    'input[autocomplete="username"]', 'input[placeholder*="email" i]',
                    'input[placeholder*="usuário" i]', 'input[placeholder*="e-mail" i]',
                    'input[aria-label*="email" i]', 'input[type="text"]',
                ],
                "password": [
                    'input[type="password"]', 'input[autocomplete="current-password"]',
                    'input[name="password"]', 'input[placeholder*="senha" i]',
                    'input[aria-label*="senha" i]',
                ],
            },
        }
        return selectors[kind][field]

    def _wait_for_visible(self, page, selectors, stop_event, seconds=None):
        deadline = time.monotonic() + (self.profile_form_wait_seconds if seconds is None else seconds)
        while True:
            if stop_event.is_set():
                raise InterruptedError("Montagem parada por você.")
            found = self._first_visible(page, selectors)
            if found:
                return found
            if time.monotonic() >= deadline:
                return None
            page.wait_for_timeout(300)

    @staticmethod
    def _login_route_detected(page, kind):
        url = str(getattr(page, "url", "") or "").casefold()
        route_markers = {
            "instagram": ("/accounts/login", "/login"),
            "outlook": ("/login", "/signin", "/sign-in", "login.srf", "oauth"),
            "mlabs": ("/login", "/signin", "/sign-in", "/auth"),
        }
        return any(marker in url for marker in route_markers[kind])

    @staticmethod
    def _login_page_detected(page, kind):
        if ProfileAssembly._login_route_detected(page, kind):
            return True
        try:
            text = page.locator("body").inner_text(timeout=800).casefold()
        except Exception:
            return False
        phrases = {
            "instagram": ("entrar no instagram", "log in to instagram", "phone number, username, or email"),
            "outlook": ("entrar", "sign in", "enter password", "digite sua senha"),
            "mlabs": ("entrar", "login", "e-mail", "senha", "password"),
        }
        return any(phrase in text for phrase in phrases[kind])

    def _wait_for_manual_login(self, page, kind, profile_id, resume_event, stop_event):
        label = {"outlook": "Outlook", "instagram": "Instagram", "mlabs": "mLabs"}[kind]
        while True:
            self._save(
                profile_id, "waiting_verification", kind,
                f"A montagem aguarda o login do {label} nesta janela. Ela continuará quando o acesso for concluído.",
            )
            if verification_required(page):
                self._wait_user(
                    profile_id, kind,
                    f"Resolva o código ou a verificação do {label} nesta janela e clique em Continuar.",
                    page, resume_event, stop_event, True,
                )
            else:
                self._wait_user(
                    profile_id, kind,
                    f"A montagem não identificou os campos de acesso do {label}. Conclua o login nesta janela e clique em Continuar.",
                    page, resume_event, stop_event,
                )
            deadline = time.monotonic() + self.profile_form_wait_seconds
            while time.monotonic() < deadline:
                if stop_event.is_set():
                    raise InterruptedError("Montagem parada por você.")
                if self._login_rejected(page, kind):
                    raise RuntimeError(f"{label} recusou o acesso informado. Confira o usuário e a senha e tente novamente.")
                if verification_required(page):
                    break
                if not self._login_page_detected(page, kind):
                    return
                page.wait_for_timeout(300)

    @staticmethod
    def _instagram_profile_fields(page):
        """Find the edit-profile inputs across Instagram's English and Portuguese UI."""
        return (
            ProfileAssembly._first_visible(page, [
                'input[name="fullName"]', 'input[name="full_name"]', 'input[name="name"]',
                'input[autocomplete="name"]', 'input[aria-label="Full name" i]',
                'input[aria-label="Name" i]', 'input[aria-label="Nome completo" i]',
                'input[aria-label="Nome" i]', 'input[placeholder="Full name" i]',
                'input[placeholder="Name" i]', 'input[placeholder="Nome completo" i]',
                'input[placeholder="Nome" i]',
            ]),
            ProfileAssembly._first_visible(page, [
                'input[name="username"]', 'input[autocomplete="username"]',
                'input[aria-label="Username" i]', 'input[aria-label="Nome de usuário" i]',
                'input[placeholder="Username" i]', 'input[placeholder="Nome de usuário" i]',
            ]),
            ProfileAssembly._first_visible(page, [
                'textarea[name="biography"]', 'textarea[name="bio"]',
                'textarea[aria-label="Bio" i]', 'textarea[aria-label="Biografia" i]',
                'textarea[placeholder="Bio" i]', 'textarea[placeholder="Biografia" i]',
            ]),
        )

    @staticmethod
    def _instagram_login_needed(page):
        try:
            if "/accounts/login" in str(getattr(page, "url", "")).casefold():
                return True
            return page.locator('input[name="password"]').first.is_visible(timeout=250)
        except Exception:
            return False

    def _wait_for_instagram_profile_fields(self, page, profile_id, resume_event, stop_event):
        edit_url = "https://www.instagram.com/accounts/edit/"
        deadline = time.monotonic() + self.profile_form_wait_seconds
        while True:
            if stop_event.is_set():
                raise InterruptedError("Montagem parada por você.")
            if verification_required(page):
                self._wait_user(
                    profile_id, "instagram_profile",
                    "O Instagram pediu uma verificação. Resolva-a na janela e clique em Continuar.",
                    page, resume_event, stop_event, True,
                )
                if stop_event.is_set():
                    raise InterruptedError("Montagem parada por você.")
                page.goto(edit_url, wait_until="domcontentloaded", timeout=45000)
                deadline = time.monotonic() + self.profile_form_wait_seconds
                continue

            fields = self._instagram_profile_fields(page)
            if all(fields):
                return fields
            if time.monotonic() < deadline:
                page.wait_for_timeout(350)
                continue

            if self._instagram_login_needed(page):
                message = (
                    "A janela do Instagram continua no login. Conclua o acesso ou a verificação "
                    "na janela oficial e clique em Continuar; vou reabrir Editar perfil."
                )
            else:
                message = (
                    "Mantive a janela aberta, mas o Instagram não mostrou os campos de nome, @ e bio. "
                    "Confira o login e abra Editar perfil nessa janela; depois clique em Continuar."
                )
            self._wait_user(profile_id, "instagram_profile", message, page, resume_event, stop_event)
            if stop_event.is_set():
                raise InterruptedError("Montagem parada por você.")

            # If the user completed a login or the site redirected elsewhere, return to
            # the official edit form. If they already opened it manually, keep that page.
            current_url = str(getattr(page, "url", "")).casefold()
            if not self._instagram_login_needed(page) and "/accounts/edit" not in current_url:
                page.goto(edit_url, wait_until="domcontentloaded", timeout=45000)
            deadline = time.monotonic() + self.profile_form_wait_seconds

    @staticmethod
    def _login_rejected(page, kind):
        try:
            text = page.locator("body").inner_text(timeout=1200).casefold()
        except Exception:
            return False
        messages = {
            "outlook": ("your account or password is incorrect", "a senha está incorreta", "password is incorrect", "sua senha está incorreta"),
            "instagram": ("the password you entered is incorrect", "senha que você digitou está incorreta", "incorrect password", "senha incorreta"),
            "mlabs": ("e-mail ou senha inválidos", "email ou senha invalidos", "senha incorreta", "acesso inválido"),
        }
        return any(message in text for message in messages.get(kind, ()))

    def _login(self, page, kind, email, password, username, profile_id, resume_event, stop_event):
        label = {"outlook": "Outlook", "instagram": "Instagram", "mlabs": "mLabs"}[kind]
        if kind == "outlook":
            page.goto("https://outlook.live.com/mail/0/", wait_until="domcontentloaded", timeout=45000)
        elif kind == "instagram":
            page.goto("https://www.instagram.com/accounts/login/", wait_until="domcontentloaded", timeout=45000)
        else:
            page.goto("https://publish.mlabs.io/", wait_until="domcontentloaded", timeout=45000)
        user_selectors = self._login_selectors(kind, "user")
        password_selectors = self._login_selectors(kind, "password")
        user = self._wait_for_visible(page, user_selectors, stop_event, seconds=5)
        pwd = self._first_visible(page, password_selectors)
        login_page = self._login_page_detected(page, kind)

        # A saved browser session is already authenticated. Never type credentials
        # into an unrelated field on an authenticated page.
        if not user and not pwd:
            if login_page:
                self._wait_for_manual_login(page, kind, profile_id, resume_event, stop_event)
            if verification_required(page):
                self._wait_user(profile_id, kind,
                    f"Resolva a verificação do {label} nesta janela e clique em Continuar.",
                    page, resume_event, stop_event, True)
        else:
            login_value = username if kind == "instagram" else email
            if user:
                user.fill(login_value)
            if not pwd and user:
                submit = self._first_visible(page, [
                    'button[type="submit"]', 'input[type="submit"]',
                    'button:has-text("Avançar")', 'button:has-text("Next")',
                    'button:has-text("Continuar")', 'button:has-text("Continue")',
                ])
                if submit:
                    submit.click()
                pwd = self._wait_for_visible(page, password_selectors, stop_event, seconds=10)
            if pwd:
                pwd.fill(password)
                submit = self._first_visible(page, [
                    'button[type="submit"]', 'input[type="submit"]',
                    'button:has-text("Entrar")', 'button:has-text("Log in")',
                    'button:has-text("Sign in")', 'button:has-text("Continuar")',
                ])
                if submit:
                    submit.click()
                else:
                    # The form may be submitted with Enter when the site has no
                    # accessible submit button.
                    try:
                        pwd.press("Enter")
                    except Exception:
                        self._wait_for_manual_login(page, kind, profile_id, resume_event, stop_event)
                page.wait_for_timeout(1600)
            elif login_page:
                self._wait_for_manual_login(page, kind, profile_id, resume_event, stop_event)

        if verification_required(page):
            self._wait_user(profile_id, kind, f"Resolva a verificação do {label} nesta janela. Quando terminar, clique em Continuar.", page, resume_event, stop_event, True)
        if self._login_rejected(page, kind):
            raise RuntimeError(f"{label} recusou o acesso informado. Confira o usuário e a senha e tente novamente.")
        if self._login_page_detected(page, kind) and (
            self._first_visible(page, user_selectors) or self._first_visible(page, password_selectors)
        ) or self._login_route_detected(page, kind):
            self._wait_for_manual_login(page, kind, profile_id, resume_event, stop_event)

    def _update_instagram(self, page, profile_id, target, resume_event, stop_event):
        self._save(profile_id, "running", "instagram_profile", "Atualizando nome, @ e bio do perfil…")
        page.goto("https://www.instagram.com/accounts/edit/", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1200)
        fields = self._wait_for_instagram_profile_fields(page, profile_id, resume_event, stop_event)
        for field, value in zip(fields, (target["name"], target["handle"], target["bio"])):
            field.fill(value)
        avatar = target.get("avatar")
        if avatar:
            asset = (self.editor.root / avatar).resolve()
            if asset.parent != self.editor.root.resolve() or not asset.is_file():
                raise RuntimeError("A logo salva no Studio não foi encontrada; confira a imagem do perfil.")
            try:
                upload = page.locator('input[type="file"]').first
                if upload.count() == 0:
                    try:
                        page.get_by_role("button", name=re.compile(r"change photo|alterar foto|mudar foto", re.I)).first.click(timeout=1200)
                    except Exception:
                        pass
                    upload = page.locator('input[type="file"]').first
                if upload.count() == 0:
                    raise RuntimeError("Não localizei o envio de foto do Instagram. A bio e o nome não foram confirmados.")
                upload.set_input_files(str(asset))
                page.wait_for_timeout(800)
            except RuntimeError:
                raise
            except Exception:
                raise RuntimeError("Não consegui selecionar a logo na janela do Instagram.") from None
        submit = self._first_visible(page, ['button[type="submit"]'])
        if submit:
            submit.click()
        else:
            try:
                page.get_by_role("button", name=re.compile(r"save|submit|salvar|enviar", re.I)).first.click(timeout=1500)
            except Exception:
                raise RuntimeError("Não localizei o botão para salvar no Instagram. Confira os campos antes de continuar.") from None
        page.wait_for_timeout(1200)
        if verification_required(page):
            self._wait_user(profile_id, "instagram_profile", "Confirme a alteração do perfil na janela oficial e clique em Continuar.", page, resume_event, stop_event, True)
        # Reopen the official edit form so the result is read back from Instagram,
        # instead of treating a click as proof that the server accepted the change.
        page.goto("https://www.instagram.com/accounts/edit/", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(700)
        if verification_required(page):
            self._wait_user(profile_id, "instagram_profile", "O Instagram pediu uma confirmação para conferir as alterações. Resolva-a e clique em Continuar.", page, resume_event, stop_event, True)
            page.goto("https://www.instagram.com/accounts/edit/", wait_until="domcontentloaded", timeout=45000)
        checks = ((['input[name="fullName"]', 'input[name="name"]'], target["name"]),
                  (['input[name="username"]'], target["handle"]),
                  (['textarea[name="biography"]'], target["bio"]))
        for selectors, expected in checks:
            field = self._first_visible(page, selectors)
            if not field or field.input_value(timeout=1500).strip() != expected.strip():
                raise RuntimeError("O Instagram não confirmou nome, @ e bio salvos. Confira o perfil na janela antes de continuar.")

    def _run(self, profile_id, target, credentials, resume_event, stop_event):
        context = None
        try:
            from playwright.sync_api import sync_playwright
            if stop_event.is_set():
                raise InterruptedError("Montagem parada por você.")
            self._save(profile_id, "running", "outlook", "Conferindo a sessão do Outlook…")
            with sync_playwright() as playwright:
                user_data = Path(self.mlabs.root) / ("chrome_" + self.mlabs.binding(profile_id))
                user_data.mkdir(parents=True, exist_ok=True)
                context = playwright.chromium.launch_persistent_context(str(user_data), channel="chrome", headless=False)
                outlook_page = context.pages[0] if context.pages else context.new_page()
                outlook_page.set_default_timeout(9000)
                self._login(outlook_page, "outlook", credentials["outlook_email"], credentials["outlook_password"], "", profile_id, resume_event, stop_event)
                if stop_event.is_set(): raise InterruptedError("Montagem parada por você.")
                self._save(profile_id, "running", "instagram_login", "Entrando no Instagram existente…")
                instagram_page = context.new_page()
                instagram_page.set_default_timeout(9000)
                self._login(instagram_page, "instagram", "", credentials["instagram_password"], credentials["instagram_username"], profile_id, resume_event, stop_event)
                self._update_instagram(instagram_page, profile_id, target, resume_event, stop_event)
                if stop_event.is_set(): raise InterruptedError("Montagem parada por você.")
                self._save(profile_id, "running", "mlabs_login", "Abrindo a sessão mLabs deste perfil…")
                mlabs_page = context.new_page()
                mlabs_page.set_default_timeout(9000)
                self._login(mlabs_page, "mlabs", credentials["mlabs_email"], credentials["mlabs_password"], "", profile_id, resume_event, stop_event)
                self._save(profile_id, "waiting_ml_abs", "mlabs_link", "Faça ou confirme o vínculo do Instagram na mLabs nesta janela. Depois clique em Continuar.")
                while not stop_event.is_set() and not resume_event.wait(.5):
                    pass
                resume_event.clear()
                if stop_event.is_set(): raise InterruptedError("Montagem parada por você.")
                self._save(profile_id, "completed", "done", "Nome, @ e bio confirmados no Instagram. Confira a logo e o vínculo na mLabs antes de usar o Explorar.")
        except InterruptedError as error:
            self._save(profile_id, "stopped", "", str(error))
        except (RuntimeError, ValueError) as error:
            safe = str(error)[:300]
            self._save(profile_id, "failed", "error", safe)
        except Exception as error:
            # Do not persist browser URLs, HTML, passwords, or raw exception details.
            detail = str(error).casefold()
            safe = ("Feche a janela Chrome já aberta deste perfil e tente novamente."
                    if "already in use" in detail or "processsingleton" in detail
                    else "A automação não conseguiu confirmar esta etapa. Confira as janelas oficiais e tente novamente.")
            self._save(profile_id, "failed", "error", safe)
        finally:
            if context:
                try: context.close()
                except Exception: pass
            credentials.clear()
            with self.lock:
                self.workers.pop(profile_id, None)
                self.resume_events.pop(profile_id, None)
                self.stop_events.pop(profile_id, None)


def register_account_assembly(app, studio):
    from flask import jsonify, request
    automation = ProfileAssembly(studio.root, app.editor, getattr(app, "mlabs", None))
    app.profile_assembly = automation

    @app.get("/api/account-assembly/state")
    def account_assembly_state():
        profile_id = str(request.args.get("profile", ""))
        if not PROFILE_ID.fullmatch(profile_id):
            return jsonify(error="Perfil inválido."), 400
        if not app.editor.profile(profile_id):
            return jsonify(error="Perfil não encontrado."), 404
        return jsonify(automation.state(profile_id))

    @app.post("/api/account-assembly/start")
    def account_assembly_start():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict): return jsonify(error="Dados inválidos."), 400
        try:
            state = automation.start(str(data.get("profile", "")), data.get("secrets"))
            return jsonify(state)
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.post("/api/account-assembly/continue")
    def account_assembly_continue():
        data = request.get_json(silent=True) or {}
        try:
            return jsonify(automation.resume(str(data.get("profile", ""))))
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.post("/api/account-assembly/stop")
    def account_assembly_stop():
        data = request.get_json(silent=True) or {}
        profile_id = str(data.get("profile", ""))
        if not PROFILE_ID.fullmatch(profile_id): return jsonify(error="Perfil inválido."), 400
        return jsonify(automation.stop(profile_id))

