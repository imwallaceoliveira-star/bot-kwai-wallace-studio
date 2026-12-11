from flask import Flask, render_template_string, request, jsonify, send_from_directory
import os
import re
import requests
from concurrent.futures import ThreadPoolExecutor
import threading
import time

app = Flask(__name__)

# Status global
status_data = {'downloads': [], 'total': 0, 'success': 0, 'fail': 0, 'active': 0}
os.makedirs('downloads', exist_ok=True)

def limpar_link(text):
    """Extrai URL do texto"""
    url_pattern = r'https?://[^\s<>"\']+|k\.kwai\.com/[^\s<>"\']+'
    urls = re.findall(url_pattern, text)
    return urls[0].rstrip('.') if urls else None

def extrair_video_id(url):
    """Extrai ID do Kwai"""
    # Link curto
    match = re.search(r'k\.kwai\.com/p/([A-Za-z0-9]+)', url)
    if match: 
        # Resolve redirect para ID completo
        headers = {"User-Agent": "Mozilla/5.0"}
        try:
            r = requests.get(f"https://k.kwai.com/p/{match.group(1)}", headers=headers, allow_redirects=False, timeout=10)
            if r.status_code in [301, 302]:
                full_url = r.headers.get('Location', '')
                vid_match = re.search(r'video/(\d+)', full_url)
                return vid_match.group(1) if vid_match else None
        except:
            pass
    # Link longo
    match = re.search(r'kwai\.com/video/(\d+)', url)
    if match: return match.group(1)
    return None

