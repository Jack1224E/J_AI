/* Verity — front-end. Talks only to the local Python server. */

const $ = (id) => document.getElementById(id);
const messagesEl = $('messages');
const inputEl = $('input');
const storeKey = 'protocol-chat-v1';

const state = {
  chats: [],
  activeId: null,
  streaming: false,
  controller: null,
  stick: true,
  mode: 'high',
  chatFilter: '',
  rowMenuChatId: null,
  attachments: [],
  statusBase: '',
  statusTimer: null,
  streamStarted: 0,
};

const EMPTY_STATE = `<div class="empty-state" id="empty-state">
  <div class="empty-icon"><svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H8l-4 3v-6.2A7.5 7.5 0 1 1 20 11.5z"/></svg></div>
  <h1>What can I help with?</h1>
  <p>Answers are checked against live sources. Pick a thinking mode in the top right.</p>
  <div class="suggestions">
    <button class="suggestion" data-prompt="Roast this claim I'm about to drop, then check the evidence and rank the sources."><span class="suggestion-icon">⚡</span><strong>Roast my take</strong><small>Bad premises get cooked</small></button>
    <button class="suggestion" data-prompt="Review my architecture for failure modes and complexity. Don't hold back, but give me real receipts."><span class="suggestion-icon">◈</span><strong>Roast my architecture</strong><small>Ship faster, suffer less</small></button>
    <button class="suggestion" data-prompt="Triangulate these two sources and tell me if they're actually cooking or just cap."><span class="suggestion-icon">⌕</span><strong>Check the receipts</strong><small>Three sources or it didn't happen</small></button>
    <button class="suggestion" data-prompt="Turn this research question into a pre-registered plan with hypotheses and falsification criteria. Keep it real."><span class="suggestion-icon">✦</span><strong>Pre-register a study</strong><small>No HARKing allowed</small></button>
  </div>
</div>`;

function safeUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url) ? url : '';
}
function domainOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ''); } catch (_) { return ''; }
}
function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
function shortModelName(model) {
  if (!model) return 'Verity';
  if (/nemotron-3-ultra/i.test(model)) return 'Nemotron Ultra';
  if (/nemotron-3\.5-bolt/i.test(model)) return 'Nemotron Bolt';
  if (/minimax-m3/i.test(model)) return 'MiniMax M3';
  return model.split('/').pop().slice(0, 24);
}
function formatRelative(timestamp) {
  if (!timestamp) return '';
  const diff = Date.now() - timestamp;
  if (diff < 60_000) return 'now';
  if (diff < 3_600_000) return Math.floor(diff / 60_000) + 'm';
  if (diff < 86_400_000) return Math.floor(diff / 3_600_000) + 'h';
  if (diff < 172_800_000) return 'yesterday';
  if (diff < 604_800_000) return Math.floor(diff / 86_400_000) + 'd';
  return new Date(timestamp).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

/* ---------- clipboard, toast ---------- */

let toastTimer = null;
function toast(message) {
  const el = $('toast');
  el.textContent = message;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
}

function flashButton(button) {
  if (!button) return;
  const label = button.querySelector('.action-label');
  const textNode = label || button;
  if (!textNode.dataset.originalText) textNode.dataset.originalText = textNode.textContent;
  clearTimeout(button._flashTimer);
  button.classList.add('copied');
  textNode.textContent = 'Copied';
  button._flashTimer = setTimeout(() => {
    button.classList.remove('copied');
    textNode.textContent = textNode.dataset.originalText;
  }, 1600);
}

async function copyText(text, button) {
  const value = String(text || '');
  if (!value) { toast('Nothing to copy yet'); return; }
  let copied = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(value);
        copied = true;
      } catch (_) { /* fall back to selection copy */ }
    }
    if (!copied) {
      const area = document.createElement('textarea');
      area.value = value;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      try { copied = document.execCommand('copy'); } finally { area.remove(); }
    }
    if (!copied) throw new Error('copy failed');
    flashButton(button);
    toast('Copied to clipboard');
  } catch (_) {
    toast('Could not copy — select the text manually');
  }
}

/* ---------- tiny markdown renderer ---------- */

function inline(s) {
  return s
    .replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
    .replace(/\[(\d+)\]/g, '<button type="button" class="cite-pill" data-cite="$1">$1</button>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}

function markdown(src) {
  if (!src) return '';
  const blocks = [];
  let text = src.replace(/```(\w*)\n?([\s\S]*?)```/g, (_, lang, code) => {
    const label = lang ? esc(lang) : 'code';
    blocks.push(`<div class="code-block"><div class="code-head"><span>${label}</span><button type="button" class="code-copy">Copy</button></div><pre><code class="lang-${esc(lang)}">${esc(code.replace(/\n$/, ''))}</code></pre></div>`);
    return `\u0000B${blocks.length - 1}\u0000`;
  });

  const lines = esc(text).split('\n');
  const out = [];
  let list = null;
  let quote = [];

  const flush = () => {
    if (list) { out.push(`<${list.tag}>${list.items.join('')}</${list.tag}>`); list = null; }
    if (quote.length) { out.push(`<blockquote>${quote.join('<br>')}</blockquote>`); quote = []; }
  };

  const isRow = (l) => /^\s*\|.*\|\s*$/.test(l);
  const isSep = (l) => /^\s*\|?[\s:\-|]+\|[\s:\-|]*$/.test(l);

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const block = line.match(/^\u0000B(\d+)\u0000$/);
    if (block) { flush(); out.push(blocks[+block[1]]); continue; }
    if (/^\s*$/.test(line)) { flush(); continue; }

    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      flush();
      const n = heading[1].length;
      out.push(`<h${n}>${inline(heading[2])}</h${n}>`);
      continue;
    }

    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { flush(); out.push('<hr>'); continue; }

    const item = line.match(/^\s*(?:([-*+])|(\d+\.))\s+(.*)$/);
    if (item) {
      if (quote.length) flush();
      const tag = item[1] ? 'ul' : 'ol';
      if (!list || list.tag !== tag) { flush(); list = { tag, items: [] }; }
      list.items.push(`<li>${inline(item[3])}</li>`);
      continue;
    }
    flush();

    if (/^&gt;\s?/.test(line)) { quote.push(inline(line.replace(/^&gt;\s?/, ''))); continue; }
    if (quote.length) flush();

    if (isRow(line) && i + 1 < lines.length && isSep(lines[i + 1])) {
      const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      const head = cells(line);
      i++;
      const rows = [];
      while (i + 1 < lines.length && isRow(lines[i + 1])) { rows.push(cells(lines[++i])); }
      out.push('<table><thead><tr>' + head.map((c) => `<th>${inline(c)}</th>`).join('') +
        '</tr></thead><tbody>' + rows.map((r) => '<tr>' + r.map((c) => `<td>${inline(c)}</td>`).join('') + '</tr>').join('') + '</tbody></table>');
      continue;
    }

    out.push(`<p>${inline(line)}</p>`);
  }
  flush();
  return out.join('\n');
}

