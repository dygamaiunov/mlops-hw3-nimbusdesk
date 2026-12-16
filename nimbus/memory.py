import uuid

from .db import connection, execute, fetch_all, fetch_one
from .models import embed
from .security import Identity


async def save_fact(identity: Identity, key: str, value: str) -> dict:
    previous = fetch_one(
        "SELECT * FROM memory_facts WHERE user_id=%s AND key=%s AND NOT deleted ORDER BY version DESC LIMIT 1",
        (identity.user_id, key),
    )
    fact_id = previous["fact_id"] if previous else uuid.uuid4()
    version = int(previous["version"]) + 1 if previous else 1
    if previous:
        execute("UPDATE memory_facts SET deleted=true WHERE fact_id=%s", (fact_id,))
    execute(
        "INSERT INTO memory_facts(fact_id,user_id,key,value,version) VALUES (%s,%s,%s,%s,%s)",
        (fact_id, identity.user_id, key, value, version),
    )
    vector = (await embed([f"{key}: {value}"], input_type="passage"))[0]
    execute(
        "INSERT INTO memory_index(fact_id,version,embedding) VALUES (%s,%s,%s::vector)",
        (fact_id, version, str(vector)),
    )
    return {"fact_id": str(fact_id), "version": version}


def delete_fact(identity: Identity, key: str) -> int:
    with connection() as conn:
        cursor = conn.execute(
            "UPDATE memory_facts SET deleted=true,updated_at=now() WHERE user_id=%s AND key=%s AND NOT deleted",
            (identity.user_id, key),
        )
        conn.commit()
        return cursor.rowcount


async def relevant_facts(identity: Identity, query: str, limit: int = 3) -> list[dict]:
    vector = (await embed([query], input_type="query"))[0]
    return fetch_all(
        """SELECT f.key,f.value,f.version
           FROM memory_index i JOIN memory_facts f
             ON f.fact_id=i.fact_id AND f.version=i.version
           WHERE f.user_id=%s AND NOT f.deleted
           ORDER BY i.embedding <=> %s::vector LIMIT %s""",
        (identity.user_id, str(vector), limit),
    )
