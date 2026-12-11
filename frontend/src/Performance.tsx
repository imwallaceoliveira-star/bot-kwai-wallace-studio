import { useEffect, useMemo, useRef, useState } from 'react';
import { Activity, AlertCircle, ArrowDown, ArrowUp, Bookmark, CalendarDays, Clock3, Eye, ExternalLink, Heart, LoaderCircle, MessageCircle, RefreshCw, Search, Share2, Square, TrendingUp, Users, Video } from 'lucide-react';
import './performance.css';

type Reel = { shortcode: string; caption: string | null; views: number | null; likes: number | null; comments: number | null; published_at?: string | null; };
type Capture = { id?: number; followers: number | null; following: number | null; posts_count: number | null; reels_count: number | null; total_views: number | null; status: string; captured_at: string; };
type HistoryCursor = { capturedAt: string; id: number };
type MlabsReport = { source: 'mlabs-analytics'; profileId?: string; clientName?: string; handle: string; period: { start: string; end: string }; syncedAt: string; widgets: Record<string, unknown>; unavailableWidgets?: string[]; };
type Profile = { id: string; name: string; handle: string; archived: boolean; latest: Capture | null; previous: Capture | null; reels: Reel[]; history: Capture[]; historyHasMore: boolean; historyCursor: HistoryCursor | null; mlabsReport?: MlabsReport | null; mlabsReportAt?: string | null; };
type DashboardState = { profiles: Profile[]; topReels: (Reel & { handle: string; profileName: string })[]; totalProfiles: number; syncedProfiles: number; mlabsAnalyticsAvailable?: boolean; };
type HistoryPage = { profileId: string; items: Capture[]; hasMore: boolean; nextCursor: HistoryCursor | null; };
type Batch = { requestId: string; mode?: string; status: string; current?: number; index?: number; total: number; handle: string; message: string; completed?: number; };

const compact = (value: number | null | undefined) => value == null ? '—' : Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 }).format(value);
const when = (value?: string | null) => value ? new Date(value).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : 'nunca lida';
const relativeAgo = (value: string) => {
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return 'horário indisponível';
  const minutes = Math.max(0, Math.floor((Date.now() - timestamp) / 60_000));
  if (minutes < 1) return 'há menos de 1 min';
  if (minutes < 60) return `há ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `há ${hours} h`;
  const days = Math.floor(hours / 24);
  return `há ${days} ${days === 1 ? 'dia' : 'dias'}`;
};
const isStale = (value?: string | null) => !!value && Number.isFinite(Date.parse(value)) && Date.now() - Date.parse(value) > 24 * 60 * 60 * 1000;
const profileKey = (handle: string) => handle.replace(/^@/, '').toLowerCase();
const localIsoDate = (value: Date) => `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
const today = new Date();
const defaultReportEnd = localIsoDate(today);
const defaultReportStart = localIsoDate(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6));
const reportLabels: Record<string, string> = {
  reach: 'Alcance', engagement: 'Engajamento', engagementRate: 'Taxa de engajamento', engagement_rate: 'Taxa de engajamento',
  frequency: 'Frequência', views: 'Visualizações', interactions: 'Interações', likes: 'Curtidas', comments: 'Comentários',
  shares: 'Compartilhamentos', saved: 'Salvos', saves: 'Salvos', clicks: 'Cliques', followers: 'Seguidores',
  newFollowers: 'Novos seguidores', unfollowers: 'Deixaram de seguir', followersGrowth: 'Crescimento de seguidores',
  followersGrowthPercentage: 'Taxa de crescimento'
};
const readableKey = (key: string) => reportLabels[key] || key.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ').replace(/^./, (letter) => letter.toUpperCase());
const metricText = (value: unknown) => {
  if (value == null || value === '') return 'sem dado';
  if (typeof value === 'number') return Intl.NumberFormat('pt-BR', { maximumFractionDigits: 2 }).format(value);
  if (typeof value === 'string' || typeof value === 'boolean') return String(value);
  return 'sem dado';
};

type ReportRecord = Record<string, unknown>;
type DatedMetric = { date: string; value: number };
type MlabsReel = { name: string; date: string | null; href: string | null; image: string | null; values: Record<string, number> };

const asRecord = (value: unknown): ReportRecord => value && typeof value === 'object' && !Array.isArray(value) ? value as ReportRecord : {};
const asList = (value: unknown): unknown[] => Array.isArray(value) ? value : [];
const numericValue = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) return Number(value);
  return null;
};
const normalizedKey = (value: unknown) => String(value ?? '').toLowerCase().replace(/[^a-z0-9]/g, '');
const metricKey = (metric: ReportRecord) => normalizedKey(metric.translationKey || metric.apiName || metric.name);
const formatExact = (value: number) => Intl.NumberFormat('pt-BR', { maximumFractionDigits: Number.isInteger(value) ? 0 : 2 }).format(value);
const formatPercent = (value: number) => `${Intl.NumberFormat('pt-BR', { maximumFractionDigits: 2 }).format(value)}%`;
const formatReportDate = (value?: string | null) => {
  const match = value?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : null;
};

function reportMetric(report: MlabsReport, key: string) {
  const normalized = normalizedKey(key);
  return asList(report.widgets?.['summary-widget']).map(asRecord).find((item) => metricKey(item) === normalized) || null;
}

function followerSnapshot(report: MlabsReport) {
  const header = asRecord(report.widgets?.['header-widget']);
  const insights = asList(header.insights).map(asRecord);
  const metric = insights.find((item) => normalizedKey(item.category || item.apiName || item.name || item.translationKey) === 'followers');
  const value = metric ? numericValue(metric.value) : null;
  const series = asList(asRecord(report.widgets?.['followers-widget']).followers).map(asRecord)
    .map((item) => ({ date: String(item.date || ''), value: numericValue(item.value) }))
    .filter((item): item is DatedMetric => !!item.date && item.value != null && item.value > 0)
    .sort((a, b) => Date.parse(a.date) - Date.parse(b.date));
  const latest = series.at(-1) || null;
  return {
    value: value ?? latest?.value ?? null,
    date: (metric?.date as string | undefined) || latest?.date || null,
    series: series.filter((point) => point.date.slice(0, 10) >= report.period.start && point.date.slice(0, 10) <= report.period.end),
  };
}

