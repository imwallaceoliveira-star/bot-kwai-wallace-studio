import json
from playwright.sync_api import sync_playwright
r=json.load(open('wallace_runtime.json',encoding='utf-8'))
port=int(r['port']);token=r['token'];base=f'http://127.0.0.1:{port}'
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
    page=browser.new_page(viewport={'width':1440,'height':1000})
    bad=[]
    page.on('response',lambda res: bad.append((res.status,res.url)) if res.status>=400 else None)
    page.goto(base+'/?launch='+token,wait_until='networkidle')
    page.goto(base+'/?view=podcast',wait_until='networkidle')
    print('title',page.locator('text=Podcast & YouTube Lab').count())
    for status,url in bad: print(status,url)
    browser.close()
