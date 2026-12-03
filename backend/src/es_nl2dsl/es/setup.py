from __future__ import annotations

import logging

from elasticsearch import AsyncElasticsearch, NotFoundError

from es_nl2dsl.config import Settings
from es_nl2dsl.indices import IndexConfig

logger = logging.getLogger(__name__)

READER_ROLE = "nl2dsl_read"


async def _role_exists(es: AsyncElasticsearch) -> bool:
    try:
        await es.security.get_role(name=READER_ROLE)
    except NotFoundError:
        return False
    return True


async def _user_exists(es: AsyncElasticsearch, username: str) -> bool:
    try:
        await es.security.get_user(username=username)
    except NotFoundError:
        return False
    return True


async def ensure_setup(
    es_admin: AsyncElasticsearch, settings: Settings, configs: list[IndexConfig]
) -> list[str]:
    """Create or update the read-only role and reader user. Idempotent.

    Returns human-readable lines describing what was created or updated.
    """
    actions: list[str] = []

    role_verb = "updated" if await _role_exists(es_admin) else "created"
    await es_admin.security.put_role(
        name=READER_ROLE,
        cluster=["monitor"],
        indices=[
            {
                "names": [f"{c.name}*" for c in configs],
                "privileges": ["read", "view_index_metadata"],
            }
        ],
    )
    actions.append(f"{role_verb} role {READER_ROLE}")

    user = settings.es_reader_user
    user_verb = "updated" if await _user_exists(es_admin, user) else "created"
    await es_admin.security.put_user(
        username=user,
        password=settings.es_reader_password.get_secret_value(),
        roles=[READER_ROLE],
    )
    actions.append(f"{user_verb} user {user}")

    for line in actions:
        logger.info(line)
    return actions
