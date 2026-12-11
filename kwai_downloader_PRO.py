import requests
import re
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import time

def limpar_link(mensagem):
    """Extrai URL do texto com propaganda do Kwai"""
    url_pattern = r'https?://[^\s<>"\']+|k\.kwai\.com/[^\s<>"\']+'
    urls = re.findall(url_pattern, mensagem)
    return urls[0].rstrip('.') if urls else None

def extrair_video_id(url):
    """Extrai ID de qualquer formato: curto, longo, com texto"""
    if not url: return None
    
    # Link curto: https://k.kwai.com/p/CQrywCLM
    match = re.search(r'k\.kwai\.com/p/([A-Za-z0-9]+)', url)
    if match: return match.group(1), "short"
    
    # Link longo: kwai.com/video/123456
    match = re.search(r'kwai\.com/video/(\d+)', url)
    if match: return match.group(1), "full"
    
    # ID direto
    match = re.search(r'(\d{10,})', url)
    if match: return match.group(1), "full"
    
    return None, None

def resolver_link_curto(codigo_curto):
    """Converte link curto em ID completo"""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        response = requests.get(f"https://k.kwai.com/p/{codigo_curto}", 
                              headers=headers, allow_redirects=False, timeout=10)
        if response.status_code in [301, 302]:
            full_url = response.headers.get('Location', '')
            match = re.search(r'video/(\d+)', full_url)
            return match.group(1) if match else None
    except: pass
    return None

def obter_url_video(kwai_id):
    """Pega URL sem marca d'água"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.kwai.com/"
    }
    
    # Página do vídeo
    try:
        response = requests.get(f"https://www.kwai.com/video/{kwai_id}", 
                              headers=headers, timeout=15)
        html = response.text
        
        # Patterns de URL
        patterns = [
            r'"playUrl"\s*:\s*"([^"]+)"',
            r'"videoUrl"\s*:\s*"([^"]+)"',
            r'src="([^"]+\.mp4[^"]*)"',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html)
            if match:
                url = match.group(1).replace('\\u002F', '/').replace('\\', '')
                if 'mp4' in url:
                    return url
    except: pass
    
    return None

def baixar_video(url, output_dir="downloads"):
    """Baixa com progress bar"""
    os.makedirs(output_dir, exist_ok=True)
    filename = f"kwai_{url.split('/')[-1][:20]}.mp4"
    filepath = os.path.join(output_dir, filename)
    
    if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
        return True, f"Já existe: {filename}"
    
    headers = {"Referer": "https://www.kwai.com/"}
    try:
        response = requests.get(url, stream=True, headers=headers, timeout=30)
        total_size = int(response.headers.get("content-length", 0))
        
        with open(filepath, "wb") as f, tqdm(
            total=total_size, unit_scale=True, desc=filename
        ) as pbar:
            for chunk in response.iter_content(8192):
                f.write(chunk)
                pbar.update(len(chunk))
        
        return True, f"✓ {filename}"
    except Exception as e:
        return False, f"✗ {str(e)}"

# === MODO MASSA ===
links = []
print("🎬 BAIXADOR KWAI PRO - MODO MASSA")
print("Cole os links/textos (um por linha), DONE para iniciar:")

while True:
    try:
        linha = input().strip()
        if linha.upper() == "DONE": break
        link = limpar_link(linha)
        if link: links.append(link)
    except: break

print(f"\n📋 {len(links)} links válidos encontrados!")

def processar_link(link):
    codigo, tipo = extrair_video_id(link)
    if not codigo:
        return link, False, "ID inválido"
    
    if tipo == "short":
        codigo = resolver_link_curto(codigo)
        if not codigo:
            return link, False, "Link curto inválido"
    
    url_video = obter_url_video(codigo)
    if not url_video:
        return link, False, "URL vídeo não encontrada"
    
    success, msg = baixar_video(url_video)
    return link, success, msg

# Download paralelo
with ThreadPoolExecutor(max_workers=8) as executor:
    results = list(executor.map(processar_link, links))

# Resultados
sucessos = sum(1 for _, s, _ in results if s)
print(f"\n✅ {sucessos}/{len(links)} baixados!")
for link, success, msg in results:
    print(f"{msg}")