/* ---------- state ---------- */

function stripToolMarkup(text) {
  let clean = String(text || '')
    .replace(/<tool_call[\s\S]*?<\/tool_call>/gi, '')
    .replace(/<function(=|\s+name=)[\s\S]*?<\/function>/gi, '')
    .replace(/<parameter(=|\s+name=)[\s\S]*?<\/parameter>/gi, '');
  if (/<tool_call/i.test(clean)) clean = clean.replace(/<tool_call[\s\S]*/i, '');
  return clean;
}

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(storeKey) || '{}');
    if (Array.isArray(saved.chats)) {
      const now = Date.now();
      state.chats = saved.chats
        .filter((chat) => chat && typeof chat.id === 'string')
        .map((chat) => ({
          pinned: false,
          renamed: false,
          createdAt: now,
          updatedAt: now,
          ...chat,
          messages: Array.isArray(chat.messages)
            ? chat.messages.map((message) => (
                message && typeof message.content === 'string'
                  ? { ...message, content: stripToolMarkup(message.content) }
                  : message
              ))
            : [],
        }));
    }
    if (saved.activeId && state.chats.some((c) => c.id === saved.activeId)) state.activeId = saved.activeId;
    if (!state.activeId && state.chats.length) state.activeId = sortedChats()[0].id;
    if (['low', 'medium', 'high', 'max'].includes(saved.mode)) state.mode = saved.mode;
  } catch (_) { /* ignore corrupt storage */ }
}

function persist() {
  try {
    localStorage.setItem(storeKey, JSON.stringify({
      chats: state.chats.slice(0, 60),
      activeId: state.activeId,
      mode: state.mode,
    }));
  } catch (_) { /* storage full or unavailable */ }
}

function touchChat(chat) { if (chat) chat.updatedAt = Date.now(); }
function sortedChats(chats = state.chats) {
  return [...chats].sort((a, b) => {
    if (!!a.pinned !== !!b.pinned) return a.pinned ? -1 : 1;
    return (b.updatedAt || 0) - (a.updatedAt || 0);
  });
}
const activeChat = () => state.chats.find((c) => c.id === state.activeId);
const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

function newChat() {
  if (state.streaming) stop();
  closeRowMenu();
  state.chatFilter = '';
  $('chat-search').value = '';
  clearAttachments();
  state.stick = true;
  state.activeId = uid();
  const now = Date.now();
  state.chats.unshift({
    id: state.activeId,
    title: 'New chat',
    messages: [],
    createdAt: now,
    updatedAt: now,
    pinned: false,
    renamed: false,
  });
  persist();
  renderAll();
  inputEl.focus();
}

function deleteChat(id) {
  if (state.streaming && state.activeId === id) stop();
  closeRowMenu();
  state.chats = state.chats.filter((c) => c.id !== id);
  if (state.activeId === id) {
    state.activeId = sortedChats()[0]?.id || null;
    state.stick = true;
  }
  persist();
  renderAll();
}

function togglePin(id) {
  const chat = state.chats.find((c) => c.id === id);
  if (!chat) return;
  chat.pinned = !chat.pinned;
  touchChat(chat);
  persist();
  renderAll();
  toast(chat.pinned ? 'Chat pinned' : 'Chat unpinned');
}

/* ---------- sidebar ---------- */

const CHAT_ICON = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H8l-4 3v-6.2A7.5 7.5 0 1 1 20 11.5z"/></svg>';
const PIN_ICON = '<svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor"><path d="M14 2 9 7l1 5-5 5 1 2 7-2 5 5 1-1-2-7 5-1-6-5-2-6z"/></svg>';

function renderChatRows(chats, container) {
  container.innerHTML = '';
  chats.forEach((chat) => {
    const row = document.createElement('div');
    row.className = 'chat-item' + (chat.id === state.activeId ? ' active' : '');
    row.dataset.chatId = chat.id;

    const icon = document.createElement('span');
    icon.className = 'chat-icon';
    icon.innerHTML = CHAT_ICON;

    const meta = document.createElement('span');
    meta.className = 'chat-meta';
    const label = document.createElement('span');
    label.className = 'label';
    label.textContent = chat.title || 'New chat';
    label.title = chat.title || 'New chat';
    const time = document.createElement('span');
    time.className = 'chat-time';
    time.textContent = formatRelative(chat.updatedAt);
    meta.append(label, time);

    row.append(icon, meta);
    if (chat.pinned) {
      const pin = document.createElement('span');
      pin.className = 'pin-mark';
      pin.title = 'Pinned';
      pin.innerHTML = PIN_ICON;
      row.appendChild(pin);
    }

    const menuBtn = document.createElement('button');
    menuBtn.type = 'button';
    menuBtn.className = 'row-menu-btn';
    menuBtn.title = 'Chat options';
    menuBtn.setAttribute('aria-label', 'Chat options');
    menuBtn.textContent = '⋯';
    menuBtn.onclick = (e) => { e.stopPropagation(); openRowMenu(chat.id, menuBtn); };

    row.appendChild(menuBtn);
    label.ondblclick = (e) => {
      e.stopPropagation();
      if (state.streaming) stop();
      state.activeId = chat.id;
      state.stick = true;
      persist();
      renderAll();
      openRenameDialog();
    };
    row.onclick = () => {
      if (state.streaming) stop();
      closeRowMenu();
      state.activeId = chat.id;
      state.stick = true;
      persist();
      renderAll();
      closeSidebar();
    };
    container.appendChild(row);
  });
}

function renderSidebar() {
  const list = $('chat-list');
  const pinnedList = $('pinned-list');
  const pinnedLabel = $('pinned-label');
  const recentLabel = $('recent-label');
  const pinnedCount = $('pinned-count');
  const query = state.chatFilter.trim().toLowerCase();

  const matches = state.chats.filter((chat) => {
    if (!query) return true;
    if ((chat.title || '').toLowerCase().includes(query)) return true;
    return chat.messages.some((msg) => (msg.content || '').toLowerCase().includes(query));
  });
  const sorted = sortedChats(matches);

  if (query) {
    pinnedLabel.classList.add('hidden');
    pinnedList.classList.add('hidden');
    pinnedList.innerHTML = '';
    recentLabel.textContent = 'RESULTS';
    if (sorted.length) renderChatRows(sorted, list);
    else list.innerHTML = '<div class="empty-history">No matching chats</div>';
    return;
  }

  const pinned = sorted.filter((c) => c.pinned);
  const recent = sorted.filter((c) => !c.pinned);
  pinnedCount.textContent = String(pinned.length);
  if (pinned.length) {
    pinnedLabel.classList.remove('hidden');
    pinnedList.classList.remove('hidden');
    renderChatRows(pinned, pinnedList);
  } else {
    pinnedLabel.classList.add('hidden');
    pinnedList.classList.add('hidden');
    pinnedList.innerHTML = '';
  }

  recentLabel.textContent = 'RECENT';
  if (recent.length) {
    renderChatRows(recent, list);
  } else {
    list.innerHTML = state.chats.length
      ? '<div class="empty-history">No recent chats</div>'
      : '<div class="empty-history">No conversations yet</div>';
  }
}

