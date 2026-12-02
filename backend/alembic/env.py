from alembic import context
from drop_viewer.config import Settings
from drop_viewer.db import create_database, metadata


def include_name(name: str | None, type_: str, parent_names: dict[str, str]) -> bool:
    return type_ != "table" or name in metadata.tables


options = {
    "target_metadata": metadata,
    "version_table": "alembic_version_drop_viewer",
    "include_name": include_name,
    "render_as_batch": True,
}

if context.is_offline_mode():
    context.configure(
        url=Settings().database_url,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **options,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = create_database(Settings().database_url)
        with engine.connect() as connection:
            context.configure(connection=connection, **options)
            with context.begin_transaction():
                context.run_migrations()
