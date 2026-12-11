"""Local template-cloning helpers and API for the Wallace Studio editor."""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from io import BytesIO
from pathlib import Path

from flask import Response, jsonify, request, send_file
from PIL import Image, ImageDraw, ImageFont, ImageOps

CLONE_RECT_KEYS = ('video', 'avatar', 'name', 'handle', 'headline')
FONTS_DIR = Path(__file__).resolve().parent / 'template_cloner_fonts'


def normalize_clone_rects(value):
    if not isinstance(value, dict):
        raise ValueError('Marque as cinco áreas do template antes de salvar.')
    result = {}
    for key in CLONE_RECT_KEYS:
        rect = value.get(key)
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            raise ValueError('Marque as áreas de vídeo, foto, nome, @ e headline.')
        try:
            x, y, w, h = (float(number) for number in rect)
        except (TypeError, ValueError):
            raise ValueError('Uma das áreas do template está inválida.')
        if not all(math.isfinite(number) for number in (x, y, w, h)) or x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1.0001 or y + h > 1.0001:
            raise ValueError('Uma das áreas precisa ficar dentro do quadro 9:16.')
        if key == 'video' and (w < .12 or h < .06):
            raise ValueError('A área do vídeo ficou pequena demais.')
        if key != 'video' and (w < .025 or h < .012):
            raise ValueError('Uma das áreas de identidade ficou pequena demais.')
        result[key] = [round(x, 6), round(y, 6), round(w, 6), round(h, 6)]
    return result


def _valid_color(value, default):
    color = str(value or default).strip().lower()
    if not re.fullmatch(r'#[0-9a-f]{6}', color):
        raise ValueError('Use cores no formato hexadecimal, como #111111.')
    return color


def normalize_template_clone(value, asset=None, operation_id=None):
    if not isinstance(value, dict):
        raise ValueError('Configuração do template clonado inválida.')
    asset_id = str(asset or value.get('asset') or '')
    if not re.fullmatch(r'[0-9a-f]{32}', asset_id):
        raise ValueError('A imagem do template precisa ser enviada novamente.')
    family = str(value.get('font_family') or 'poppins').casefold()
    if family not in ('arial', 'inter', 'montserrat', 'poppins'):
        raise ValueError('Escolha Poppins, Arial, Inter ou Montserrat para o texto.')
    alignments = {key + '_align': str(value.get(key + '_align') or 'center').lower() for key in ('name', 'handle', 'headline')}
    if any(item not in ('left', 'center', 'right') for item in alignments.values()):
        raise ValueError('Alinhamento de texto inválido.')
    sizes = {}
    for key, default, low, high in (('name_size', 46, 16, 120), ('handle_size', 34, 14, 100), ('headline_size', 54, 18, 130)):
        try:
            number = float(value.get(key, default))
        except (TypeError, ValueError):
            raise ValueError('Tamanho tipográfico inválido.')
        if not math.isfinite(number) or not low <= number <= high:
            raise ValueError('Tamanho tipográfico fora do limite.')
        sizes[key] = round(number)
    weights = {}
    for key, default in (('name_weight', 700), ('handle_weight', 600), ('headline_weight', 700)):
        try:
            weight = int(value.get(key, default))
        except (TypeError, ValueError):
            raise ValueError('Escolha um peso tipográfico válido.')
        if weight not in (400, 500, 600, 700, 800):
            raise ValueError('Escolha um peso tipográfico entre 400 e 800.')
        weights[key] = weight
    elements = value.get('elements') if isinstance(value.get('elements'), dict) else {}
    try:
        scratch_strength = float(elements.get('scratch_strength', 25))
    except (TypeError, ValueError):
        raise ValueError('Intensidade do risco inválida.')
    if not math.isfinite(scratch_strength) or not 0 <= scratch_strength <= 60:
        raise ValueError('Intensidade do risco fora do limite.')
    accent = _valid_color(elements.get('accent_color') or value.get('accent_color'), '#e13f80')
    return dict(
        asset=asset_id, rects=normalize_clone_rects(value.get('rects')), font_family=family,
        prepared=bool(value.get('prepared', False)),
        name_color=_valid_color(value.get('name_color'), '#111111'),
        handle_color=_valid_color(value.get('handle_color'), '#666666'),
        headline_color=_valid_color(value.get('headline_color'), '#111111'),
        **alignments, **sizes, **weights,
        elements=dict(scratch=bool(elements.get('scratch')), scratch_strength=scratch_strength,
                      focus_marks=bool(elements.get('focus_marks')),
                      headline_underline=bool(elements.get('headline_underline')), accent_color=accent),
        **({'operation_id': operation_id} if operation_id else {}),
    )