function metricSeries(report: MlabsReport, key: 'newFollowers' | 'unfollowers') {
  const raw = asList(asRecord(report.widgets?.['followers-widget'])[key]).map(asRecord)
    .map((item) => ({ date: String(item.date || ''), value: numericValue(item.value) }))
    .filter((item): item is DatedMetric => !!item.date && item.value != null && item.date.slice(0, 10) >= report.period.start && item.date.slice(0, 10) <= report.period.end)
    .sort((a, b) => Date.parse(a.date) - Date.parse(b.date));
  return raw.length ? raw : null;
}

function reelMetricValues(value: unknown) {
  const record = asRecord(value);
  const values: Record<string, number> = {};
  for (const raw of asList(record.data)) {
    const item = asRecord(raw);
    const key = normalizedKey(item.translationKey || item.apiName || item.name);
    const amount = numericValue(item.value);
    if (key && amount != null) values[key] = amount;
  }
  const insights = asRecord(record.insights);
  for (const key of ['views', 'interactions']) {
    const amount = numericValue(insights[key]);
    if (amount != null && values[key] == null) values[key] = amount;
  }
  if (values.interactions == null && values.totalinteractions != null) values.interactions = values.totalinteractions;
  if (values.saves == null && values.saved != null) values.saves = values.saved;
  return values;
}

function toMlabsReel(value: unknown): MlabsReel | null {
  const reel = asRecord(value);
  const values = reelMetricValues(reel);
  if (!Object.keys(values).length) return null;
  const hrefValue = typeof reel.href === 'string' && /^https:\/\/www\.instagram\.com\//i.test(reel.href) ? reel.href : null;
  const imageValue = typeof reel.image === 'string' && /^https:\/\//i.test(reel.image) ? reel.image : null;
  return {
    name: typeof reel.name === 'string' ? reel.name : 'Reel sem legenda disponível',
    date: typeof reel.date === 'string' ? reel.date : null,
    href: hrefValue,
    image: imageValue,
    values,
  };
}

function MetricCard({ label, value, detail, featured = false }: { label: string; value: string; detail?: string; featured?: boolean }) {
  return <article className={`performance-mlabs-metric${featured ? ' featured' : ''}`}>
    <span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}
  </article>;
}

function MlabsFollowersChart({ points }: { points: DatedMetric[] }) {
  if (points.length < 2) return <div className="performance-mlabs-chart-empty">A mLabs não trouxe pontos suficientes de seguidores neste período.</div>;
  const width = 760, height = 230, left = 62, right = 18, top = 18, bottom = 36;
  const values = points.map((point) => point.value);
  const rawMin = Math.min(...values), rawMax = Math.max(...values);
  const padding = rawMin === rawMax ? Math.max(1, rawMax * 0.02) : (rawMax - rawMin) * 0.12;
  const min = Math.max(0, rawMin - padding), max = rawMax + padding;
  const firstTime = Date.parse(points[0].date), lastTime = Date.parse(points.at(-1)!.date);
  const x = (date: string) => left + ((Date.parse(date) - firstTime) / Math.max(1, lastTime - firstTime)) * (width - left - right);
  const y = (value: number) => top + ((max - value) / Math.max(1, max - min)) * (height - top - bottom);
  const line = points.map((point) => `${x(point.date)},${y(point.value)}`).join(' ');
  const ticks = [0, 1, 2, 3].map((index) => max - ((max - min) * index) / 3);
  return <div className="performance-mlabs-chart-wrap"><svg className="performance-mlabs-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Evolução oficial de seguidores informada pela mLabs">
    {ticks.map((tick, index) => <g key={index}><line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} className="performance-mlabs-chart-grid"/><text x={left - 9} y={y(tick) + 4} textAnchor="end" className="performance-mlabs-chart-label">{compact(Math.round(tick))}</text></g>)}
    <polyline points={line} className="performance-mlabs-chart-line"/>
    {points.map((point) => <circle key={point.date} cx={x(point.date)} cy={y(point.value)} r="4" className="performance-mlabs-chart-point"><title>{`${formatReportDate(point.date)} · ${formatExact(point.value)} seguidores`}</title></circle>)}
    <text x={left} y={height - 8} className="performance-mlabs-chart-label">{formatReportDate(points[0].date)}</text>
    <text x={width - right} y={height - 8} textAnchor="end" className="performance-mlabs-chart-label">{formatReportDate(points.at(-1)!.date)}</text>
  </svg></div>;
}

const demographicLabels: Record<string, string> = {
  male: 'Homens', female: 'Mulheres', undefined: 'Não informado', BR: 'Brasil', PT: 'Portugal',
};

function MlabsBreakdown({ title, data }: { title: string; data: unknown }) {
  const rows = asList(data).map(asRecord).map((item) => ({
    label: String(demographicLabels[String(item.label)] || item.label || ''),
    value: numericValue(item.value), percentage: numericValue(item.percentage),
  })).filter((item) => item.label && (item.value != null || item.percentage != null)).slice(0, 7);
  if (!rows.length) return null;
  const max = Math.max(1, ...rows.map((row) => row.percentage ?? row.value ?? 0));
  return <article className="performance-mlabs-breakdown"><h4>{title}</h4><div>{rows.map((row, index) => {
    const bar = row.percentage ?? row.value ?? 0;
    return <div className="performance-mlabs-breakdown-row" key={`${row.label}-${index}`}>
      <div><span>{row.label}</span><strong>{row.percentage != null ? formatPercent(row.percentage) : row.value != null ? formatExact(row.value) : 'sem dado'}</strong></div>
      <i><b style={{ width: `${Math.min(100, Math.max(0, (bar / max) * 100))}%` }}/></i>
      {row.percentage != null && row.value != null && <small>{formatExact(row.value)} pessoas</small>}
    </div>;
  })}</div></article>;
}

