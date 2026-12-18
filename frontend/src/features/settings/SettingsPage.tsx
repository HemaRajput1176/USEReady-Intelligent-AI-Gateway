import { RefreshCw, Server } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { useGatewayHealth } from '@/hooks/useGatewayHealth';
import { API_BASE_URL } from '@/services/apiClient';

export function SettingsPage() {
  const { data: health, isLoading, isError, refetch, isFetching } = useGatewayHealth();
  const apiBaseUrl = API_BASE_URL || 'Same-origin proxy (Nginx)';

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-gateway-text">System Settings</h1>
        <p className="mt-1 text-sm text-gateway-muted">
          Phase 1 environment diagnostics, backend connectivity, and platform configuration.
        </p>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Gateway API Connection"
            subtitle="Live probe to FastAPI GET /health endpoint"
            action={
              <Button
                variant="outline"
                size="sm"
                onClick={() => void refetch()}
                disabled={isFetching}
                icon={<RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />}
              >
                Re-test
              </Button>
            }
          />
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-gateway-border pb-2.5">
              <span className="text-gateway-muted">Configured Base URL</span>
              <code className="rounded bg-gateway-bg px-2 py-0.5 font-mono text-gateway-text">
                {apiBaseUrl}
              </code>
            </div>
            <div className="flex items-center justify-between border-b border-gateway-border pb-2.5">
              <span className="text-gateway-muted">Health Probe Status</span>
              {isLoading ? (
                <Badge tone="neutral">Checking...</Badge>
              ) : isError || !health ? (
                <Badge tone="warning" dot>
                  Unreachable
                </Badge>
              ) : (
                <Badge tone="success" dot>
                  {health.status}
                </Badge>
              )}
            </div>
            <div className="flex items-center justify-between border-b border-gateway-border pb-2.5">
              <span className="text-gateway-muted">Reported Phase</span>
              <span className="font-medium text-gateway-text">
                {health?.phase ?? 'Phase 1 Foundation (Frontend)'}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-gateway-muted">Last Checked</span>
              <span className="font-mono text-[11px] text-gateway-muted">
                {health?.timestamp ?? 'Awaiting backend response'}
              </span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Platform Architecture Scope"
            subtitle="Current implementation status for stakeholder review"
          />
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-start gap-3 rounded-lg border border-gateway-border bg-gateway-bg p-3">
              <Server className="mt-0.5 h-4 w-4 shrink-0 text-gateway-primary" />
              <div>
                <p className="font-semibold text-gateway-text">Zero-Paid-API Foundation</p>
                <p className="mt-1 leading-relaxed text-gateway-muted">
                  Configured for local Ollama execution and verified free-tier adapters (Groq,
                  Hugging Face, Google Gemini) with a $0.00 default paid spend cap.
                </p>
              </div>
            </div>
            <div className="flex items-center justify-between border-b border-gateway-border pb-2.5">
              <span className="text-gateway-muted">Zero-Paid-API Policy</span>
              <Badge tone="success" dot>
                {health?.policy?.zero_paid_api_policy === false ? 'Custom Budget' : 'Enforced ($0.00)'}
              </Badge>
            </div>
            <div className="flex items-center justify-between border-b border-gateway-border pb-2.5">
              <span className="text-gateway-muted">Unified Gateway Endpoint</span>
              <code className="rounded bg-gateway-bg px-2 py-0.5 font-mono text-[11px] text-gateway-text">
                POST /v1/chat/completions
              </code>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-gateway-muted">Configured Providers</span>
              <span className="font-medium text-gateway-text tabular-nums">
                {health?.policy
                  ? `${health.policy.configured_providers} / ${health.policy.total_supported_providers}`
                  : '0 / 4 (Awaiting API)'}
              </span>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
