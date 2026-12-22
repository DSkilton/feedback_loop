import os

from alembic import context
from sqlalchemy import create_engine

from mvp.base import Base

os.environ["FEEDBACK_LOOP_SCHEMA_ONLY"]="1"
from mvp import api
os.environ.pop("FEEDBACK_LOOP_SCHEMA_ONLY",None)

url=os.environ.get("FEEDBACK_LOOP_DB_URL")
if not url:
    raise RuntimeError("Explicit FEEDBACK_LOOP_DB_URL required for schema operations.")
if context.is_offline_mode():
    context.configure(url=url,target_metadata=Base.metadata,literal_binds=True,dialect_opts={"paramstyle":"named"})
    with context.begin_transaction():
        context.run_migrations()
else:
    engine=create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection,target_metadata=Base.metadata,compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
