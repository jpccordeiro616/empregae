// ==========================================================
// Empregae — Chat funcional entre jovem aprendiz e empresa
// Cada conversa pertence a uma candidatura (garante privacidade por padrão).
// ==========================================================

let chatPollingTimer = null;

function estadoChatInicial() {
    return {
        conversas: null,
        ativaId: null,
        mensagens: {},       // { [candidatura_id]: [...] }
        carregando: false,
        enviando: false,
        rascunhos: {},       // { [candidatura_id]: 'texto em edição' }
    };
}

function estaNaAbaChat() {
    return (
        (state.view === 'painel-jovem' && state.jovem.aba === 'mensagens' && !state.jovem.empresaAberta) ||
        (state.view === 'painel-empresa' && state.empresa && state.empresa.aba === 'mensagens')
    );
}

function totalMensagensNaoLidas() {
    return (state.chat.conversas || []).reduce((soma, c) => soma + (c.nao_lidas || 0), 0);
}

function renderBadgeMensagens() {
    const total = totalMensagensNaoLidas();
    return `<span id="chat_tab_badge" class="count${total ? ' count-unread' : ''}"${total ? '' : ' style="display:none"'}>${total || ''}</span>`;
}

function atualizarBadgeAbaChat() {
    const badge = document.getElementById('chat_tab_badge');
    if (!badge) return;
    const total = totalMensagensNaoLidas();
    badge.textContent = total ? String(total) : '';
    badge.style.display = total ? '' : 'none';
    badge.classList.toggle('count-unread', total > 0);
}

function formatarHoraChat(iso) {
    if (!iso) return '';
    const data = new Date(iso);
    if (Number.isNaN(data.getTime())) return '';
    const agora = new Date();
    const hora = data.toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'});
    const mesmoDia = data.toDateString() === agora.toDateString();
    if (mesmoDia) return hora;
    const ontem = new Date(agora);
    ontem.setDate(agora.getDate() - 1);
    if (data.toDateString() === ontem.toDateString()) return `Ontem ${hora}`;
    const diaMes = data.toLocaleDateString('pt-BR', {day: '2-digit', month: '2-digit'});
    return `${diaMes} ${hora}`;
}

function rolarChatParaFim() {
    const box = document.getElementById('chat_mensagens');
    if (box) box.scrollTop = box.scrollHeight;
}

function iniciarPollingChat() {
    pararPollingChat();
    chatPollingTimer = setInterval(() => {
        if (!state.token || document.hidden) return;
        atualizarChatEmSegundoPlano();
    }, 4000);
}

function pararPollingChat() {
    if (chatPollingTimer) {
        clearInterval(chatPollingTimer);
        chatPollingTimer = null;
    }
}

async function carregarConversas({silencioso = false, carregarAtiva = false} = {}) {
    const token = state.token;
    if (!token) return;
    try {
        const conversas = await api('/conversas');
        if (state.token !== token) return;
        state.chat.conversas = conversas;

        // Mantém a conversa ativa se ela ainda existir; senão escolhe a primeira.
        const ativaExiste = conversas.some(c => c.candidatura_id === state.chat.ativaId);
        if (!ativaExiste) {
            state.chat.ativaId = conversas.length ? conversas[0].candidatura_id : null;
        }
        atualizarBadgeAbaChat();

        if (!silencioso) {
            if (estaNaAbaChat()) {
                render();
                if (state.chat.ativaId && (carregarAtiva || !state.chat.mensagens[state.chat.ativaId])) {
                    await carregarMensagens(state.chat.ativaId);
                } else {
                    rolarChatParaFim();
                }
            }
        } else if (estaNaAbaChat()) {
            atualizarListaChatNoDom();
        }
    } catch (err) {
        if (!silencioso) {
            state.chat.conversas = state.chat.conversas || [];
            toast(err.message, true);
            if (estaNaAbaChat()) render();
        }
    }
}

async function carregarMensagens(candidaturaId, {silencioso = false, rolar = true} = {}) {
    const token = state.token;
    if (!token || !candidaturaId) return;
    const anteriores = state.chat.mensagens[candidaturaId] || [];
    const ultimoIdAntes = anteriores.length ? anteriores[anteriores.length - 1].id : null;

    if (!silencioso && !state.chat.mensagens[candidaturaId]) {
        state.chat.carregando = true;
        if (estaNaAbaChat()) atualizarMensagensChatNoDom();
    }

    try {
        const mensagens = await api(`/conversas/${candidaturaId}/mensagens`);
        if (state.token !== token) return;
        state.chat.mensagens[candidaturaId] = mensagens;
        state.chat.carregando = false;

        // Ao carregar a conversa, o backend marca as recebidas como lidas.
        const conv = (state.chat.conversas || []).find(c => c.candidatura_id === candidaturaId);
        if (conv) {
            conv.nao_lidas = 0;
            if (mensagens.length) conv.ultima_mensagem = mensagens[mensagens.length - 1];
        }
        atualizarBadgeAbaChat();

        const ultimoIdDepois = mensagens.length ? mensagens[mensagens.length - 1].id : null;
        const mudou = !silencioso || mensagens.length !== anteriores.length || ultimoIdAntes !== ultimoIdDepois;

        if (estaNaAbaChat() && state.chat.ativaId === candidaturaId && mudou) {
            const box = document.getElementById('chat_mensagens');
            const estavaNoFim = !box || (box.scrollHeight - box.scrollTop - box.clientHeight < 60);
            atualizarMensagensChatNoDom();
            atualizarListaChatNoDom();
            if (rolar || estavaNoFim) rolarChatParaFim();
        }
    } catch (err) {
        state.chat.carregando = false;
        if (!silencioso) toast(err.message, true);
    }
}

