import os
from datetime import date

os.environ["DATABASE_URL"] = "sqlite://"
os.environ.setdefault("JWT_SECRET", "chave-de-teste-com-pelo-menos-32-bytes")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import chat
import models
from chat import Mensagem, app
from database import get_db

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine)


def override_get_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


@pytest.fixture(autouse=True)
def banco_limpo_chat(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)
    models.Base.metadata.drop_all(bind=engine)
    models.Base.metadata.create_all(bind=engine)


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def nascido_ha(anos):
    hoje = date.today()
    try:
        return hoje.replace(year=hoje.year - anos).isoformat()
    except ValueError:
        return hoje.replace(year=hoje.year - anos, day=28).isoformat()


def cadastrar_jovem(email="ana@ex.com", nome="Ana"):
    res = client.post("/jovens/", json={
        "nome": nome,
        "email": email,
        "senha": "senha123",
        "descricao": "gosto de organizar documentos e rotinas administrativas",
        "aceitou_lgpd": True,
        "aceitou_lei_aprendizagem": True,
        "data_nascimento": nascido_ha(20),
    })
    assert res.status_code == 201, res.text
    return res.json()["token"]


def cadastrar_empresa(email="rh@tech.com", nome="TechCorp"):
    res = client.post("/empresas/", json={
        "nome": nome,
        "email": email,
        "senha": "senha123",
    })
    assert res.status_code == 201, res.text
    return res.json()["token"]


def criar_vaga(token, titulo="Assistente Administrativo"):
    res = client.post("/vagas/", json={
        "titulo": titulo,
        "descricao": "auxiliar nas rotinas administrativas e organizar documentos",
    }, headers=auth(token))
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_chat_fluxo_completo_e_nao_lidas():
    empresa = cadastrar_empresa()
    vaga_id = criar_vaga(empresa)
    jovem = cadastrar_jovem()
    cand_id = client.post(f"/vagas/{vaga_id}/candidaturas", headers=auth(jovem)).json()["id"]

    # Antes de qualquer mensagem, a conversa já existe para ambos com 0 não lidas
    conv_emp = client.get("/conversas", headers=auth(empresa)).json()
    assert len(conv_emp) == 1 and conv_emp[0]["candidatura_id"] == cand_id
    assert conv_emp[0]["outro_nome"] == "Ana" and conv_emp[0]["nao_lidas"] == 0 and conv_emp[0]["ultima_mensagem"] is None

    # Empresa envia mensagem -> jovem vê 1 não lida
    m1 = client.post(f"/conversas/{cand_id}/mensagens", json={"conteudo": "  Olá Ana! Podemos conversar?  "}, headers=auth(empresa))
    assert m1.status_code == 201
    assert m1.json()["conteudo"] == "Olá Ana! Podemos conversar?" and m1.json()["remetente_tipo"] == "empresa"

    conv_jovem = client.get("/conversas", headers=auth(jovem)).json()
    assert conv_jovem[0]["outro_nome"] == "TechCorp" and conv_jovem[0]["nao_lidas"] == 1
    assert conv_jovem[0]["ultima_mensagem"]["conteudo"] == "Olá Ana! Podemos conversar?"

    # Jovem abre a conversa -> lê a mensagem e zera não lidas
    msgs = client.get(f"/conversas/{cand_id}/mensagens", headers=auth(jovem)).json()
    assert len(msgs) == 1 and msgs[0]["lida"] is True
    assert client.get("/conversas", headers=auth(jovem)).json()[0]["nao_lidas"] == 0

    # Jovem responde -> empresa vê 1 não lida, e depois lê
    m2 = client.post(f"/conversas/{cand_id}/mensagens", json={"conteudo": "Claro, tenho disponibilidade à tarde!"}, headers=auth(jovem))
    assert m2.status_code == 201 and m2.json()["remetente_tipo"] == "jovem"
    assert client.get("/conversas", headers=auth(empresa)).json()[0]["nao_lidas"] == 1

    msgs_emp = client.get(f"/conversas/{cand_id}/mensagens", headers=auth(empresa)).json()
    assert [m["remetente_tipo"] for m in msgs_emp] == ["empresa", "jovem"]
    assert client.get("/conversas", headers=auth(empresa)).json()[0]["nao_lidas"] == 0


def test_chat_privacidade_e_validacoes():
    empresa = cadastrar_empresa()
    vaga_id = criar_vaga(empresa)
    jovem = cadastrar_jovem()
    cand_id = client.post(f"/vagas/{vaga_id}/candidaturas", headers=auth(jovem)).json()["id"]

    # Sem login -> 401
    assert client.get("/conversas").status_code == 401
    assert client.get(f"/conversas/{cand_id}/mensagens").status_code == 401

    # Outro jovem e outra empresa não podem ler nem enviar mensagens nessa conversa
    outro_jovem = cadastrar_jovem(email="intruso@ex.com")
    outra_empresa = cadastrar_empresa(email="outra@ex.com")
    for token_intruso in (outro_jovem, outra_empresa):
        assert client.get(f"/conversas/{cand_id}/mensagens", headers=auth(token_intruso)).status_code == 404
        assert client.post(f"/conversas/{cand_id}/mensagens", json={"conteudo": "oi"}, headers=auth(token_intruso)).status_code == 404

    # Mensagem vazia ou acima de 2000 caracteres -> 422
    assert client.post(f"/conversas/{cand_id}/mensagens", json={"conteudo": "   "}, headers=auth(jovem)).status_code == 422
    assert client.post(f"/conversas/{cand_id}/mensagens", json={"conteudo": "a" * 2001}, headers=auth(jovem)).status_code == 422


def test_chat_mensagens_apagadas_ao_excluir_conta():
    empresa = cadastrar_empresa()
    vaga_id = criar_vaga(empresa)
    jovem = cadastrar_jovem()
    cand_id = client.post(f"/vagas/{vaga_id}/candidaturas", headers=auth(jovem)).json()["id"]
    client.post(f"/conversas/{cand_id}/mensagens", json={"conteudo": "Oi!"}, headers=auth(jovem))

    db = TestingSession()
    assert db.query(Mensagem).count() == 1
    db.close()

    assert client.delete("/jovens/me", headers=auth(jovem)).status_code == 200
    db = TestingSession()
    assert db.query(Mensagem).count() == 0
    db.close()

    # Também apaga quando a empresa exclui a conta
    jovem2 = cadastrar_jovem(email="bia@ex.com", nome="Bia")
    cand2 = client.post(f"/vagas/{vaga_id}/candidaturas", headers=auth(jovem2)).json()["id"]
    client.post(f"/conversas/{cand2}/mensagens", json={"conteudo": "Olá!"}, headers=auth(empresa))
    assert client.delete("/empresas/me", headers=auth(empresa)).status_code == 200
    db = TestingSession()
    assert db.query(Mensagem).count() == 0
    db.close()


def test_chat_preserva_rotas_originais_e_frontend():
    assert client.get("/saude").json()["status"] == "ok"
    home = client.get("/")
    assert home.status_code == 200 and "js/chat.js" in home.text and "chat.css" in home.text
