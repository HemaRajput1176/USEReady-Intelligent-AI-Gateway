import { Link } from 'react-router-dom';
import { ArrowUpRight, Boxes, FileText, GitBranch, MessageSquare } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';

const QUICK_ACTIONS = [
  {
    title: 'Chat Playground',
    description: 'Send live streaming & non-streaming gateway completions',
    to: '/playground',
    icon: MessageSquare,
  },
  {
    title: 'Manage Providers',
    description: 'Inspect Groq Free Plan, Ollama & model discovery',
    to: '/providers',
    icon: Boxes,
  },
  {
    title: 'Routing Policies',
    description: 'Configure provider priority & cross-provider fallbacks',
    to: '/routing-policies',
    icon: GitBranch,
  },
  {
    title: 'Requests & Logs',
    description: 'Inspect persisted request latency, tokens & attempts',
    to: '/requests',
    icon: FileText,
  },
];

export function QuickActionsPanel() {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        title="Quick Actions"
        subtitle="Navigate directly to core gateway administration modules"
      />
      <CardContent className="grid flex-1 gap-2.5 sm:grid-cols-2">
        {QUICK_ACTIONS.map((action) => {
          const Icon = action.icon;
          return (
            <Link
              key={action.to}
              to={action.to}
              className="group flex items-center justify-between rounded-xl border border-gateway-border bg-gateway-bg/60 p-3 transition-colors duration-150 hover:border-[#CFE3D6] hover:bg-gateway-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
            >
              <div className="flex items-start gap-3">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gateway-card text-gateway-primary shadow-sm">
                  <Icon className="h-4 w-4" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-gateway-text group-hover:text-gateway-primary">
                    {action.title}
                  </p>
                  <p className="mt-0.5 text-[11px] text-gateway-muted">{action.description}</p>
                </div>
              </div>
              <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-gateway-muted transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-gateway-primary" />
            </Link>
          );
        })}
      </CardContent>
    </Card>
  );
}