function openRowMenu(chatId, anchor) {
  const chat = state.chats.find((c) => c.id === chatId);
  const menu = $('chat-row-menu');
  if (!chat) return;
  state.rowMenuChatId = chatId;
  $('row-pin-label').textContent = chat.pinned ? 'Unpin chat' : 'Pin chat';
  menu.classList.add('show');
  const rect = anchor.getBoundingClientRect();
  const width = menu.offsetWidth || 190;
  const height = menu.offsetHeight || 130;
  let left = Math.min(rect.right - width, window.innerWidth - width - 10);
  left = Math.max(10, left);
  let top = rect.bottom + 6;
  if (top + height > window.innerHeight - 10) top = rect.top - height - 6;
  menu.style.left = left + 'px';
  menu.style.top = Math.max(10, top) + 'px';
}

function closeRowMenu() {
  $('chat-row-menu').classList.remove('show');
  state.rowMenuChatId = null;
}

/* ---------- message rendering ---------- */

const COPY_ICON = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>';
const EDIT_ICON = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';
const REGEN_ICON = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>';

function attachmentMarkup(item) {
  const url = safeUrl(item.url) || '';
  const thumb = item.type && item.type.startsWith('image/')
    ? `<img class="attachment-thumb" src="${esc(url)}" alt="">`
    : '<span class="attachment-thumb" style="display:grid;place-items:center;font-size:11px">▤</span>';
  return `<a class="attachment-chip" href="${esc(url)}" target="_blank" rel="noopener" title="${esc(item.name || 'Attachment')}">${thumb}<span class="attachment-name">${esc(item.name || 'Attachment')}</span></a>`;
}

function renderMessageAttachments(el, attachments) {
  const container = el.querySelector('.attachments');
  if (!container) return;
  container.innerHTML = (attachments || []).map(attachmentMarkup).join('');
}

function renderMessageImages(el, images) {
  const container = el.querySelector('.image-strip');
  if (!container) return;
  if (!images || !images.length) { container.innerHTML = ''; return; }
  container.innerHTML = images.map((item) => {
    const proxy = '/api/image?url=' + encodeURIComponent(item.image || item.url || '');
    const link = safeUrl(item.url) || '#';
    return `<a class="image-card" href="${esc(link)}" target="_blank" rel="noopener noreferrer">
      <img src="${esc(proxy)}" alt="${esc(item.title || 'Lesson image')}" loading="lazy" referrerpolicy="no-referrer">
      <span class="image-meta"><span class="image-title">${esc(item.title || 'Image')}</span><span class="image-credit">${esc(item.source || 'Source')} · ${esc(item.license || 'see source')}</span></span>
    </a>`;
  }).join('');
}

function renderArtifacts(el, msg) {
  const container = el.querySelector('.artifacts');
  if (!container) return;
  const artifacts = msg.artifacts || [];
  if (!artifacts.length) { container.innerHTML = ''; return; }
  container.innerHTML = artifacts.map((a, i) => {
    const id = esc(a.id || '');
    if (a.type === 'mcq') {
      const options = (a.options || []).map((o, j) =>
        `<button type="button" class="artifact-option" data-choice="${j}">${String.fromCharCode(65 + j)}. ${esc(o)}</button>`).join('');
      return `<div class="artifact-card" data-artifact-id="${id}" data-artifact-index="${i}">
        <div class="artifact-head"><span class="artifact-kind">MCQ</span><span class="artifact-title">${esc(a.title || 'Knowledge check')}</span></div>
        <p class="artifact-question">${esc(a.question || '')}</p>
        ${a.hint ? `<div class="artifact-hint" style="font-size:10.5px;color:var(--faint);margin-bottom:8px">hint: ${esc(a.hint)}</div>` : ''}
        <div class="artifact-options">${options}</div>
        <div class="artifact-actions"><button type="button" class="btn-primary" data-action="artifact-check">Check answer</button></div>
        <div class="artifact-feedback" hidden></div>
      </div>`;
    }
    if (a.type === 'flashcard') {
      return `<div class="artifact-card" data-artifact-id="${id}" data-artifact-index="${i}">
        <div class="artifact-head"><span class="artifact-kind">Flashcard</span><span class="artifact-title">${esc(a.title || 'Recall')}</span></div>
        <div class="flashcard-face">${esc(a.front || '')}</div>
        <div class="artifact-actions"><button type="button" class="btn-primary" data-action="artifact-reveal">Reveal answer</button></div>
        <div class="artifact-feedback" hidden></div>
      </div>`;
    }
    return `<div class="artifact-card" data-artifact-id="${id}" data-artifact-index="${i}">
      <div class="artifact-head"><span class="artifact-kind">Visual</span><span class="artifact-title">${esc(a.title || 'Interactive visual')}</span></div>
      <iframe class="visual-frame" sandbox="allow-scripts" srcdoc="${esc(a.html || '')}" title="${esc(a.title || 'Learning visual')}"></iframe>
    </div>`;
  }).join('');
}

function actionButton(action, index, label, title, icon) {
  return `<button type="button" class="msg-action" data-action="${action}" data-index="${index}" title="${esc(title)}" aria-label="${esc(title)}">${icon}<span class="action-label">${esc(label)}</span></button>`;
}

function actionsMarkup(msg, index, isLast) {
  const buttons = [];
  if (msg.content) {
    buttons.push(actionButton('copy', index, 'Copy', msg.role === 'user' ? 'Copy prompt' : 'Copy response', COPY_ICON));
  }
  if (msg.role === 'user') {
    buttons.push(actionButton('edit', index, 'Edit', 'Edit and resend prompt', EDIT_ICON));
  } else if (isLast) {
    buttons.push(msg.error
      ? actionButton('retry', index, 'Retry', 'Retry this response', REGEN_ICON)
      : actionButton('regenerate', index, 'Regenerate', 'Regenerate this response', REGEN_ICON));
  }
  return buttons.length ? `<div class="msg-actions">${buttons.join('')}</div>` : '';
}

