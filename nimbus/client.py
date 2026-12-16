import argparse
import json
import uuid

import httpx

from .settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    chat_parser = sub.add_parser("chat")
    chat_parser.add_argument("dialog")
    chat_parser.add_argument("message")
    remember = sub.add_parser("remember")
    remember.add_argument("key")
    remember.add_argument("value")
    confirm = sub.add_parser("confirm")
    confirm.add_argument("proposal_id")
    confirm.add_argument("--key", default=uuid.uuid4().hex)
    parser.add_argument("--token", default=get_settings().demo_token)
    parser.add_argument("--url", default="http://localhost:8000")
    args = parser.parse_args()
    headers = {"Authorization": f"Bearer {args.token}"}
    with httpx.Client(base_url=args.url, headers=headers, timeout=120) as client:
        if args.command == "remember":
            response = client.post("/v1/memory", json={"key": args.key, "value": args.value})
            print(response.text)
            response.raise_for_status()
        elif args.command == "confirm":
            response = client.post(
                f"/v1/proposals/{args.proposal_id}/confirm", json={"confirmation_key": args.key}
            )
            print(response.text)
            response.raise_for_status()
        else:
            payload = {
                "dialog_id": args.dialog,
                "message": args.message,
                "idempotency_key": uuid.uuid4().hex,
            }
            with client.stream("POST", "/v1/chat", json=payload) as response:
                response.raise_for_status()
                event_name = "message"
                for line in response.iter_lines():
                    if line.startswith("event: "):
                        event_name = line[7:]
                    elif line.startswith("data: "):
                        data = json.loads(line[6:])
                        if event_name == "text":
                            print(data["text"], end="", flush=True)
                        elif event_name != "tool":
                            print(f"\n[{event_name}] {data}")
            print()


if __name__ == "__main__":
    main()
