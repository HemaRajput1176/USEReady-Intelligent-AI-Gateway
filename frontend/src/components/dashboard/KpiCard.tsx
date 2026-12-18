import type { LucideIcon } from 'lucide-react';
import { Minus, TrendingDown, TrendingUp } from 'lucide-react';
import { motion } from 'framer-motion';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { cn } from '@/utils/cn';
import type { DataOrigin, KpiMetric, StatusTone } from '@/types/gateway';

interface KpiCardProps {
  metric: KpiMetric;
  icon: LucideIcon;
  index: number;
}

const ORIGIN_BADGE_TONE: Record<DataOrigin, StatusTone> = {
  live: 'success',
  persisted: 'neutral',
  unavailable: 'warning',
  unconfigured: 'neutral',
};

export function KpiCard({ metric, icon: Icon, index }: KpiCardProps) {
  const TrendIcon =
    metric.trend === 'up' ? TrendingUp : metric.trend === 'down' ? TrendingDown : Minus;

  const trendColor =
    metric.tone === 'success'
      ? 'text-gateway-success'
      : metric.tone === 'primary'
        ? 'text-gateway-primary'
        : 'text-gateway-muted';

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2, delay: index * 0.04, ease: 'easeOut' }}
      className="h-full"
    >
      <Card hoverable className="flex h-full flex-col justify-between border-gateway-border/90 p-4 shadow-sm">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-gateway-muted">
              {metric.label}
            </p>
            <div className="mt-1.5 flex items-baseline gap-1.5">
              <p className="text-2xl font-semibold tracking-tight text-gateway-text tabular-nums">
                {metric.value}
              </p>
              {metric.unit && (
                <span className="text-xs font-medium text-gateway-muted">{metric.unit}</span>
              )}
            </div>
            <p className="mt-1 text-[11px] text-gateway-muted">{metric.timeframe}</p>
          </div>
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-gateway-primary/15 bg-gateway-soft text-gateway-primary">
            <Icon className="h-4 w-4" />
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-gateway-border pt-2.5">
          <span className={cn('inline-flex min-w-0 items-center gap-1 text-[11px] font-medium', trendColor)}>
            <TrendIcon className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{metric.changeLabel}</span>
          </span>
          <Badge tone={ORIGIN_BADGE_TONE[metric.dataOrigin]} className="shrink-0 text-[10px]">
            {metric.originLabel}
          </Badge>
        </div>
      </Card>
    </motion.div>
  );
}