function messageNode(msg, index, chat) {
  const el = document.createElement('div');
  el.className = 'message ' + msg.role;
  el.dataset.index = String(index);
  const isLast = index === chat.messages.length - 1;
  const actions = actionsMarkup(msg, index, isLast);
  const avatar = msg.role === 'user'
    ? 'Y'
    : '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><path d="m12 3 8 3v5c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6l8-3z"/><path d="m9 12 2 2 4-4"/></svg>';

  el._sources = msg.sources || [];
  el._attachments = msg.attachments || [];

  if (msg.role === 'user') {
    el.innerHTML = `<div class="avatar">${avatar}</div>
      <div class="body">
        <div class="attachments"></div>
        <div class="bubble"></div>
        <div class="edit-box" hidden>
          <textarea class="edit-input" aria-label="Edit prompt"></textarea>
          <div class="edit-actions">
            <button type="button" class="btn-ghost" data-edit="cancel">Cancel</button>
            <button type="button" class="btn-primary" data-edit="save">Save &amp; send</button>
          </div>
          <div class="edit-hint">Saving drops every message after this prompt.</div>
        </div>
        ${actions}
      </div>`;
  } else {
    el.innerHTML = `<div class="avatar" title="${esc(shortModelName(msg.model))}">${avatar}</div>
      <div class="body">
        <div class="attachments"></div>
        <div class="image-strip"></div>
        <div class="artifacts"></div>
        <div class="gen-loader" hidden><span class="gen-orb"><i></i><i></i><i></i></span><span>thinking…</span></div>
        <div class="checks"></div>
        <div class="content"></div>
        ${actions}
      </div>`;
  }
  renderMessageAttachments(el, msg.attachments);
  paintMessage(el, msg);
  return el;
}

function paintMessage(el, msg) {
  if (msg.role === 'user') {
    el.querySelector('.bubble').textContent = msg.content;
    return;
  }
  const target = el.querySelector('.content');
  renderMessageImages(el, msg.images);
  renderArtifacts(el, msg);
  const sources = msg.sources || [];
  el._sources = sources;
  const warning = msg.searchNote || '';
  const readCount = sources.filter((item) => item.read).length;
  const badges = [];
  if (warning) badges.push('<span class="checks-badge">Review</span>');
  if (msg.notice) badges.push('<span class="checks-badge">fallback model</span>');

  const checksEl = el.querySelector('.checks');
  const wasOpen = !!checksEl.querySelector('details')?.open;
  if (sources.length || msg.thinking || badges.length) {
    checksEl.innerHTML = `<details class="checks-row" ${wasOpen ? 'open' : ''}>
      <summary>
        <span class="checks-icon">⌕</span>
        <span class="checks-title">Checks</span>
        ${sources.length ? `<span class="checks-count">${sources.length} source${sources.length === 1 ? '' : 's'}${readCount ? ` · ${readCount} read` : ''}</span>` : ''}
        ${badges.join('')}
        <svg class="checks-chevron" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2"><path d="m6 9 6 6 6-6"/></svg>
      </summary>
      <div class="checks-body">
        ${msg.thinking ? `<div class="checks-section"><h4>Reasoning</h4><pre>${esc(msg.thinking)}</pre></div>` : ''}
        ${sources.length ? `<div class="checks-section"><h4>Sources</h4><div class="source-grid">${sources.map((item, i) => {
          const url = safeUrl(item.url);
          return `<a class="source-card" href="${esc(url)}" target="_blank" rel="noopener" title="${esc((item.snippet || item.title || '') + (item.read ? ' · page read' : ''))}">
            <span class="source-num">${i + 1}</span>
            <span class="source-body">
              <span class="source-title">${esc(item.title || url || 'Untitled source')}</span>
              <span class="source-domain">${esc(domainOf(url))}</span>
            </span></a>`;
        }).join('')}</div></div>` : ''}
      </div>
    </details>`;
  } else {
    checksEl.innerHTML = '';
  }

  const loader = el.querySelector('.gen-loader');
  if (loader) loader.hidden = !(state.streaming && el.dataset.live === '1' && !msg.content && !msg.error);

  let html = msg.content ? markdown(stripToolMarkup(msg.content)) : '';
  if (state.streaming && el.dataset.live === '1' && !msg.error) html += '<span class="cursor"></span>';
  if (msg.error) html += `<div class="error-box">${esc(msg.error)}</div>`;
  target.innerHTML = html;
}

const DEPTH_LABELS = ['', 'Easy intuition', 'Mental model', 'Mechanics', 'Application', 'Mastery'];

function renderLessonStrip(chat) {
  const strip = $('lesson-strip');
  if (state.mode !== 'learn' || !chat || !chat.lesson) { strip.hidden = true; return; }
  const lesson = chat.lesson;
  const depth = Math.max(1, Math.min(5, Number(lesson.depth) || 1));
  const pct = Math.max(6, Math.min(100, Math.round(((lesson.cleared || []).length / 6) * 100)));
  strip.hidden = false;
  strip.innerHTML = `<span class="lesson-icon">✦</span>
    <span class="lesson-copy"><span class="lesson-topic">${esc(lesson.topic || 'New lesson')}</span><span class="lesson-sub">${esc(DEPTH_LABELS[depth])} · ${(lesson.cleared || []).length}/6 concepts cleared</span></span>
    <span class="lesson-score">${lesson.correct || 0}/${lesson.answers || 0} checks</span>
    <span class="lesson-depth">L${depth}</span>
    <span style="width:72px;height:5px;border-radius:999px;background:var(--soft-2);overflow:hidden"><span style="display:block;width:${pct}%;height:100%;background:var(--accent)"></span></span>`;
}

function renderMessages() {
  messagesEl.innerHTML = '';
  const chat = activeChat();
  renderLessonStrip(chat);
  const lastModel = chat && [...chat.messages].reverse().find((m) => m.role === 'assistant' && m.model)?.model;
  $('chat-subtitle').textContent = chat && chat.messages.length
    ? `${chat.messages.length} messages · ${shortModelName(lastModel)}`
    : 'Live web search · verified answers';

  if (!chat || !chat.messages.length) {
    messagesEl.innerHTML = EMPTY_STATE;
    $('chat-title').textContent = chat ? (chat.title || 'New chat') : 'New chat';
    updateMenuState();
    updateJumpButton();
    return;
  }
  $('chat-title').textContent = chat.title || 'New chat';
  chat.messages.forEach((msg, index) => messagesEl.appendChild(messageNode(msg, index, chat)));
  if (state.streaming && chat.messages[chat.messages.length - 1]?.role === 'assistant') {
    messagesEl.lastElementChild.dataset.live = '1';
  }
  updateMenuState();
  if (state.stick) scrollToBottom();
  else updateJumpButton();
}

function renderAll() {
  closeRowMenu();
  renderSidebar();
  renderMessages();
}

function scrollToBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
  state.stick = true;
  updateJumpButton();
}

function updateJumpButton() {
  const gap = messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight;
  $('jump-latest').classList.toggle('show', gap > 220);
}

/* ---------- status / streaming ---------- */

function status(text, kind = '') {
  state.statusBase = text || '';
  $('status-text').textContent = text;
  $('status-dot').className = 'status-dot' + (kind ? ' ' + kind : '');
  $('status-pill').className = 'status-pill' + (kind ? ' ' + kind : '');
  if (kind !== 'busy') {
    clearInterval(state.statusTimer);
    state.statusTimer = null;
    state.streamStarted = 0;
  }
}