function MlabsReelCard({ reel, rank, featured = false }: { reel: MlabsReel; rank?: number; featured?: boolean }) {
  const [imageFailed, setImageFailed] = useState(false);
  const metric = (key: string) => reel.values[key] == null ? 'sem dado' : formatExact(reel.values[key]);
  return <article className={`performance-mlabs-reel${featured ? ' featured' : ''}`}>
    <div className="performance-mlabs-reel-cover">
      {reel.image && !imageFailed ? <img src={reel.image} alt="Capa do Reel" loading="lazy" referrerPolicy="no-referrer" onError={() => setImageFailed(true)}/> : <Video size={24}/>}
      {rank != null && <span className="performance-mlabs-reel-rank">#{rank}</span>}
    </div>
    <div className="performance-mlabs-reel-content">
      <div className="performance-mlabs-reel-heading"><div>{featured && <span className="performance-mlabs-badge">Melhor Reel do período</span>}<h4>{reel.name || 'Reel sem legenda disponível'}</h4></div>{reel.href && <a href={reel.href} target="_blank" rel="noreferrer" aria-label="Abrir Reel no Instagram"><ExternalLink size={15}/></a>}</div>
      {reel.date && <small className="performance-mlabs-reel-date"><CalendarDays size={13}/>{formatReportDate(reel.date)}</small>}
      <div className="performance-mlabs-reel-stats">
        <span><Eye size={14}/><strong>{metric('views')}</strong><small>views</small></span>
        <span><TrendingUp size={14}/><strong>{metric('interactions')}</strong><small>interações</small></span>
        <span><Heart size={14}/><strong>{metric('likes')}</strong><small>curtidas</small></span>
        <span><MessageCircle size={14}/><strong>{metric('comments')}</strong><small>comentários</small></span>
        <span><Share2 size={14}/><strong>{metric('shares')}</strong><small>compart.</small></span>
        <span><Bookmark size={14}/><strong>{metric('saves')}</strong><small>salvos</small></span>
      </div>
    </div>
  </article>;
}

function MlabsReportPanel({ report, reportAt }: { report: MlabsReport | null | undefined; reportAt?: string | null }) {
  if (!report) return null;
  const metrics = asList(report.widgets?.['summary-widget']).map(asRecord);
  const readAt = reportAt || report.syncedAt;
  const unavailable = new Set(report.unavailableWidgets || []);
  const followers = followerSnapshot(report);
  const newFollowers = metricSeries(report, 'newFollowers');
  const unfollowers = metricSeries(report, 'unfollowers');
  const netGrowth = followers.series.length > 1 ? followers.series.at(-1)!.value - followers.series[0].value : null;
  const followerCoverage = formatReportDate(followers.series.at(-1)?.date);
  const demographic = asRecord(report.widgets?.['demographic-widget']);
  const reelsWidget = asRecord(report.widgets?.['top-reels-widget']);
  const reelsInsight = asRecord(reelsWidget.insights);
  const bestReel = toMlabsReel(reelsInsight.bestMedia);
  const reels = asList(reelsWidget.reels).map(toMlabsReel).filter((item): item is MlabsReel => item != null);
  const bestTimes = Object.entries(report.widgets || {}).find(([key]) => key.startsWith('best-time'))?.[1];
  const bestTimesRecord = asRecord(bestTimes);
  const bestTimesAvailable = bestTimes != null && !bestTimesRecord.message && !bestTimesRecord.error && Object.keys(bestTimesRecord).length > 0;
  const mainMetrics = ['reach', 'views', 'interactions', 'engagementRate'];
  const metricOrder = (metric: ReportRecord) => normalizedKey(metric.name || metric.translationKey || metric.apiName);
  const primary = mainMetrics.map((key) => metrics.find((metric) => metricOrder(metric) === normalizedKey(key))).filter((item): item is ReportRecord => !!item);
  const secondary = metrics.filter((metric) => !primary.includes(metric));
  const [rankingBy, setRankingBy] = useState<'views' | 'interactions'>('views');
  const [showAllReels, setShowAllReels] = useState(false);
  const rankedReels = [...reels].filter((reel) => reel.values[rankingBy] != null).sort((a, b) => b.values[rankingBy] - a.values[rankingBy]);
  const rankingCount = numericValue(reelsWidget.mediaCount) ?? reels.length;
  const readDate = formatReportDate(followers.date);
  return <section className="performance-panel performance-mlabs-report">
    <div className="performance-mlabs-title"><div><span className="performance-kicker">RELATÓRIO OFICIAL</span><h3>Insights da mLabs</h3><p>Dados da conta conectada, organizados para leitura rápida.</p></div><strong className="performance-mlabs-account">@{report.handle}</strong></div>
    <div className="performance-mlabs-meta"><span>Última leitura: {when(readAt)} · {relativeAgo(readAt)}</span>{isStale(readAt) && <span className="performance-status stale">dados antigos</span>}<span>Período: {new Date(`${report.period.start}T12:00:00`).toLocaleDateString('pt-BR')} – {new Date(`${report.period.end}T12:00:00`).toLocaleDateString('pt-BR')}</span></div>
    <div className="performance-mlabs-overview">
      <article className="performance-mlabs-followers-hero"><div className="performance-mlabs-hero-icon"><Users size={19}/></div><span>Seguidores exatos</span><strong>{followers.value == null ? 'sem dado' : formatExact(followers.value)}</strong><small>{readDate ? `mLabs · até ${readDate}` : 'Valor informado no Analytics'}</small></article>
      {primary.map((item, index) => {
        const name = String(item.name || item.translationKey || `Métrica ${index + 1}`);
        const format = String(item.valueFormatType || '').toLowerCase();
        const isPercent = format.includes('percent') || /rate|percentage/i.test(name);
        const amount = numericValue(item.value);
        const value = amount == null ? metricText(item.value) : isPercent ? formatPercent(amount) : formatExact(amount);
        return <MetricCard key={name} label={readableKey(name)} value={value} detail={typeof item.effectiveWidgetPeriod === 'string' ? item.effectiveWidgetPeriod : undefined} featured/>
      })}
    </div>
    {metrics.length > 0 && <div className="performance-mlabs-secondary-metrics">{secondary.map((item, index) => {
      const name = String(item.name || item.translationKey || `Métrica ${index + 1}`);
      const amount = numericValue(item.value);
      const isPercent = String(item.valueFormatType || '').toLowerCase().includes('percent') || /rate|percentage/i.test(name);
      return <MetricCard key={`${name}-${index}`} label={readableKey(name)} value={amount == null ? metricText(item.value) : isPercent ? formatPercent(amount) : formatExact(amount)}/>;
    })}</div>}
    {!metrics.length && <div className="performance-empty">A mLabs não retornou métricas de resumo para este período.</div>}

    <section className="performance-mlabs-section">
      <div className="performance-mlabs-section-heading"><div><span className="performance-mlabs-section-icon"><TrendingUp size={17}/></span><div><h4>Seguidores e crescimento</h4><p>Contagem e evolução informadas pelo Analytics da mLabs.</p></div></div>{netGrowth != null && <span className={`performance-mlabs-growth ${netGrowth >= 0 ? 'positive' : 'negative'}`}>{netGrowth >= 0 ? <ArrowUp size={14}/> : <ArrowDown size={14}/>} {formatExact(Math.abs(netGrowth))} no histórico</span>}</div>
      <div className="performance-mlabs-growth-layout"><MlabsFollowersChart points={followers.series}/><div className="performance-mlabs-growth-stats">
        {newFollowers && <MetricCard label="Novos seguidores" value={formatExact(newFollowers.reduce((sum, point) => sum + point.value, 0))} detail={`Soma dos dias retornados${formatReportDate(newFollowers.at(-1)?.date) ? ` · até ${formatReportDate(newFollowers.at(-1)?.date)}` : ''}`}/>}
        {unfollowers && <MetricCard label="Deixaram de seguir" value={formatExact(unfollowers.reduce((sum, point) => sum + point.value, 0))} detail={`Soma dos dias retornados${formatReportDate(unfollowers.at(-1)?.date) ? ` · até ${formatReportDate(unfollowers.at(-1)?.date)}` : ''}`}/>}
        {!newFollowers && !unfollowers && <p className="performance-mlabs-chart-empty">Sem dados de novos seguidores neste período.</p>}
        {followerCoverage && <small className="performance-mlabs-data-coverage">Evolução disponível até {followerCoverage}.</small>}
      </div></div>
    </section>

    {bestReel && <section className="performance-mlabs-section"><div className="performance-mlabs-section-heading"><div><span className="performance-mlabs-section-icon"><Video size={17}/></span><div><h4>Melhor Reel do período</h4><p>Escolha da própria mLabs para @{report.handle}.</p></div></div></div><MlabsReelCard reel={bestReel} featured/></section>}

    <section className="performance-mlabs-section"><div className="performance-mlabs-section-heading performance-mlabs-ranking-heading"><div><span className="performance-mlabs-section-icon"><Eye size={17}/></span><div><h4>Top Reels</h4><p>{rankingCount ? `Base: ${rankingCount} Reels retornados pela mLabs neste período.` : 'Classificação dos Reels disponíveis no relatório.'}</p></div></div><div className="performance-mlabs-toggle" role="group" aria-label="Ordenar Reels"><button type="button" className={rankingBy === 'views' ? 'selected' : ''} onClick={() => setRankingBy('views')}>Visualizações</button><button type="button" className={rankingBy === 'interactions' ? 'selected' : ''} onClick={() => setRankingBy('interactions')}>Interações</button></div></div>
      {rankedReels.length ? <div className="performance-mlabs-ranking">{rankedReels.slice(0, showAllReels ? 20 : 5).map((reel, index) => <MlabsReelCard key={`${reel.href || reel.name}-${index}`} reel={reel} rank={index + 1}/>)}</div> : <p className="performance-mlabs-no-data">{unavailable.has('top-reels-widget') ? 'A mLabs não retornou os Reels deste período.' : 'sem Reels com esta métrica neste período.'}</p>}
      {rankedReels.length > 5 && <button type="button" className="performance-mlabs-show-more" onClick={() => setShowAllReels((value) => !value)}>{showAllReels ? 'Mostrar menos' : `Ver os ${Math.min(20, rankedReels.length)} Reels`}</button>}
    </section>

    <section className="performance-mlabs-section"><div className="performance-mlabs-section-heading"><div><span className="performance-mlabs-section-icon"><Users size={17}/></span><div><h4>Perfil do público</h4><p>Distribuição oficial disponibilizada para esta conta.</p></div></div></div><div className="performance-mlabs-demographics">
      <MlabsBreakdown title="Por gênero · seguidores" data={demographic.fans}/><MlabsBreakdown title="Faixa etária · seguidores" data={demographic.fansByAge}/><MlabsBreakdown title="Principais cidades" data={demographic.fansByCity}/><MlabsBreakdown title="Principais países" data={demographic.fansByCountry}/>
      {!['fans', 'fansByAge', 'fansByCity', 'fansByCountry'].some((key) => asList(demographic[key]).length > 0) && <p className="performance-mlabs-no-data">A mLabs não trouxe dados demográficos neste período.</p>}
    </div></section>

    <details className="performance-mlabs-secondary-sections"><summary>Outros Insights</summary><div>
      {(['top-stories-widget', 'top-posts-widget'] as const).map((key) => <article key={key}><h4>{key === 'top-stories-widget' ? 'Stories' : 'Publicações'}</h4><p>{report.widgets?.[key] && !unavailable.has(key) ? 'Dados recebidos pela mLabs; esta conta não trouxe itens para exibição neste período.' : unavailable.has(key) ? 'A mLabs não retornou esse conteúdo para o período selecionado.' : 'Sem dado neste período.'}</p></article>)}
      <article><h4>Melhores horários</h4><p>{bestTimesAvailable ? 'A mLabs retornou o relatório, mas o formato desta conta ainda não pôde ser apresentado como gráfico.' : 'A mLabs não disponibilizou melhores horários para esta conta/período.'}</p></article>
    </div></details>
  </section>;
}

async function api(path: string, body?: unknown) {
  const response = await fetch(`/api/${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    credentials: 'same-origin', cache: 'no-store',
    headers: body === undefined ? { Accept: 'application/json' } : { 'Content-Type': 'application/json', 'X-Wallace-App': '1' },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Não foi possível carregar o desempenho.');
  return data;
}

function FollowerHistoryChart({ captures, days }: { captures: Capture[]; days: 7 | 30 | 90 }) {
  const now = Date.now();
  const start = now - days * 24 * 60 * 60 * 1000;
  const points = captures
    .filter((capture) => capture.followers != null && Number.isFinite(Date.parse(capture.captured_at)) && Date.parse(capture.captured_at) >= start && Date.parse(capture.captured_at) <= now)
    .sort((a, b) => Date.parse(a.captured_at) - Date.parse(b.captured_at));
  if (points.length < 2) return <div className="performance-empty">sem histórico suficiente</div>;

  const width = 760, height = 250, left = 58, right = 18, top = 16, bottom = 36;
  const plotWidth = width - left - right, plotHeight = height - top - bottom;
  const values = points.map((point) => point.followers as number);
  const rawMin = Math.min(...values), rawMax = Math.max(...values);
  const padding = rawMin === rawMax ? Math.max(1, rawMax * 0.02) : (rawMax - rawMin) * 0.12;
  const min = Math.max(0, rawMin - padding), max = rawMax + padding;
  const x = (timestamp: number) => left + ((timestamp - start) / (now - start)) * plotWidth;
  const y = (value: number) => top + ((max - value) / Math.max(1, max - min)) * plotHeight;
  const polyline = points.map((point) => `${x(Date.parse(point.captured_at))},${y(point.followers as number)}`).join(' ');
  const ticks = [0, 1, 2, 3].map((index) => max - ((max - min) * index) / 3);
  const firstDate = new Date(start).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  const lastDate = new Date(now).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });

  return <div className="performance-chart-wrap">
    <svg className="performance-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Evolução de seguidores nos últimos ${days} dias`}>
      {ticks.map((value, index) => <g key={index}>
        <line x1={left} x2={width - right} y1={y(value)} y2={y(value)} className="performance-chart-grid"/>
        <text x={left - 9} y={y(value) + 4} textAnchor="end" className="performance-chart-label">{compact(Math.round(value))}</text>
      </g>)}
      <polyline points={polyline} className="performance-chart-line"/>
      {points.map((point) => <circle key={point.id ?? point.captured_at} cx={x(Date.parse(point.captured_at))} cy={y(point.followers as number)} r="4" className="performance-chart-point">
        <title>{`${when(point.captured_at)} · ${compact(point.followers)} seguidores`}</title>
      </circle>)}
      <text x={left} y={height - 8} className="performance-chart-label">{firstDate}</text>
      <text x={width - right} y={height - 8} textAnchor="end" className="performance-chart-label">{lastDate}</text>
    </svg>
  </div>;
}

export default function Performance() {
  const [data, setData] = useState<DashboardState>({ profiles: [], topReels: [], totalProfiles: 0, syncedProfiles: 0 });
  const [batch, setBatch] = useState<Batch | null>(null);
  const [filter, setFilter] = useState('');
  const [historyByProfile, setHistoryByProfile] = useState<Record<string, Capture[]>>({});
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [selectedProfileId, setSelectedProfileId] = useState('');
  const [historyDays, setHistoryDays] = useState<7 | 30 | 90>(30);
  const [reportStartDate, setReportStartDate] = useState(defaultReportStart);
  const [reportEndDate, setReportEndDate] = useState(defaultReportEnd);
  const [reportSyncing, setReportSyncing] = useState(false);
  const [reportError, setReportError] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const ackTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const loadedHistory = useRef(new Set<string>());
  const historyInFlight = useRef(new Set<string>());
  const [, setClock] = useState(Date.now());

  const refresh = async () => {
    try {
      const next = await api('performance/state') as DashboardState;
      setData(next);
      setHistoryByProfile(Object.fromEntries(next.profiles.map((profile) => [profile.id, profile.history || []])));
      loadedHistory.current.clear();
      setSelectedProfileId((current) => next.profiles.some((profile) => profile.id === current) ? current : next.profiles[0]?.id || '');
      setError('');
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void refresh();
    const onMessage = (event: MessageEvent) => {
      if (event.source !== window || event.origin !== window.location.origin) return;
      const message = event.data;
      if (message?.source !== 'wallace-instagram-extension') return;
      const current = message.batch as Record<string, unknown> | null;
      if (message.type === 'sync') {
        if (current?.mode === 'performance') {
          setBatch({
            requestId: String(message.requestId || ''), mode: 'performance', status: String(current.status || 'idle'),
            total: Number(current.total || 0), index: Number(current.index || 0),
            handle: String(current.currentHandle || ''), completed: Array.isArray(current.results) ? current.results.length : 0,
            message: 'Sincronização recuperada da extensão.'
          });
        }
        return;
      }
      if (message.type === 'start_ack') {
        if (ackTimer.current) clearTimeout(ackTimer.current);
        if (!message.ok) setBatch((old) => old && old.requestId === message.requestId ? { ...old, status: 'error', message: message.error || 'A extensão não conseguiu iniciar.' } : old);
        else setBatch((old) => old && old.requestId === message.requestId ? { ...old, status: 'running', message: 'A extensão abriu o Instagram e começou a leitura.' } : old);
        return;
      }
      setBatch((old) => {
        if (!old || old.requestId !== message.requestId) return old;
        if (message.type === 'started') return { ...old, status: 'running', handle: String(current?.currentHandle || ''), total: Number(current?.total || old.total), message: String(message.message || 'Iniciando leitura…') };
        if (message.type === 'progress') return { ...old, status: 'running', index: Number(message.index || current?.index || old.index || 0), handle: String(current?.currentHandle || ''), total: Number(current?.total || old.total), completed: Array.isArray(current?.results) ? current.results.length : old.completed, message: String(message.message || 'Lendo próximo perfil…') };
        if (message.type === 'profile') return { ...old, status: 'running', index: Number(message.index || old.index || 0), handle: String(message.profile?.handle || old.handle), completed: Array.isArray(current?.results) ? current.results.length : (old.completed || 0) + 1, message: String(message.message || `Dados de @${message.profile?.handle || ''} salvos.`) };
        if (message.type === 'paused') return { ...old, status: 'paused', handle: String(message.profile?.handle || current?.currentHandle || old.handle), message: String(message.message || 'Resolva a verificação do Instagram e retome.') };
        if (message.type === 'complete') return { ...old, status: 'complete', completed: Number(current?.total || old.total), index: Number(current?.total || old.total), handle: '', message: String(message.message || 'Sincronização concluída.') };
        if (message.type === 'cancelled') return { ...old, status: 'cancelled', handle: '', message: String(message.message || 'Sincronização parada.') };
        if (message.type === 'error') return { ...old, status: 'error', message: String(message.message || 'A extensão encontrou uma falha.') };
        return old;
      });
      if (message.type === 'profile' || message.type === 'complete' || message.type === 'paused') void refresh();
    };
    window.addEventListener('message', onMessage);
    window.postMessage({ source: 'wallace-studio-app', type: 'GET_METRICS_STATUS' }, window.location.origin);
    return () => {
      window.removeEventListener('message', onMessage);
      if (ackTimer.current) clearTimeout(ackTimer.current);
    };
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const selectedProfile = data.profiles.find((profile) => profile.id === selectedProfileId) || data.profiles[0] || null;
  const selectedMlabsReport = selectedProfile?.mlabsReport || null;

  useEffect(() => {
    if (!selectedProfile?.historyHasMore || selectedProfile.historyCursor == null) return;
    const profileId = selectedProfile.id;
    if (loadedHistory.current.has(profileId) || historyInFlight.current.has(profileId)) return;
    let cancelled = false;
    historyInFlight.current.add(profileId);
    setHistoryLoading(true);
    setHistoryError('');
    const loadPages = async () => {
      let cursor: HistoryCursor | null = selectedProfile.historyCursor;
      let hasMore = true;
      while (hasMore && cursor != null && !cancelled) {
        const query = new URLSearchParams({ history_profile_id: profileId, history_cursor_at: cursor.capturedAt, history_cursor_id: String(cursor.id), history_limit: '30' });
        const result = await api(`performance/state?${query.toString()}`) as { historyPage?: HistoryPage };
        const page = result.historyPage;
        if (!page || page.profileId !== profileId) throw new Error('O Studio não retornou a página de histórico esperada.');
        setHistoryByProfile((current) => {
          const combined = new Map((current[profileId] || []).map((item) => [item.id, item]));
          for (const item of page.items) combined.set(item.id, item);
          return { ...current, [profileId]: Array.from(combined.values()) };
        });
        cursor = page.nextCursor;
        hasMore = page.hasMore;
      }
      if (!cancelled) loadedHistory.current.add(profileId);
    };
    void loadPages().catch((failure) => { if (!cancelled) setHistoryError((failure as Error).message); }).finally(() => {
      historyInFlight.current.delete(profileId);
      if (!cancelled) setHistoryLoading(false);
    });
    return () => { cancelled = true; historyInFlight.current.delete(profileId); setHistoryLoading(false); };
  }, [data.profiles, selectedProfileId]);

  const active = !!batch && ['starting', 'running', 'paused'].includes(batch.status);
  const visible = useMemo(() => data.profiles.filter((profile) =>
    `${profile.handle} ${profile.name}`.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase())
  ), [data.profiles, filter]);
  const totals = useMemo(() => {
    const captured = data.profiles.filter((profile) => profile.latest?.status === 'ok');
    const viewValues = captured.map((profile) => profile.latest?.total_views).filter((value): value is number => value != null);
    const followerValues = captured.map((profile) => profile.latest?.followers).filter((value): value is number => value != null);
    const deltaValues = captured.flatMap((profile) => profile.latest?.followers != null && profile.previous?.followers != null
      ? [profile.latest.followers - profile.previous.followers] : []);
    const latestViews = viewValues.length ? viewValues.reduce((sum, value) => sum + value, 0) : null;
    const followerCount = followerValues.length ? followerValues.reduce((sum, value) => sum + value, 0) : null;
    const deltas = deltaValues.length ? deltaValues.reduce((sum, value) => sum + value, 0) : null;
    return { captured: captured.length, latestViews, followerCount, deltas };
  }, [data.profiles]);

  const selectedHistory = selectedProfile ? historyByProfile[selectedProfile.id] || selectedProfile.history || [] : [];
  const selectedReelViews = selectedProfile?.reels.map((reel) => reel.views).filter((value): value is number => value != null) || [];
  const selectedInteractionValues = selectedProfile?.reels.flatMap((reel) => reel.likes != null && reel.comments != null ? [reel.likes + reel.comments] : []) || [];
  const selectedViews = selectedReelViews.length ? selectedReelViews.reduce((sum, value) => sum + value, 0) : null;
  const selectedInteractions = selectedInteractionValues.length ? selectedInteractionValues.reduce((sum, value) => sum + value, 0) : null;

  const start = (retryOnly = false) => {
    const allProfiles = data.profiles.filter((profile) => !profile.archived && /^[a-z0-9._]{1,30}$/i.test(profileKey(profile.handle)));
    const profiles = retryOnly ? allProfiles.filter((profile) => profile.latest?.status !== 'ok') : allProfiles;
    if (!profiles.length) {
      setError(retryOnly ? 'Não há perfis pendentes ou com falha.' : 'Nenhum perfil ativo com @ válido foi encontrado.');
      return;
    }
    const requestId = crypto.randomUUID();
    setError('');
    setBatch({ requestId, mode: 'performance', status: 'starting', index: 0, total: profiles.length, handle: '', completed: 0, message: 'Conectando à extensão…' });
    window.postMessage({
      source: 'wallace-studio-app', type: 'START_METRICS', requestId, mode: 'performance',
      profiles: profiles.map((profile) => ({ id: profile.id, handle: profile.handle }))
    }, window.location.origin);
    ackTimer.current = setTimeout(() => {
      setBatch((old) => old?.requestId === requestId && old.status === 'starting'
        ? { ...old, status: 'error', message: 'Extensão não detectada. Recarregue a extensão Olho de Deus e o Studio.' }
        : old);
    }, 5000);
  };

  const sendControl = (type: 'CONTINUE_METRICS' | 'STOP_METRICS') => {
    if (!batch) return;
    if (type === 'CONTINUE_METRICS') setBatch((old) => old ? { ...old, status: 'running', message: 'Retomando a leitura…' } : old);
    if (type === 'STOP_METRICS') setBatch((old) => old ? { ...old, status: 'cancelled', message: 'Parando a sincronização…' } : old);
    window.postMessage({ source: 'wallace-studio-app', type, requestId: batch.requestId }, window.location.origin);
  };

  const syncMlabsReport = async () => {
    if (!selectedProfile) return;
    if (reportStartDate > reportEndDate) {
      setReportError('A data inicial precisa ser anterior à data final.');
      return;
    }
    setReportError('');
    setReportSyncing(true);
    try {
      await api('performance/capture', {
        mode: 'mlabs', profileId: selectedProfile.id,
        startDate: reportStartDate, endDate: reportEndDate,
      });
      await refresh();
    } catch (failure) {
      setReportError((failure as Error).message);
    } finally {
      setReportSyncing(false);
    }
  };

  const progress = batch?.total ? Math.min(100, Math.round(((batch.completed || 0) / batch.total) * 100)) : 0;

  return <div className="performance-page">
    {error && <div className="performance-notice" role="alert"><AlertCircle size={18}/><span>{error}</span><button onClick={() => setError('')} aria-label="Fechar aviso">×</button></div>}
    <section className="performance-sync-card">
      <div className="performance-sync-copy">
        <span className="performance-kicker"><Activity size={15}/> LEITURA PELO INSTAGRAM</span>
        <h2>Acompanhe seus perfis juntos.</h2>
        <p>O Studio envia todos os perfis ativos à extensão. Ela lê um por vez e grava um histórico de seguidores e visualizações públicas dos Reels.</p>
      </div>
      <div className="performance-sync-actions">
        <button className="button primary" onClick={() => start(false)} disabled={active || loading || !data.totalProfiles}>
          {active ? <LoaderCircle size={16} className="spin"/> : <RefreshCw size={16}/>} Sincronizar todos
        </button>
        {batch?.status === 'paused' && <button className="button secondary" onClick={() => sendControl('CONTINUE_METRICS')}>Continuar</button>}
        {active && batch?.status !== 'paused' && <button className="button secondary" onClick={() => sendControl('STOP_METRICS')}><Square size={14}/> Parar</button>}
        {!!data.totalProfiles && <button className="performance-link-button" onClick={() => start(true)} disabled={active}>{data.totalProfiles - data.syncedProfiles} pendentes / com falha</button>}
      </div>
      {active && <div className="performance-progress" role="status">
        <div className="performance-progress-label"><strong>{batch?.status === 'paused' ? 'Aguardando verificação' : `Perfil ${Math.min((batch?.completed || 0) + 1, batch?.total || 1)} de ${batch?.total || data.totalProfiles}`}</strong><span>{batch?.handle ? `@${batch.handle}` : 'Preparando fila'}</span></div>
        <div className="performance-progress-track"><span style={{ width: `${progress}%` }}/></div>
        <small>{batch?.message}</small>
      </div>}
      {!active && batch && <div className={`performance-sync-result ${batch.status}`} role="status"><span>{batch.message}</span>{batch.status === 'error' && <button className="text-button" onClick={() => start(false)}>Tentar novamente</button>}</div>}
    </section>

    <div className="performance-summary-grid">
      <article className="performance-stat"><span><Users size={16}/> Perfis com dados</span><strong>{totals.captured}<small> / {data.totalProfiles}</small></strong><small>Contas lidas pela extensão</small></article>
      <article className="performance-stat"><span><Users size={16}/> Seguidores somados</span><strong>{compact(totals.followerCount)}</strong><small>Variação acumulada: {totals.deltas == null ? 'sem histórico suficiente' : `${totals.deltas > 0 ? '+' : ''}${compact(totals.deltas)}`}</small></article>
      <article className="performance-stat"><span><Eye size={16}/> Visualizações lidas</span><strong>{compact(totals.latestViews)}</strong><small>Soma dos Reels capturados na última leitura</small></article>
      <article className="performance-stat"><span><Video size={16}/> Reels monitorados</span><strong>{totals.captured ? compact(data.profiles.reduce((sum, profile) => sum + (profile.reels?.length || 0), 0)) : '—'}</strong><small>Até 30 por perfil em cada sincronização</small></article>
    </div>

    <section className="performance-panel performance-history-panel">
      <div className="performance-panel-head performance-history-head">
        <div><h3>Evolução de seguidores</h3><p>Histórico local por perfil, usando somente snapshots já gravados no Studio.</p></div>
        {data.profiles.length > 0 && <label className="performance-profile-select"><span>Perfil</span><select value={selectedProfile?.id || ''} onChange={(event) => { setHistoryError(''); setSelectedProfileId(event.target.value); }} aria-label="Perfil do histórico">
          {data.profiles.map((profile) => <option value={profile.id} key={profile.id}>@{profile.handle}</option>)}
        </select></label>}
      </div>
      <div className="performance-history-toolbar">
        <p className="performance-last-read">{selectedProfile?.latest ? <>Última leitura: {when(selectedProfile.latest.captured_at)} · {relativeAgo(selectedProfile.latest.captured_at)}</> : 'nunca lida'}
          {selectedProfile?.latest && isStale(selectedProfile.latest.captured_at) && <span className="performance-status stale">dados antigos</span>}
        </p>
        <div className="performance-period-switch" role="group" aria-label="Período do histórico">
          {([7, 30, 90] as const).map((days) => <button type="button" className={historyDays === days ? 'selected' : ''} onClick={() => setHistoryDays(days)} key={days}>{days} dias</button>)}
        </div>
      </div>
      {historyLoading && <p className="performance-history-loading"><LoaderCircle size={14} className="spin"/> Carregando páginas do histórico…</p>}
      {historyError && <p className="performance-history-error" role="status">{historyError}</p>}
      {selectedProfile ? <FollowerHistoryChart captures={selectedHistory} days={historyDays}/> : <div className="performance-empty">Nenhum perfil ativo para mostrar.</div>}
      {selectedProfile && <div className="performance-account-results">
        <article><span>Views dos Reels visíveis</span><strong>{compact(selectedViews)}</strong><small>Leitura mais recente de @{selectedProfile.handle}</small></article>
        <article><span>Interações capturadas</span><strong>{compact(selectedInteractions)}</strong><small>Curtidas + comentários visíveis nos Reels completos</small></article>
        <article><span>Taxa de engajamento</span><strong className="performance-no-data">sem dado</strong><small>sem dado (faltam compartilhamentos)</small></article>
      </div>}
    </section>

    {data.mlabsAnalyticsAvailable && <section className="performance-panel performance-mlabs-sync-panel">
      <div className="performance-panel-head"><div><h3>Relatório da mLabs</h3><p>Selecione um perfil do Studio e busque os Insights oficiais da conta conectada.</p></div></div>
      <div className="performance-mlabs-sync">
        <label className="performance-mlabs-profile"><span>Perfil do Studio</span><select value={selectedProfile?.id || ''} onChange={(event) => { setReportError(''); setSelectedProfileId(event.target.value); }} aria-label="Perfil para o relatório mLabs" disabled={!data.profiles.length}>
          {data.profiles.map((profile) => <option value={profile.id} key={profile.id}>@{profile.handle}</option>)}
        </select></label>
        <label><span>De</span><input type="date" value={reportStartDate} max={reportEndDate} onChange={(event) => setReportStartDate(event.target.value)}/></label>
        <label><span>Até</span><input type="date" value={reportEndDate} min={reportStartDate} onChange={(event) => setReportEndDate(event.target.value)}/></label>
        <button className="button primary" onClick={() => void syncMlabsReport()} disabled={!selectedProfile || reportSyncing || loading}>
          {reportSyncing ? <LoaderCircle size={15} className="spin"/> : <RefreshCw size={15}/>} {reportSyncing ? 'Lendo mLabs…' : 'Buscar Insights'}
        </button>
      </div>
      <p className="performance-mlabs-source-note">A sincronização usa a sessão mLabs salva para este perfil. Os dados ficam no computador e só são atualizados quando você clicar.</p>
      {reportError && <p className="performance-mlabs-error" role="alert">{reportError}</p>}
    </section>}
    {data.mlabsAnalyticsAvailable && selectedMlabsReport && <MlabsReportPanel report={selectedMlabsReport} reportAt={selectedProfile?.mlabsReportAt}/>}

    <section className="performance-panel">
      <div className="performance-panel-head">
        <div><h3>Todos os perfis</h3><p>{data.totalProfiles} perfis ativos do Editor, sem cadastro manual.</p></div>
        <label className="performance-search"><Search size={16}/><input value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Buscar perfil" aria-label="Buscar perfil"/></label>
      </div>
      {loading ? <div className="performance-empty"><LoaderCircle className="spin"/> Carregando perfis…</div> : visible.length ? <div className="performance-table-wrap">
        <table className="performance-table"><thead><tr><th>Perfil</th><th>Seguidores</th><th>Variação</th><th>Views lidos</th><th>Última leitura</th><th>Status</th></tr></thead>
          <tbody>{visible.map((profile) => {
            const delta = profile.latest?.followers != null && profile.previous?.followers != null ? profile.latest.followers - profile.previous.followers : null;
            const profileViews = profile.reels?.filter((reel) => reel.views != null).map((reel) => reel.views as number) || [];
            const latest = profile.latest;
            const stale = isStale(latest?.captured_at);
            const profileState = !latest ? 'never' : stale ? 'stale' : latest.status === 'ok' ? 'ok' : latest.status;
            const profileStatus = !latest ? 'nunca lida' : stale ? 'dados antigos' : latest.status === 'ok' ? 'Leitura recente' : latest.status === 'missing' ? 'Sem dados visíveis' : latest.status === 'needs_attention' ? 'Verificação' : 'Pendente';
            const shownViews = profileViews.length ? profileViews.reduce((sum, value) => sum + value, 0) : latest?.total_views;
            return <tr key={profile.id}>
              <td><strong>{profile.name}</strong><small>@{profile.handle}</small></td>
              <td>{compact(profile.latest?.followers)}</td>
              <td className={delta == null ? '' : delta >= 0 ? 'positive' : 'negative'}>{delta == null ? '—' : <>{delta >= 0 ? <ArrowUp size={13}/> : <ArrowDown size={13}/>} {compact(Math.abs(delta))}</>}</td>
              <td>{compact(shownViews)}</td>
              <td><span className="performance-date"><Clock3 size={13}/>{latest ? `Última leitura: ${when(latest.captured_at)} · ${relativeAgo(latest.captured_at)}` : 'nunca lida'}</span></td>
              <td><span className={`performance-status ${profileState}`}>{profileStatus}</span></td>
            </tr>;
          })}</tbody>
        </table>
      </div> : <div className="performance-empty">Nenhum perfil corresponde à busca.</div>}
    </section>

    <section className="performance-panel">
      <div className="performance-panel-head"><div><h3>Reels com mais visualizações</h3><p>Comparação dos Reels públicos capturados na leitura mais recente de cada perfil.</p><p className="performance-sample-note">Base: até 30 Reels visíveis por leitura. As contas podem ter amostras diferentes, então o ranking não é totalmente comparável.</p></div></div>
      {data.topReels.length ? <div className="performance-reel-grid">{data.topReels.slice(0, 12).map((reel) => <article className="performance-reel" key={`${reel.handle}-${reel.shortcode}`}>
        <div className="performance-reel-icon"><Video size={18}/></div>
        <div className="performance-reel-main"><strong>@{reel.handle}</strong><p>{reel.caption || 'Reel sem legenda visível'}</p><div className="performance-reel-metrics"><span><Eye size={13}/>{compact(reel.views)}</span><span><Heart size={13}/>{compact(reel.likes)}</span><span><MessageCircle size={13}/>{compact(reel.comments)}</span></div></div>
        <a href={`https://www.instagram.com/reel/${encodeURIComponent(reel.shortcode)}/`} target="_blank" rel="noreferrer" aria-label={`Abrir Reel de ${reel.handle}`}>Abrir</a>
      </article>)}</div> : <div className="performance-empty"><Video size={19}/> Os Reels aparecem aqui após sincronizar os perfis.</div>}
    </section>

    <p className="performance-footnote">A leitura usa somente dados já visíveis e gravados pela extensão. Compartilhamentos não são capturados, então a taxa de engajamento permanece sem dado. Perfis privados, bloqueios ou verificações podem ficar sem leitura.</p>
  </div>;
}
