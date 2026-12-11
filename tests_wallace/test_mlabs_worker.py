import sqlite3
import unittest
from unittest.mock import patch

import wallace_mlabs_worker as worker
from wallace_mlabs_worker import (
    TEST_REELS_CONFIRMATION_ERROR,
    batch_network,
    caption_matches,
    batch_failure_must_pause,
    browser_session_start_hint,
    apply_reel_cover_with_retry,
    closed_session_recovery,
    check_reel_size_rejection,
    reel_size_rejection,
    ReelSizeRejected,
    MlabsCharacterLimitRejected,
    mlabs_character_limit_rejection,
    check_mlabs_character_limit_rejection,
    classify_mlabs_expired_access,
    dismiss_known_mlabs_black_friday_promo,
    prepare_test_reels_before_upload,
    reopen_publisher_form,
    submission_needs_review_but_can_continue,
    schedule_date_value_matches,
    set_schedule_date,
)


class BrowserSessionStartHintTests(unittest.TestCase):
    def test_black_friday_popup_clicks_known_close_and_verifies_dialog_hidden(self):
        class Modal:
            def __init__(self):
                self.visible=True
                self.close_clicks=0
            def count(self):return 1
            def is_visible(self):return self.visible
            def locator(self,_selector):return Close(self)
            def wait_for(self,state,timeout):
                if state=='hidden' and not self.visible:return
                raise TimeoutError('dialog remains visible')

        class Close:
            def __init__(self,modal):self.modal=modal
            def count(self):return 1
            def is_visible(self):return self.modal.visible
            def is_enabled(self):return True
            def click(self,**_kwargs):
                self.modal.close_clicks+=1
                self.modal.visible=False
            def evaluate(self,_script):self.modal.visible=False

        class Frame:
            def __init__(self,modal):self.modal=modal
            def locator(self,_selector):return self.modal

        class Page:
            url='https://publish.mlabs.io/schedule/new'
            def __init__(self):
                self.modal=Modal()
                self.frames=[Frame(self.modal)]

        page=Page()
        self.assertTrue(dismiss_known_mlabs_black_friday_promo(page))
        self.assertFalse(page.modal.visible)
        self.assertEqual(page.modal.close_clicks,1)

    def test_social_network_expiry_popup_is_classified_as_reconnect_required(self):
        popup = (
            'Ops... Algumas redes sociais estão expiradas. '
            'Gostaria de reconectar antes de começar o seu agendamento? '
            'Caso você não reconecte, seus posts não serão agendados!'
        )
        self.assertEqual(classify_mlabs_expired_access(popup), ('social_networks', ''))
        self.assertTrue(batch_failure_must_pause(
            RuntimeError('Acesso mLabs expirado · redes sociais desconectadas.'),
            False, False, 'carregar a publicação da mLabs',
        ))
        self.assertIsNone(classify_mlabs_expired_access('Nenhuma rede social expirada.'))

    def test_subscription_expiry_notice_keeps_profile_usable_through_the_stated_day(self):
        notice='Seu período de teste expirou. O acesso é válido até 19/10/2026.'
        self.assertIsNone(classify_mlabs_expired_access(notice,today=worker.datetime(2026,10,19).date()))
        self.assertEqual(
            classify_mlabs_expired_access(notice,today=worker.datetime(2026,10,20).date()),
            ('subscription','2026-10-19'),
        )
        self.assertEqual(
            classify_mlabs_expired_access('Acesso expirado, reconecte agora.',today=worker.datetime(2026,10,17).date()),
            ('subscription',''),
        )

    def test_inactive_profile_expiry_on_plans_page_is_classified(self):
        plans_page=(
            'Personalize seu plano. Escolha os produtos para cada perfil. '
            'Perfis: 1. Novo Perfil. Inativo. Expirado em: 18/10/2026.'
        )
        self.assertEqual(
            classify_mlabs_expired_access(plans_page,today=worker.datetime(2026,10,20).date()),
            ('subscription','2026-10-18'),
        )
        self.assertIsNone(
            classify_mlabs_expired_access(plans_page,today=worker.datetime(2026,10,18).date())
        )
        self.assertTrue(worker.is_mlabs_plans_url('https://mlabsplans.mlabs.io'))
        self.assertTrue(worker.is_mlabs_plans_url('https://mlabsplans.mlabs.io/'))
        self.assertFalse(worker.is_mlabs_plans_url('https://publish.mlabs.io/schedule/new'))

    def test_plans_redirect_checks_expiry_without_navigating_back_to_publisher(self):
        expired=(
            'Personalize seu plano. Perfis: 1. Novo Perfil. '
            'Inativo. Expirado em: 18/10/2026.'
        )

        class Body:
            def inner_text(self, **_kwargs):
                return expired

        class Page:
            url='about:blank'

            def __init__(self):
                self.navigations=[]
                self.waits=0

            def goto(self, target, **_kwargs):
                self.navigations.append(target)
                self.url='https://mlabsplans.mlabs.io'

            def locator(self, _selector):
                return Body()

            def wait_for_timeout(self, _milliseconds):
                self.waits+=1

        page=Page()

        def check_access():
            issue=classify_mlabs_expired_access(page.locator('body').inner_text())
            if issue:
                raise RuntimeError('Acesso mLabs expirado · reconexão necessária.')

        with patch.object(worker,'publisher_ready',return_value=False):
            with self.assertRaisesRegex(RuntimeError,'Acesso mLabs expirado'):
                worker.wait_for_login_then_open_schedule(
                    page,lambda _message: None,lambda: None,check_access=check_access
                )
        self.assertEqual(page.navigations,['https://publish.mlabs.io/schedule/new'])
        self.assertEqual(page.waits,0)

    def test_plans_redirect_is_not_fought_while_subscription_page_loads(self):
        class Body:
            def inner_text(self, **_kwargs):
                return 'Personalize seu plano'

        class Page:
            url='about:blank'

            def __init__(self):
                self.navigations=[]
                self.waits=0

            def goto(self, target, **_kwargs):
                self.navigations.append(target)
                self.url='https://mlabsplans.mlabs.io'

            def locator(self, _selector):
                return Body()

            def wait_for_timeout(self, _milliseconds):
                self.waits+=1

        page=Page()
        checks=0

        def stop_after_plans_wait():
            nonlocal checks
            checks+=1
            if checks==2:
                raise InterruptedError()

        with patch.object(worker,'publisher_ready',return_value=False):
            with self.assertRaises(InterruptedError):
                worker.wait_for_login_then_open_schedule(
                    page,lambda _message: None,stop_after_plans_wait,
                    check_access=lambda: classify_mlabs_expired_access(page.locator('body').inner_text()),
                )
        self.assertEqual(page.navigations,['https://publish.mlabs.io/schedule/new'])
        self.assertEqual(page.waits,1)

    def test_schedule_wait_stops_immediately_when_reconnect_popup_is_visible(self):
        popup = 'Algumas redes sociais estão expiradas. Reconectar? Seus posts não serão agendados.'

        class Body:
            def inner_text(self, **_kwargs):
                return popup

        class Page:
            url = 'https://publish.mlabs.io/schedule/new'

            def __init__(self):
                self.waits = 0

            def goto(self, target, **_kwargs):
                self.url = target

            def locator(self, _selector):
                return Body()

            def wait_for_timeout(self, _milliseconds):
                self.waits += 1

        page = Page()

        def check_access():
            issue = classify_mlabs_expired_access(page.locator('body').inner_text())
            if issue:
                raise RuntimeError('Acesso mLabs expirado · redes sociais desconectadas.')

        with patch.object(worker, 'publisher_ready', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'redes sociais desconectadas'):
                worker.wait_for_login_then_open_schedule(
                    page, lambda _message: None, lambda: None, check_access=check_access
                )
        self.assertEqual(page.waits, 0)

    def test_exact_caption_preserves_japanese_unicode_and_line_breaks(self):
        import unicodedata

        expected='静かな海🌙\nおやすみ #新しいアカウント'
        self.assertTrue(caption_matches(expected,expected,exact=True))
        self.assertTrue(caption_matches(expected.replace('\n','\r\n'),expected,exact=True))
        self.assertFalse(caption_matches(expected.replace('\n',' '),expected,exact=True))
        self.assertTrue(caption_matches('normal   caption','normal caption'))
        self.assertTrue(caption_matches('legenda\u00a0com\u200b marcador','legenda com marcador',exact=True))
        accented='Ação, você e coração #novela'
        decomposed=unicodedata.normalize('NFD',accented)
        self.assertTrue(caption_matches(decomposed,accented,exact=True))
        self.assertTrue(caption_matches(decomposed,accented))
        joined_emoji='Legenda 👩\u200d🚀 #Reels'
        mlabs_editor_value=joined_emoji.replace('\u200d','')
        self.assertTrue(caption_matches(mlabs_editor_value,joined_emoji))
        self.assertFalse(caption_matches(mlabs_editor_value,joined_emoji,exact=True))
        self.assertTrue(caption_matches('legenda principal\nAssinatura salva no perfil','legenda principal'))
        self.assertFalse(caption_matches('legenda principal\nAssinatura salva no perfil','legenda principal',exact=True))

    def test_caption_confirmation_waits_for_the_controlled_editor_to_update(self):
        expected='Legenda do Reel com atualização assíncrona'

        class EmptyLocator:
            def count(self): return 0

        class Field:
            def __init__(self):
                self.value=''
                self.pending=''
                self.attrs='Legenda do post'

            def is_visible(self): return True
            def is_enabled(self): return True
            def scroll_into_view_if_needed(self): return None
            def fill(self, value, timeout=None): self.pending=value
            def evaluate(self, expression, timeout=None):
                if 'getAttribute' in expression: return self.attrs
                return self.value

        class FieldsLocator:
            def __init__(self, field): self.field=field
            def count(self): return 1
            def nth(self, _index): return self.field

        class Page:
            def __init__(self):
                self.field=Field()
                self.waited=0

            def get_by_placeholder(self, _pattern): return EmptyLocator()
            def get_by_label(self, _pattern): return EmptyLocator()
            def locator(self, selector):
                if selector.startswith('textarea, input[type="text"]'):
                    return FieldsLocator(self.field)
                return EmptyLocator()
            def wait_for_timeout(self, milliseconds):
                self.waited+=milliseconds
                if self.waited>=400:
                    self.field.value=self.field.pending

        page=Page()
        self.assertTrue(worker.set_batch_caption(page,expected))
        self.assertGreaterEqual(page.waited,400)

    def test_caption_editor_discovery_waits_for_async_upload_render(self):
        expected='Legenda após processar o vídeo'

        class EmptyLocator:
            def count(self): return 0

        class Field:
            def __init__(self):
                self.visible=False
                self.value=''
                self.attrs='Legenda do post'

            def is_visible(self): return self.visible
            def is_enabled(self): return True
            def scroll_into_view_if_needed(self): return None
            def fill(self, value, timeout=None): self.value=value
            def evaluate(self, expression, timeout=None):
                if 'getAttribute' in expression: return self.attrs
                return self.value

        class FieldsLocator:
            def __init__(self, field): self.field=field
            def count(self): return 1
            def nth(self, _index): return self.field

        class Page:
            def __init__(self):
                self.field=Field()
                self.waited=0

            def get_by_placeholder(self, _pattern): return EmptyLocator()
            def get_by_label(self, _pattern): return EmptyLocator()
            def locator(self, selector):
                if selector.startswith('textarea, input[type="text"]'):
                    return FieldsLocator(self.field)
                return EmptyLocator()
            def wait_for_timeout(self, milliseconds):
                self.waited+=milliseconds
                if self.waited>=500:
                    self.field.visible=True

        page=Page()
        self.assertTrue(worker.set_batch_caption(page,expected))
        self.assertGreaterEqual(page.waited,500)

    def test_network_reads_sqlite_batch_rows_for_facebook(self):
        connection=sqlite3.connect(':memory:')
        connection.row_factory=sqlite3.Row
        try:
            row=connection.execute("SELECT 'facebook_page' AS network").fetchone()
            self.assertEqual(batch_network(row),'facebook_page')
            empty=connection.execute('SELECT NULL AS network').fetchone()
            self.assertEqual(batch_network(empty),'instagram')
        finally:
            connection.close()

    def test_uncertain_confirmation_moves_to_next_reel_without_retry(self):
        error=RuntimeError('Confira na mLabs se este agendamento foi aceito antes de reenviar.')
        self.assertTrue(submission_needs_review_but_can_continue(error,True,False,'confirmar o agendamento/publicação na mLabs'))
        self.assertFalse(submission_needs_review_but_can_continue(error,False,False,'confirmar o agendamento/publicação na mLabs'))
        self.assertFalse(submission_needs_review_but_can_continue(error,True,True,'confirmar o agendamento/publicação na mLabs'))
        self.assertFalse(submission_needs_review_but_can_continue(error,True,False,'reconectar à mLabs'))
    def test_closed_session_pauses_without_automatic_requeue_or_retry(self):
        self.assertEqual(closed_session_recovery(True,True),'pause_review')
        self.assertEqual(closed_session_recovery(False,True),'pause_retry')
        self.assertEqual(closed_session_recovery(False,False),'continue')
    def test_explicit_300mb_rejection_is_safe_to_skip_after_click(self):
        self.assertTrue(reel_size_rejection('O Instagram Reels não aceita vídeos com mais de 300mb. Os vídeos inválidos serão descartados.'))
        self.assertFalse(reel_size_rejection('Confira na mLabs se este agendamento foi aceito.'))
        class Body:
            def inner_text(self, **_kwargs):
                return 'O Instagram Reels não aceita vídeos com mais de 300mb.'
        class Page:
            def locator(self, _selector):
                return Body()
        with self.assertRaises(ReelSizeRejected) as caught:
            check_reel_size_rejection(Page())
        self.assertFalse(batch_failure_must_pause(caught.exception, True, False, 'confirmar o agendamento/publicação na mLabs'))

    def test_systemic_upload_and_composer_failures_pause_without_cascade(self):
        cases = (
            ('aguardar o processamento do vídeo', 'A mLabs não confirmou o processamento.'),
            ('abrir o formulário de publicação', 'A tela de publicação não voltou.'),
        )
        for stage, message in cases:
            with self.subTest(stage=stage):
                self.assertTrue(batch_failure_must_pause(
                    RuntimeError(message), False, False, stage
                ))

    def test_cover_failure_is_item_level_and_does_not_pause_batch(self):
        self.assertFalse(batch_failure_must_pause(
            RuntimeError('A mLabs não confirmou a capa do Reel após 2 tentativas; o item foi preservado para nova tentativa.'),
            False, False, 'aplicar a capa do Reel',
        ))

    def test_cover_apply_retries_before_reporting_failure(self):
        class Page:
            def __init__(self):
                self.waits=[]
            def is_closed(self):return False
            def wait_for_timeout(self,ms):self.waits.append(ms)
        class Bot:
            def __init__(self,results):self.results=list(results);self.calls=[]
            def apply_reel_cover(self,page,path):
                self.calls.append(path)
                result=self.results.pop(0)
                if isinstance(result,Exception):raise result
                return result
        page=Page();bot=Bot([False,True]);statuses=[]
        self.assertTrue(apply_reel_cover_with_retry(bot,page,'C:/cover.jpg',statuses.append,retry_wait_ms=7))
        self.assertEqual(len(bot.calls),2)
        self.assertEqual(page.waits,[7])
        self.assertTrue(statuses)
        page=Page();bot=Bot([False,False,False])
        self.assertFalse(apply_reel_cover_with_retry(bot,page,'C:/cover.jpg',retry_wait_ms=7))
        self.assertEqual(len(bot.calls),3)
        self.assertEqual(page.waits,[7,7])

    def test_caption_confirmation_failure_pauses_instead_of_failing_every_reel(self):
        self.assertTrue(batch_failure_must_pause(
            RuntimeError('O campo de legenda não foi localizado ou não confirmou o texto na mLabs.'),
            False, False, 'substituir a legenda do post',
        ))

    def test_character_limit_rejection_pauses_batch_and_is_not_uncertain(self):
        popup = 'Voc\u00ea tem um ou mais agendamentos que excederam o limite de caracteres permitidos.'
        self.assertTrue(mlabs_character_limit_rejection(popup))
        self.assertFalse(mlabs_character_limit_rejection('Agendamento salvo com sucesso.'))

        class Body:
            def inner_text(self, **_kwargs):
                return popup

        class Page:
            def locator(self, _selector):
                return Body()

        error = None
        with self.assertRaises(MlabsCharacterLimitRejected) as caught:
            check_mlabs_character_limit_rejection(Page())
        error = caught.exception
        self.assertTrue(batch_failure_must_pause(error, True, False, 'confirmar o agendamento/publicacao na mLabs'))
        self.assertFalse(submission_needs_review_but_can_continue(error, True, False, 'confirmar o agendamento/publicacao na mLabs'))

    def test_schedule_confirmation_detects_character_limit_without_waiting_or_retrying(self):
        popup = 'Voc\u00ea tem um ou mais agendamentos que excederam o limite de caracteres permitidos.'

        class Body:
            def inner_text(self, **_kwargs):
                return popup

        class Page:
            def locator(self, _selector):
                return Body()

            def wait_for_timeout(self, _milliseconds):
                raise AssertionError('Known rejection should stop the wait immediately')

        with self.assertRaises(MlabsCharacterLimitRejected):
            worker.wait_optional_confirmation_then_success(Page(), timeout_seconds=1)

    def test_reopen_publisher_form_retries_then_verifies_composer(self):
        class Page:
            url = 'https://publish.mlabs.io/schedule'

            def __init__(self):
                self.loaded = False
                self.goto_calls = 0

            def goto(self, target, **_kwargs):
                self.goto_calls += 1
                self.url = target
                self.loaded = True

            def wait_for_timeout(self, _milliseconds):
                return None

        class Bot:
            def open_schedule_page(self, _page, reuse=False):
                self.reuse = reuse
                return False

        page = Page()
        bot = Bot()
        with patch.object(worker, 'publisher_ready', side_effect=lambda p, **_kwargs: p.loaded):
            self.assertTrue(reopen_publisher_form(bot, page, lambda _message: None, lambda: None))
        self.assertEqual(page.goto_calls, 1)
        self.assertFalse(bot.reuse)

    def test_reopen_publisher_form_pauses_when_composer_never_returns(self):
        class Page:
            url = 'https://publish.mlabs.io/schedule'

            def goto(self, target, **_kwargs):
                self.url = target

            def wait_for_timeout(self, _milliseconds):
                return None

        class Bot:
            def open_schedule_page(self, _page, reuse=False):
                return False

        with patch.object(worker, 'publisher_ready', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'pendentes foram preservados'):
                reopen_publisher_form(Bot(), Page(), lambda _message: None, lambda: None, timeout_seconds=0.01)

    def test_profile_lock_is_actionable_and_does_not_expose_path(self):
        error = RuntimeError(
            'ProcessSingleton: profile C:\\private\\chrome_123 is already in use'
        )
        message = browser_session_start_hint(error)
        self.assertIn('outra janela', message)
        self.assertIn('nenhum Reel foi enviado', message)
        self.assertNotIn('C:\\private', message)

    def test_missing_chrome_has_installation_hint(self):
        message = browser_session_start_hint(RuntimeError("Executable doesn't exist"))
        self.assertIn('Google Chrome', message)
        self.assertIn('instalação', message)

    def test_unknown_error_is_sanitized(self):
        message = browser_session_start_hint(RuntimeError('secret path and token'))
        self.assertIn('sessão salva da mLabs', message)
        self.assertNotIn('secret', message)
        self.assertNotIn('token', message)