function setStreaming(on) {
  state.streaming = on;
  document.body.classList.toggle('streaming', on);
  $('send-btn').disabled = on;
  clearInterval(state.statusTimer);
  state.statusTimer = null;
  if (on) {
    state.streamStarted = Date.now();
    state.statusTimer = setInterval(() => {
      if (!state.streaming) return;
      const secs = Math.max(1, Math.round((Date.now() - state.streamStarted) / 1000));
      $('status-text').textContent = `${state.statusBase || 'Working…'} · ${secs}s`;
    }, 1000);
  } else {
    status('');
  }
}

function stop() { if (state.controller) state.controller.abort(); }

/* ---------- message actions ---------- */

function handleAction(action, index, button) {
  const chat = activeChat();
  const msg = chat && chat.messages[index];
  if (!msg) return;
  if (action === 'copy') { copyText(msg.content, button); return; }
  if (action === 'edit') { beginEdit(index); return; }
  if (action === 'regenerate' || action === 'retry') { regenerate(index); return; }
}

async function submitArtifact(card, choice) {
  const id = card.dataset.artifactId;
  if (!id || card.dataset.submitted === '1') return;
  card.dataset.submitted = '1';
  const feedback = card.querySelector('.artifact-feedback');
  feedback.hidden = false;
  feedback.textContent = 'Checking…';
  try {
    const res = await fetch('/api/learn/artifact/' + encodeURIComponent(id) + '/submit', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ choice }),
    });
    const result = await res.json();
    if (!res.ok) throw new Error(result.error || 'Check failed');
    feedback.textContent = result.correct ? 'That’s the one. ' + (result.explanation || '') : 'Not quite. ' + (result.explanation || '');
    feedback.className = 'artifact-feedback ' + (result.correct ? 'good' : 'bad');
    card.querySelectorAll('.artifact-option').forEach((b) => { b.disabled = true; });

    const chat = activeChat();
    if (chat && chat.lesson) {
      const lesson = chat.lesson;
      lesson.answers = (lesson.answers || 0) + 1;
      if (result.correct) {
        lesson.correct = (lesson.correct || 0) + 1;
        lesson.depth = Math.min(5, (lesson.depth || 1) + 1);
        const cleared = lesson.cleared || [];
        const title = card.querySelector('.artifact-title')?.textContent || 'Concept';
        if (!cleared.includes(title)) cleared.push(title);
        lesson.cleared = cleared.slice(-6);
      } else {
        const weak = lesson.weakSpots || [];
        const title = card.querySelector('.artifact-title')?.textContent || 'Concept';
        if (!weak.includes(title)) weak.push(title);
        lesson.weakSpots = weak.slice(-5);
      }
      lesson.awaitingCheck = false;
      touchChat(chat);
      persist();
      renderLessonStrip(chat);
      continueLesson(result, card);
    }
  } catch (err) {
    feedback.textContent = err.message || 'Could not check that answer.';
    feedback.className = 'artifact-feedback bad';
    card.dataset.submitted = '';
  }
}

function continueLesson(result, card) {
  if (state.streaming) return;
  const chat = activeChat();
  if (!chat) return;
  const chosen = card.querySelector('.artifact-option.selected')?.textContent || 'an answer';
  const synthetic = [{
    role: 'user',
    content: `[Learning check] I answered ${chosen}. Result: ${result.correct ? 'correct' : 'incorrect'}. ${result.explanation || ''} Adjust the lesson using the updated VERITY LEARN STATE and pivot before moving on.`,
  }];
  const reply = { role: 'assistant', content: '', thinking: '' };
  chat.messages.push(reply);
  state.stick = true;
  persist();
  renderAll();
  startReply(chat, reply, [], chat.lesson, synthetic);
}

function beginEdit(index) {
  if (state.streaming) { toast('Stop the current reply first'); return; }
  const chat = activeChat();
  const msg = chat && chat.messages[index];
  if (!msg || msg.role !== 'user') return;
  const node = messagesEl.querySelectorAll('.message')[index];
  if (!node) return;
  const bubble = node.querySelector('.bubble');
  const box = node.querySelector('.edit-box');
  const area = box.querySelector('.edit-input');
  bubble.hidden = true;
  box.hidden = false;
  node.classList.add('editing');
  area.value = msg.content;
  autoGrowEl(area);
  area.focus();
  area.setSelectionRange(area.value.length, area.value.length);
  area.onkeydown = (e) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancelEdit(index); }
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); saveEdit(index); }
  };
}

function cancelEdit(index) {
  const node = messagesEl.querySelectorAll('.message')[index];
  if (!node) return;
  node.querySelector('.bubble').hidden = false;
  node.querySelector('.edit-box').hidden = true;
  node.classList.remove('editing');
}

function saveEdit(index) {
  if (state.streaming) { toast('Stop the current reply first'); return; }
  const chat = activeChat();
  if (!chat) return;
  const node = messagesEl.querySelectorAll('.message')[index];
  const area = node?.querySelector('.edit-input');
  const text = area ? area.value.trim() : '';
  if (!text) { toast('Write something first'); area?.focus(); return; }

  chat.messages = chat.messages.slice(0, index);
  chat.messages.push({ role: 'user', content: text });
  if (index === 0 && !chat.renamed) chat.title = text.replace(/\s+/g, ' ').slice(0, 48) || 'New chat';
  const reply = { role: 'assistant', content: '', thinking: '' };
  chat.messages.push(reply);
  touchChat(chat);
  state.stick = true;
  persist();
  renderAll();
  startReply(chat, reply);
}

function regenerate(index) {
  if (state.streaming) { toast('Stop the current reply first'); return; }
  const chat = activeChat();
  const msg = chat && chat.messages[index];
  if (!chat || !msg || msg.role !== 'assistant') return;
  let userIndex = -1;
  for (let i = index - 1; i >= 0; i--) {
    if (chat.messages[i].role === 'user') { userIndex = i; break; }
  }
  if (userIndex < 0) { toast('No prompt to regenerate from'); return; }

  chat.messages = chat.messages.slice(0, userIndex + 1);
  const reply = { role: 'assistant', content: '', thinking: '' };
  chat.messages.push(reply);
  touchChat(chat);
  state.stick = true;
  persist();
  renderAll();
  startReply(chat, reply);
}

/* ---------- sending ---------- */

async function send(text) {
  text = text.trim();
  if (!text) return;
  if (state.streaming) { toast('Wait for the current reply — or hit stop'); return; }

  if (!activeChat()) {
    state.activeId = uid();
    const now = Date.now();
    state.chats.unshift({ id: state.activeId, title: 'New chat', messages: [], createdAt: now, updatedAt: now, pinned: false, renamed: false });
  }
  const chat = activeChat();
  if (chat.messages.length === 0 && !chat.renamed) chat.title = text.replace(/\s+/g, ' ').slice(0, 48) || 'New chat';
  if (state.mode === 'learn') {
    if (!chat.lesson) chat.lesson = defaultLesson(chat.title);
    if (!chat.lesson.topic) chat.lesson.topic = chat.title;
  }

  const attachments = state.attachments.slice();
  chat.messages.push({ role: 'user', content: text, attachments });
  const reply = { role: 'assistant', content: '', thinking: '' };
  chat.messages.push(reply);
  inputEl.value = '';
  clearAttachments();
  autoGrow();
  touchChat(chat);
  state.stick = true;
  persist();
  renderAll();
  startReply(chat, reply, attachments, chat.lesson);
}

