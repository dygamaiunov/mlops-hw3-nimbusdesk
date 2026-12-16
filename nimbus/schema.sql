CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS domain;

CREATE TABLE IF NOT EXISTS dialogs (
  id text NOT NULL,
  user_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (id, user_id)
);
CREATE TABLE IF NOT EXISTS messages (
  id bigserial PRIMARY KEY,
  dialog_id text NOT NULL,
  user_id text NOT NULL,
  role text NOT NULL,
  content text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (dialog_id, user_id) REFERENCES dialogs(id, user_id)
);
CREATE TABLE IF NOT EXISTS agent_requests (
  request_id uuid PRIMARY KEY,
  user_id text NOT NULL,
  dialog_id text NOT NULL,
  idempotency_key text NOT NULL,
  request_hash text NOT NULL,
  state text NOT NULL,
  response_text text,
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, dialog_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS knowledge_chunks (
  document_id text NOT NULL,
  version text NOT NULL,
  chunk_id text NOT NULL,
  scope text NOT NULL,
  is_current boolean NOT NULL,
  text text NOT NULL,
  embedding vector(1536),
  PRIMARY KEY (document_id, version, chunk_id)
);
CREATE INDEX IF NOT EXISTS knowledge_current_idx
  ON knowledge_chunks (is_current, scope);
CREATE TABLE IF NOT EXISTS memory_facts (
  fact_id uuid PRIMARY KEY,
  user_id text NOT NULL,
  key text NOT NULL,
  value text NOT NULL,
  version integer NOT NULL DEFAULT 1,
  deleted boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memory_owner_idx ON memory_facts (user_id, key, deleted);
CREATE TABLE IF NOT EXISTS memory_index (
  fact_id uuid NOT NULL,
  version integer NOT NULL,
  embedding vector(1536),
  PRIMARY KEY (fact_id, version)
);
CREATE TABLE IF NOT EXISTS proposals (
  proposal_id uuid PRIMARY KEY,
  user_id text NOT NULL,
  dialog_id text NOT NULL,
  subject text NOT NULL,
  description text NOT NULL,
  content_hash text NOT NULL,
  state text NOT NULL DEFAULT 'open',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS confirmations (
  confirmation_id uuid PRIMARY KEY,
  proposal_id uuid NOT NULL REFERENCES proposals(proposal_id),
  confirmation_key text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (proposal_id, confirmation_key)
);
CREATE TABLE IF NOT EXISTS traces (
  id bigserial PRIMARY KEY,
  request_id uuid NOT NULL,
  stage text NOT NULL,
  payload jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS domain.accounts (
  tenant_id text PRIMARY KEY,
  name text NOT NULL,
  plan text NOT NULL,
  region text NOT NULL,
  storage_used_gib integer NOT NULL,
  storage_limit_gib integer NOT NULL
);
CREATE TABLE IF NOT EXISTS domain.services (
  region text NOT NULL,
  service_id text NOT NULL,
  status text NOT NULL,
  incident_id text,
  description text NOT NULL,
  PRIMARY KEY (region, service_id)
);
CREATE TABLE IF NOT EXISTS domain.tickets (
  ticket_id text PRIMARY KEY,
  tenant_id text NOT NULL,
  user_id text NOT NULL,
  service_id text,
  idempotency_key text NOT NULL,
  subject text NOT NULL,
  description text NOT NULL,
  priority text NOT NULL DEFAULT 'P3',
  status text NOT NULL DEFAULT 'open',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, user_id, idempotency_key)
);
