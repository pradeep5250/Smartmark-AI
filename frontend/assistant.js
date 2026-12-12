/**
 * Collapsible Side AI Assistant Drawer (Clean Markdown Formatting, Typing Dots & History)
 */

window.SmartMarksAssistant = (function () {
  let activeSheetId = null;

  function escapeHtml(str) {
    return (str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function formatMarkdown(text) {
    const clean = (text || '').trim();
    if (!clean) return '';
    const escaped = escapeHtml(clean);
    return escaped
      .replace(/^###\s+(.+)$/gm, '<div style="font-weight:700;margin:0.35rem 0 0.15rem;">$1</div>')
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/(?:^|[\s(])\*([^*\n]+)\*(?:$|[\s).,])/g, (m, p1) => m.replace(`*${p1}*`, `<em>${p1}</em>`))
      .replace(/(?:^|[\s(])_([^_\n]+)_(?:$|[\s).,])/g, (m, p1) => m.replace(`_${p1}_`, `<em>${p1}</em>`))
      .replace(/`([^`]+)`/g, '<code class="mono" style="background:var(--bg-canvas);padding:0.1rem 0.35rem;border-radius:5px;font-size:0.8em;">$1</code>')
      .replace(/^\s*[-*•]\s+(.+)$/gm, '<li>$1</li>')
      .replace(/(<li>[\s\S]*?<\/li>)/g, '<ul style="margin:0.35rem 0 0.35rem 1.15rem;padding:0;">$1</ul>')
      .replace(/<\/ul>\s*<ul[^>]*>/g, '')
      .replace(/\n{2,}/g, '<br><br>')
      .replace(/\n/g, '<br>');
  }

  function appendBubble(sender, text, isTemp = false) {
    const container = document.getElementById('chat-messages');
    if (!container) return null;
    const trimmed = (text || '').trim();
    if (!trimmed || /^\[Started .* Live Session\]$/.test(trimmed)) return null;

    const div = document.createElement('div');
    div.className = `chat-bubble ${sender}`;
    if (isTemp) {
      div.dataset.temp = '1';
      div.innerHTML = '<span style="color:var(--text-muted);font-style:italic;">Analyzing...</span>';
    } else if (sender === 'assistant') {
      div.innerHTML = formatMarkdown(trimmed);
    } else {
      div.textContent = trimmed;
    }
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
    return div;
  }

  async function loadHistory() {
    const container = document.getElementById('chat-messages');
    if (!container) return;
    try {
      const data = await apiFetch('/api/chat/history');
      container.innerHTML = '';
      const visible = (data.messages || []).filter(
        (m) => m.message && !/^\[Started .* Live Session\]$/.test(m.message.trim()) && m.message.trim() !== '• *'
      );
      if (!visible.length) {
        appendBubble(
          'assistant',
          'Hello! Ask me about **class averages**, **pass rates**, **subject gaps**, or **how to upload & manage marks**, or click **Live Voice**.'
        );
        return;
      }
      visible.forEach((m) => appendBubble(m.sender, m.message));
    } catch {
      // ignore
    }
  }

  async function sendMessage(text) {
    const input = document.getElementById('chat-input');
    const langSel = document.getElementById('ai-lang-select');
    const msg = (text ?? input?.value ?? '').trim();
    if (!msg) return;
    if (input && text === undefined) input.value = '';

    appendBubble('user', msg);
    const thinkingEl = appendBubble('assistant', 'Analyzing...', true);
    const sendBtn = document.getElementById('chat-send-btn');
    if (sendBtn) sendBtn.disabled = true;

    try {
      const res = await apiFetch('/api/chat', {
        method: 'POST',
        body: JSON.stringify({
          sheet_id: activeSheetId,
          message: msg,
          language: langSel ? langSel.value : 'English',
        }),
      });
      if (thinkingEl) thinkingEl.remove();
      appendBubble('assistant', res.reply);
    } catch (err) {
      if (thinkingEl) thinkingEl.remove();
      appendBubble('assistant', `Error: ${err.message}`);
    } finally {
      if (sendBtn) sendBtn.disabled = false;
    }
  }

  function init(options = {}) {
    const drawer = document.getElementById('ai-drawer');
    const openBtn = document.getElementById('open-ai-btn');
    const closeBtn = document.getElementById('close-ai-btn');
    const sendBtn = document.getElementById('chat-send-btn');
    const input = document.getElementById('chat-input');

    if (openBtn && drawer) {
      openBtn.onclick = () => {
        drawer.classList.add('open');
        loadHistory();
      };
    }
    if (closeBtn && drawer) {
      closeBtn.onclick = () => drawer.classList.remove('open');
    }
    if (sendBtn) sendBtn.onclick = () => sendMessage();
    if (input) {
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          sendMessage();
        }
      });
    }

    document.querySelectorAll('.chip[data-prompt]').forEach((chip) => {
      chip.onclick = () => sendMessage(chip.dataset.prompt);
    });

    if (options.sheetId) activeSheetId = options.sheetId;
  }

  return {
    init,
    setSheetId(id) {
      activeSheetId = id;
    },
    getSheetId() {
      return activeSheetId || 'latest';
    },
    appendBubble,
  };
})();
