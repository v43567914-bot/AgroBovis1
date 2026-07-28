import os
import time
import socket
import sys

try:
    import dj_database_url
except ImportError:
    dj_database_url = None


def main():
    url = os.environ.get('DATABASE_URL')
    if not url or not dj_database_url:
        return

    config = dj_database_url.parse(url)
    host = config.get('HOST')
    port = int(config.get('PORT', 5432))

    print(f'Waiting for PostgreSQL at {host}:{port} ...')
    for _ in range(30):
        try:
            with socket.create_connection((host, port), timeout=2):
                break
        except OSError:
            time.sleep(1)
    else:
        print('Postgres не доступен после ожидания.')
        sys.exit(1)
    print('Postgres доступен.')


if __name__ == '__main__':
    main()
