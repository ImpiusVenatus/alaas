from app.config import Settings
from app.storage.base import Storage
from app.storage.postgres import PostgresStorage
from app.storage.sqlite import SQLiteStorage


def create_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "sqlite":
        storage = SQLiteStorage(settings.sqlite_path)
        return storage
    return PostgresStorage(settings.database_url)
