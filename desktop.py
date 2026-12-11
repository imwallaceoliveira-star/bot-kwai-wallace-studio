"""Entry point retained for the existing launcher, now opens React locally."""
from datetime import datetime
import logging
import sys
from pathlib import Path

if __name__ == '__main__':
    # Werkzeug's per-request INFO logs made the local Studio log grow by
    # hundreds of megabytes during normal polling. Keep warnings and errors.
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    if sys.stdout is None or sys.stderr is None:
        log_path = Path(__file__).resolve().parent / 'wallace_web.log'
        # Preserve an oversized diagnostic log intact before starting a fresh
        # one; never truncate the previous session's evidence.
        if log_path.exists() and log_path.stat().st_size >= 32 * 1024 * 1024:
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
            archive = log_path.with_name(f'wallace_web-{stamp}.log')
            suffix = 1
            while archive.exists():
                archive = log_path.with_name(f'wallace_web-{stamp}-{suffix}.log')
                suffix += 1
            log_path.replace(archive)
        log = log_path.open('a', encoding='utf-8')
        sys.stdout = sys.stderr = log
    from wallace_web import main
    main()
