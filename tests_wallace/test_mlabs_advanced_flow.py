"""Offline mLabs screenshot-structure simulation. Does NOT visit mLabs or publish."""
import unittest
from unittest.mock import Mock
from playwright.sync_api import sync_playwright
from wallace_mlabs_advanced import apply_advanced,AdvancedSettingsError,_collaborator_is_selected
from wallace_mlabs_worker import batch_failure_must_pause

HTML=r'''<!doctype html><html><head><meta charset="UTF-8"></head><body>
  <section id="composer">
    <div>2. Selecione canais</div>
    <label><input type="checkbox" checked/> Instagram Reels</label>
    <div>4. Mídias</div><div>1 vídeo carregado</div>
    <button id="go">6. Configurações avançadas</button>
    <button id="final" onclick="window.published++">Agendar</button>
  </section>
  <section id="advanced" hidden>
    <nav><button id="audio-tab">Configuração de áudio</button>
      <button id="collab-tab">Colaborador</button>
      <button>Primeiro comentário</button>
    </nav>
    <div id="audio">
      <button id="commercial">Músicas comerciais</button><button>Sons originais</button>
      <input id="music-input" placeholder="Buscar áudio...">
      <button id="music-search">Buscar</button>
      <div id="music-results"></div>
      <p id="music-selected" hidden>música selecionada</p>
    </div>
    <div id="collab" hidden>
      <div>Para convidar colaboradores de contas profissionais</div>
      <input id="collab-input" placeholder="Ex.: @socialmlabs">
      <button id="collab-search">Buscar</button>
      <div id="collab-results"></div>
      <p id="collab-selected" hidden>colaborador selecionado</p>
    </div>
    <button id="save">Salvar e voltar</button>
  </section>
  <script>
  window.published=0;window.saved=0;window.musicChosen=false;window.collabChosen=false;
  const by=id=>document.getElementById(id);
  by('go').onclick=()=>{
    by('composer').hidden=true;by('advanced').hidden=false;
    by('audio').hidden=false;by('collab').hidden=true;
  };
  by('audio-tab').onclick=()=>{by('audio').hidden=false;by('collab').hidden=true};
  by('collab-tab').onclick=()=>{by('audio').hidden=true;by('collab').hidden=false};
  by('music-search').onclick=()=>{
    const v=by('music-input').value.toLowerCase();
    by('music-results').replaceChildren();
    if(!v.includes('plano c'))return;
    const node=document.createElement('button');
    node.textContent='Plano C (Ao Vivo) - Zé Neto & Cristiano';
    node.onclick=()=>{node.classList.add('selected');window.musicChosen=true;
      by('music-selected').hidden=false};
    by('music-results').appendChild(node);
  };
  by('collab-search').onclick=()=>{
    const v=by('collab-input').value.toLowerCase();
    by('collab-results').replaceChildren();
    if(v!=='@gabriela2012tv')return;
    const node=document.createElement('button');
    node.textContent='@gabriela2012tv';
    node.onclick=()=>{node.classList.add('selected');window.collabChosen=true;
      by('collab-selected').hidden=false};
    by('collab-results').appendChild(node);
  };
  by('save').onclick=()=>{
    window.saved++;by('advanced').hidden=true;by('composer').hidden=false;
  };
  </script>
</body></html>'''


class AdvancedFlowTests(unittest.TestCase):
    def test_none_skips_ui(self):
        empty=Mock()
        result=apply_advanced(empty,{})
        self.assertEqual(result,{'music_requested':False,'collaborator_requested':False})
        empty.assert_not_called()

    def test_advanced_failures_pause_batch(self):
        for stage in ('confirmar música e colaboração',):
            self.assertTrue(batch_failure_must_pause(
                AdvancedSettingsError('Configurações avançadas não confirmadas: música indisponível'),
                False,False,stage))

    def test_catalog_controls_wait_until_enabled(self):
        html=HTML.replace("by('audio').hidden=false;by('collab').hidden=true;\n  };", """
          by('audio').hidden=false;by('collab').hidden=true;
          const controls=['commercial','music-input','music-search'];
          controls.forEach(id=>by(id).disabled=true);
          setTimeout(()=>controls.forEach(id=>by(id).disabled=false),1600);
        };""",1)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,
                executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
            try:
                page=browser.new_page();page.set_content(html)
                apply_advanced(page,{'music':'Plano C (Ao Vivo)'})
                self.assertTrue(page.evaluate('window.musicChosen'))
                self.assertEqual(page.evaluate('window.saved'),1)
                self.assertEqual(page.evaluate('window.published'),0)
            finally:browser.close()

    def test_collaborator_search_selects_account_without_second_click(self):
        html=HTML.replace("by('collab-results').appendChild(node);", """
          setTimeout(()=>{
            by('collab-results').innerHTML='<p><strong>Conta:</strong> gabriela2012tv <a>(visualizar conta)</a></p><button>Remover colaborador</button>';
            window.collabChosen=true;
          },1100);
        """,1)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,
                executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
            try:
                page=browser.new_page();page.set_content(html)
                apply_advanced(page,{'collaborator':'@gabriela2012tv'})
                self.assertTrue(page.evaluate('window.collabChosen'))
                self.assertEqual(page.evaluate('window.saved'),1)
                self.assertEqual(page.evaluate('window.published'),0)
                page.locator('#advanced').evaluate('(e)=>e.hidden=false')
                page.locator('#collab').evaluate('(e)=>e.hidden=false')
                self.assertTrue(_collaborator_is_selected(page,'@gabriela2012tv'))
                self.assertFalse(_collaborator_is_selected(page,'@gabriela2012'))
            finally:browser.close()

    def test_page_simulation(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,
                        executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
            try:
                page=browser.new_page()
                page.set_content(HTML)
                statuses=[]
                result=apply_advanced(page,{'music':'Zé Neto & Cristiano • Plano C (Ao Vivo)',
                                            'collaborator':'@gabriela2012tv'},statuses.append)
                self.assertEqual(result,{'music_requested':True,'collaborator_requested':True})
                self.assertEqual(page.evaluate('window.saved'),1)
                self.assertTrue(page.evaluate('window.musicChosen'))
                self.assertTrue(page.evaluate('window.collabChosen'))
                self.assertEqual(page.evaluate('window.published'),0)
                self.assertTrue(page.locator('#composer').is_visible())
                self.assertFalse(page.locator('#advanced').is_visible())

                page.goto('about:blank')
                page.set_content(HTML)
                self.assertEqual(page.evaluate('window.saved'),0,'Fixture deve limpar os testes anteriores')
                with self.assertRaises(AdvancedSettingsError) as failure:
                    apply_advanced(page,{'music':'Música inexistente'})
                self.assertIn('música',str(failure.exception).lower())
                self.assertEqual(page.evaluate('window.saved'),0)
                self.assertEqual(page.evaluate('window.published'),0)

                page.goto('about:blank')
                page.set_content(HTML)
                result=apply_advanced(page,{'collaborator':'@gabriela2012tv'})
                self.assertEqual(result,{'music_requested':False,'collaborator_requested':True})
                self.assertEqual(page.evaluate('window.saved'),1)
                self.assertEqual(page.evaluate('window.published'),0)
            finally:
                browser.close()


if __name__=='__main__':
    unittest.main()