class ScheduleDateTests(unittest.TestCase):
    def test_matches_native_iso_and_localized_date_values_strictly(self):
        self.assertTrue(schedule_date_value_matches('16/10/2026', '2026-10-16'))
        self.assertTrue(schedule_date_value_matches('16/10/2026', '16/10/2026'))
        self.assertFalse(schedule_date_value_matches('16/10/2026', '2026-10-17'))
        self.assertFalse(schedule_date_value_matches('16/10/2026', ''))
        self.assertFalse(schedule_date_value_matches('31/02/2026', '2026-02-31'))

    def test_native_date_input_uses_iso_value_and_verifies_it(self):
        class Field:
            def __init__(self):
                self.value = '2026-10-15'
                self.filled = ''

            def is_visible(self):
                return True

            def input_value(self):
                return self.value

            def fill(self, value):
                self.filled = value
                self.value = value

            def press(self, _key):
                return None

        class Locator:
            def __init__(self, fields):
                self.fields = fields

            def count(self):
                return len(self.fields)

            def nth(self, index):
                return self.fields[index]

        class Page:
            def __init__(self, fields):
                self.fields = fields

            def locator(self, _selector):
                return Locator(self.fields)

            def wait_for_timeout(self, _milliseconds):
                return None

        field = Field()
        fallback_calls = []
        self.assertTrue(set_schedule_date(
            Page([field]), lambda value: fallback_calls.append(value) or False, '16/10/2026'
        ))
        self.assertEqual(field.filled, '2026-10-16')
        self.assertEqual(fallback_calls, [])

    def test_native_date_mismatch_does_not_accept_legacy_false_confirmation(self):
        class Field:
            def is_visible(self):
                return True

            def input_value(self):
                return '2026-10-15'

            def fill(self, _value):
                return None

            def press(self, _key):
                return None

        class Locator:
            def count(self):
                return 1

            def nth(self, _index):
                return Field()

        class Page:
            def locator(self, _selector):
                return Locator()

            def wait_for_timeout(self, _milliseconds):
                return None

        self.assertFalse(set_schedule_date(Page(), lambda _value: True, '16/10/2026'))

    def test_legacy_helper_remains_fallback_when_no_native_date_input_exists(self):
        class Locator:
            def count(self):
                return 0

        class Page:
            def locator(self, _selector):
                return Locator()

        self.assertTrue(set_schedule_date(Page(), lambda value: value == '16/10/2026', '16/10/2026'))

    def test_unconfirmed_date_or_time_pauses_instead_of_cascading_failures(self):
        self.assertTrue(worker.batch_failure_must_pause(
            RuntimeError('Data de publicação não confirmada.'), False, False, 'preencher a data e o horário'
        ))
        self.assertTrue(worker.batch_failure_must_pause(
            RuntimeError('Horário de publicação não confirmado.'), False, False, 'preencher a data e o horário'
        ))

    def test_test_mode_is_confirmed_before_upload_and_failure_is_blocking(self):
        events = []

        class FakeBot:
            def enable_test_reels_mode(self, page, force=False):
                events.append(('confirm', force))
                return False

        with self.assertRaisesRegex(RuntimeError, 'Modo Reels de teste'):
            prepare_test_reels_before_upload(
                {'test_reels': 1}, FakeBot(), object(), events.append
            )
        events.append(('would-upload',))
        self.assertEqual(events[1], ('confirm', True))
        self.assertTrue(batch_failure_must_pause(
            RuntimeError(TEST_REELS_CONFIRMATION_ERROR), False, False,
            'confirmar o modo Reels de teste',
        ))

    def test_test_mode_does_not_change_normal_batches(self):
        events = []

        class UnexpectedBot:
            def enable_test_reels_mode(self, *_args, **_kwargs):
                raise AssertionError('normal batch should not touch Test Reels settings')

        prepare_test_reels_before_upload(
            {'test_reels': 0}, UnexpectedBot(), object(), events.append
        )
        self.assertEqual(events, [])


if __name__ == '__main__':
    unittest.main()