async function startReply(chat, reply, attachments = [], lesson = null, syntheticMessages = null) {
  const chatId = chat.id;
  state.stick = true;
  setStreaming(true);
  status('Searching the web…', 'busy');
  const controller = new AbortController();
  state.controller = controller;
  const history = chat.messages
    .filter((m) => m.role === 'user' || m.content)
    .map(({ role, content }) => ({ role, content }));
  if (syntheticMessages) history.push(...syntheticMessages);
  const liveEl = messagesEl.lastElementChild;
  if (liveEl) liveEl.dataset.live = '1';

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: history, mode: state.mode, attachments, lesson }),
      signal: controller.signal,
    });
    if (!res.ok) {
      const raw = await res.text();
      let detail = raw;
      try { detail = JSON.parse(raw).error || raw; } catch (_) { /* keep raw */ }
      throw new Error(detail || `Server returned ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finished = false;

    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf('\n\n')) !== -1) {
        const chunk = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const line = chunk.split('\n').find((l) => l.startsWith('data:'));
        if (!line) continue;
        let event;
        try { event = JSON.parse(line.slice(5).trim()); } catch (_) { continue; }

        // If the user switched chats mid-stream, never paint old-chat events
        // into the current conversation.
        if (activeChat()?.id !== chatId) {
          if (liveEl) delete liveEl.dataset.live;
          finished = true;
          break;
        }

        if (event.error) { reply.error = event.error; finished = true; break; }
        if (event.model) reply.model = event.model;
        if (event.status) status(event.status, 'busy');
        if (event.notice) reply.notice = event.notice;
        if (event.search_note) reply.searchNote = event.search_note;
        if (event.quality_warning) reply.searchNote = event.quality_warning;
        if (event.sources) reply.sources = event.sources;
        if (event.images) reply.images = event.images;
        if (event.artifact) {
          reply.artifacts = reply.artifacts || [];
          reply.artifacts.push(event.artifact);
          const chatLesson = chat && chat.lesson;
          if (chatLesson) chatLesson.awaitingCheck = true;
          status('Activity ready', 'busy');
        }
        if (event.sources || event.images || event.artifact || event.search_note || event.quality_warning) status('Generating…', 'busy');
        if (event.thinking) reply.thinking += event.thinking;
        if (event.text) { reply.content += event.text; status('Generating…', 'busy'); }
        if (event.done) { finished = true; buffer = ''; break; }

        if (liveEl) paintMessage(liveEl, reply);
        if (state.stick) scrollToBottom();
      }
    }
  } catch (err) {
    if (err.name === 'AbortError') {
      if (!reply.content && !reply.thinking) reply.error = 'Stopped before a response was received.';
      else reply.content += (reply.content ? '\n\n' : '') + '*Stopped.*';
    } else {
      reply.error = err.message || String(err);
      status('Error', 'error');
    }
  } finally {
    if (state.controller === controller) state.controller = null;
    setStreaming(false);
    touchChat(chat);
    persist();
    renderMessages();
    inputEl.focus();
  }
}

/* ---------- chat menu, share, rename, export ---------- */

function toggleMenu(open) {
  const menu = $('chat-menu');
  const button = $('chat-menu-btn');
  const next = typeof open === 'boolean' ? open : !menu.classList.contains('open');
  menu.classList.toggle('open', next);
  button.setAttribute('aria-expanded', String(next));
}

function updateMenuState() {
  const chat = activeChat();
  const hasMessages = !!chat && chat.messages.length > 0;
  $('chat-menu').querySelectorAll('[data-menu]').forEach((button) => {
    const action = button.dataset.menu;
    button.disabled = !chat || (['share', 'copy', 'export-md', 'export-json', 'clear'].includes(action) && !hasMessages);
  });
  const pinLabel = chat && chat.pinned ? 'Unpin chat' : 'Pin chat';
  $('menu-pin-label').textContent = pinLabel;
  $('share-btn').disabled = !hasMessages;
}

async function shareChat() {
  const chat = activeChat();
  if (!chat || !chat.messages.length) { toast('Nothing to share yet'); return; }
  const text = chatToMarkdown(chat, false) + `\n\nshared from Verity · ${location.href}`;
  if (navigator.share) {
    try {
      await navigator.share({ title: chat.title || 'Verity chat', text });
      toast('Shared');
      return;
    } catch (err) {
      if (err && err.name === 'AbortError') return;
    }
  }
  await copyText(text, null);
}

function menuAction(action) {
  const chat = activeChat();
  if (!chat) return;
  if (action === 'share') { shareChat(); return; }
  if (action === 'pin') { togglePin(chat.id); return; }
  if (action === 'rename') { openRenameDialog(); return; }
  if (action === 'copy') {
    if (!chat.messages.length) { toast('Nothing to copy yet'); return; }
    copyText(chatToMarkdown(chat, false), null);
    return;
  }
  if (action === 'export-md') { exportChat(chat, 'md'); return; }
  if (action === 'export-json') { exportChat(chat, 'json'); return; }
  if (action === 'clear') {
    if (!chat.messages.length) return;
    if (!confirm('Clear this conversation? This cannot be undone.')) return;
    if (state.streaming) stop();
    chat.messages = [];
    chat.title = 'New chat';
    chat.renamed = false;
    touchChat(chat);
    persist();
    renderAll();
    toast('Conversation cleared');
    return;
  }
  if (action === 'delete') {
    if (!confirm('Delete this chat? This cannot be undone.')) return;
    deleteChat(chat.id);
    toast('Chat deleted');
  }
}

function slugify(text) {
  return String(text || 'chat').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 52) || 'chat';
}

function chatToMarkdown(chat, includeMeta = true) {
  const lines = [`# ${chat.title || 'New chat'}`, ''];
  if (includeMeta) lines.push(`_Exported ${new Date().toLocaleString()}_`, '');
  chat.messages.forEach((msg) => {
    lines.push(msg.role === 'user' ? '## You' : '## Assistant', '');
    if (msg.content) lines.push(msg.content);
    if (msg.error) lines.push(`_Error: ${msg.error}_`);
    if (msg.sources && msg.sources.length) {
      lines.push('', 'Sources:');
      msg.sources.forEach((source, i) => {
        lines.push(`${i + 1}. [${source.title || source.url || 'Source'}](${safeUrl(source.url) || source.url || ''})`);
      });
    }
    lines.push('');
  });
  return lines.join('\n');
}

function downloadFile(filename, content, type) {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function exportChat(chat, kind) {
  const base = `verity-${slugify(chat.title)}-${new Date().toISOString().slice(0, 10)}`;
  if (kind === 'json') {
    downloadFile(base + '.json', JSON.stringify({
      title: chat.title,
      pinned: !!chat.pinned,
      exportedAt: new Date().toISOString(),
      messages: chat.messages,
    }, null, 2), 'application/json');
  } else {
    downloadFile(base + '.md', chatToMarkdown(chat), 'text/markdown;charset=utf-8');
  }
  toast('Chat exported');
}

function openRenameDialog() {
  const chat = activeChat();
  if (!chat) { toast('Start a chat first'); return; }
  const dialog = $('rename-dialog');
  const input = $('rename-input');
  if (dialog.open) return;
  input.value = chat.title || 'New chat';
  if (typeof dialog.showModal === 'function') {
    dialog.showModal();
    setTimeout(() => { input.focus(); input.select(); }, 0);
  } else {
    const name = prompt('Rename chat', chat.title || 'New chat');
    if (name && name.trim()) {
      chat.title = name.trim().slice(0, 80);
      chat.renamed = true;
      touchChat(chat);
      persist();
      renderAll();
    }
  }
}

/* ---------- composer / layout ---------- */

const ALLOWED_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif', 'application/pdf'];
const MAX_ATTACHMENTS = 4;
const MAX_FILE_SIZE = 10 * 1024 * 1024;

function defaultLesson(topic = '') {
  return { topic: String(topic || '').slice(0, 160), depth: 1, cleared: [], weakSpots: [], stage: 'intuition', awaitingCheck: false, answers: 0, correct: 0 };
}

function setMode(value) {
  if (!['low', 'medium', 'high', 'max', 'learn'].includes(value)) return;
  const chat = activeChat();
  if (value === 'learn' && chat && !chat.lesson) chat.lesson = defaultLesson(chat.title);
  state.mode = value;
  $('mode-select').value = value;
  $('mode-select-menu').value = value;
  $('mode-label').textContent = value[0].toUpperCase() + value.slice(1);
  $('mode-menu').querySelectorAll('[data-mode]').forEach((b) => {
    b.classList.toggle('active', b.dataset.mode === value);
  });
  persist();
  renderLessonStrip(activeChat());
}

function toggleModeMenu(open) {
  const menu = $('mode-menu');
  const button = $('mode-btn');
  const next = typeof open === 'boolean' ? open : !menu.classList.contains('open');
  menu.classList.toggle('open', next);
  button.setAttribute('aria-expanded', String(next));
  if (next) {
    closeRowMenu();
    toggleMenu(false);
  }
}

function renderTray() {
  const tray = $('attachment-tray');
  tray.innerHTML = state.attachments.map((item, i) => {
    const thumb = item.type && item.type.startsWith('image/')
      ? `<img src="${esc(item.url)}" alt="">`
      : '<span style="display:grid;place-items:center;font-size:11px">▤</span>';
    return `<span class="tray-item" title="${esc(item.name || 'Attachment')}">${thumb}<span class="attachment-name">${esc(item.name || 'Attachment')}</span><button type="button" data-remove="${i}" aria-label="Remove attachment">×</button></span>`;
  }).join('');
}

async function uploadAttachment(file) {
  const dataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('Could not read file'));
    reader.readAsDataURL(file);
  });
  const res = await fetch('/api/attachments', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: file.name, type: file.type, data: dataUrl }),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(payload.error || `Upload failed (${res.status})`);
  return payload;
}

