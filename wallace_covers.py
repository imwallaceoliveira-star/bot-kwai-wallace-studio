"""Fetch small public previews without touching Tk from worker threads."""
from io import BytesIO
from PIL import Image, ImageOps
from wallace_core import KwaiClient


def fetch_cover(urls, cancel, size=(78, 100)):
    client = KwaiClient(cancel)
    try:
        for url in urls[:4]:
            if cancel.is_set():
                break
            try:
                with client.get(url) as response:
                    data = bytearray()
                    for chunk in response.iter_content(32768):
                        client.check()
                        data.extend(chunk)
                        if len(data) > 5 * 1024 * 1024:
                            raise ValueError('Capa muito grande')
                with Image.open(BytesIO(data)) as original:
                    if original.width * original.height > 16000000:
                        raise ValueError('Dimensões excessivas')
                    picture = ImageOps.exif_transpose(original)
                    picture.thumbnail(size, Image.Resampling.LANCZOS)
                    return picture.convert('RGB')
            except Exception:
                continue
    finally:
        client.session.close()
    return None
