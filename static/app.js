const bulkText = document.getElementById('bulkText');
const parseBtn = document.getElementById('parseBtn');
const downloadBtn = document.getElementById('downloadBtn');
const clearBtn = document.getElementById('clearBtn');
const detectedList = document.getElementById('detectedList');
const detectedCount = document.getElementById('detectedCount');
const results = document.getElementById('results');
const historyCount = document.getElementById('historyCount');
const themeToggle = document.getElementById('themeToggle');

const statTotal = document.getElementById('statTotal');
const statSuccess = document.getElementById('statSuccess');
const statFail = document.getElementById('statFail');
const statActive = document.getElementById('statActive');
const progressLabel = document.getElementById('progressLabel');
const progressFill = document.getElementById('progressFill');

async function parseLinks() {
  const response = await fetch('/parse', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: bulkText.value })
  });

  const data = await response.json();
  renderDetected(data.links || []);
}

function renderDetected(links) {
  detectedCount.textContent = links.length;
  if (!links.length) {
    detectedList.className = 'link-list empty-state';
    detectedList.innerHTML = '<li>Nenhum link detectado ainda.</li>';
    return;
  }

  detectedList.className = 'link-list';
  detectedList.innerHTML = links.map(link => `
    <li class="link-item"><code>${escapeHtml(link)}</code></li>
  `).join('');
}

function renderResults(downloads) {
  historyCount.textContent = downloads.length;
  if (!downloads.length) {
    results.className = 'results empty-state';
    results.innerHTML = 'Aguardando processamento.';
    return;
  }

  results.className = 'results';
  results.innerHTML = downloads.slice().reverse().map(item => {
    const isSuccess = item.status === 'success';
    const meta = [];
    if (item.timestamp) meta.push(`<span>${escapeHtml(item.timestamp)}</span>`);
    if (item.file) meta.push(`<span>Arquivo: ${escapeHtml(item.file)}</span>`);
    if (item.size) meta.push(`<span>Tamanho: ${formatBytes(item.size)}</span>`);
    if (item.message) meta.push(`<span>${escapeHtml(item.message)}</span>`);

    return `
      <article class="result-item ${isSuccess ? 'success' : 'fail'}">
        <div class="result-top">
          <div class="url">${escapeHtml(item.link)}</div>
          <span class="badge ${isSuccess ? 'success' : 'fail'}">${isSuccess ? 'Sucesso' : 'Falha'}</span>
        </div>
        <div class="result-meta">${meta.join('')}</div>
        ${item.file ? `<div class="result-meta"><a class="download-link" href="/downloads/${encodeURIComponent(item.file)}" target="_blank" rel="noopener noreferrer">Baixar arquivo salvo</a></div>` : ''}
      </article>
    `;
  }).join('');
}

async function updateStatus() {
  const response = await fetch('/status');
  const data = await response.json();

  statTotal.textContent = data.total;
  statSuccess.textContent = data.success;
  statFail.textContent = data.fail;
  statActive.textContent = data.active;
  progressLabel.textContent = `${data.progress}%`;
  progressFill.style.width = `${data.progress}%`;
  renderResults(data.downloads || []);
}

async function startDownload() {
  const response = await fetch('/download', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: bulkText.value })
  });

  const data = await response.json();
  if (!response.ok) {
    alert(data.message || 'Não foi possível iniciar os downloads.');
    return;
  }

  renderDetected(data.links || []);
  updateStatus();
}

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function formatBytes(bytes) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(value >= 10 || unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

parseBtn.addEventListener('click', parseLinks);
downloadBtn.addEventListener('click', startDownload);
clearBtn.addEventListener('click', () => {
  bulkText.value = '';
  renderDetected([]);
});

themeToggle.addEventListener('click', () => {
  const html = document.documentElement;
  const next = html.dataset.theme === 'dark' ? 'light' : 'dark';
  html.dataset.theme = next;
});

setInterval(updateStatus, 1500);
updateStatus();
