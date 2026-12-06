-- Empregae — tabela do sistema de chat (PostgreSQL / Supabase)
-- Execute no SQL Editor do Supabase após o schema.sql principal.
-- Pode ser executado mais de uma vez: só cria o que ainda não existe.

CREATE TABLE IF NOT EXISTS mensagens (
    id              SERIAL PRIMARY KEY,
    candidatura_id  INTEGER NOT NULL REFERENCES candidaturas(id) ON DELETE CASCADE,
    remetente_tipo  VARCHAR NOT NULL CHECK (remetente_tipo IN ('jovem', 'empresa')),
    conteudo        TEXT NOT NULL,
    lida            BOOLEAN NOT NULL DEFAULT FALSE,
    criado_em       TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_mensagens_candidatura_criado
    ON mensagens (candidatura_id, criado_em);

CREATE INDEX IF NOT EXISTS idx_mensagens_nao_lidas
    ON mensagens (candidatura_id, remetente_tipo)
    WHERE lida = FALSE;

-- Bloqueia acesso público pela API automática do Supabase (mesmo padrão do schema.sql).
ALTER TABLE mensagens ENABLE ROW LEVEL SECURITY;
