"""Módulo isolado do sistema de chat do Empregae.

Mantém `main.py` e `models.py` intactos: define a tabela `mensagens`,
as rotas `/conversas` via APIRouter e acopla tudo à aplicação FastAPI
sem modificar o arquivo principal.

Para subir a API com o chat ativo:
    uvicorn chat:app --reload
ou:
    python chat.py
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import AfterValidator, BaseModel
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, event, func
from sqlalchemy.orm import Session

import models
from auth import usuario_logado
from database import engine, get_db
from main import app as main_app

BASE_DIR = Path(__file__).resolve().parent


# ---------- Modelo de dados ----------

class Mensagem(models.Base):
    """Mensagem trocada no chat entre jovem e empresa dentro de uma candidatura."""

    __tablename__ = "mensagens"

    id = Column(Integer, primary_key=True, index=True)
    candidatura_id = Column(
        Integer,
        ForeignKey("candidaturas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    remetente_tipo = Column(String, nullable=False)  # 'jovem' ou 'empresa'
    conteudo = Column(Text, nullable=False)
    lida = Column(Boolean, default=False, nullable=False)
    criado_em = Column(DateTime(timezone=True), server_default=func.now())


@event.listens_for(models.Candidatura, "before_delete")
def _apagar_mensagens_da_candidatura(mapper, connection, target):
    """Garante a exclusão das mensagens quando a candidatura é apagada (LGPD),
    inclusive em SQLite onde ON DELETE CASCADE pode estar desligado."""
    connection.execute(
        Mensagem.__table__.delete().where(Mensagem.candidatura_id == target.id)
    )


# ---------- Esquemas e helpers ----------

def _validar_mensagem(conteudo: str) -> str:
    conteudo = conteudo.strip()
    if not conteudo:
        raise ValueError("Escreva uma mensagem antes de enviar.")
    if len(conteudo) > 2000:
        raise ValueError("A mensagem pode ter no máximo 2000 caracteres.")
    return conteudo


class MensagemCriar(BaseModel):
    conteudo: Annotated[str, AfterValidator(_validar_mensagem)]


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _dados_mensagem(m: Mensagem) -> dict:
    return {
        "id": m.id,
        "candidatura_id": m.candidatura_id,
        "remetente_tipo": m.remetente_tipo,
        "conteudo": m.conteudo,
        "lida": m.lida,
        "criado_em": _iso_utc(m.criado_em),
    }


def _carregar_usuario_ativo(usuario: tuple[int, str], db: Session):
    usuario_id, tipo = usuario
    modelo = models.JovemAprendiz if tipo == "jovem" else models.Empresa
    registro = db.get(modelo, usuario_id)
    if not registro:
        raise HTTPException(status_code=401, detail="Sessão inválida. Faça login novamente.")
    return registro, tipo


def _candidatura_do_usuario(
    candidatura_id: int,
    usuario: tuple[int, str],
    db: Session,
) -> tuple[models.Candidatura, str]:
    registro, tipo = _carregar_usuario_ativo(usuario, db)
    candidatura = db.get(models.Candidatura, candidatura_id)
    pertence = candidatura and (
        candidatura.jovem_id == registro.id
        if tipo == "jovem"
        else candidatura.vaga.empresa_id == registro.id
    )
    if not pertence:
        raise HTTPException(status_code=404, detail="Conversa não encontrada.")
    return candidatura, tipo


# ---------- Rotas do chat ----------

router = APIRouter(tags=["chat"])


@router.get("/conversas")
def listar_conversas(
    usuario: tuple[int, str] = Depends(usuario_logado),
    db: Session = Depends(get_db),
):
    registro, tipo = _carregar_usuario_ativo(usuario, db)
    if tipo == "jovem":
        candidaturas = list(registro.candidaturas)
    else:
        candidaturas = [c for v in registro.vagas for c in v.candidaturas]

    if not candidaturas:
        return []

    cand_ids = [c.id for c in candidaturas]
    todas_msgs = (
        db.query(Mensagem)
        .filter(Mensagem.candidatura_id.in_(cand_ids))
        .order_by(Mensagem.id.asc())
        .all()
    )
    msgs_por_cand: dict[int, list[Mensagem]] = {cid: [] for cid in cand_ids}
    for msg in todas_msgs:
        msgs_por_cand[msg.candidatura_id].append(msg)

    conversas = []
    for c in candidaturas:
        mensagens = msgs_por_cand[c.id]
        ultima = mensagens[-1] if mensagens else None
        nao_lidas = sum(1 for m in mensagens if m.remetente_tipo != tipo and not m.lida)
        atualizado = ultima.criado_em if ultima else c.criado_em
        outro = c.vaga.empresa if tipo == "jovem" else c.jovem
        conversas.append({
            "candidatura_id": c.id,
            "vaga_id": c.vaga_id,
            "vaga_titulo": c.vaga.titulo,
            "vaga_aberta": c.vaga.aberta,
            "status": c.status,
            "outro_id": outro.id,
            "outro_nome": outro.nome,
            "ultima_mensagem": _dados_mensagem(ultima) if ultima else None,
            "nao_lidas": nao_lidas,
            "atualizado_em": _iso_utc(atualizado),
            "_ordem": (ultima is not None, _iso_utc(atualizado) or "", c.id),
        })

    conversas.sort(key=lambda item: item["_ordem"], reverse=True)
    for item in conversas:
        item.pop("_ordem", None)
    return conversas


@router.get("/conversas/{candidatura_id}/mensagens")
def listar_mensagens(
    candidatura_id: int,
    usuario: tuple[int, str] = Depends(usuario_logado),
    db: Session = Depends(get_db),
):
    candidatura, tipo = _candidatura_do_usuario(candidatura_id, usuario, db)
    mensagens = (
        db.query(Mensagem)
        .filter(Mensagem.candidatura_id == candidatura.id)
        .order_by(Mensagem.id.asc())
        .all()
    )
    alterou = False
    for m in mensagens:
        if m.remetente_tipo != tipo and not m.lida:
            m.lida = True
            alterou = True
    if alterou:
        db.commit()
    return [_dados_mensagem(m) for m in mensagens]


@router.post("/conversas/{candidatura_id}/mensagens", status_code=201)
def enviar_mensagem(
    candidatura_id: int,
    dados: MensagemCriar,
    usuario: tuple[int, str] = Depends(usuario_logado),
    db: Session = Depends(get_db),
):
    candidatura, tipo = _candidatura_do_usuario(candidatura_id, usuario, db)
    mensagem = Mensagem(
        candidatura_id=candidatura.id,
        remetente_tipo=tipo,
        conteudo=dados.conteudo,
    )
    db.add(mensagem)
    db.commit()
    db.refresh(mensagem)
    return _dados_mensagem(mensagem)


# ---------- Registro sem alterar main.py ----------

def registrar_chat(fastapi_app: FastAPI) -> FastAPI:
    """Anexa as rotas do chat antes do StaticFiles montado em '/'."""
    ja_registrado = any(getattr(r, "path", None) == "/conversas" for r in fastapi_app.router.routes)
    if ja_registrado:
        return fastapi_app

    mounts_frontend = [
        r for r in fastapi_app.router.routes if getattr(r, "name", None) == "frontend"
    ]
    for mount in mounts_frontend:
        fastapi_app.router.routes.remove(mount)

    fastapi_app.include_router(router)
    fastapi_app.router.routes.extend(mounts_frontend)
    return fastapi_app


if engine.dialect.name == "sqlite":
    models.Base.metadata.create_all(bind=engine)

app = registrar_chat(main_app)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("chat:app", host="127.0.0.1", port=8000, reload=True, app_dir=str(BASE_DIR))
