function doGet() {
  return HtmlService.createHtmlOutputFromFile('Dashboard').setTitle('Wallace Studio · Painel pessoal').addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

function doPost(e) {
  const props = PropertiesService.getScriptProperties();
  const secret = props.getProperty('SYNC_SECRET');
  if (!secret) return json_({ok:false,error:'SYNC_SECRET não configurado.'});
  try {
    const body = JSON.parse(e.postData.contents || '{}');
    const timestamp = String(body.timestamp || ''), nonce = String(body.nonce || ''), payload = String(body.payload || ''), signature = String(body.signature || '');
    const now = Date.now();
    if (!/^\d{13}$/.test(timestamp) || Math.abs(now - Number(timestamp)) > 300000 || !/^[A-Za-z0-9_-]{16,80}$/.test(nonce) || payload.length > 900000 || !signature) throw new Error('Solicitação inválida ou expirada.');
    const cache = CacheService.getScriptCache(), nonceKey = 'nonce:' + digest_(nonce);
    if (cache.get(nonceKey)) throw new Error('Solicitação já usada.');
    const expected = Utilities.base64Encode(Utilities.computeHmacSha256Signature(timestamp + '.' + nonce + '.' + payload, secret));
    if (!constantTime_(expected, signature)) throw new Error('Assinatura inválida.');
    cache.put(nonceKey, '1', 300);
    const decoded = Utilities.newBlob(Utilities.base64Decode(payload)).getDataAsString('UTF-8');
    const snapshot = JSON.parse(decoded);
    if (snapshot.version !== 1 || !Array.isArray(snapshot.profiles) || !Array.isArray(snapshot.vault)) throw new Error('Formato do Wallace Studio desconhecido.');
    writeSnapshot_(snapshot);
    PropertiesService.getScriptProperties().setProperty('LAST_HEARTBEAT', String(now));
    return json_({ok:true,at:now,profiles:snapshot.profiles.length});
  } catch (err) { return json_({ok:false,error:String(err.message || err).slice(0,180)}); }
}

function setupWallaceSheet_() {
  const props = PropertiesService.getScriptProperties();
  let id = props.getProperty('SPREADSHEET_ID');
  if (!id) {
    const ss = SpreadsheetApp.create('Wallace Studio · Painel privado');
    id = ss.getId(); props.setProperty('SPREADSHEET_ID', id);
    const overview = ss.getSheets()[0]; overview.setName('Painel');
    overview.getRange('A1:B1').setValues([['Atualização do Wallace Studio','Valor']]);
    ss.insertSheet('Perfis').getRange(1,1,1,13).setValues([['ID','Perfil','@','Ativo','mLabs','Agenda verificada','Reels futuros','Seguidores','Posts','Criado em','Instagram','Próximos horários','Agenda conferida em']]);
    ss.insertSheet('Cofre criptografado').getRange(1,1,1,3).setValues([['ID do perfil','Envelope criptografado','Atualizado']]);
    ss.insertSheet('Operação').getRange('A1:B1').setValues([['Atualização','Resumo operacional']]);
    [overview,ss.getSheetByName('Perfis'),ss.getSheetByName('Cofre criptografado'),ss.getSheetByName('Operação')].forEach(sheet=>{sheet.setFrozenRows(1);sheet.getRange(1,1,1,sheet.getLastColumn()).setFontWeight('bold').setBackground('#f8bf43');});
  }
  if (!props.getProperty('DASHBOARD_PIN')) props.setProperty('DASHBOARD_PIN', Utilities.getUuid().replace(/-/g,'').substring(0,20));
  if (!props.getProperty('SYNC_SECRET')) props.setProperty('SYNC_SECRET', Utilities.getUuid().replace(/-/g,'') + Utilities.getUuid().replace(/-/g,''));
  const existing = ScriptApp.getProjectTriggers().filter(t=>t.getHandlerFunction()==='checkWallaceHeartbeat');
  existing.forEach(t=>ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('checkWallaceHeartbeat').timeBased().everyMinutes(1).create();
  const result={spreadsheetUrl:SpreadsheetApp.openById(id).getUrl(), dashboardPin:props.getProperty('DASHBOARD_PIN'), syncSecret:props.getProperty('SYNC_SECRET'), note:'Guarde estes dois códigos em seu gerenciador de senhas. O PIN abre o painel; a chave conecta o notebook.'};
  console.log(JSON.stringify(result));
  return result;
}

function checkWallaceHeartbeat() {
  const props = PropertiesService.getScriptProperties(), id = props.getProperty('SPREADSHEET_ID');
  if (!id) return;
  const last = Number(props.getProperty('LAST_HEARTBEAT') || 0), online = last && Date.now() - last < 180000;
  const sheet = SpreadsheetApp.openById(id).getSheetByName('Painel');
  sheet.getRange(2,1,7,2).setValues([
    ['Estado do Studio',online?'Online':'Offline'],['Último contato',last?new Date(last):'Sem sincronização'],
    ['Notebook ativo',online?'Sim':'Não'],['Ocupação atual','Atualizada no último contato'],
    ['Verificação automática',new Date()],['Frequência aproximada','1 minuto'],
    ['Limite de dados','Atualizado pelo Studio local; credenciais criptografadas']
  ]);
}

function getWallaceDashboard(pin) {
  const props = PropertiesService.getScriptProperties(), expected = props.getProperty('DASHBOARD_PIN') || '';
  const cache = CacheService.getScriptCache(), tries = Number(cache.get('wallace-pin-tries') || 0);
  if (tries >= 8) throw new Error('Muitas tentativas. Aguarde 15 minutos.');
  if (!constantTime_(String(pin || ''), expected)) {cache.put('wallace-pin-tries',String(tries+1),900);throw new Error('PIN incorreto.');}
  cache.remove('wallace-pin-tries');
  const id = props.getProperty('SPREADSHEET_ID'); if (!id) throw new Error('Execute setupWallaceSheet_ no Apps Script.');
  const ss=SpreadsheetApp.openById(id);
  const operation=ss.getSheetByName('Operação');
  const ops=operation&&operation.getLastRow()>1?safeJson_(operation.getRange(2,2).getValue()):{};
  return {overview:rows_(ss.getSheetByName('Painel')),operations:ops};
}

function writeSnapshot_(data) {
  const id=PropertiesService.getScriptProperties().getProperty('SPREADSHEET_ID'); if(!id) throw new Error('Execute setupWallaceSheet_ no Apps Script.');
  const ss=SpreadsheetApp.openById(id), profiles=ss.getSheetByName('Perfis'), vault=ss.getSheetByName('Cofre criptografado'), studio=data.studio||{};
  const rows=data.profiles.map(p=>[p.id,p.name,p.handle,p.archived?'Arquivado':'Ativo',p.mlabs_connected?'Conectado':'Não conectado',p.calendar_status||'—',p.scheduled_reels||0,p.followers??'',p.posts??'',p.created_at||'',p.instagram||'',JSON.stringify(p.upcoming||[]),p.calendar_checked_at||'']);
  profiles.clearContents(); profiles.getRange(1,1,1,13).setValues([['ID','Perfil','@','Status','mLabs','Agenda verificada','Reels futuros','Seguidores','Posts','Criado em','Instagram','Próximos horários','Agenda conferida em']]);
  if(rows.length)profiles.getRange(2,1,rows.length,13).setValues(rows);
  profiles.setFrozenRows(1);
  const secretRows=data.vault.map(v=>[v.profile,JSON.stringify(v.envelope),new Date(Number(v.updated)*1000)]);
  vault.clearContents();vault.getRange(1,1,1,3).setValues([['ID do perfil','Envelope criptografado','Atualizado']]);
  if(secretRows.length)vault.getRange(2,1,secretRows.length,3).setValues(secretRows);
  vault.setFrozenRows(1);
  let operation=ss.getSheetByName('Operação');
  if(!operation){operation=ss.insertSheet('Operação');operation.getRange('A1:B1').setValues([['Atualização','Resumo operacional']]);operation.setFrozenRows(1);}
  operation.getRange('A2:B2').setValues([[new Date(Number(data.generated_at)*1000),JSON.stringify(studio)]]);
  const overview=ss.getSheetByName('Painel');
  overview.getRange(2,1,7,2).setValues([
    ['Estado do Studio','Online'],['Último contato',new Date(Number(data.generated_at)*1000)],
    ['Downloads ativos',studio.downloads_active||0],['Downloads na fila',studio.downloads_queued||0],
    ['Renderizações ativas',studio.renders_active||0],['Renderizações na fila',studio.renders_queued||0],['Contas em mLabs',studio.mlabs_active||0]
  ]);
}

function rows_(sheet) {if(!sheet||sheet.getLastRow()<2)return [];return sheet.getRange(2,1,sheet.getLastRow()-1,sheet.getLastColumn()).getValues().map(row=>row.map(value=>value instanceof Date?value.toISOString():value));}
function safeJson_(value){try{return JSON.parse(String(value||'[]'))}catch(_){return []}}
function digest_(value){return Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,value));}
function constantTime_(a,b){if(typeof a!=='string'||typeof b!=='string'||a.length!==b.length)return false;let diff=0;for(let i=0;i<a.length;i++)diff|=a.charCodeAt(i)^b.charCodeAt(i);return diff===0;}
function json_(value){return ContentService.createTextOutput(JSON.stringify(value)).setMimeType(ContentService.MimeType.JSON);}
