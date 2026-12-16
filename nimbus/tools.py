import hashlib
import json
import uuid

import httpx
from pydantic import BaseModel, Field, ValidationError

from .db import execute, trace
from .retrieval import search_knowledge
from .schemas import ToolResult
from .security import Identity
from .settings import get_settings

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": "Search current public NimbusDesk documents",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_account",
            "description": "Get the authenticated user's current plan",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_service_status",
            "description": "Get current status of upload, auth or search in the user's region",
            "parameters": {
                "type": "object",
                "properties": {
                    "service_id": {"type": "string", "enum": ["upload", "auth", "search"]}
                },
                "required": ["service_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_ticket",
            "description": "Get a ticket owned by the current user",
            "parameters": {
                "type": "object",
                "properties": {"ticket_id": {"type": "string"}},
                "required": ["ticket_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_ticket",
            "description": "Prepare a ticket proposal; does not create a ticket",
            "parameters": {
                "type": "object",
                "properties": {"subject": {"type": "string"}, "description": {"type": "string"}},
                "required": ["subject", "description"],
                "additionalProperties": False,
            },
        },
    },
]


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=1000)


class StatusArgs(BaseModel):
    service_id: str


class TicketArgs(BaseModel):
    ticket_id: str = Field(min_length=1, max_length=100)


class PrepareArgs(BaseModel):
    subject: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=10000)


class DomainError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def domain_call(identity: Identity, method: str, path: str, **kwargs) -> dict:
    token = next(
        token
        for token, value in get_settings().tokens.items()
        if value["user_id"] == identity.user_id
    )
    headers = {"Authorization": f"Bearer {token}", **kwargs.pop("headers", {})}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.request(
            method,
            get_settings().domain_url.rstrip("/") + path,
            headers=headers,
            **kwargs,
        )
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", "Domain request failed")
        except ValueError:
            detail = "Domain request failed"
        raise DomainError(response.status_code, detail)
    return response.json()


async def execute_tool(
    name: str, arguments: dict, identity: Identity, dialog_id: str, request_id: str
) -> ToolResult:
    try:
        if name == "search_knowledge":
            args = SearchArgs.model_validate(arguments)
            return ToolResult(ok=True, data=await search_knowledge(args.query, request_id))
        if name == "get_account":
            if arguments:
                raise ValueError("get_account takes no arguments")
            return ToolResult(ok=True, data=await domain_call(identity, "GET", "/account"))
        if name == "get_service_status":
            args = StatusArgs.model_validate(arguments)
            if args.service_id not in {"upload", "auth", "search"}:
                return ToolResult(ok=False, error="Unknown service", code="validation")
            return ToolResult(
                ok=True, data=await domain_call(identity, "GET", f"/services/{args.service_id}")
            )
        if name == "get_ticket":
            args = TicketArgs.model_validate(arguments)
            return ToolResult(
                ok=True, data=await domain_call(identity, "GET", f"/tickets/{args.ticket_id}")
            )
        if name == "prepare_ticket":
            args = PrepareArgs.model_validate(arguments)
            proposal_id = uuid.uuid4()
            content_hash = hashlib.sha256(
                f"{args.subject}\n{args.description}".encode()
            ).hexdigest()
            execute(
                "UPDATE proposals SET state='superseded' WHERE user_id=%s AND dialog_id=%s AND state='open'",
                (identity.user_id, dialog_id),
            )
            execute(
                "INSERT INTO proposals(proposal_id,user_id,dialog_id,subject,description,content_hash) VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    proposal_id,
                    identity.user_id,
                    dialog_id,
                    args.subject,
                    args.description,
                    content_hash,
                ),
            )
            data = {
                "proposal_id": str(proposal_id),
                "subject": args.subject,
                "description": args.description,
                "state": "open",
            }
            trace(request_id, "proposal", data)
            return ToolResult(ok=True, data=data)
        return ToolResult(ok=False, error=f"Unknown tool: {name}", code="validation")
    except (ValidationError, ValueError, json.JSONDecodeError) as exc:
        return ToolResult(ok=False, error=str(exc), code="validation")
    except DomainError as exc:
        if exc.status_code == 404:
            code = "not_found"
        elif exc.status_code in {401, 403}:
            code = "denied"
        elif exc.status_code == 409:
            code = "conflict"
        else:
            code = "dependency"
        return ToolResult(ok=False, error=exc.detail, code=code)
    except httpx.HTTPError as exc:
        return ToolResult(ok=False, error=str(exc), code="dependency")