async function handleFiles(files) {
  const incoming = Array.from(files || []);
  if (!incoming.length) return;
  for (const file of incoming) {
    if (state.attachments.length >= MAX_ATTACHMENTS) { toast('Max 4 attachments'); break; }
    if (!ALLOWED_TYPES.includes(file.type)) { toast(`Unsupported file: ${file.name}`); continue; }
    if (file.size > MAX_FILE_SIZE) { toast(`${file.name} is over 10 MB`); continue; }
    try {
      state.attachments.push(await uploadAttachment(file));
    } catch (err) {
      toast(err.message || 'Upload failed');
    }
  }
  renderTray();
  inputEl.focus();
}

function clearAttachments() {
  state.attachments = [];
  renderTray();
}

function showCitePopover(pill) {
  const message = pill.closest('.message');
  const index = Number(pill.dataset.cite) - 1;
  const source = message?._sources?.[index];
  const popover = $('cite-popover');
  if (!source) return;
  const url = safeUrl(source.url);
  popover.innerHTML = `<strong>${esc(source.title || 'Source')}</strong><span>${esc(domainOf(url))}</span>`;
  const rect = pill.getBoundingClientRect();
  popover.style.left = Math.max(10, Math.min(rect.left, window.innerWidth - 290)) + 'px';
  popover.style.top = Math.max(10, rect.top - 74) + 'px';
  popover.classList.add('show');
}
function hideCitePopover() { $('cite-popover').classList.remove('show'); }

function autoGrowEl(el) {
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 190) + 'px';
}
function autoGrow() { autoGrowEl(inputEl); }
function openSidebar() { $('sidebar').classList.add('open'); $('overlay').classList.add('show'); closeRowMenu(); }
function closeSidebar() { $('sidebar').classList.remove('open'); $('overlay').classList.remove('show'); }

function setTheme(dark) {
  document.body.classList.toggle('dark', !!dark);
  localStorage.setItem('verity-theme', dark ? 'dark' : 'light');
  document.querySelector('meta[name="theme-color"]').setAttribute('content', dark ? '#0e1016' : '#ffffff');
}

/* ---------- wiring ---------- */

$('mode-select').addEventListener('change', (e) => setMode(e.target.value));
$('mode-select-menu').addEventListener('change', (e) => setMode(e.target.value));
$('mode-btn').onclick = (e) => { e.stopPropagation(); toggleModeMenu(); };
$('mode-menu').addEventListener('click', (e) => {
  const button = e.target.closest('[data-mode]');
  if (!button) return;
  setMode(button.dataset.mode);
  toggleModeMenu(false);
});
$('theme-toggle').onclick = () => setTheme(!document.body.classList.contains('dark'));

$('composer').addEventListener('submit', (e) => { e.preventDefault(); send(inputEl.value); });
inputEl.addEventListener('input', autoGrow);
inputEl.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(inputEl.value); return; }
  if (e.key === 'ArrowUp' && !inputEl.value.trim() && !state.streaming) {
    const chat = activeChat();
    const lastUser = chat && [...chat.messages].reverse().find((m) => m.role === 'user');
    if (lastUser) {
      e.preventDefault();
      inputEl.value = lastUser.content;
      autoGrow();
      inputEl.setSelectionRange(inputEl.value.length, inputEl.value.length);
    }
  }
});

