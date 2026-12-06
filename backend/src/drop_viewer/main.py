import logging
import sys

from waitress import serve

from drop_viewer.api.app import create_app
from drop_viewer.config import Settings
from drop_viewer.db import create_database, migrate
from drop_viewer.retention import retention_worker
from drop_viewer.sando import SandoSync, sando_worker


def main() -> None:
    settings = Settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stdout,
    )
    engine = create_database(settings.database_url)
    try:
        migrate(engine)
        sando = SandoSync(engine, settings.sando_urls, settings.trusted_management_hosts)
        with retention_worker(engine), sando_worker(sando):
            app = create_app(settings, engine, sando)
            serve(
                app,
                host=settings.api_listen_address,
                port=settings.api_port,
                threads=4,
                max_request_body_size=settings.max_body_bytes,
                expose_tracebacks=False,
                clear_untrusted_proxy_headers=True,
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
