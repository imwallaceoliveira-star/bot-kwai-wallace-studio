import {topicSearchQueries} from './profile-topic-radar';
import {PROFILE_SEARCH_MEMORY_KEY,subjectFromProfile,type SearchProfile} from './radar-profile-memory';

export type KwaiSearchProfile=SearchProfile&{
 bio?:string|null;
 caption?:string|null;
 search_keyword?:string|null;
};

const genericTopicWords=new Set([
 'reel','reels','cena','cenas','video','videos','corte','cortes','oficial','brasil',
 'novela','novelas','serie','series','filme','filmes','instagram','siga','segue',
 'acompanhe','perfil','canal','momentos','melhores','melhor','conteudo','conteudos',
 'viral','virais','edit','edits','clipe','clips','dublado','dublados','hd',
 'de','da','do','das','dos','e','o','a','os','as','um','uma','uns','umas','com','por','para','sobre','no','na','nos','nas',
]);
const normalize=(value:string)=>value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase();
const cleanPhrase=(value:string)=>value.replace(/https?:\/\/\S+/gi,' ').replace(/@\w+/g,' ')
 .replace(/[#*_]+/g,' ').replace(/[|•·]+/g,' ').replace(/\s+/g,' ').trim()
 .replace(/^[,;:–—-]+|[,;:–—-]+$/g,'').slice(0,100);

function topicFromDescription(text:string):string{
 const source=String(text||'').replace(/https?:\/\/\S+/gi,' ');
 const phrasePatterns=[
  /\b(?:cenas?|trechos?|momentos?)\s+(?:da|do|de|das|dos)\s+([^.!?\n#]{3,70})/i,
  /\b(?:novela|s[eé]rie|filme|programa|personagem)\s+(?:da|do|de|das|dos)\s+([^.!?\n#]{3,70})/i,
  /\b(?:sobre|conte[uú]do\s+(?:de|da|do))\s+([^.!?\n#]{3,70})/i,
 ];
 for(const pattern of phrasePatterns){
  const match=source.match(pattern);
  if(match?.[1]){
   const candidate=cleanPhrase(match[1].split(/\b(?:siga|segue|acompanhe|inscreva-se|todos os dias|aqui)\b/i)[0]);
   const usefulWords=candidate.split(/\s+/).filter(word=>!genericTopicWords.has(normalize(word)));
   if(usefulWords.length)return usefulWords.join(' ');
  }
 }
 const tags=[...source.matchAll(/#([\p{L}\p{N}_]+)/gu)].map(match=>match[1]
  .replace(/([a-zá-ú])([A-ZÁ-Ú])/g,'$1 $2').replace(/[_]+/g,' ').trim())
  .filter(tag=>tag.length>=3&&!genericTopicWords.has(normalize(tag).replace(/\s+/g,'')));
 if(tags.length){
  const distinct=[...new Map(tags.map(tag=>[normalize(tag),tag])).values()];
  return cleanPhrase(distinct.slice(0,2).join(' '));
 }
 return '';
}

/**
 * Builds an editable per-account Kwai query from explicit Studio memory,
 * curated topics, saved niche and caption clues, then falls back to the name.
 * It never starts a search or infers a subject from the avatar image.
 */
export function keywordForKwai(profile:KwaiSearchProfile):string{
 const configured=cleanPhrase(String(profile.search_keyword||''));
 if(configured)return configured.slice(0,200);
 const handle=String(profile.handle||'').trim().replace(/^@/,'');
 if(profile.id){
  try{
   const memory=JSON.parse(localStorage.getItem(PROFILE_SEARCH_MEMORY_KEY)||'{}') as Record<string,{handle?:string;subject?:string}>;
   const saved=memory[profile.id];
   if(saved?.subject&&saved.handle?.replace(/^@/,'').toLocaleLowerCase()===handle.toLocaleLowerCase()){
    return cleanPhrase(saved.subject).slice(0,200);
   }
  }catch{/* Keep suggestions available when local storage is unavailable. */}
 }
 const curated=topicSearchQueries({handle:profile.handle,name:profile.name||undefined})[0];
 if(curated)return cleanPhrase(curated).slice(0,200);
 const niche=cleanPhrase(String(profile.niche||''));
 if(niche.length>=3)return niche.slice(0,200);
 const description=topicFromDescription([profile.bio,profile.caption].filter(Boolean).join('\n'));
 if(description)return description.slice(0,200);
 return cleanPhrase(subjectFromProfile(profile)).slice(0,200);
}
