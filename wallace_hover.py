"""Stream an existing search result for hover playback; no file saved."""
import re
from flask import Response, request
from wallace_core import KwaiClient

def register_hover(app, studio):
    @app.get('/api/hover/<vid>')
    def hover(vid):
        with studio.lock:
            video=studio.records.get(vid)
        if not video:return '',404
        client=KwaiClient()
        upstream=None
        try:
            range_header=request.headers.get('Range','')
            if range_header:
                if not re.fullmatch(r'bytes=\d*-\d*',range_header):
                    client.session.close()
                    return '',416
                client.session.headers['Range']=range_header
            media=list(video.media)
            if not media and 'kwai.com/' in video.url:
                media=client.resolve(video.url).media
            for url in media:
                if '.m3u8' in url or '.mpd' in url:continue
                try:
                    upstream=client.get(url)
                    if 'text/' in upstream.headers.get('Content-Type',''):
                        upstream.close();upstream=None;continue
                    break
                except Exception:
                    upstream=None
            if upstream is None:
                client.session.close()
                return '',404
            headers={k:upstream.headers[k] for k in ('Content-Range','Content-Length','Accept-Ranges') if k in upstream.headers}
            def chunks():
                try:
                    yield from upstream.iter_content(65536)
                finally:
                    upstream.close();client.session.close()
            response=Response(chunks(),status=upstream.status_code,headers=headers,content_type=upstream.headers.get('Content-Type','video/mp4'))
            response.call_on_close(lambda:(upstream.close(),client.session.close()))
            return response
        except Exception:
            if upstream:upstream.close()
            client.session.close()
            return '',502
