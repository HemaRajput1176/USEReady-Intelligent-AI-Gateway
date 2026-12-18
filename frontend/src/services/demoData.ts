import type {
  KpiMetric,
  ProviderHealthSummaryItem,
  ProviderPerformanceItem,
  RecentRequestLog,
  RequestVolumePoint,
} from '@/types/gateway';

/**
 * Phase 1 Real-Data & Zero-Paid-API Baseline
 * No invented request counts, availability percentages, or paid API spend are displayed.
 * Empty datasets trigger honest empty states until Phase 2 persistence is active.
 */
export const INITIAL_KPIS: KpiMetric[] = [
  {
    id: 'total-requests',
    label: 'Total Requests',
    value: '0',
    unit: 'requests',
    timeframe: 'Persisted history',
    changeLabel: 'No persisted request records yet',
    trend: 'neutral',
    tone: 'neutral',
    dataOrigin: 'persisted',
    originLabel: 'Persisted Data',
  },
  {
    id: 'successful-requests',
    label: 'Successful Requests',
    value: '—',
    unit: 'rate',
    timeframe: 'Requires live inference',
    changeLabel: 'Awaiting Phase 2 execution pipeline',
    trend: 'neutral',
    tone: 'warning',
    dataOrigin: 'unavailable',
    originLabel: 'Unavailable',
  },
  {
    id: 'configured-providers',
    label: 'Local & Free Providers',
    value: '0 / 4',
    unit: 'configured',
    timeframe: 'Ollama, Groq, HF, Gemini',
    changeLabel: 'Zero-paid-API adapters in standby',
    trend: 'neutral',
    tone: 'neutral',
    dataOrigin: 'unconfigured',
    originLabel: 'Unconfigured',
  },
  {
    id: 'estimated-cost',
    label: 'Paid API Spend',
    value: '$0.00',
    unit: 'USD',
    timeframe: 'Cap: $0.00 / month',
    changeLabel: 'Zero-paid-API policy enforced',
    trend: 'neutral',
    tone: 'success',
    dataOrigin: 'live',
    originLabel: 'Live Policy',
  },
];

export const INITIAL_REQUEST_VOLUME: RequestVolumePoint[] = [];

export const INITIAL_PROVIDER_PERFORMANCE: ProviderPerformanceItem[] = [];

export const INITIAL_RECENT_REQUESTS: RecentRequestLog[] = [];

export const SUPPORTED_ZERO_PAID_PROVIDERS: ProviderHealthSummaryItem[] = [
  {
    id: 'ollama',
    name: 'Ollama',
    providerType: 'local',
    endpointHint: 'http://localhost:11434 (configurable)',
    authRequirement: 'No API key required',
    freeTierPolicy: 'Local execution ($0.00)',
    configState: 'Unconfigured',
    healthState: 'Unavailable',
  },
  {
    id: 'gemini',
    name: 'Google Gemini',
    providerType: 'hosted',
    endpointHint: 'generativelanguage.googleapis.com • Streaming',
    authRequirement: 'GEMINI_API_KEY via backend env',
    freeTierPolicy: 'Verified free tier ($0 AI Studio)',
    configState: 'Unconfigured',
    healthState: 'Unavailable',
  },
  {
    id: 'groq',
    name: 'Groq',
    providerType: 'hosted',
    endpointHint: 'api.groq.com • Streaming',
    authRequirement: 'GROQ_API_KEY via backend env',
    freeTierPolicy: 'Eligible free tier (quota verified)',
    configState: 'Unconfigured',
    healthState: 'Unavailable',
  },
  {
    id: 'huggingface',
    name: 'Hugging Face',
    providerType: 'hosted',
    endpointHint: 'router.huggingface.co ($0 free credits)',
    authRequirement: 'Requires pre-paid credits / PRO',
    freeTierPolicy: 'Blocked under Zero-Paid-API Policy',
    configState: 'Unconfigured',
    healthState: 'Unavailable',
  },
];
