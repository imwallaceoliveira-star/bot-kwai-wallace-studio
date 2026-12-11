import './reel-style-picker.css';

export type ReelStyle = 'standard' | 'viral' | 'viral_header' | 'original';

const options: {id: ReelStyle; title: string; description: string}[] = [
  {id: 'standard', title: 'Headline padrão', description: 'Mantém o template atual'},
  {id: 'viral', title: 'Perfil Viral', description: 'Perfil + frase grande'},
  {id: 'viral_header', title: 'Cabeçalho Viral', description: 'Logo + headline no topo'},
  {id: 'original', title: 'Original', description: 'Vídeo sem elementos'},
];

export default function ReelStylePicker({value, onChange}: {
  value: ReelStyle;
  onChange: (value: ReelStyle) => void;
}) {
  return <section className="reel-style-picker" aria-label="Pré-seleção de estilo do Reel">
    <div className="reel-style-heading">
      <strong>Pré-seleção do estilo de Reels</strong>
      <small>Salve um modelo por perfil; a escolha será usada na prévia e em todo o lote.</small>
    </div>
    <div className="reel-style-options" role="group" aria-label="Modelos disponíveis">
      {options.map(option => <button key={option.id} type="button"
        className={'reel-style-option' + (value === option.id ? ' selected' : '')}
        aria-pressed={value === option.id}
        onClick={() => onChange(option.id)}>
        <span aria-hidden="true" className={'reel-style-thumbnail ' + option.id}>
          {option.id === 'standard' ? <>
            <i className="rs-avatar"/><i className="rs-name"/><i className="rs-title"/><i className="rs-video"/>
          </> : option.id === 'viral' || option.id === 'viral_header' ? <>
            <i className="rs-avatar"/><i className="rs-name"/><i className="rs-handle"/>
            <i className="rs-title"/><i className="rs-title second"/><i className="rs-title third"/>
            <i className="rs-video"/>
          </> : <i className="rs-video"/>}
        </span>
        <span className="reel-style-copy"><strong>{option.title}</strong><small>{option.description}</small></span>
        <span className="reel-style-radio" aria-hidden="true">{value === option.id ? '✓' : ''}</span>
      </button>)}
    </div>
    <small className="reel-style-help">
      {value === 'viral'
        ? 'Fundo preto, avatar circular, nome e @, headline branca em destaque e vídeo abaixo. PNG do Canva e fundo customizado ficam guardados, mas não aparecem neste modelo.'
        : value === 'viral_header'
          ? 'Novo layout por perfil: logo e nome centralizados, headline branca no cabeçalho e vídeo ocupando a área abaixo. Ajustes ficam salvos no perfil e a prévia usa o mesmo render da exportação.'
        : value === 'original'
          ? 'Sem headline, logo, marca d’água ou fundo gráfico. Preserva o áudio e usa o enquadramento escolhido.'
          : 'O modelo atual, incluindo seus fundos, headline, foto e PNG do Canva, continua intacto.'}
    </small>
  </section>;
}
