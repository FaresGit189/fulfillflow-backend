cat > src/fulfillflow/db/session.py <<'EOF'
import os
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@lru_cache
def get_session_factory():
    database_url = os.environ["DATABASE_URL"]
    engine = create_engine(database_url, pool_pre_ping=True)
    return sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )


def get_db():
    session_factory = get_session_factory()

    with session_factory() as session:
        yield session
EOF