async function atualizarChatEmSegundoPlano() {
    const token = state.token;
    if (!token) return;
    const estavaNoChat = estaNaAbaChat();
    const antesQtd = (state.chat.conversas || []).length;
    await carregarConversas({silencioso: true});
    if (state.token !== token) return;

    if (estavaNoChat && estaNaAbaChat()) {
        const depoisQtd = (state.chat.conversas || []).length;
        // Se passou de vazio para ter conversas (ou vice-versa), redesenha a estrutura do chat.
        if ((antesQtd === 0 && depoisQtd > 0) || (antesQtd > 0 && depoisQtd === 0)) {
            render();
        }
        if (state.chat.ativaId) {
            await carregarMensagens(state.chat.ativaId, {silencioso: true, rolar: false});
        }
    }
}

async function selecionarConversa(candidaturaId) {
    state.chat.ativaId = candidaturaId;
    render();
    rolarChatParaFim();
    await carregarMensagens(candidaturaId, {silencioso: false, rolar: true});
    const input = document.getElementById('chat_input_texto');
    if (input) input.focus();
}

async function abrirConversa(candidaturaId) {
    state.chat.ativaId = candidaturaId;
    if (state.tipo === 'jovem') {
        state.jovem.aba = 'mensagens';
        state.jovem.empresaAberta = null;
    } else {
        state.empresa.aba = 'mensagens';
    }
    render();
    await carregarConversas({silencioso: false, carregarAtiva: true});
    const input = document.getElementById('chat_input_texto');
    if (input) input.focus();
}

function atualizarRascunhoChat(valor) {
    if (state.chat.ativaId) {
        state.chat.rascunhos[state.chat.ativaId] = valor;
    }
}

async function enviarMensagemChat(e) {
    e.preventDefault();
    const candidaturaId = state.chat.ativaId;
    const input = document.getElementById('chat_input_texto');
    if (!candidaturaId || !input || state.chat.enviando) return;
    const conteudo = input.value.trim();
    if (!conteudo) return;

    const botao = e.target.querySelector('button[type="submit"]');
    state.chat.enviando = true;
    input.disabled = true;
    if (botao) botao.disabled = true;

    try {
        const msg = await api(`/conversas/${candidaturaId}/mensagens`, {
            method: 'POST',
            body: {conteudo},
        });
        const lista = state.chat.mensagens[candidaturaId] || [];
        lista.push(msg);
        state.chat.mensagens[candidaturaId] = lista;
        state.chat.rascunhos[candidaturaId] = '';
        input.value = '';

        // Atualiza prévia e move a conversa para o topo da lista.
        const conversas = state.chat.conversas || [];
        const idx = conversas.findIndex(c => c.candidatura_id === candidaturaId);
        if (idx >= 0) {
            const conv = conversas[idx];
            conv.ultima_mensagem = msg;
            conv.atualizado_em = msg.criado_em;
            conversas.splice(idx, 1);
            conversas.unshift(conv);
        }

        atualizarMensagensChatNoDom();
        atualizarListaChatNoDom();
        rolarChatParaFim();
    } catch (err) {
        toast(err.message, true);
    } finally {
        state.chat.enviando = false;
        input.disabled = false;
        if (botao) botao.disabled = false;
        input.focus();
    }
}

// ---------- Renderização do componente de chat ----------

function renderItensListaChat() {
    const conversas = state.chat.conversas || [];
    return conversas.map(c => {
        const ativa = c.candidatura_id === state.chat.ativaId;
        const ultima = c.ultima_mensagem;
        const hora = ultima ? formatarHoraChat(ultima.criado_em) : formatarData(c.atualizado_em);
        const prefixo = ultima && ultima.remetente_tipo === state.tipo ? 'Você: ' : '';
        const preview = ultima ? prefixo + ultima.conteudo : 'Nenhuma mensagem ainda';
        return `
            <button type="button" class="chat-item ${ativa ? 'active' : ''}" onclick="selecionarConversa(${Number(c.candidatura_id)})">
                <div class="avatar">${iniciais(c.outro_nome)}</div>
                <div class="info">
                    <div class="row-between">
                        <strong class="small chat-nome">${esc(c.outro_nome)}</strong>
                        <span class="muted chat-hora">${esc(hora)}</span>
                    </div>
                    <div class="chat-vaga-label">${esc(c.vaga_titulo)}</div>
                    <div class="row-between" style="gap: 6px; flex-wrap: nowrap;">
                        <div class="preview">${esc(preview)}</div>
                        ${c.nao_lidas ? `<span class="chat-unread" aria-label="${c.nao_lidas} não lidas">${c.nao_lidas}</span>` : ''}
                    </div>
                </div>
            </button>
        `;
    }).join('');
}