$('new-chat').onclick = newChat;
$('open-sidebar').onclick = openSidebar;
$('close-sidebar').onclick = closeSidebar;
$('overlay').onclick = () => { closeSidebar(); closeRowMenu(); };
$('stop-btn').onclick = stop;
$('jump-latest').onclick = () => { state.stick = true; scrollToBottom(); };
$('share-btn').onclick = shareChat;
$('attach-btn').onclick = () => $('file-input').click();
$('file-input').addEventListener('change', (e) => { handleFiles(e.target.files); e.target.value = ''; });
$('attachment-tray').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-remove]');
  if (!btn) return;
  state.attachments.splice(Number(btn.dataset.remove), 1);
  renderTray();
});
$('composer').addEventListener('dragover', (e) => { e.preventDefault(); $('composer').classList.add('dragover'); });
$('composer').addEventListener('dragleave', () => $('composer').classList.remove('dragover'));
$('composer').addEventListener('drop', (e) => {
  e.preventDefault();
  $('composer').classList.remove('dragover');
  handleFiles(e.dataTransfer?.files);
});
inputEl.addEventListener('paste', (e) => {
  const files = Array.from(e.clipboardData?.files || []).filter((f) => f.type.startsWith('image/'));
  if (files.length) { e.preventDefault(); handleFiles(files); }
});

$('chat-search').addEventListener('input', (e) => {
  state.chatFilter = e.target.value;
  closeRowMenu();
  renderSidebar();
});
$('chat-search').addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    e.stopPropagation();
    e.target.value = '';
    state.chatFilter = '';
    renderSidebar();
  }
});

$('chat-menu-btn').onclick = (e) => { e.stopPropagation(); closeRowMenu(); toggleMenu(); };
$('chat-menu').addEventListener('click', (e) => {
  const button = e.target.closest('[data-menu]');
  if (!button) return;
  toggleMenu(false);
  menuAction(button.dataset.menu);
});
$('chat-title').ondblclick = openRenameDialog;

$('chat-row-menu').addEventListener('click', (e) => {
  const button = e.target.closest('[data-row-action]');
  if (!button) return;
  const id = state.rowMenuChatId;
  const chat = state.chats.find((c) => c.id === id);
  const action = button.dataset.rowAction;
  closeRowMenu();
  if (!chat) return;
  if (action === 'rename') {
    if (state.streaming) stop();
    state.activeId = chat.id;
    state.stick = true;
    persist();
    renderAll();
    openRenameDialog();
  } else if (action === 'pin') {
    togglePin(chat.id);
  } else if (action === 'delete') {
    if (!confirm('Delete this chat? This cannot be undone.')) return;
    deleteChat(chat.id);
    toast('Chat deleted');
  }
});

$('rename-form').addEventListener('submit', (e) => {
  e.preventDefault();
  const chat = activeChat();
  const name = $('rename-input').value.trim();
  if (!chat) return;
  if (!name) { $('rename-input').focus(); return; }
  chat.title = name.slice(0, 80);
  chat.renamed = true;
  touchChat(chat);
  persist();
  $('rename-dialog').close();
  renderAll();
  toast('Chat renamed');
});
$('rename-cancel').onclick = () => $('rename-dialog').close();
$('rename-dialog').addEventListener('click', (e) => {
  if (e.target === $('rename-dialog')) $('rename-dialog').close();
});

messagesEl.addEventListener('click', (e) => {
  const option = e.target.closest('.artifact-option');
  if (option) {
    const card = option.closest('.artifact-card');
    if (card.dataset.submitted === '1') return;
    card.querySelectorAll('.artifact-option').forEach((b) => b.classList.remove('selected'));
    option.classList.add('selected');
    return;
  }

  const check = e.target.closest('[data-action="artifact-check"]');
  if (check) {
    const card = check.closest('.artifact-card');
    const choice = Number(card.querySelector('.artifact-option.selected')?.dataset.choice);
    if (!Number.isInteger(choice)) { toast('Pick an answer first'); return; }
    submitArtifact(card, choice);
    return;
  }

  const reveal = e.target.closest('[data-action="artifact-reveal"]');
  if (reveal) {
    const card = reveal.closest('.artifact-card');
    submitArtifact(card, 0);
    return;
  }

  const pill = e.target.closest('.cite-pill');
  if (pill) {
    const message = pill.closest('.message');
    const source = message?._sources?.[Number(pill.dataset.cite) - 1];
    if (source && safeUrl(source.url)) window.open(safeUrl(source.url), '_blank', 'noopener');
    return;
  }

  const suggestion = e.target.closest('.suggestion');
  if (suggestion) {
    inputEl.value = suggestion.dataset.prompt;
    autoGrow();
    inputEl.focus();
    return;
  }

  const editButton = e.target.closest('[data-edit]');
  if (editButton) {
    const node = editButton.closest('.message');
    const index = Number(node?.dataset.index);
    if (editButton.dataset.edit === 'cancel') cancelEdit(index);
    else saveEdit(index);
    return;
  }

  const codeButton = e.target.closest('.code-copy');
  if (codeButton) {
    const code = codeButton.closest('.code-block')?.querySelector('code');
    copyText(code?.textContent || '', codeButton);
    return;
  }

  const actionButtonEl = e.target.closest('[data-action]');
  if (actionButtonEl) handleAction(actionButtonEl.dataset.action, Number(actionButtonEl.dataset.index), actionButtonEl);
});

messagesEl.addEventListener('mouseover', (e) => {
  const pill = e.target.closest('.cite-pill');
  if (pill) showCitePopover(pill);
});
messagesEl.addEventListener('mouseout', (e) => {
  const pill = e.target.closest('.cite-pill');
  if (pill && !e.relatedTarget?.closest?.('.cite-pill')) hideCitePopover();
});
messagesEl.addEventListener('focusin', (e) => {
  const pill = e.target.closest('.cite-pill');
  if (pill) showCitePopover(pill);
});
messagesEl.addEventListener('focusout', hideCitePopover);

messagesEl.addEventListener('scroll', () => {
  const gap = messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight;
  state.stick = gap < 90;
  hideCitePopover();
  updateJumpButton();
});

$('history-area').addEventListener('scroll', closeRowMenu);

document.addEventListener('click', (e) => {
  if (!e.target.closest('.chat-menu-wrap')) toggleMenu(false);
  if (!e.target.closest('.mode-wrap')) toggleModeMenu(false);
  if (!e.target.closest('.chat-row-menu') && !e.target.closest('.row-menu-btn')) closeRowMenu();
});

document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    newChat();
    return;
  }
  if (e.key === 'Escape') {
    if ($('rename-dialog').open) return;
    if (state.rowMenuChatId) { closeRowMenu(); return; }
    if ($('mode-menu').classList.contains('open')) { toggleModeMenu(false); return; }
    if ($('chat-menu').classList.contains('open')) { toggleMenu(false); return; }
    if (state.streaming) stop();
  }
});

window.addEventListener('resize', closeRowMenu);

setTheme(localStorage.getItem('verity-theme') === 'dark');
if (!/Mac|iPhone|iPad/i.test(navigator.platform || '')) {
  document.querySelector('.new-chat-key').textContent = 'Ctrl K';
}
load();
persist(); // store the cleaned message text back onto disk
setMode(state.mode);
renderTray();
renderAll();