def obter_url_video(kwai_id):
    """Pega URL MP4 sem marca d'água"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.kwai.com/"
    }
    
    # Tenta página
    try:
        r = requests.get(f"https://www.kwai.com/video/{kwai_id}", headers=headers, timeout=15)
        html = r.text
        
        patterns = [
            r'"playUrl"\s*:\s*"([^"]+)"',
            r'"videoUrl"\s*:\s*"([^"]+)"',
            r'src="([^"]+\.mp4[^"]*)"',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html)
            if match:
                url = match.group(1).replace('\\u002F', '/').replace('\\', '')
                if '.mp4' in url:
                    return url
    except:
        pass
    return None

def baixar_video(url_video, link_original):
    """Baixa vídeo real"""
    if not url_video:
        return {'link': link_original, 'status': 'fail', 'message': 'URL não encontrada'}
    
    filename = f"kwai_{int(time.time())}_{len(os.listdir('downloads'))}.mp4"
    filepath = os.path.join('downloads', filename)
    
    headers = {"Referer": "https://www.kwai.com/"}
    try:
        r = requests.get(url_video, headers=headers, stream=True, timeout=60)
        if r.status_code == 200:
            with open(filepath, 'wb') as f:
                for chunk in r.iter_content(8192):
                    f.write(chunk)
            return {'link': link_original, 'status': 'success', 'file': filename, 'size': os.path.getsize(filepath)}
    except Exception as e:
        return {'link': link_original, 'status': 'fail', 'message': str(e)}

def processar_link(link_original):
    """Processa 1 link completo"""
    link_limpo = limpar_link(link_original)
    if not link_limpo:
        return {'link': link_original, 'status': 'fail', 'message': 'Link inválido'}
    
    kwai_id = extrair_video_id(link_limpo)
    if not kwai_id:
        return {'link': link_original, 'status': 'fail', 'message': 'ID não encontrado'}
    
    url_video = obter_url_video(kwai_id)
    result = baixar_video(url_video, link_original)
    return result

@app.route('/')
def index():
    return """
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Kwai SaaS Bot</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>body{font-family:'Inter',sans-serif}</style>
</head>
<body class="bg-gradient-to-br from-indigo-900 to-purple-900 min-h-screen p-8">
    <div class="max-w-4xl mx-auto bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20">
        <h1 class="text-4xl font-bold text-white mb-8 text-center">🎬 Kwai Pro SaaS</h1>
        
        <!-- Stats -->
        <div class="grid grid-cols-2 md:grid-cols-4 gap-6 mb-8 text-center">
            <div><p class="text-gray-400 text-sm mb-1">Total</p><p id="total" class="text-3xl font-bold text-white">0</p></div>
            <div><p class="text-gray-400 text-sm mb-1">✅ Sucesso</p><p id="success" class="text-3xl font-bold text-green-400">0</p></div>
            <div><p class="text-gray-400 text-sm mb-1">❌ Falhas</p><p id="fail" class="text-3xl font-bold text-red-400">0</p></div>
            <div><p class="text-gray-400 text-sm mb-1">⏳ Ativos</p><p id="active" class="text-3xl font-bold text-yellow-400">0</p></div>
        </div>
        
        <!-- Upload -->
        <div class="mb-8">
            <textarea id="links" rows="6" class="w-full p-6 bg-white/20 rounded-2xl border border-white/30 text-white text-lg resize-vertical mb-4" placeholder="Cole seus links Kwai aqui... (aceita texto com propaganda)"></textarea>
            <button onclick="startDownload()" class="w-full bg-gradient-to-r from-emerald-500 to-teal-600 hover:from-emerald-600 hover:to-teal-700 text-white py-5 px-8 rounded-2xl font-bold text-xl shadow-2xl transition-all">
                🚀 Iniciar Downloads em Massa
            </button>
        </div>
        
        <!-- Results -->
        <div id="results" class="space-y-3 min-h-32"></div>
    </div>

    <script>
        function updateStatus() {
            fetch('/status').then(r=>r.json()).then(data => {
                document.getElementById('total').textContent = data.total;
                document.getElementById('success').textContent = data.success;
                document.getElementById('fail').textContent = data.fail;
                document.getElementById('active').textContent = data.active;
                
                const results = document.getElementById('results');
                results.innerHTML = data.downloads.map(d => `
                    <div class="p-4 rounded-xl border ${d.status === 'success' ? 'bg-green-500/20 border-green-500/50' : 'bg-red-500/20 border-red-500/50'}">
                        <div class="flex justify-between items-center">
                            <span class="font-mono text-sm text-white truncate max-w-xs">${d.link}</span>
                            <span class="text-xl font-bold ${d.status === 'success' ? 'text-green-400' : 'text-red-400'}">
                                ${d.status === 'success' ? '✅' : '❌'}
                            </span>
                        </div>
                        ${d.file ? `<div class="text-xs text-gray-300 mt-1">📁 ${d.file}</div>` : ''}
                        ${d.message ? `<div class="text-xs text-gray-400 mt-1">${d.message}</div>` : ''}
                    </div>
                `).join('') || '<p class="text-gray-400 text-center py-8">Aguardando links...</p>';
            });
        }

        function startDownload() {
            const links = document.getElementById('links').value;
            fetch('/download', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({links: links.split('\\n')})
            });
        }

        // Auto update
        setInterval(updateStatus, 1500);
        updateStatus(); // Initial
    </script>
</body>
</html>
"""

@app.route('/status')
def status():
    return jsonify(status_data)

@app.route('/download', methods=['POST'])
def download():
    data = request.json
    links_raw = data['links']
    
    # Limpa e filtra links válidos
    links = []
    for line in links_raw:
        link = limpar_link(line)
        if link: links.append(link)
    
    status_data['downloads'] = []
    status_data['total'] = len(links)
    status_data['success'] = 0
    status_data['fail'] = 0
    status_data['active'] = len(links)
    
    def worker():
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(processar_link, link) for link in links]
            for future in futures:
                result = future.result()
                status_data['downloads'].append(result)
                if result['status'] == 'success':
                    status_data['success'] += 1
                else:
                    status_data['fail'] += 1
                status_data['active'] -= 1
    
    threading.Thread(target=worker, daemon=True).start()
    return jsonify({'status': 'started', 'count': len(links)})

if __name__ == '__main__':
    print("🚀 SaaS Kwai Bot rodando em http://localhost:4000")
    print("📁 Downloads salvos em ./downloads/")
    app.run(host='0.0.0.0', port=5000, debug=True)
