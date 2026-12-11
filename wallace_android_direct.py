"""Local Instagram Reel publishing through Android Debug Bridge.

This connector transfers a selected video to the paired Galaxy S20 FE,
advances Instagram's accessible Reel composer, fills and verifies the caption
when needed, and taps Share only on the matching final composer screen.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from flask import Response, jsonify, request


PACKAGE = 'com.instagram.android'
REMOTE_DIR = '/sdcard/Movies/WallaceStudio'
ACTIVE_RECORD_STATES = {'Preparado', 'Aberto para conferência', 'Aguardando conferência', 'Publicado'}


def _safe_text(value, limit=2000):
    return value.strip()[:limit] if isinstance(value, str) else ''


class AndroidInstagramPublisher:
    def __init__(self, app, studio):
        self.app = app
        self.studio = studio
        self.root = Path(studio.root).resolve()
        self.store_path = self.root / 'wallace_direct_instagram.json'
        self.lock = threading.RLock()
        self.busy = False

    @staticmethod
    def _adb_path():
        candidate = shutil.which('adb')
        if candidate:
            return candidate
        local = os.environ.get('LOCALAPPDATA', '')
        options = [Path(local) / 'ADB' / 'adb.exe'] if local else []
        options.append(Path(r'C:\Users\Wallace\AppData\Local\ADB\adb.exe'))
        return next((str(path) for path in options if path.is_file()), '')

    def _run(self, args, serial=None, timeout=20, binary=False):
        adb = self._adb_path()
        if not adb:
            raise ValueError('ADB não encontrado. Instale ou conecte o ADB já configurado no Windows.')
        command = [adb]
        if serial:
            command.extend(['-s', serial])
        command.extend(args)
        result = subprocess.run(command, capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        stdout = result.stdout if binary else result.stdout.decode('utf-8', errors='replace')
        stderr = result.stderr.decode('utf-8', errors='replace')
        if result.returncode:
            message = (stderr or (stdout.decode('utf-8', errors='replace') if binary else stdout)).strip()
            raise ValueError(message[-500:] or 'O ADB recusou o comando.')
        return stdout

    def _devices(self):
        adb = self._adb_path()
        if not adb:
            return '', [], 'ADB não encontrado.'
        try:
            version = self._run(['version'], timeout=8).splitlines()[0]
            listing = self._run(['devices', '-l'], timeout=8)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            return version if 'version' in locals() else '', [], str(error)

        rows = []
        for line in listing.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, status = parts[0], parts[1]
            if status != 'device':
                rows.append(dict(serial=serial, status=status, model='', transport=''))
                continue
            try:
                model = self._shell(serial, ['getprop', 'ro.product.model'], timeout=8).strip()
                android = self._shell(serial, ['getprop', 'ro.build.version.release'], timeout=8).strip()
                hardware = self._shell(serial, ['getprop', 'ro.serialno'], timeout=8).strip()
                if not hardware or hardware.lower() in ('unknown', '0'):
                    hardware = self._shell(serial, ['getprop', 'ro.boot.serialno'], timeout=8).strip()
                package_info = self._shell(serial, ['dumpsys', 'package', PACKAGE], timeout=10)
                installed = 'versionName=' in package_info or 'pkg=' + PACKAGE in package_info
                version_match = re.search(r'versionName=([^\s]+)', package_info)
                rows.append(dict(serial=serial, status='device', model=model or 'Android',
                                 android=android or 'versão indisponível', instagram_installed=installed,
                                 instagram_version=version_match.group(1) if version_match else '',
                                 hardware=hardware, transport='Wi-Fi' if ':' in serial else 'USB'))
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                rows.append(dict(serial=serial, status='device', model='Android', transport='Wi-Fi' if ':' in serial else 'USB',
                                 error=str(error)))

        # A USB and a Wi-Fi transport for one phone normally report the same
        # hardware serial. Keep just one connection and prefer USB.
        unique, seen = [], set()
        for row in sorted(rows, key=lambda item: (item.get('status') != 'device', item.get('transport') != 'USB')):
            hardware = row.get('hardware')
            key = hardware.lower() if hardware and hardware.lower() not in ('unknown', '0') else row['serial']
            if row.get('status') == 'device' and key in seen:
                continue
            if row.get('status') == 'device':
                seen.add(key)
            row.pop('hardware', None)
            unique.append(row)
        return version, unique, ''

    def _shell(self, serial, args, timeout=20):
        return self._run(['-s', serial, 'shell', *args], timeout=timeout)

    def _read_store(self):
        try:
            data = json.loads(self.store_path.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError()
        except (OSError, ValueError, TypeError):
            data = {}
        campaign = data.get('campaign') if isinstance(data.get('campaign'), dict) else {}
        captions = campaign.get('captions')
        if not isinstance(captions, list):
            captions = [''] * 21
        captions = [value[:2200] if isinstance(value, str) else '' for value in captions[:21]]
        captions.extend([''] * (21 - len(captions)))
        records = data.get('records') if isinstance(data.get('records'), list) else []
        return dict(campaign=dict(days=21, reels_per_day=10, captions=captions), records=records)

    def _write_store(self, data):
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.store_path.with_suffix('.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(self.store_path)

    def state(self):
        version, devices, error = self._devices()
        profiles = []
        for profile in self.app.editor.profile_catalog():
            if profile.get('platform', 'instagram') != 'instagram' or profile.get('archived'):
                continue
            headlines = profile.get('headlines') if isinstance(profile.get('headlines'), list) else []
            profiles.append(dict(id=profile.get('id', ''), name=profile.get('name', ''),
                                 handle=profile.get('handle', ''),
                                 headlines=[_safe_text(value, 280) for value in headlines if isinstance(value, str)]))
        stored = self._read_store()
        return dict(adb_version=version, devices=devices, adb_error=error, busy=self.busy,
                    instagram_profiles=profiles, campaign=stored['campaign'], records=stored['records'][-60:])

    def save_campaign(self, payload):
        captions = payload.get('captions')
        if not isinstance(captions, list) or len(captions) > 21 or any(not isinstance(value, str) for value in captions):
            raise ValueError('Informe até 21 legendas em texto.')
        if any(len(value) > 2200 for value in captions):
            raise ValueError('Cada legenda pode ter até 2.200 caracteres.')
        with self.lock:
            stored = self._read_store()
            stored['campaign']['captions'] = [value.strip() for value in captions] + [''] * (21 - len(captions))
            self._write_store(stored)
        return stored['campaign']

    def _device(self, serial):
        _, devices, error = self._devices()
        if error:
            raise ValueError(error)
        device = next((item for item in devices if item.get('serial') == serial and item.get('status') == 'device'), None)
        if not device:
            raise ValueError('O S20 FE selecionado não está conectado ou a depuração ADB não foi autorizada.')
        model = (device.get('model') or '').upper()
        if 'S20 FE' not in model and 'SM-G781' not in model:
            raise ValueError(f'O aparelho conectado é {device.get("model")}; este fluxo aceita somente o Galaxy S20 FE.')
        if not device.get('instagram_installed'):
            raise ValueError('O aplicativo oficial do Instagram não foi encontrado no S20 FE.')
        return device

    def open_instagram(self, payload):
        serial = _safe_text(payload.get('serial'), 120)
        self._device(serial)
        output = self._shell(serial, ['monkey', '-p', PACKAGE, '-c', 'android.intent.category.LAUNCHER', '1'], timeout=25)
        return dict(ok=True, message='Instagram aberto no celular. O envio usará a conta que estiver ativa no aplicativo.', output=output[-500:])

    @staticmethod
    def _sha256(path):
        digest = hashlib.sha256()
        with path.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
        return digest.hexdigest()

    def _media_id(self, serial, filename):
        where = f"_display_name='{filename}'"
        # adb shell parses the command remotely; quote the whole SQL expression
        # so the single quotes around the media-store filename reach `content`.
        quoted_where = shlex.quote(where)
        for _ in range(20):
            output = self._shell(serial, ['content', 'query', '--uri', 'content://media/external/video/media',
                                          '--projection', '_id:_display_name', '--where', quoted_where], timeout=12)
            match = re.search(r'_id=(\d+)', output)
            if match:
                return match.group(1)
            time.sleep(.75)
        return ''

    def _ui_dump(self, serial):
        remote_path = '/sdcard/Download/wallace_instagram_ui.xml'
        self._shell(serial, ['uiautomator', 'dump', '--compressed', remote_path], timeout=20)
        try:
            xml = self._shell(serial, ['cat', remote_path], timeout=10)
        finally:
            self._shell(serial, ['rm', '-f', remote_path], timeout=8)
        if '<hierarchy' not in xml:
            raise ValueError('Não consegui ler a tela atual do Instagram com acessibilidade. Nenhum post foi enviado.')
        return xml

    @staticmethod
    def _normalized_ui_text(value):
        return re.sub(r'\s+', ' ', value or '').strip().casefold()

    @classmethod
    def _caption_is_visible(cls, xml, caption):
        expected = cls._normalized_ui_text(caption)
        if not expected:
            return False
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return False
        return any(
            node.attrib.get('class', '').endswith('EditText')
            and cls._normalized_ui_text(node.attrib.get('text', '')) == expected
            for node in root.iter()
        )

    @classmethod
    def _is_reel_screen(cls, xml):
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return False
        # A bare "Reels" label is also present in Instagram's feed navigation;
        # it is not enough to prove that the Reel composer is open.
        reel_labels = {'novo reel', 'new reel', 'editar reel', 'edit reel', 'criar reel', 'create reel'}
        for node in root.iter():
            label = cls._normalized_ui_text(node.attrib.get('text') or node.attrib.get('content-desc'))
            resource_id = cls._normalized_ui_text(node.attrib.get('resource-id'))
            if label in reel_labels or 'reel_editor' in resource_id or 'reel_composer' in resource_id:
                return True
        return False

    @classmethod
    def _is_instagram_main_screen(cls, xml):
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return False
        labels = {
            cls._normalized_ui_text(node.attrib.get('text') or node.attrib.get('content-desc'))
            for node in root.iter()
        }
        home = {'início', 'pagina inicial', 'página inicial', 'home'}
        reels = {'reels', 'reel'}
        search = {'pesquisar', 'buscar', 'search', 'explorar', 'explore'}
        profile = {'perfil', 'profile'}
        groups = (home, reels, search, profile)
        return sum(bool(labels & group) for group in groups) >= 3

    @classmethod
    def _is_publish_error_screen(cls, xml):
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return False
        text = cls._normalized_ui_text(' '.join(
            node.attrib.get('text', '') + ' ' + node.attrib.get('content-desc', '')
            for node in root.iter()
        ))
        return any(message in text for message in (
            'não foi possível compartilhar', 'nao foi possivel compartilhar',
            'não foi possível publicar', 'nao foi possivel publicar',
            'tente novamente', 'try again', 'couldn’t share', "couldn't share",
            'could not be shared', 'something went wrong', 'ação bloqueada',
            'acao bloqueada', 'action blocked', 'erro ao compartilhar',
        ))

    def _tap_ui_label(self, serial, xml, labels):
        wanted = {self._normalized_ui_text(label) for label in labels}
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return False
        parents = {child: parent for parent in root.iter() for child in parent}
        matches = []
        for node in root.iter():
            label = self._normalized_ui_text(node.attrib.get('text') or node.attrib.get('content-desc'))
            if label not in wanted:
                continue
            target = node
            while target is not None and target.attrib.get('clickable') != 'true':
                target = parents.get(target)
            if target is not None and (target.attrib.get('enabled') == 'false'
                                       or target.attrib.get('visible-to-user') == 'false'):
                continue
            bounds = target.attrib.get('bounds', '') if target is not None else ''
            match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', bounds)
            if match:
                left, top, right, bottom = map(int, match.groups())
                point = ((left + right) // 2, (top + bottom) // 2)
                if point not in matches:
                    matches.append(point)
        # Never guess between duplicate buttons with the same action label.
        if len(matches) != 1:
            return False
        x, y = matches[0]
        self._shell(serial, ['input', 'tap', str(x), str(y)], timeout=8)
        return True

    @classmethod
    def _caption_field_bounds(cls, xml):
        """Find one safe caption editor on Instagram's final Reel screen."""
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return None
        share_labels = {'compartilhar', 'share'}
        parents = {child: parent for parent in root.iter() for child in parent}
        share_buttons = set()
        for node in root.iter():
            label = cls._normalized_ui_text(node.attrib.get('text') or node.attrib.get('content-desc'))
            if label not in share_labels:
                continue
            target = node
            while target is not None and target.attrib.get('clickable') != 'true':
                target = parents.get(target)
            if target is not None and target.attrib.get('enabled') != 'false':
                bounds = target.attrib.get('bounds', '')
                match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', bounds)
                if match:
                    share_buttons.add(tuple(map(int, match.groups())))
        if len(share_buttons) != 1:
            return None

        fields = []
        for node in root.iter():
            if not node.attrib.get('class', '').endswith('EditText'):
                continue
            if node.attrib.get('enabled') == 'false' or node.attrib.get('visible-to-user') == 'false':
                continue
            match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.attrib.get('bounds', ''))
            if not match:
                continue
            fields.append(dict(bounds=tuple(map(int, match.groups())),
                               text=node.attrib.get('text', '')))
        return fields[0] if len(fields) == 1 else None

    @staticmethod
    def _caption_input_steps(caption):
        """Build ADB input commands without letting percent escapes eat text."""
        steps = []
        token = []

        def flush():
            if token:
                # Quote for Android's remote shell; each percent is sent alone
                # because `input text` treats the sequence "%s" as a space.
                steps.append(['input', 'text', shlex.quote(''.join(token))])
                token.clear()

        for character in caption:
            if character == '%':
                flush()
                steps.append(['input', 'text', "'%'"])
            elif character == '\n':
                flush()
                steps.append(['input', 'keyevent', 'KEYCODE_ENTER'])
            elif character == '\r':
                continue
            elif character.isspace():
                flush()
                steps.append(['input', 'text', "'%s'"])
            else:
                token.append(character)
        flush()
        return steps

    def _fill_caption(self, serial, field, caption):
        if not field or field.get('text', '').strip():
            return False
        left, top, right, bottom = field['bounds']
        self._shell(serial, ['input', 'tap', str((left + right) // 2), str((top + bottom) // 2)], timeout=8)
        for command in self._caption_input_steps(caption):
            self._shell(serial, command, timeout=12)
        time.sleep(.8)
        return self._caption_is_visible(self._ui_dump(serial), caption)

    def _publish_from_instagram(self, serial, caption):
        next_labels = ('Avançar', 'Next', 'Continuar', 'Continue')
        share_labels = ('Compartilhar', 'Share')
        time.sleep(1.5)
        reel_context = False
        for _ in range(4):
            xml = self._ui_dump(serial)
            reel_context = reel_context or self._is_reel_screen(xml)
            if self._caption_is_visible(xml, caption):
                if not reel_context:
                    raise ValueError('Não consegui confirmar que o Instagram abriu um Reel. O botão de compartilhar não foi acionado.')
                if not self._tap_ui_label(serial, xml, share_labels):
                    raise ValueError('A legenda está pronta, mas não encontrei um único botão “Compartilhar” seguro. O Reel ficou aberto e não foi enviado.')
                # Instagram may show a progress screen, a success toast, or
                # return to the feed. Only report success when it confirms it.
                main_screen_streak = 0
                for _ in range(20):
                    time.sleep(.8)
                    try:
                        result_xml = self._ui_dump(serial)
                        result_root = ET.fromstring(result_xml)
                    except (OSError, subprocess.SubprocessError, ValueError, ET.ParseError):
                        continue
                    result_text = self._normalized_ui_text(' '.join(
                        node.attrib.get('text', '') + ' ' + node.attrib.get('content-desc', '')
                        for node in result_root.iter()
                    ))
                    if any(message in result_text for message in (
                        'seu reel foi compartilhado', 'reel compartilhado',
                        'sua publicação foi compartilhada', 'your reel has been shared',
                        'reel was shared', 'your post has been shared',
                    )):
                        return True
                    if self._is_publish_error_screen(result_xml):
                        return False
                    # On some Instagram builds the success toast is too brief
                    # for accessibility. A stable return to the main
                    # navigation after tapping Share is the positive signal.
                    main_screen_streak = main_screen_streak + 1 if self._is_instagram_main_screen(result_xml) else 0
                    if main_screen_streak >= 2:
                        return True
                return False
            field = self._caption_field_bounds(xml) if reel_context else None
            if field:
                if field.get('text', '').strip():
                    raise ValueError('A tela de legenda do Reel contém outro texto. Não substituí nem publiquei; confira o celular antes de continuar.')
                if not self._fill_caption(serial, field, caption):
                    raise ValueError('O Instagram abriu a legenda do Reel, mas não confirmou o texto completo. O envio foi interrompido sem compartilhar; confira o celular.')
                continue
            if not self._tap_ui_label(serial, xml, next_labels):
                raise ValueError('O Instagram não chegou à tela final do Reel ou não aceitou a legenda. O fluxo foi interrompido sem publicar; confira o celular.')
            time.sleep(1.1)
        raise ValueError('O Instagram mudou de tela mais vezes que o esperado. O fluxo foi interrompido sem publicar; confira o celular.')

    def prepare(self, payload):
        profile_id = _safe_text(payload.get('profile_id'), 120)
        serial = _safe_text(payload.get('serial'), 120)
        source_text = _safe_text(payload.get('video_path'), 2000)
        headline = _safe_text(payload.get('headline'), 280)
        caption = _safe_text(payload.get('caption'), 2200)
        day = payload.get('campaign_day')
        if not isinstance(day, int) or not 1 <= day <= 21:
            raise ValueError('Escolha um dia entre 1 e 21 da campanha.')
        profiles = {item['id']: item for item in self.state()['instagram_profiles']}
        profile = profiles.get(profile_id)
        if not profile:
            raise ValueError('Selecione um perfil Instagram cadastrado no Editor.')
        path = Path(source_text).expanduser().resolve()
        if path.suffix.lower() not in ('.mp4', '.mov') or not path.is_file():
            raise ValueError('Escolha um vídeo MP4 ou MOV existente no computador.')
        if not caption.strip():
            raise ValueError('Escreva ou salve a legenda do dia antes de preparar o Reel.')
        digest = self._sha256(path)
        with self.lock:
            if self.busy:
                raise ValueError('Já existe uma transferência para o celular em andamento.')
            stored = self._read_store()
            duplicate = next((record for record in stored['records']
                              if record.get('profile_id') == profile_id and record.get('video_sha256') == digest
                              and record.get('status') in ACTIVE_RECORD_STATES), None)
            if duplicate:
                raise ValueError('Este vídeo já foi preparado ou registrado para esse perfil. Confira o Instagram antes de tentar novamente.')
            self.busy = True
        record = dict(id=uuid.uuid4().hex, created=datetime.now().astimezone().isoformat(timespec='seconds'),
                      profile_id=profile_id, profile_handle=profile['handle'], video_name=path.name,
                      video_sha256=digest, campaign_day=day, headline=headline, caption=caption,
                      status='Transferindo', result='', device_model='', remote_path='')
        try:
            device = self._device(serial)
            record['device_model'] = device.get('model', 'Galaxy S20 FE')
            base = re.sub(r'[^A-Za-z0-9._-]+', '_', path.stem).strip('._-')[:90] or 'reel'
            filename = f'WS_{record["id"][:10]}_{base}{path.suffix.lower()}'
            remote = f'{REMOTE_DIR}/{filename}'
            self._shell(serial, ['mkdir', '-p', REMOTE_DIR], timeout=10)
            free = self._shell(serial, ['df', '-k', '/sdcard'], timeout=10)
            available_kb = None
            for line in reversed(free.splitlines()):
                columns = line.split()
                percent_index = next((index for index, value in enumerate(columns) if re.fullmatch(r'\d+%', value)), None)
                if percent_index is not None and percent_index >= 1 and columns[percent_index - 1].isdigit():
                    available_kb = int(columns[percent_index - 1])
                    break
            if available_kb is not None and available_kb * 1024 < path.stat().st_size + 16 * 1024 * 1024:
                raise ValueError('Não há espaço livre suficiente no celular para transferir este vídeo.')
            self._run(['push', str(path), remote], serial=serial, timeout=600)
            self._shell(serial, ['am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE',
                                 '-d', 'file://' + remote], timeout=20)
            media_id = self._media_id(serial, filename)
            if media_id:
                uri = f'content://media/external/video/media/{media_id}'
                mime_type = 'video/quicktime' if path.suffix.lower() == '.mov' else 'video/mp4'
                output = self._shell(serial, ['am', 'start', '-W', '--grant-read-uri-permission',
                                               '-a', 'android.intent.action.SEND', '-t', mime_type,
                                               '--eu', 'android.intent.extra.STREAM', uri,
                                               '--es', 'android.intent.extra.TEXT', caption,
                                               '-p', PACKAGE], timeout=35)
                if 'Error:' in output or 'Exception' in output:
                    raise ValueError(output[-500:])
                published = self._publish_from_instagram(serial, caption)
                if published:
                    record['status'] = 'Publicado'
                    record['result'] = 'O Instagram confirmou o compartilhamento automático do Reel.'
                    record['completed'] = datetime.now().astimezone().isoformat(timespec='seconds')
                else:
                    record['status'] = 'Aguardando conferência'
                    record['result'] = 'O botão de publicação foi acionado, mas o Instagram não confirmou o resultado. Confira o perfil antes de tentar novamente.'
            else:
                record['status'] = 'Aguardando conferência'
                record['result'] = 'Vídeo transferido, mas o Instagram não confirmou a entrada na galeria. Confira o celular; não foi feita tentativa de publicação.'
            record['remote_path'] = remote
            record['headline'] = headline
            with self.lock:
                stored = self._read_store()
                stored['records'].append(record)
                self._write_store(stored)
            return dict(ok=True, record=record)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            # Preserve uncertain transfers in the local history so the user
            # checks the phone before retrying the same file.
            if record.get('device_model'):
                record['status'] = 'Aguardando conferência'
                record['result'] = f'Transferência interrompida: {str(error)[:400]}. Confira o celular antes de reenviar.'
                with self.lock:
                    stored = self._read_store()
                    stored['records'].append(record)
                    self._write_store(stored)
            raise ValueError(str(error))
        finally:
            with self.lock:
                self.busy = False

    def mark_result(self, payload):
        record_id = _safe_text(payload.get('id'), 40)
        result = _safe_text(payload.get('result'), 30)
        allowed = {'publicado': ('Publicado', 'Confirmado manualmente pelo usuário no Instagram.'),
                   'nao_publicado': ('Não publicado', 'Usuário confirmou que o Reel não foi publicado.'),
                   'incerto': ('Aguardando conferência', 'Resultado incerto; confira o Instagram antes de reenviar.')}
        if result not in allowed:
            raise ValueError('Selecione publicado, não publicado ou resultado incerto.')
        with self.lock:
            stored = self._read_store()
            record = next((item for item in stored['records'] if item.get('id') == record_id), None)
            if not record:
                raise ValueError('Registro não encontrado.')
            record['status'], record['result'] = allowed[result]
            record['completed'] = datetime.now().astimezone().isoformat(timespec='seconds')
            self._write_store(stored)
            return dict(ok=True, record=record)

    def screenshot(self, serial):
        self._device(serial)
        image = self._run(['exec-out', 'screencap', '-p'], serial=serial, timeout=20, binary=True)
        if not image.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('O celular não retornou uma captura de tela válida.')
        return Response(image, mimetype='image/png', headers={'Cache-Control': 'no-store'})


def register_android_direct(app, studio):
    publisher = AndroidInstagramPublisher(app, studio)
    app.android_instagram = publisher

    @app.get('/api/direct-instagram/state')
    def direct_instagram_state():
        return jsonify(publisher.state())

    @app.post('/api/direct-instagram/campaign')
    def direct_instagram_campaign():
        data = request.get_json(silent=True) or {}
        return jsonify(ok=True, campaign=publisher.save_campaign(data))

    @app.post('/api/direct-instagram/choose-video')
    def direct_instagram_choose_video():
        try:
            python = str(Path(sys.executable).with_name('python.exe')) if os.name == 'nt' else sys.executable
            result = subprocess.run(
                [python, '-X', 'utf8', str(Path(__file__).resolve().parent / 'wallace_folder_picker.py'),
                 str(studio.settings['pasta']), 'instagram_video'],
                capture_output=True, text=True, encoding='utf-8', timeout=180,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except subprocess.TimeoutExpired:
            raise ValueError('O seletor de vídeos expirou. Tente novamente.')
        if result.returncode:
            raise ValueError('Não foi possível abrir o seletor de vídeos.')
        paths = json.loads(result.stdout)
        if not isinstance(paths, list):
            raise ValueError('O seletor retornou uma lista inválida.')
        return jsonify(paths=paths)

    @app.post('/api/direct-instagram/open')
    def direct_instagram_open():
        data = request.get_json(silent=True) or {}
        return jsonify(publisher.open_instagram(data))

    @app.post('/api/direct-instagram/prepare')
    def direct_instagram_prepare():
        data = request.get_json(silent=True) or {}
        return jsonify(publisher.prepare(data))

    @app.post('/api/direct-instagram/result')
    def direct_instagram_result():
        data = request.get_json(silent=True) or {}
        return jsonify(publisher.mark_result(data))

    @app.get('/api/direct-instagram/screenshot')
    def direct_instagram_screenshot():
        return publisher.screenshot(request.args.get('serial', ''))
