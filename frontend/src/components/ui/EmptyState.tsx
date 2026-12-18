import type { LucideIcon } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Card, CardContent } from './Card';
import { Badge } from './Badge';
import { Button } from './Button';

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description: string;
  phaseLabel?: string;
  plannedCapabilities: string[];
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  phaseLabel = 'Phase 1 Placeholder — Architecture Ready',
  plannedCapabilities,
}: EmptyStateProps) {
  return (
    <Card>
      <CardContent className="flex flex-col items-start gap-5 p-6 sm:p-8">
        <div className="flex w-full flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gateway-soft text-gateway-primary">
              <Icon className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-semibold tracking-tight text-gateway-text">{title}</h1>
              <p className="text-xs text-gateway-muted">{description}</p>
            </div>
          </div>
          <Badge tone="neutral">{phaseLabel}</Badge>
        </div>

        <div className="w-full rounded-xl border border-gateway-border bg-gateway-bg p-4">
          <p className="text-xs font-semibold uppercase tracking-wider text-gateway-muted">
            Planned Module Scope
          </p>
          <ul className="mt-2.5 grid gap-2 sm:grid-cols-2">
            {plannedCapabilities.map((item) => (
              <li key={item} className="flex items-center gap-2 text-xs text-gateway-text">
                <span className="h-1.5 w-1.5 rounded-full bg-gateway-secondary" />
                {item}
              </li>
            ))}
          </ul>
        </div>

        <Link to="/">
          <Button variant="outline" size="sm">
            Return to Dashboard Overview
          </Button>
        </Link>
      </CardContent>
    </Card>
  );
}
