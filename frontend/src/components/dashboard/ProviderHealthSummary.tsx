import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import type { ProviderHealthSummaryItem } from '@/types/gateway';

interface ProviderHealthSummaryProps {
  providers: ProviderHealthSummaryItem[];
}

function OllamaLogo() {
  return (
    <svg viewBox="0 0 32 32" className="h-7 w-7 text-gateway-text" fill="none" aria-hidden="true">
      <path
        d="M11 6c-1.5 0-2.5 1.4-2.2 3l.6 3.1C7.4 13.7 6 16.2 6 19c0 4.4 4.5 8 10 8s10-3.6 10-8c0-2.8-1.4-5.3-3.4-6.9l.6-3.1c.3-1.6-.7-3-2.2-3-1.2 0-2.2.8-2.6 2-.8-.2-1.6-.3-2.4-.3s-1.6.1-2.4.3C13.2 6.8 12.2 6 11 6Z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
      <circle cx="12.5" cy="17.5" r="1.25" fill="currentColor" />
      <circle cx="19.5" cy="17.5" r="1.25" fill="currentColor" />
      <path d="M14 21.5c1.2.8 2.8.8 4 0" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function GroqLogo() {
  return (
    <div className="flex h-7 w-7 items-center justify-center rounded-md bg-[#F55036]/10 text-[#F55036]">
      <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" aria-hidden="true">
        <path
          d="M12 3a9 9 0 1 0 8.5 12h-4.2a5 5 0 1 1-1.3-6.5l2.8-2.8A8.96 8.96 0 0 0 12 3Z"
          fill="currentColor"
        />
      </svg>
    </div>
  );
}

function ProviderLogo({ id }: { id: string }) {
  const slug = id.toLowerCase();
  if (slug.includes('ollama')) return <OllamaLogo />;
  if (slug.includes('groq')) return <GroqLogo />;
  return (
    <div className="flex h-7 w-7 items-center justify-center rounded-md bg-gateway-soft text-xs font-semibold text-gateway-primary">
      {id.slice(0, 2).toUpperCase()}
    </div>
  );
}

export function ProviderHealthSummary({ providers }: ProviderHealthSummaryProps) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        title="Supported Providers (Zero-Paid-API)"
        subtitle="Local and eligible free-tier adapter architecture"
        action={
          <Link
            to="/provider-health"
            className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-xs font-medium text-gateway-primary transition-colors hover:bg-gateway-soft/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
          >
            Health Monitor
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        }
      />
      <CardContent className="flex-1">
        {providers.length === 0 ? (
          <div className="rounded-xl border border-dashed border-gateway-border bg-gateway-bg/60 p-6 text-center text-xs text-gateway-muted">
            <p className="font-medium text-gateway-text">No workspace providers configured yet</p>
            <p className="mt-1">
              Add a local Ollama or eligible free-tier provider in{' '}
              <Link to="/saas/providers" className="font-medium text-gateway-primary underline">
                BYOK &amp; Providers
              </Link>
              .
            </p>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {providers.map((provider) => {
              const tone =
                provider.healthState === 'Available' || provider.healthState === 'Verified'
                  ? 'success'
                  : provider.healthState === 'Unavailable'
                    ? 'error'
                    : 'warning';
              return (
                <div
                  key={provider.id}
                  className="flex flex-col items-center justify-between rounded-xl border border-gateway-border bg-gateway-bg/50 p-4 text-center transition-colors hover:border-gateway-primary/30 hover:bg-gateway-soft/30"
                >
                  <ProviderLogo id={provider.id} />
                  <div className="mt-2.5">
                    <p className="text-xs font-semibold text-gateway-text">{provider.name}</p>
                    <p className="mt-0.5 text-[11px] text-gateway-muted">
                      {provider.providerType === 'local' ? 'Local · Free' : 'Free Tier'} · {provider.configState}
                    </p>
                  </div>
                  <div className="mt-3">
                    <Badge tone={tone} dot>
                      {provider.healthState}
                    </Badge>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
