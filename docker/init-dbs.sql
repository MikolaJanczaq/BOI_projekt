-- Executed once on initial startup with an empty PostgreSQL volume.
-- Creates two isolated databases for DEV (Ollama, 768 dims) and DEMO (OpenAI, 1536 dims).

CREATE DATABASE helpdesk_ollama;
CREATE DATABASE helpdesk_openai;

\connect helpdesk_ollama
CREATE EXTENSION IF NOT EXISTS vector;

\connect helpdesk_openai
CREATE EXTENSION IF NOT EXISTS vector;