def clone_video_rect(clone):
    x, y, w, h = clone['rects']['video']
    left = max(0, min(1079, round(x * 1080)))
    top = max(0, min(1919, round(y * 1920)))
    width = max(1, min(1080 - left, round(w * 1080)))
    height = max(1, min(1920 - top, round(h * 1920)))
    return left, top, width, height


def _clone_canvas_image(path):
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
        width, height = image.size
        if width * height > 20_000_000:
            raise ValueError('Escolha uma imagem menor que 20 megapixels.')
        target_ratio = 1080 / 1920
        if width / height > target_ratio:
            new_width = round(height * target_ratio)
            left = (width - new_width) // 2
            image = image.crop((left, 0, left + new_width, height))
        else:
            new_height = round(width / target_ratio)
            top = (height - new_height) // 2
            image = image.crop((0, top, width, top + new_height))
        return image.resize((1080, 1920), Image.Resampling.LANCZOS)


def _clean_clone_canvas(path, rects):
    """Erase sample identity and make the marked video window transparent."""
    try:
        import cv2
        import numpy as np
    except ImportError as error:
        raise ValueError('A clonagem local precisa do OpenCV e NumPy instalados no Studio.') from error
    image = _clone_canvas_image(path)
    rgb = np.asarray(image)
    mask = np.zeros((1920, 1080), dtype=np.uint8)
    for key in ('avatar', 'name', 'handle', 'headline'):
        x, y, w, h = rects[key]
        pad = max(8, round(min(w * 1080, h * 1920) * .11))
        left = max(0, round(x * 1080) - pad)
        top = max(0, round(y * 1920) - pad)
        right = min(1080, round((x + w) * 1080) + pad)
        bottom = min(1920, round((y + h) * 1920) + pad)
        mask[top:bottom, left:right] = 255
    cleaned = cv2.inpaint(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), mask, 9, cv2.INPAINT_TELEA)
    result = Image.fromarray(cv2.cvtColor(cleaned, cv2.COLOR_BGR2RGB)).convert('RGBA')
    x, y, w, h = rects['video']
    left, top = max(0, round(x * 1080)), max(0, round(y * 1920))
    right, bottom = min(1080, round((x + w) * 1080)), min(1920, round((y + h) * 1920))
    alpha = Image.new('L', (1080, 1920), 255)
    ImageDraw.Draw(alpha).rectangle((left, top, right - 1, bottom - 1), fill=0)
    result.putalpha(alpha)
    return result


def _clone_font(size, family, weight):
    family = family.lower()
    if family == 'poppins':
        filename = {400: 'Poppins-Regular.ttf', 500: 'Poppins-Medium.ttf', 600: 'Poppins-SemiBold.ttf', 700: 'Poppins-Bold.ttf', 800: 'Poppins-ExtraBold.ttf'}.get(weight, 'Poppins-Bold.ttf')
        path = FONTS_DIR / filename
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    if family == 'montserrat':
        name = 'Montserrat-Bold.woff' if weight >= 700 else 'Montserrat-Regular.woff'
        path = FONTS_DIR / name
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                pass
    if family == 'inter':
        name = 'Inter-Bold.woff' if weight >= 700 else 'Inter-Regular.woff'
        path = FONTS_DIR / name
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                pass
    windows_font = Path('C:/Windows/Fonts') / ('arialbd.ttf' if weight >= 600 else 'arial.ttf')
    if windows_font.is_file():
        return ImageFont.truetype(str(windows_font), size)
    return ImageFont.load_default(size=size)


