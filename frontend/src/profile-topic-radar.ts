/**
 * Deterministic niche identities for the WALLACE STUDIO search radar.
 * A profile's @ is an identifier, not necessarily a meaningful search query.
 * Expand a rule when users confirm what a page publishes; never guess a genre
 * from ambiguous suffixes such as cinefilo, cenas, reels or news.
 */
export type TopicProfile = {handle: string; name?: string};
type TopicRule = {
  id: string;
  label: string;
  handles: string[];
  prefixes?: string[];
  queries: string[];
  // Canonical title evidence; single broad words like "serie" never qualify.
  anchors: string[];
  // Two corroborating clues may qualify when the canonical title is omitted.
  pairs?: [string, string][];
};
const rules: TopicRule[] = [
 {id:'gabi-medvedovski',label:'Gabriela Medvedovski atriz',handles:['gabicontracenas'],
  queries:['Gabriela Medvedovski cenas','Gabi Medvedovski','Gabriela Medvedovsky','Gabriela Medvedovski novelas','Gabi Medvedovski atriz'],
  anchors:['gabriela medvedovski','gabi medvedovski','gabriela medvedovsky','gabi medvedovsky','medvedovski','medvedovsky']},
 {id:'marjorie-estiano',label:'Marjorie Estiano atriz',handles:['marjoriecenasx','marjoriereels9'],
  queries:['Marjorie Estiano cenas','Marjorie Estiano novelas','Marjorie Estiano atriz','Marjorie Estiano personagens','Marjorie Estiano entrevistas'],
  anchors:['marjorie estiano','marjorie estanio','marjorie estiani','marjorie atriz'],pairs:[['marjorie','novela'],['marjorie','cena']]},
 {id:'coracao-indomavel',label:'Coracao Indomavel (novela)',handles:['momentotigresa'],
  queries:['Coracao Indomavel Maricruz','Coracao Indomavel cenas','Maricruz e Octavio','Maricruz novela','Coracao Indomavel dublado'],
  anchors:['coracao indomavel','maricruz','maricruz olivarez','maricruz e octavio'],
  pairs:[['maricruz','octavio'],['maricruz','novela'],['maricruz','otavio']]},
 {id:'etamundobom',label:'Eta Mundo Bom (novela)',handles:['etamundobomreels'],
  queries:['Eta Mundo Bom Candinho','Eta Mundo Bom novela','Candinho Eta Mundo Bom','Eta Mundo Bom Filomena','Eta Mundo Bom cenas'],
  anchors:['eta mundo bom','eta mundo melhor','candinho eta'],pairs:[['candinho','filomena'],['candinho','pancracio']]},
 {id:'chacal',label:'O Dia do Chacal',handles:['diadechacalreels'],
  queries:['O Dia do Chacal serie','O Dia do Chacal cenas','Day of the Jackal serie','Chacal serie dublado','O Dia do Chacal episodios'],
  anchors:['dia do chacal','day of the jackal'],pairs:[['chacal','serie'],['chacal','episodio']]},
 {id:'felix',label:'Felix Amor a Vida',handles:['felixiconico'],
  queries:['Felix Amor a Vida novela','Felix e Cesar Amor a Vida','Felix e Niko Amor a Vida','Felix novela cenas','Felix Amor a Vida melhores momentos'],
  anchors:['felix amor a vida','felix novela','felix e niko'],pairs:[['felix','niko'],['felix','cesar'],['felix','amor a vida']]},
 {id:'juvenal',label:'Juvenal Antena Duas Caras',handles:['juvenalantenacenas'],
  queries:['Juvenal Antena Duas Caras','Juvenal Antena novela','Duas Caras Juvenal','Juvenal Antena cenas','Juvenal Antena Portelinha'],
  anchors:['juvenal antena','duas caras juvenal'],pairs:[['juvenal','portelinha']]},
 {id:'costinha',label:'Costinha (humorista)',handles:['costinharisadas'],
  queries:['Costinha piadas','Costinha humorista','Costinha risadas','Costinha piadas antigas','Costinha comedia'],
  anchors:['costinha'],pairs:[['costinha','piadas']]},
 {id:'impuros',label:'Impuros (serie)',handles:[
  'impuroscinefolo','impuroseriebr','impurosfacto','impurosemcena','impurosnatela',
  'evandroimpurosreels','gilmardeimpurus'],
  prefixes:['impuros'],
  queries:['Impuros serie','Impuros Evandro','Impuros Gilmar','Impuros cenas','Evandro Gilmar Impuros'],
  anchors:['impuros serie','serie impuros','impuros evandro','impuros gilmar',
   'impuros temporada','impuros cenas','impuros disney','impuros episodio',
   'impuros capitulo','impuros trailer'],
  pairs:[['evandro','gilmar'],['impuros','evandro'],['impuros','gilmar'],
   ['impuros','serie'],['impuros','temporada'],['impuros','cena'],
   ['impuros','disney'],['impuros','episodio'],['impuros','trailer']]}, 
 {id:'oclone',label:'O Clone (novela)',handles:['jadeclonereels'],
  queries:['O Clone Jade','Jade e Lucas O Clone','O Clone novela','Jade novela O Clone','Jade e Said O Clone'],
  anchors:['o clone','jade o clone'],pairs:[['jade','lucas'],['jade','albieri']]},
 {id:'imperio',label:'Imperio (Jose Alfredo)',handles:['josealfredocenas'],
  queries:['Jose Alfredo Imperio','Imperio novela Jose Alfredo','Comendador Jose Alfredo','Imperio novela cenas','Jose Alfredo Maria Marta Imperio'],
  anchors:['jose alfredo','imperio novela','comendador jose'],pairs:[['comendador','imperio']]},
 {id:'mariafatima',label:'Maria de Fatima (Vale Tudo)',handles:['mariafatimacenas'],
  queries:['Maria de Fatima Vale Tudo','Maria de Fatima novela','Maria de Fatima e Raquel','Maria de Fatima cenas Vale Tudo','Maria de Fatima Cesar Vale Tudo'],
  anchors:['maria de fatima','fatima vale tudo'],pairs:[['fatima','raquel']]},
 {id:'leila',label:'Leila (Vale Tudo)',handles:['leilacenasx'],
  queries:['Leila Vale Tudo','Leila e Marco Aurelio Vale Tudo','Leila novela'],
  anchors:['leila vale tudo','leila marco aurelio'],pairs:[['leila','marco aurelio']]},
 {id:'tropadeelite',label:'Tropa de Elite',handles:['nascimentocenas'],
  queries:['Capitao Nascimento Tropa de Elite','Tropa de Elite cenas','Nascimento Tropa de Elite','Capitao Nascimento BOPE','Tropa de Elite 2 Nascimento'],
  anchors:['tropa de elite','capitao nascimento'],pairs:[['nascimento','bope']]},
 {id:'cro',label:'Cro (Fina Estampa)',handles:['ocroniverso','crodoaldocenas'],
  queries:['Cro Fina Estampa','Crodoaldo Fina Estampa','Cro novela cenas','Cro Baltazar Fina Estampa','Cro Tereza Cristina'],
  anchors:['crodoaldo','fina estampa','cro novela'],pairs:[['cro','tereza cristina']]},
 {id:'paraisotropical',label:'Paraiso Tropical',handles:['paisotropicalcenas'],
  queries:['Paraiso Tropical novela','Bebel Paraiso Tropical','Paraiso Tropical cenas','Bebel Olavo Paraiso Tropical','Paula Tais Paraiso Tropical'],
  anchors:['paraiso tropical'],pairs:[['bebel','olavo']]},
 {id:'reacher',label:'Reacher (serie)',handles:['reachercenasx'],
  queries:['Reacher serie','Jack Reacher cenas','Reacher temporada','Reacher dublado','Jack Reacher luta'],
  anchors:['reacher','jack reacher']},
 {id:'saidebaixo',label:'Sai de Baixo',handles:['saidebaixofeed'],
  queries:['Sai de Baixo serie','Sai de Baixo Caco','Sai de Baixo comedia'],
  anchors:['sai de baixo','caco antibes','magda sai de baixo']},
 {id:'sintonia',label:'Sintonia (serie)',handles:['sintoniavisao'],
  queries:['Sintonia serie Netflix','Sintonia Nando Doni Rita','Sintonia cenas'],
  anchors:['sintonia netflix','sintonia serie'],pairs:[['doni','nando'],['rita','nando'],['doni','rita']]},
 {id:'carminha',label:'Carminha (Avenida Brasil)',handles:[
  'forumcarminha','novelacarminha','carminhasemsata','carminhatopico','CARMINHACENTRAL'],
  prefixes:['carminha'],
  queries:['Carminha Avenida Brasil','Carminha Nina Avenida Brasil','Carminha novela','Avenida Brasil Carminha'],
  anchors:['carminha','avenida brasil'],pairs:[['nina','tufao']]},
 {id:'gabriela',label:'Gabriela (novela 2012)',handles:[
  'novelasbahianas','gabriela2012tv','novelagabriela2012','coroneisgabriela'],
  queries:['Gabriela novela 2012','Gabriela Nacib','Gabriela Jorge Amado','Gabriela Coronel Jesuino'],
  anchors:['gabriela 2012','gabriela novela','nacib','coronel jesuino'],pairs:[['gabriela','nacib']]},
 {id:'jesuino',label:'Coronel Jesuino (Gabriela)',handles:[
  'coronelsemimi2026','coroneljesuinos','coroneljunqueti','coronelmachao','coronelmafioso',
  'coronelmaxista','reelsdocoronel2026','coronelchucrox','coroneldaglovo',
  'coronelantigo','rabugentocoronel','MOMENTOCORONEL','sendochucro1'],
  queries:['Coronel Jesuino Gabriela','Coronel Jesuino cenas','Jesuino Gabriela 2012'],
  anchors:['coronel jesuino','jesuino gabriela','jesuino'],pairs:[['coronel','gabriela']]},
 {id:'bibiperigosa',label:'Bibi Perigosa (A Forca do Querer)',handles:[
  'bibicarnivora','bibinasuatv','bibiperigosareel','bibiperigosareels','bibiperigotv',
  'centralbibisanta','paesebibicenas'],
  queries:['Bibi Perigosa A Forca do Querer','Bibi Perigosa cenas','Bibi e Rubinho novela'],
  anchors:['bibi perigosa','forca do querer'],pairs:[['bibi','rubinho'],['bibi','caio']]},
 {id:'usurpadora',label:'A Usurpadora',handles:['usurpadoracenas','usurpadorareels'],
  queries:['Paola Bracho A Usurpadora','A Usurpadora novela','Paulina Paola Bracho'],
  anchors:['usurpadora','paola bracho','paulina martinez'],pairs:[['paola','paulina']]},
 {id:'henrydanger',label:'Henry Danger',handles:['univehenrydanger'],
  queries:['Henry Danger dublado','Henry Danger cenas','Kid Danger'],
  anchors:['henry danger','kid danger','jace norman'],pairs:[['henry','capitao man']]},
 {id:'teenwolf',label:'Teen Wolf',handles:['bandoteenwolf'],
  queries:['Teen Wolf serie','Teen Wolf Scott Stiles','Teen Wolf cenas'],
  anchors:['teen wolf'],pairs:[['scott','stiles']]},
 {id:'zorra',label:'Zorra Total',handles:['zorratotalcorex'],
  queries:['Zorra Total cenas','Zorra Total humor','Lady Kate Zorra'],
  anchors:['zorra total','lady kate'],pairs:[['valeria','janete']]},
 {id:'leonardo',label:'Leonardo (cantor)',handles:['perolasleonardo'],
  queries:['Leonardo cantor engraçado','Leonardo sertanejo entrevistas','Leonardo show cantor'],
  anchors:['leonardo cantor','leonardo sertanejo','cantor leonardo']},
 {id:'lauracardoso',label:'Laura Cardoso (atriz)',handles:['lauracardosocenasx'],
  queries:['Laura Cardoso novelas','Laura Cardoso cenas','Atriz Laura Cardoso'],
  anchors:['laura cardoso']},
 {id:'quemamacuida',label:'Quem Ama Cuida',handles:['quemamacuidareels'],
  queries:['Quem Ama Cuida novela','Quem Ama Cuida cenas'],
  anchors:['quem ama cuida']},
 {id:'reviewshopee',label:'Reviews Shopee',handles:['reviewdaxopee'],
  queries:['review produtos Shopee','testando produtos Shopee','achados Shopee'],
  anchors:['shopee','achadinhos'],pairs:[['review','produto'],['teste','produto']]},
 {id:'modaplussize',label:'Moda plus size',handles:['modaxopeesize'],
  queries:['moda plus size','looks plus size','roupas plus size shopee'],
  anchors:['plus size','plussize','moda plus']},
 {id:'humorclt',label:'Humor CLT',handles:['saidadotrampo'],
  queries:['humor trabalho CLT','memes trabalho','volta do trabalho humor'],
  anchors:['clt','humor trabalho','memes trabalho','volta do trabalho'],pairs:[['patrao','trabalho']]},
 {id:'memes',label:'Memes e humor',handles:['cerebroemfolga1','coyotehumorx'],
  queries:['memes engra?ados','humor engra?ado','memes virais'],
  anchors:['meme','memes','engra?ado','humor','comedia'],pairs:[['pegadinha','risada']]},
 {id:'misterio',label:'Misterios e enigmas',handles:['quermisterio'],
  queries:['misterios inexplicaveis','enigmas resolvidos','curiosidades misteriosas','casos misteriosos reais','fatos inexplicaveis'],
  anchors:['misterio','misterios','enigma','enigmas','inexplicavel']},
];
// Normalize Unicode and punctuation before testing *whole phrases*, not substrings.
function words(value: string): string {
 return ' ' + (value||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'')
  .toLowerCase().replace(/[^a-z0-9]+/g,' ').trim().replace(/\s+/g,' ') + ' ';
}
function hasPhrase(text: string, phrase: string): boolean {
 const needle=words(phrase).trim();
 return needle.length>1&&text.includes(' '+needle+' ');
}
const rulesByHandle=new Map<string,TopicRule>();
for(const rule of rules){
 for(const raw of rule.handles) {
  const h=raw.replace(/^@/,'').toLowerCase();
  if(rulesByHandle.has(h))throw Error('Duplicate topic mapping '+h);
  rulesByHandle.set(h,rule);
 }
}
export function resolveProfileTopic(profile: TopicProfile): TopicRule|null{
 const h=String(profile.handle||'').replace(/^@/,'').trim().toLowerCase();
 const exact=rulesByHandle.get(h);
 if(exact)return exact;
 const candidates=rules.filter(r=>(r.prefixes||[]).some(p=>h.startsWith(p)));
 return candidates.length===1?candidates[0]:null;
}
export function topicSearchQueries(profile: TopicProfile):string[]{
 return resolveProfileTopic(profile)?.queries||[];
}
/** Returns 0 for mismatched title. Views must never override subject mismatch. */
export function scoreProfileTopicTitle(profile:TopicProfile,title:string):number {
 const topic=resolveProfileTopic(profile);
 if(!topic)return 0;
 const text=words(title);
 if(!text.trim())return 0;
 let matched=0;
 for(const anchor of topic.anchors)if(hasPhrase(text,anchor))matched=Math.max(matched,12);
 for(const pair of topic.pairs||[])if(hasPhrase(text,pair[0])&&hasPhrase(text,pair[1]))matched=Math.max(matched,8);
 return matched;
}
export function allConfiguredTopics():Array<{id:string;label:string;handles:string[]}>{
 return rules.map(x=>({id:x.id,label:x.label,handles:[...x.handles]}));
}
