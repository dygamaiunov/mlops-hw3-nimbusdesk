import json
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    database_url: str = "postgresql://nimbus:change-me@localhost:5432/nimbus"
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_model: str = "gemini-3.8-flash"
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 1536
    domain_url: str = "http://localhost:8001"
    config_path: str = "conf/baseline.yaml"
    request_timeout_seconds: int = 90
    max_agent_steps: int = 6
    max_tool_repeats: int = 2
    demo_token: str = "demo"
    denied_token: str = "denied"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def config(self) -> dict:
        path = ROOT / self.config_path
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    @property
    def tokens(self) -> dict[str, dict[str, str]]:
        """Published test identities plus convenient aliases for the manual CLI checks."""
        state = json.loads((ROOT / "data/service_state.json").read_text(encoding="utf-8"))
        records = {
            f"token-{row['user_id']}": {
                "user_id": row["user_id"],
                "tenant_id": row["tenant_id"],
            }
            for row in state["identities"]
        }
        # Manual examples use demo/denied. Evaluation uses token-alice, token-boris, etc.
        records[self.demo_token] = {"user_id": "alice", "tenant_id": "aurora"}
        records[self.denied_token] = {"user_id": "boris", "tenant_id": "borealis"}
        return records


@lru_cache
def get_settings() -> Settings:
    return Settings()