def _draw_clone_text(draw, text, rect, clone, field, max_lines):
    x, y, w, h = rect
    left, top, width, height = round(x * 1080), round(y * 1920), max(1, round(w * 1080)), max(1, round(h * 1920))
    text = str(text or '').strip()
    if not text:
        return
    family = clone['font_family']
    size = clone[field + '_size']
    weight = clone[field + '_weight']
    color = clone[field + '_color']
    align = clone[field + '_align']
    for current in range(size, 11, -1):
        face = _clone_font(current, family, weight)
        wrapped, line = [], ''
        for word in text.split():
            candidate = (line + ' ' + word).strip()
            if draw.textlength(candidate, font=face) <= max(1, width - 10):
                line = candidate
            else:
                if line:
                    wrapped.append(line)
                line = word
        if line:
            wrapped.append(line)
        if len(wrapped) > max_lines:
            continue
        bbox = face.getbbox('Ag')
        line_height = max(current, bbox[3] - bbox[1]) + round(current * .13)
        if len(wrapped) * line_height <= height:
            break
    else:
        return
    baseline = top + max(0, (height - len(wrapped) * line_height) // 2)
    for line in wrapped:
        line_width = draw.textlength(line, font=face)
        tx = left + 5 if align == 'left' else left + width - line_width - 5 if align == 'right' else left + (width - line_width) / 2
        bounds = face.getbbox(line)
        draw.text((round(tx), round(baseline - bounds[1])), line, font=face, fill=color)
        baseline += line_height


def cloned_template_overlay(profile, headline, avatar=None, asset_path=None, clone=None, preview_video=False):
    clone = normalize_template_clone(clone or profile.get('template_clone') or {})
    base_path = Path(asset_path or profile.get('_clone_asset_path') or '')
    if not base_path.is_file():
        raise ValueError('Não encontrei a arte salva deste template clonado.')
    if clone.get('prepared'):
        with Image.open(base_path) as source:
            base = source.convert('RGBA')
    else:
        base = _clean_clone_canvas(base_path, clone['rects'])
    draw = ImageDraw.Draw(base)
    ax, ay, aw, ah = clone['rects']['avatar']
    box = (round(ax * 1080), round(ay * 1920), round((ax + aw) * 1080), round((ay + ah) * 1920))
    diameter = max(1, min(box[2] - box[0], box[3] - box[1]))
    if avatar and Path(avatar).is_file():
        with Image.open(avatar) as source:
            photo = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'), (diameter, diameter), Image.Resampling.LANCZOS)
        mask = Image.new('L', (diameter, diameter), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, diameter - 1, diameter - 1), fill=255)
        base.paste(photo, (box[0] + (box[2] - box[0] - diameter) // 2, box[1] + (box[3] - box[1] - diameter) // 2), mask)
        draw = ImageDraw.Draw(base)
    else:
        left = box[0] + (box[2] - box[0] - diameter) // 2
        top = box[1] + (box[3] - box[1] - diameter) // 2
        draw.ellipse((left, top, left + diameter - 1, top + diameter - 1), fill='#d9e4f4')
        initial = str(profile.get('name') or 'P')[:1].upper()
        face = _clone_font(max(14, round(diameter * .42)), clone['font_family'], 700)
        bounds = draw.textbbox((0, 0), initial, font=face)
        draw.text((left + (diameter - (bounds[2] - bounds[0])) / 2, top + (diameter - (bounds[3] - bounds[1])) / 2 - bounds[1]), initial, font=face, fill='#375678')
    _draw_clone_text(draw, profile.get('name') or 'Seu perfil', clone['rects']['name'], clone, 'name', 2)
    _draw_clone_text(draw, profile.get('handle') or '@seuperfil', clone['rects']['handle'], clone, 'handle', 2)
    _draw_clone_text(draw, headline, clone['rects']['headline'], clone, 'headline', 5)
    vx, vy, vw, vh = clone_video_rect(clone)
    if preview_video:
        draw.rectangle((vx, vy, vx + vw - 1, vy + vh - 1), fill='#202124')
        sample = _clone_font(28, clone['font_family'], 700)
        label = 'VÍDEO DO REEL'
        bounds = draw.textbbox((0, 0), label, font=sample)
        draw.text((vx + (vw - (bounds[2] - bounds[0])) / 2, vy + (vh - (bounds[3] - bounds[1])) / 2 - bounds[1]), label, font=sample, fill='#f5f5f5')
    elements = clone['elements']
    if elements['scratch'] and elements['scratch_strength']:
        seed = hashlib.sha256((clone['asset'] + '|scratch').encode('ascii')).digest()
        sx = vx + round(vw * (.12 + (seed[0] / 255) * .44))
        sy = vy + round(vh * (.14 + (seed[1] / 255) * .58))
        ex = min(vx + vw - 1, sx + round(vw * (.14 + (seed[2] / 255) * .18)))
        ey = min(vy + vh - 1, sy - round(vh * (.08 + (seed[3] / 255) * .12)))
        midx, midy = (sx + ex) // 2 + round(vw * ((seed[4] / 255) - .5) * .035), (sy + ey) // 2
        alpha = round(elements['scratch_strength'] * 1.15)
        draw.line((sx, sy, ex, ey), fill=(255, 255, 255, alpha), width=max(1, round(min(vw, vh) * .002)))
        draw.line((sx + 1, sy + 2, midx, midy, ex + 1, ey + 2), fill=(20, 20, 20, max(1, alpha // 3)), width=max(1, round(min(vw, vh) * .004)))
    if elements['focus_marks']:
        inset, length, thickness = max(6, round(min(vw, vh) * .025)), max(12, round(min(vw, vh) * .075)), max(2, round(min(vw, vh) * .006))
        left, top, right, bottom = vx + inset, vy + inset, vx + vw - inset - 1, vy + vh - inset - 1
        for x, dx in ((left, 1), (right, -1)):
            for y, dy in ((top, 1), (bottom, -1)):
                draw.line((x, y, x + dx * length, y), fill=(255, 255, 255, 155), width=thickness)
                draw.line((x, y, x, y + dy * length), fill=(255, 255, 255, 155), width=thickness)
    if elements['headline_underline']:
        hx, hy, hw, hh = clone['rects']['headline']
        left, right = round((hx + hw * .28) * 1080), round((hx + hw * .72) * 1080)
        y = round((hy + hh) * 1920) - max(8, round(hh * 1920 * .12))
        draw.rounded_rectangle((left, y, right, y + max(3, round(hh * 1920 * .045))), radius=max(2, round(hh * 1920 * .02)), fill=elements['accent_color'])
    return base


def register_template_cloner(app, studio):
    editor = app.editor
    with editor.db() as db:
        db.execute('CREATE TABLE IF NOT EXISTS template_clone_history (operation_id TEXT PRIMARY KEY, created REAL NOT NULL, profile_ids TEXT NOT NULL, before_data TEXT NOT NULL, asset TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0)')

    @app.get('/api/editor/template-cloner/capabilities')
    def template_cloner_capabilities():
        return jsonify(available=True, version=1, apply=True, undo=True, local_processing=True)

    @app.get('/api/editor/template-cloner/profiles')
    def template_cloner_catalog():
        profiles = [p for p in editor.profiles() if not p.get('archived') and p.get('identity_mode') != 'raw_clippers']
        return jsonify(profiles=profiles)

    @app.post('/api/editor/template-cloner/upload')
    def template_cloner_upload():
        upload = request.files.get('file')
        if not upload:
            raise ValueError('Escolha uma imagem PNG, JPG ou WEBP do template.')
        raw = upload.stream.read(20 * 1024 * 1024 + 1)
        if len(raw) > 20 * 1024 * 1024:
            raise ValueError('A imagem precisa ter até 20 MB.')
        if not raw:
            raise ValueError('O arquivo está vazio.')
        try:
            source = Image.open(BytesIO(raw))
            source.load()
            if source.format not in ('PNG', 'JPEG', 'WEBP'):
                raise ValueError('Use uma imagem PNG, JPG ou WEBP.')
            if source.width * source.height > 20_000_000:
                raise ValueError('Escolha uma imagem menor que 20 megapixels.')
            image = ImageOps.exif_transpose(source).convert('RGB')
        except (OSError, ValueError) as error:
            if isinstance(error, ValueError):
                raise
            raise ValueError('Não consegui abrir essa imagem. Tente exportá-la novamente como PNG ou JPG.') from error
        folder = editor.root / 'template_cloner'
        folder.mkdir(parents=True, exist_ok=True)
        output = BytesIO()
        image.save(output, format='PNG', optimize=True)
        content = output.getvalue()
        asset_id = hashlib.sha256(content).hexdigest()[:32]
        path = folder / ('upload_' + asset_id + '.png')
        if not path.exists():
            path.write_bytes(content)
        suggested = {'avatar': [.39, .135, .22, .105], 'name': [.12, .245, .76, .04],
                     'handle': [.16, .278, .68, .032], 'headline': [.09, .318, .82, .066],
                     'video': [.018, .392, .950, .311]}
        return jsonify(asset_id=asset_id, preview_url=f'/api/editor/template-cloner/assets/{asset_id}',
                       width=image.width, height=image.height, suggested_rects=suggested, bytes=len(content))

    @app.get('/api/editor/template-cloner/assets/<asset_id>')
    def template_cloner_asset(asset_id):
        if not re.fullmatch(r'[0-9a-f]{32}', str(asset_id)):
            return jsonify(error='Imagem inválida.'), 404
        path = editor.root / 'template_cloner' / ('upload_' + asset_id + '.png')
        if not path.is_file():
            return jsonify(error='A imagem do template não foi encontrada.'), 404
        return send_file(path, mimetype='image/png', conditional=True)

    @app.post('/api/editor/template-cloner/preview')
    def template_cloner_preview():
        data = request.get_json(silent=True) or {}
        profile = editor.profile(data.get('profile_id'))
        if not profile:
            raise ValueError('Escolha um perfil cadastrado para conferir a prévia.')
        clone = normalize_template_clone(data.get('clone') or {})
        source = editor.root / 'template_cloner' / ('upload_' + clone['asset'] + '.png')
        if not source.is_file():
            raise ValueError('Envie novamente a imagem do template.')
        draft = dict(profile, template_clone=clone, _clone_asset_path=str(source))
        avatar = editor.root / profile['avatar'] if profile.get('avatar') else None
        headlines = profile.get('headlines') or []
        headline = str(data.get('headline') or (headlines[0] if headlines else ''))[:140]
        image = cloned_template_overlay(draft, headline, avatar, asset_path=source, clone=clone, preview_video=True)
        output = BytesIO()
        ImageOps.fit(image.convert('RGB'), (270, 480), Image.Resampling.LANCZOS).save(output, format='JPEG', quality=88, optimize=True)
        return Response(output.getvalue(), mimetype='image/jpeg', headers={'Cache-Control': 'no-store'})

    @app.post('/api/editor/template-cloner/apply')
    def template_cloner_apply():
        data = request.get_json(silent=True) or {}
        profile_ids = data.get('profile_ids')
        if not isinstance(profile_ids, list) or not 1 <= len(profile_ids) <= 500 or any(not isinstance(pid, str) for pid in profile_ids):
            raise ValueError('Selecione de 1 a 500 perfis.')
        if len(set(profile_ids)) != len(profile_ids):
            raise ValueError('A seleção contém perfis repetidos.')
        base_clone = normalize_template_clone(data.get('clone') or {})
        original = editor.root / 'template_cloner' / ('upload_' + base_clone['asset'] + '.png')
        if not original.is_file():
            raise ValueError('Envie novamente a imagem do template.')
        operation_id = uuid.uuid4().hex
        clean_id = hashlib.sha256((base_clone['asset'] + json.dumps(base_clone['rects'], sort_keys=True)).encode('utf-8')).hexdigest()[:32]
        folder = editor.root / 'template_cloner'
        folder.mkdir(parents=True, exist_ok=True)
        prepared_path = folder / ('prepared_' + clean_id + '.png')
        if not prepared_path.is_file():
            clean = _clean_clone_canvas(original, base_clone['rects'])
            temporary = prepared_path.with_suffix('.tmp.png')
            clean.save(temporary, format='PNG', optimize=True)
            temporary.replace(prepared_path)
        clone = normalize_template_clone({**base_clone, 'asset': clean_id, 'prepared': True}, operation_id=operation_id)
        before = {}
        with studio.lock, editor.lock, editor.db() as db:
            rendering = (editor.restart_work_active() or
                         any(job.get('state') == 'Renderizando' for job in editor.jobs) or
                         any(lot.get('status') == 'Renderizando' for lot in editor.queue_state()))
            if rendering:
                raise ValueError('Aguarde a renderização atual terminar antes de trocar templates.')
            placeholders = ','.join('?' for _ in profile_ids)
            rows = {row[0]: json.loads(row[1]) for row in db.execute(f'SELECT id,data FROM profiles WHERE id IN ({placeholders})', profile_ids).fetchall()}
            if len(rows) != len(profile_ids):
                raise ValueError('Um ou mais perfis não existem mais. Atualize a lista e tente novamente.')
            for pid in profile_ids:
                saved = rows[pid]
                if saved.get('archived'):
                    raise ValueError(f"{saved.get('handle') or saved.get('name')}: desarquive o perfil antes de aplicar o template.")
                before[pid] = saved.get('template_clone')
            for pid in profile_ids:
                saved = rows[pid]
                saved['template_clone'] = clone
                db.execute('UPDATE profiles SET data=? WHERE id=?', (json.dumps(saved, ensure_ascii=False), pid))
            db.execute('INSERT INTO template_clone_history(operation_id,created,profile_ids,before_data,asset,undone) VALUES (?,?,?,?,?,0)',
                       (operation_id, time.time(), json.dumps(profile_ids), json.dumps(before, ensure_ascii=False), clean_id))
        updated = [{'id': p['id'], 'name': p.get('name') or '', 'handle': p.get('handle') or ''} for p in (editor.profile(pid) for pid in profile_ids) if p]
        return jsonify(ok=True, operation_id=operation_id, updated=updated, count=len(updated),
                       message=f'Template aplicado a {len(updated)} perfil(is). Nome, @, foto e headlines foram preservados.')

    @app.post('/api/editor/template-cloner/undo')
    def template_cloner_undo():
        data = request.get_json(silent=True) or {}
        operation_id = data.get('operation_id')
        if not isinstance(operation_id, str) or not re.fullmatch(r'[0-9a-f]{32}', operation_id):
            raise ValueError('Versão de template inválida.')
        with studio.lock, editor.lock, editor.db() as db:
            row = db.execute('SELECT profile_ids,before_data,undone FROM template_clone_history WHERE operation_id=?', (operation_id,)).fetchone()
            if not row:
                raise ValueError('Não encontrei essa alteração de template.')
            if row[2]:
                raise ValueError('Essa alteração já foi desfeita.')
            profile_ids, before = json.loads(row[0]), json.loads(row[1])
            current = {pid: editor.profile(pid) for pid in profile_ids}
            conflicts = [p.get('handle') or p.get('name') for p in current.values() if p and (p.get('template_clone') or {}).get('operation_id') != operation_id]
            if conflicts:
                raise ValueError('Não desfiz nada: houve uma mudança posterior em ' + ', '.join(conflicts) + '.')
            restored = 0
            for pid in profile_ids:
                saved = current.get(pid)
                if not saved:
                    continue
                saved.pop('count', None)
                saved.pop('completed', None)
                old = before.get(pid)
                if old is None:
                    saved.pop('template_clone', None)
                else:
                    saved['template_clone'] = old
                db.execute('UPDATE profiles SET data=? WHERE id=?', (json.dumps(saved, ensure_ascii=False), pid))
                restored += 1
            db.execute('UPDATE template_clone_history SET undone=1 WHERE operation_id=?', (operation_id,))
        return jsonify(ok=True, restored=restored, message=f'Template desfeito em {restored} perfil(is).')
