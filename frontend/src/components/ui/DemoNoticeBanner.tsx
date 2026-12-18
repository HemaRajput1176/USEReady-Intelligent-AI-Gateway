import { ShieldCheck } from 'lucide-react';
import { Badge } from './Badge';
import { useGatewayHealth } from '@/hooks/useGatewayHealth';

interface DemoNoticeBannerProps {
  title?: string;
  description?: string;
}

export function DemoNoticeBanner({
  title = 'Zero-Paid-API Policy & Real-Data Transparency',
  description = 'Only live /health probes and enforced budget policy ($0.00 paid spend) are reported as live data. Unconfigured local/free-tier providers and uncollected historical telemetry are explicitly shown as unconfigured or empty.',
}: DemoNoticeBannerProps) {
  const { data: health, isError, isLoading } = useGatewayHealth();

  return (
    <div className="flex flex-col gap-3 rounded-card border border-[#CFE3D6] bg-gateway-soft/60 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-start gap-2.5">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-gateway-primary" />
        <div>
          <p className="text-xs font-semibold text-gateway-text">{title}</p>
          <p className="mt-0.5 text-xs leading-relaxed text-gateway-muted">{description}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 self-start sm:self-center shrink-0">
        <Badge tone={isLoading ? 'neutral' : isError || !health ? 'warning' : 'success'} dot>
          {isLoading
            ? 'Probing /health'
            : isError || !health
              ? 'API: Unavailable'
              : `Live API: ${health.status}`}
        </Badge>
        <Badge tone="primary">$0.00 Paid Spend Policy</Badge>
      </div>
    </div>
  );
}