function renderBolhasMensagens(candidaturaId) {
    if (state.chat.carregando && !state.chat.mensagens[candidaturaId]) {
        return `<div class="chat-empty-thread"><i data-lucide="loader"></i><p>Carregando mensagens...</p></div>`;
    }
    const lista = state.chat.mensagens[candidaturaId] || [];
    if (!lista.length) {
        return `
            <div class="chat-empty-thread">
                <i data-lucide="message-circle"></i>
                <p><strong>Nenhuma mensagem nesta conversa ainda.</strong></p>
                <p class="small">Envie a primeira mensagem para tirar dúvidas ou combinar os próximos passos da vaga.</p>
            </div>
        `;
    }
    return lista.map(m => {
        const classe = m.remetente_tipo === state.tipo ? 'enviada' : 'recebida';
        return `<div class="bubble ${classe}">${esc(m.conteudo)}<small>${esc(formatarHoraChat(m.criado_em))}</small></div>`;
    }).join('');
}

function atualizarListaChatNoDom() {
    const el = document.getElementById('chat_lista');
    if (el) el.innerHTML = renderItensListaChat();
}

function atualizarMensagensChatNoDom() {
    const el = document.getElementById('chat_mensagens');
    if (!el || !state.chat.ativaId) return;
    el.innerHTML = renderBolhasMensagens(state.chat.ativaId);
    if (window.lucide) lucide.createIcons();
}

function renderAbaChat() {
    const conversas = state.chat.conversas;
    if (conversas === null) {
        return renderVazio('loader', 'Carregando suas conversas...');
    }
    if (!conversas.length) {
        if (state.tipo === 'jovem') {
            return `
                <div class="card empty-state">
                    <i data-lucide="message-square"></i>
                    <p>Você ainda não tem conversas.</p>
                    <p class="small">Candidate-se a uma vaga para poder conversar diretamente com a empresa.</p>
                    <button class="btn btn-primary btn-sm" style="margin-top: 1rem;" onclick="trocarAbaJovem('vagas')">Ver vagas recomendadas</button>
                </div>
            `;
        }
        return `
            <div class="card empty-state">
                <i data-lucide="message-square"></i>
                <p>Nenhuma conversa disponível ainda.</p>
                <p class="small">Por privacidade, o chat é liberado assim que um jovem se candidata a uma vaga da sua empresa.</p>
                <button class="btn btn-primary btn-sm" style="margin-top: 1rem;" onclick="trocarAbaEmpresa('vagas')">Ver minhas vagas</button>
            </div>
        `;
    }

    const ativa = conversas.find(c => c.candidatura_id === state.chat.ativaId) || conversas[0];
    state.chat.ativaId = ativa.candidatura_id;
    const mapaStatus = state.tipo === 'jovem' ? STATUS_CANDIDATURA : STATUS_EMPRESA;
    const [rotuloStatus, classeStatus] = mapaStatus[ativa.status] || [ativa.status, 'badge-neutral'];
    const rascunho = state.chat.rascunhos[ativa.candidatura_id] || '';
    const cabecalhoNome = state.tipo === 'jovem'
        ? linkEmpresa(ativa.outro_id, ativa.outro_nome)
        : `<strong>${esc(ativa.outro_nome)}</strong>`;

    return `
        <div class="chat">
            <div class="chat-list" id="chat_lista">
                ${renderItensListaChat()}
            </div>
            <div class="chat-thread">
                <div class="chat-thread-header">
                    <div class="avatar">${iniciais(ativa.outro_nome)}</div>
                    <div class="chat-thread-meta">
                        <div class="row-between">
                            <div>${cabecalhoNome}</div>
                            <span class="badge ${classeStatus}">${esc(rotuloStatus)}</span>
                        </div>
                        <div class="muted small">${esc(ativa.vaga_titulo)}${ativa.vaga_aberta ? '' : ' · Vaga encerrada'}</div>
                    </div>
                </div>
                <div class="chat-messages" id="chat_mensagens">
                    ${renderBolhasMensagens(ativa.candidatura_id)}
                </div>
                <form class="chat-input" onsubmit="enviarMensagemChat(event)">
                    <input type="text" id="chat_input_texto" class="form-control" maxlength="2000" autocomplete="off"
                        placeholder="Escreva uma mensagem..." value="${esc(rascunho)}"
                        oninput="atualizarRascunhoChat(this.value)" required>
                    <button type="submit" class="btn btn-primary" title="Enviar mensagem"><i data-lucide="send"></i></button>
                </form>
            </div>
        </div>
    `;
}

