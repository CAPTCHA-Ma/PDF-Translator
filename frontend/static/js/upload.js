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
        alert('设置已保存');
    }
}

// ── Upload ──────────────────────────────────────────────
const dropZone = document.getElementById('drop-zone');
const fileInput = document.getElementById('file-input');
const uploadProgress = document.getElementById('upload-progress');
const uploadStatus = document.getElementById('upload-status');

if (dropZone && fileInput) {
    dropZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropZone.classList.add('drag-over');
    });
    dropZone.addEventListener('dragleave', () => {
        dropZone.classList.remove('drag-over');
    });
    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropZone.classList.remove('drag-over');
        const files = e.dataTransfer.files;
        if (files.length) uploadFile(files[0]);
    });
    fileInput.addEventListener('change', () => {
        if (fileInput.files.length) uploadFile(fileInput.files[0]);
    });
    // Click on the label triggers the hidden input
    dropZone.querySelector('label').addEventListener('click', (e) => {
        e.stopPropagation();
    });
}

async function uploadFile(file) {
    if (!file.name.toLowerCase().endsWith('.pdf')) {
        alert('只支持 PDF 文件');
        return;
    }

    dropZone.classList.add('hidden');
    uploadProgress.classList.remove('hidden');
    uploadStatus.textContent = '正在上传并提取文本...';

    const formData = new FormData();
    formData.append('file', file);

    try {
        const resp = await fetch('/api/upload', { method: 'POST', body: formData });
        const paper = await resp.json();
        if (resp.ok) {
            window.location.reload();
        } else {
            alert('上传失败: ' + (paper.detail || '未知错误'));
            dropZone.classList.remove('hidden');
            uploadProgress.classList.add('hidden');
        }
    } catch (err) {
        alert('上传失败: ' + err.message);
        dropZone.classList.remove('hidden');
        uploadProgress.classList.add('hidden');
    }
}

// ── Paper Actions ───────────────────────────────────────
async function startTranslate(paperId) {
    const card = document.getElementById('paper-' + paperId);
    const statusEl = card.querySelector('.paper-status');
    statusEl.textContent = '翻译中...';
    statusEl.className = 'paper-status status-processing';

    try {
        const resp = await fetch('/api/translate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ paper_id: paperId }),
        });
        if (resp.ok) {
            window.location.reload();
        } else {
            const err = await resp.json();
            alert('翻译失败: ' + (err.detail || err.error_message || '未知错误'));
            window.location.reload();
        }
    } catch (err) {
        alert('翻译请求失败: ' + err.message);
        window.location.reload();
    }
}

async function retryTranslate(paperId) {
    await startTranslate(paperId);
}

async function deletePaper(paperId) {
    if (!confirm('确定要删除这篇论文吗？')) return;
    await fetch('/api/paper/' + paperId, { method: 'DELETE' });
    window.location.reload();
}
