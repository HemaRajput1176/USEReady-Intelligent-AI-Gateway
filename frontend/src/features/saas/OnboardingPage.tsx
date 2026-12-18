import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  BarChart3,
  BookOpen,
  Box,
  CheckCircle2,
  ChevronRight,
  Circle,
  Copy,
  FileText,
  Headphones,
  KeyRound,
  Lightbulb,
  Mail,
  MessageSquare,
  Play,
  PlayCircle,
  RefreshCw,
  Rocket,
  Terminal,
  Trophy,
  Wrench,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { useSaasSession } from '@/hooks/useSaasSession';
import { saasService } from '@/services/saasService';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Request failed.';
}

const JOURNEY_STEPS = [
  {
    key: 'setup',
    title: 'Setup Environment',
    description: 'Install tools and clone repository',
  },
  {
    key: 'api_access',
    title: 'Get API Access',
    description: 'Configure credentials and access tokens',
  },
  {
    key: 'examples',
    title: 'Explore Examples',
    description: 'Run sample requests and see results',
  },
  {
    key: 'build',
    title: 'Build Your Project',
    description: 'Integrate and deploy your solution',
  },
  {
    key: 'live',
    title: 'Go Live',
    description: 'Launch and scale your application',
  },
];

export function OnboardingPage() {
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const [keyName, setKeyName] = useState('onboarding-quickstart');
  const [createdKeyOnce, setCreatedKeyOnce] = useState<string | null>(null);
  const [snippetTab, setSnippetTab] = useState<'curl' | 'python' | 'ts'>('curl');
  const [activePanel, setActivePanel] = useState<'none' | 'quickstart' | 'examples'>('none');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const statusQuery = useQuery({
    queryKey: ['saas', 'onboarding-status', user?.id, activeOrg?.id],
    queryFn: () => saasService.getOnboardingStatus(),
    enabled: Boolean(user),
    retry: false,
  });

  if (!user) {
    return (
      <Card>
        <CardContent className="space-y-3 py-10 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Register or sign in to resume your developer onboarding checklist.
          </p>
          <div className="flex justify-center gap-2">
            <Link to="/account">
              <Button size="sm">Register / Sign In</Button>
            </Link>
            <Link to="/verify-email">
              <Button size="sm" variant="outline">
                Verify Email
              </Button>
            </Link>
          </div>
        </CardContent>
      </Card>
    );
  }

  const data = statusQuery.data;
  const totalSteps = 5;
  const backendCompleted = data?.completed_steps ?? 0;
  const backendTotal = data?.total_steps ?? 0;
  const completedCount =
    backendTotal > 0
      ? Math.min(totalSteps, Math.max(1, Math.round((backendCompleted / backendTotal) * totalSteps)))
      : 1;
  const pct = Math.round((completedCount / totalSteps) * 100);

  const gatewayBase = window.location.origin;
  const sampleKey = createdKeyOnce ?? 'ugw_<YOUR_TENANT_API_KEY>';

  const snippets: Record<'curl' | 'python' | 'ts', string> = {
    curl: `curl -X POST "${gatewayBase}/v1/chat/completions" \\
  -H "Authorization: Bearer ${sampleKey}" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "qwen2.5:0.5b",
    "messages": [{"role": "user", "content": "Say hello from USEReady Gateway"}],
    "max_tokens": 32
  }'`,
    python: `from openai import OpenAI

client = OpenAI(
    base_url="${gatewayBase}/v1",
    api_key="${sampleKey}",
)
resp = client.chat.completions.create(
    model="qwen2.5:0.5b",
    messages=[{"role": "user", "content": "Say hello from USEReady Gateway"}],
    max_tokens=32,
)
print(resp.choices[0].message.content)`,
    ts: `const res = await fetch("${gatewayBase}/v1/chat/completions", {
  method: "POST",
  headers: {
    "Authorization": "Bearer ${sampleKey}",
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    model: "qwen2.5:0.5b",
    messages: [{ role: "user", content: "Say hello from USEReady Gateway" }],
    max_tokens: 32,
  }),
});
console.log(await res.json());`,
  };

  async function handleCreateQuickstartKey() {
    if (!activeOrg) return;
    setBusy(true);
    setFeedback(null);
    try {
      const res = await saasService.createOrgApiKey(activeOrg.id, {
        name: keyName.trim() || 'onboarding-quickstart',
        role: 'gateway',
      });
      setCreatedKeyOnce(res.api_key);
      setFeedback({
        tone: 'success',
        text: 'Tenant API key created. Copy it now — it will not be shown again.',
      });
      await queryClient.invalidateQueries({ queryKey: ['saas', 'onboarding-status'] });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  async function handleCopy(text: string, label: string) {
    try {
      await navigator.clipboard.writeText(text);
      setFeedback({ tone: 'success', text: `${label} copied to clipboard.` });
    } catch {
      setFeedback({ tone: 'error', text: 'Clipboard copy failed.' });
    }
  }

  const ringRadius = 42;
  const ringCircumference = 2 * Math.PI * ringRadius;
  const ringOffset = ringCircumference - (pct / 100) * ringCircumference;

  return (
    <div className="space-y-5 pb-4">
      {/* Top Hero Banner — Clean, minimal industry-standard SaaS header */}
      <div className="rounded-2xl border border-emerald-200/80 bg-gradient-to-r from-emerald-50/70 via-white to-emerald-50/40 px-6 py-5 shadow-sm">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div className="flex items-start gap-4">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700">
              <Rocket className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight text-slate-900">
                Developer Onboarding
              </h1>
              <p className="mt-1 max-w-2xl text-xs leading-relaxed text-slate-600">
                Get started with USEReady in just a few simple steps. Set up your environment,
                explore our APIs, and start building with the power of our LLM Gateway.
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Link
              to="/playground"
              className="inline-flex items-center rounded-lg border border-emerald-200 bg-white px-3 py-1.5 text-xs font-medium text-emerald-800 shadow-xs transition-colors hover:bg-emerald-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-600"
            >
              Open Playground →
            </Link>
          </div>
        </div>
      </div>

      {feedback && (
        <div
          className={`flex items-center justify-between rounded-xl border px-4 py-2.5 text-xs ${
            feedback.tone === 'success'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
              : 'border-rose-200 bg-rose-50 text-rose-900'
          }`}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="ml-4 font-medium underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Main 2-Column Grid */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Column */}
        <div className="space-y-5 lg:col-span-8">
          {/* Your Onboarding Journey */}
          <Card className="border-slate-200/90 shadow-sm">
            <CardContent className="p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <Play className="mt-0.5 h-4 w-4 fill-emerald-700 text-emerald-700" />
                  <div>
                    <h2 className="text-sm font-semibold text-slate-900">
                      Your Onboarding Journey
                    </h2>
                    <p className="text-xs text-slate-500">
                      Follow these steps to set up your developer environment and start using
                      USEReady.
                    </p>
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => statusQuery.refetch()}
                  disabled={statusQuery.isFetching}
                  title="Refresh onboarding status"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${statusQuery.isFetching ? 'animate-spin' : ''}`}
                  />
                </Button>
              </div>

              {/* 5-Step Horizontal Stepper */}
              <div className="relative mt-6 grid grid-cols-2 gap-4 sm:grid-cols-5">
                <div className="pointer-events-none absolute top-4 right-8 left-8 hidden h-px bg-slate-200 sm:block" />
                {JOURNEY_STEPS.map((step, idx) => {
                  const done = idx < completedCount;
                  const isActive = idx === completedCount;
                  return (
                    <button
                      key={step.key}
                      type="button"
                      onClick={() =>
                        setActivePanel(
                          idx === 1 ? 'quickstart' : idx === 2 ? 'examples' : 'quickstart',
                        )
                      }
                      className="group relative z-10 flex flex-col items-center rounded-lg p-1 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-600"
                    >
                      <div
                        className={`flex h-8 w-8 items-center justify-center rounded-full text-xs font-semibold transition-all ${
                          done
                            ? 'bg-emerald-700 text-white shadow-sm'
                            : isActive
                              ? 'border-2 border-emerald-700 bg-emerald-50 text-emerald-800 ring-4 ring-emerald-100'
                              : 'border border-slate-300 bg-white text-slate-500 group-hover:border-emerald-500 group-hover:text-emerald-700'
                        }`}
                      >
                        {done ? <CheckCircle2 className="h-4 w-4" /> : idx + 1}
                      </div>
                      <p
                        className={`mt-2 text-xs font-semibold ${
                          done || isActive ? 'text-slate-900' : 'text-slate-600'
                        }`}
                      >
                        {step.title}
                      </p>
                      <p className="mt-0.5 text-[11px] leading-snug text-slate-500">
                        {step.description}
                      </p>
                    </button>
                  );
                })}
              </div>

              {/* Progress Bar */}
              <div className="mt-6 flex items-center gap-4">
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-emerald-700 transition-all duration-300"
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <span className="shrink-0 text-xs font-medium text-slate-600">
                  {completedCount} / {totalSteps} steps completed
                </span>
              </div>
            </CardContent>
          </Card>

          {/* Expandable Interactive Quickstart / Code Examples Panel */}
          {activePanel !== 'none' && (
            <Card className="border-emerald-200 bg-emerald-50/20 shadow-sm">
              <CardContent className="space-y-4 p-5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    {activePanel === 'quickstart' ? (
                      <KeyRound className="h-4 w-4 text-emerald-700" />
                    ) : (
                      <Terminal className="h-4 w-4 text-emerald-700" />
                    )}
                    <h3 className="text-sm font-semibold text-slate-900">
                      {activePanel === 'quickstart'
                        ? 'Quick Start: Create Tenant API Key'
                        : 'Code Examples (OpenAI-Compatible)'}
                    </h3>
                  </div>
                  <Button size="sm" variant="ghost" onClick={() => setActivePanel('none')}>
                    Close
                  </Button>
                </div>

                {activePanel === 'quickstart' && (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        value={keyName}
                        onChange={(e) => setKeyName(e.target.value)}
                        placeholder="Key name (e.g. onboarding-quickstart)"
                        className="h-8 flex-1 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none"
                      />
                      <Button
                        size="sm"
                        onClick={handleCreateQuickstartKey}
                        disabled={busy || !activeOrg}
                      >
                        {busy ? 'Creating...' : 'Create API Key'}
                      </Button>
                    </div>
                    {createdKeyOnce && (
                      <div className="flex items-center justify-between rounded-lg border border-emerald-300 bg-white px-3 py-2">
                        <code className="text-xs font-mono text-emerald-900 break-all">
                          {createdKeyOnce}
                        </code>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => handleCopy(createdKeyOnce, 'API key')}
                        >
                          <Copy className="mr-1 h-3.5 w-3.5" /> Copy
                        </Button>
                      </div>
                    )}
                  </div>
                )}

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <div className="flex gap-1.5">
                      {(['curl', 'python', 'ts'] as const).map((tab) => (
                        <button
                          key={tab}
                          type="button"
                          onClick={() => setSnippetTab(tab)}
                          className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                            snippetTab === tab
                              ? 'bg-emerald-700 text-white'
                              : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-50'
                          }`}
                        >
                          {tab === 'curl' ? 'cURL' : tab === 'python' ? 'Python' : 'TypeScript'}
                        </button>
                      ))}
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => handleCopy(snippets[snippetTab], 'Code snippet')}
                    >
                      <Copy className="mr-1 h-3.5 w-3.5" /> Copy
                    </Button>
                  </div>
                  <pre className="overflow-x-auto rounded-lg bg-slate-900 p-3 text-[11px] leading-relaxed text-emerald-200">
                    <code>{snippets[snippetTab]}</code>
                  </pre>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Developer Resources */}
          <Card className="border-slate-200/90 shadow-sm">
            <CardContent className="p-5">
              <div className="flex items-start gap-2.5">
                <BookOpen className="mt-0.5 h-4 w-4 text-emerald-700" />
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">Developer Resources</h2>
                  <p className="text-xs text-slate-500">
                    Everything you need to start building with USEReady.
                  </p>
                </div>
              </div>

              <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <a
                  href="/api/docs"
                  target="_blank"
                  rel="noreferrer"
                  className="group flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3.5 transition-all hover:border-emerald-300 hover:shadow-sm"
                >
                  <div>
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                      <FileText className="h-4 w-4" />
                    </div>
                    <h3 className="mt-3 text-xs font-semibold text-slate-900">
                      API Documentation
                    </h3>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                      Explore our complete API reference
                    </p>
                  </div>
                  <div className="mt-3 flex items-center justify-between text-xs font-medium text-emerald-700">
                    <span>Read Docs →</span>
                    <ArrowRight className="h-3.5 w-3.5 text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:text-emerald-700" />
                  </div>
                </a>

                <button
                  type="button"
                  onClick={() =>
                    setActivePanel(activePanel === 'examples' ? 'none' : 'examples')
                  }
                  className="group flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3.5 text-left transition-all hover:border-emerald-300 hover:shadow-sm"
                >
                  <div>
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                      <Box className="h-4 w-4" />
                    </div>
                    <h3 className="mt-3 text-xs font-semibold text-slate-900">Code Examples</h3>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                      Ready-to-use examples in your favorite language
                    </p>
                  </div>
                  <div className="mt-3 flex items-center justify-between text-xs font-medium text-emerald-700">
                    <span>View Examples →</span>
                    <ArrowRight className="h-3.5 w-3.5 text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:text-emerald-700" />
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() =>
                    setActivePanel(activePanel === 'quickstart' ? 'none' : 'quickstart')
                  }
                  className="group flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3.5 text-left transition-all hover:border-emerald-300 hover:shadow-sm"
                >
                  <div>
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                      <PlayCircle className="h-4 w-4" />
                    </div>
                    <h3 className="mt-3 text-xs font-semibold text-slate-900">Quick Start Guide</h3>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                      Get up and running in 5 minutes
                    </p>
                  </div>
                  <div className="mt-3 flex items-center justify-between text-xs font-medium text-emerald-700">
                    <span>Start Guide →</span>
                    <ArrowRight className="h-3.5 w-3.5 text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:text-emerald-700" />
                  </div>
                </button>

                <Link
                  to="/playground"
                  className="group flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3.5 transition-all hover:border-emerald-300 hover:shadow-sm"
                >
                  <div>
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                      <Wrench className="h-4 w-4" />
                    </div>
                    <h3 className="mt-3 text-xs font-semibold text-slate-900">Developer Tools</h3>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                      Test, debug and monitor your integrations
                    </p>
                  </div>
                  <div className="mt-3 flex items-center justify-between text-xs font-medium text-emerald-700">
                    <span>Open Tools →</span>
                    <ArrowRight className="h-3.5 w-3.5 text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:text-emerald-700" />
                  </div>
                </Link>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Right Column */}
        <div className="space-y-5 lg:col-span-4">
          {/* Your Progress */}
          <Card className="border-slate-200/90 shadow-sm">
            <CardContent className="p-5">
              <div className="flex items-center gap-2">
                <BarChart3 className="h-4 w-4 text-emerald-700" />
                <h2 className="text-sm font-semibold text-slate-900">Your Progress</h2>
              </div>

              <div className="mt-4 flex items-center gap-5">
                {/* Circular Progress Ring */}
                <div className="relative flex h-24 w-24 shrink-0 items-center justify-center">
                  <svg className="h-24 w-24 -rotate-90" viewBox="0 0 100 100">
                    <circle
                      cx="50"
                      cy="50"
                      r={ringRadius}
                      fill="none"
                      stroke="#e2e8f0"
                      strokeWidth="8"
                    />
                    <circle
                      cx="50"
                      cy="50"
                      r={ringRadius}
                      fill="none"
                      stroke="#047857"
                      strokeWidth="8"
                      strokeLinecap="round"
                      strokeDasharray={ringCircumference}
                      strokeDashoffset={ringOffset}
                    />
                  </svg>
                  <div className="absolute inset-0 flex flex-col items-center justify-center">
                    <span className="text-lg font-bold text-slate-900">{pct}%</span>
                    <span className="text-[10px] text-slate-500">Completed</span>
                  </div>
                </div>

                {/* Checklist */}
                <div className="flex-1 space-y-2">
                  {[
                    'Account Setup',
                    'API Access',
                    'Explore Examples',
                    'Build Project',
                    'Go Live',
                  ].map((label, idx) => {
                    const done = idx < completedCount;
                    return (
                      <div key={label} className="flex items-center gap-2 text-xs">
                        {done ? (
                          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
                        ) : (
                          <Circle className="h-4 w-4 shrink-0 text-slate-300" />
                        )}
                        <span className={done ? 'font-medium text-slate-800' : 'text-slate-500'}>
                          {label}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Next Step Callout */}
              <div className="mt-5 flex items-center justify-between gap-3 rounded-xl border border-emerald-200/80 bg-emerald-50/70 p-3">
                <div className="flex items-start gap-2">
                  <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
                  <div>
                    <p className="text-xs font-semibold text-slate-900">Next Step</p>
                    <p className="text-[11px] leading-snug text-slate-600">
                      Explore our API documentation to make your first API request.
                    </p>
                  </div>
                </div>
                <a
                  href="/api/docs"
                  target="_blank"
                  rel="noreferrer"
                  className="shrink-0 rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-900"
                >
                  View Docs →
                </a>
              </div>
            </CardContent>
          </Card>

          {/* Need Help? */}
          <Card className="border-slate-200/90 shadow-sm">
            <CardContent className="p-5">
              <div className="flex items-start gap-2.5">
                <Headphones className="mt-0.5 h-4 w-4 text-emerald-700" />
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">Need Help?</h2>
                  <p className="text-xs text-slate-500">
                    Our developer support team is here to help.
                  </p>
                </div>
              </div>

              <div className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200/80 bg-white overflow-hidden">
                <a
                  href="mailto:developer@useready.com"
                  className="flex items-center justify-between px-3.5 py-3 transition-colors hover:bg-emerald-50/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-emerald-600"
                >
                  <div className="flex items-center gap-3">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                      <Mail className="h-4 w-4" />
                    </div>
                    <div>
                      <p className="text-xs font-semibold text-slate-900">
                        developer@useready.com
                      </p>
                      <p className="text-[11px] text-slate-500">Get help via email</p>
                    </div>
                  </div>
                  <ChevronRight className="h-4 w-4 text-slate-400" />
                </a>

                <a
                  href="/api/docs"
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center justify-between px-3.5 py-3 transition-colors hover:bg-emerald-50/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-emerald-600"
                >
                  <div className="flex items-center gap-3">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                      <BookOpen className="h-4 w-4" />
                    </div>
                    <div>
                      <p className="text-xs font-semibold text-slate-900">Documentation</p>
                      <p className="text-[11px] text-slate-500">Browse our docs</p>
                    </div>
                  </div>
                  <ChevronRight className="h-4 w-4 text-slate-400" />
                </a>

                <Link
                  to="/playground"
                  className="flex items-center justify-between px-3.5 py-3 transition-colors hover:bg-emerald-50/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-emerald-600"
                >
                  <div className="flex items-center gap-3">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                      <MessageSquare className="h-4 w-4" />
                    </div>
                    <div>
                      <p className="text-xs font-semibold text-slate-900">Join Community</p>
                      <p className="text-[11px] text-slate-500">Ask questions &amp; share ideas</p>
                    </div>
                  </div>
                  <ChevronRight className="h-4 w-4 text-slate-400" />
                </Link>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Bottom CTA Banner */}
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-emerald-200/80 bg-gradient-to-r from-emerald-50 via-white to-emerald-100/70 px-6 py-4 shadow-sm sm:flex-row sm:items-center">
        <div className="flex items-center gap-3.5">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-600">
            <Trophy className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-900">Start Building Today!</h3>
            <p className="text-xs text-slate-600">
              Join thousands of developers building intelligent applications with USEReady.
            </p>
          </div>
        </div>
        <Link
          to="/playground"
          className="inline-flex shrink-0 items-center justify-center rounded-xl bg-emerald-800 px-4 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-emerald-900"
        >
          Explore Playground →
        </Link>
      </div>
    </div>
  );
}
