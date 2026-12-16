from dataclasses import dataclass

from fastapi import Header, HTTPException

from .settings import get_settings


@dataclass(frozen=True)
class Identity:
    user_id: str
    tenant_id: str


def identity(authorization: str = Header(default="")) -> Identity:
    scheme, _, token = authorization.partition(" ")
    record = get_settings().tokens.get(token) if scheme.lower() == "bearer" else None
    if record is None:
        raise HTTPException(status_code=401, detail="Invalid bearer token")
    return Identity(**record)
