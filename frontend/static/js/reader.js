// ── Settings ────────────────────────────────────────────
function toggleSettings() {
    document.getElementById('settings-panel').classList.toggle('hidden');
}

async function saveSettings() {
    const data = {
        openai_api_key: document.getElementById('api-key').value,
        openai_base_url: document.getElementById('base-url').value,
        openai_model: document.getElementById('model').value,
    };
    const resp = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
    });
    if (resp.ok) {
        document.getElementById('settings-panel').classList.add('hidden');
    }
}

// ── Translation ─────────────────────────────────────────
async function startTranslate(mode) {
    const progress = document.getElementById('translate-progress');
    const progressFill = document.getElementById('progress-fill');
    const progressText = document.getElementById('progress-text');
    progress.classList.remove('hidden');
    progressFill.style.width = '5%';
    progressText.textContent = mode === 'overlay' ? '正在嵌字翻译...' : '正在文本翻译...';

    try {
        const resp = await fetch('/api/translate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ paper_id: PAPER_ID, mode: mode }),
        });
        if (resp.ok) {
            progressFill.style.width = '100%';
            progressText.textContent = '翻译完成！';
            setTimeout(() => window.location.reload(), 800);
        } else {
            const err = await resp.json();
            alert('翻译失败: ' + (err.detail || err.error_message || '未知错误'));
            progress.classList.add('hidden');
        }
    } catch (err) {
        alert('翻译请求失败: ' + err.message);
        progress.classList.add('hidden');
    }
}

// ── Mode Switching ──────────────────────────────────────
function switchMode(mode) {
    currentMode = mode;
    const overlayMode = document.getElementById('overlay-mode');
    const textMode = document.getElementById('text-mode');
    const btnOverlay = document.getElementById('btn-overlay');
    const btnText = document.getElementById('btn-text');

    if (mode === 'overlay') {
        overlayMode.classList.remove('hidden');
        textMode.classList.add('hidden');
        btnOverlay.classList.add('btn-primary');
        btnText.classList.remove('btn-primary');
        loadPage(currentPage);
    } else {
        overlayMode.classList.add('hidden');
        textMode.classList.remove('hidden');
        btnText.classList.add('btn-primary');
        btnOverlay.classList.remove('btn-primary');
        initTextModeSync();
    }
}

// ── Page Navigation (Overlay Mode) ──────────────────────
function loadPage(pageNum) {
    currentPage = pageNum;
    document.getElementById('cur-page').textContent = pageNum;

    const origImg = document.getElementById('orig-image');
    const transImg = document.getElementById('trans-image');
    const hasOutput = document.getElementById('btn-overlay').classList.contains('btn-primary') ||
                      (HAS_OUTPUT && PAPER_STATUS === 'completed');

    origImg.src = `/api/paper/${PAPER_ID}/page/${pageNum - 1}/image`;

    if (HAS_OUTPUT || PAPER_STATUS === 'completed') {
        transImg.src = `/api/paper/${PAPER_ID}/page/${pageNum - 1}/translated-image`;
    } else {
        transImg.src = origImg.src;
    }

    // Sync scroll when images load
    if (document.getElementById('sync-scroll').checked) {
        syncImageScroll();
    }
}

function nextPage() {
    if (currentPage < TOTAL_PAGES) loadPage(currentPage + 1);
}
function prevPage() {
    if (currentPage > 1) loadPage(currentPage - 1);
}

function syncImageScroll() {
    const origWrap = document.getElementById('orig-wrapper');
    const transWrap = document.getElementById('trans-wrapper');
    let syncing = false;

    [origWrap, transWrap].forEach(wrap => {
        wrap.addEventListener('scroll', () => {
            if (syncing) return;
            syncing = true;
            if (wrap === origWrap) transWrap.scrollTop = origWrap.scrollTop;
            else origWrap.scrollTop = transWrap.scrollTop;
            syncing = false;
        });
    });
}

// ── Text Mode Sync ──────────────────────────────────────
function initTextModeSync() {
    const colEn = document.getElementById('column-en');
    const colZh = document.getElementById('column-zh');
    if (!colEn || !colZh) return;
    let syncing = false;

    colEn.addEventListener('scroll', () => {
        if (syncing) return; syncing = true;
        colZh.scrollTop = colEn.scrollTop; syncing = false;
    });
    colZh.addEventListener('scroll', () => {
        if (syncing) return; syncing = true;
        colEn.scrollTop = colZh.scrollTop; syncing = false;
    });

    document.querySelectorAll('.para-block').forEach(block => {
        block.addEventListener('click', () => {
            const idx = block.dataset.index;
            document.querySelectorAll('.para-block').forEach(b => b.classList.remove('highlight'));
            document.querySelectorAll(`.para-block[data-index="${idx}"]`).forEach(b => {
                b.classList.add('highlight');
                b.scrollIntoView({ behavior: 'smooth', block: 'center' });
            });
        });
    });
}

// ── Keyboard Navigation ─────────────────────────────────
document.addEventListener('keydown', (e) => {
    if (currentMode !== 'overlay') return;
    if (e.key === 'ArrowRight' || e.key === 'PageDown') nextPage();
    if (e.key === 'ArrowLeft' || e.key === 'PageUp') prevPage();
});

// ── Init ────────────────────────────────────────────────
(function init() {
    // Show text mode by default if overlay has no output
    if (!HAS_OUTPUT && PAPER_STATUS !== 'completed') {
        const overlayMode = document.getElementById('overlay-mode');
        const textMode = document.getElementById('text-mode');
        if (overlayMode && textMode) {
            // Keep overlay visible but show text mode button active
        }
    }

    if (TOTAL_PAGES > 0) {
        loadPage(1);
    }

    initTextModeSync();
})();
