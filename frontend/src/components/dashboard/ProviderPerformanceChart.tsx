import { Activity, Play } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import type { ProviderPerformanceItem } from '@/types/gateway';

interface ProviderPerformanceChartProps {
  data: ProviderPerformanceItem[];
}

export function ProviderPerformanceChart({ data }: ProviderPerformanceChartProps) {
  const navigate = useNavigate();
  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        title="Provider Latency Benchmark"
        subtitle="Observed average response time (ms) across configured adapters"
        action={
          <Badge tone="warning">
            {data.length > 0 ? 'Measured Latency' : 'Unavailable'}
          </Badge>
        }
      />
      <CardContent className="flex flex-1 flex-col justify-between">
        {data.length === 0 ? (
          <div className="flex min-h-[140px] flex-col items-center justify-center rounded-xl border border-dashed border-gateway-border bg-gateway-bg/70 px-5 py-5 text-center">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gateway-soft text-gateway-primary">
              <Activity className="h-5 w-5" />
            </div>
            <p className="mt-3 text-xs font-semibold text-gateway-text">
              No Measured Provider Latency Yet
            </p>
            <p className="mt-1 max-w-sm text-[11px] leading-relaxed text-gateway-muted">
              Average response times populate automatically once requests execute against Ollama or Groq.
            </p>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="mt-3"
              icon={<Play className="h-3.5 w-3.5" />}
              onClick={() => navigate('/playground')}
            >
              Open Playground
            </Button>
          </div>
        ) : (
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 0 }} barSize={32}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E8EDE9" vertical={false} />
                <XAxis
                  dataKey="provider"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#77827B', fontSize: 11 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#77827B', fontSize: 11 }}
                  unit="ms"
                />
                <Tooltip
                  cursor={{ fill: '#F7F9F7' }}
                  formatter={(value: number) => [`${value} ms`, 'Avg Latency']}
                  contentStyle={{
                    backgroundColor: '#FFFFFF',
                    borderColor: '#E8EDE9',
                    borderRadius: '8px',
                    fontSize: '12px',
                    color: '#26332D',
                    boxShadow: '0 4px 12px rgba(38, 51, 45, 0.08)',
                  }}
                />
                <Bar
                  dataKey="avgLatencyMs"
                  name="Avg Latency (ms)"
                  fill="#397B61"
                  radius={[6, 6, 0, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}

        {data.length > 0 && (
          <div className="mt-4 flex items-center justify-between border-t border-gateway-border pt-3 text-[11px] text-gateway-muted">
            <div className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-sm bg-gateway-primary" />
              <span>Mean Latency (ms) — lower is faster</span>
            </div>
            <span>Unit: milliseconds</span>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
