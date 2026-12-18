import { BarChart3, Play } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import type { RequestVolumePoint } from '@/types/gateway';

interface RequestVolumeChartProps {
  data: RequestVolumePoint[];
}

export function RequestVolumeChart({ data }: RequestVolumeChartProps) {
  const navigate = useNavigate();
  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        title="Request Volume & Completions"
        subtitle="Persisted daily gateway traffic vs. successful completions"
        action={
          <Badge tone="neutral">
            {data.length > 0 ? 'Persisted Data' : 'No Persisted Records'}
          </Badge>
        }
      />
      <CardContent className="flex flex-1 flex-col justify-between">
        {data.length === 0 ? (
          <div className="flex min-h-[140px] flex-col items-center justify-center rounded-xl border border-dashed border-gateway-border bg-gateway-bg/70 px-5 py-5 text-center">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gateway-soft text-gateway-primary">
              <BarChart3 className="h-5 w-5" />
            </div>
            <p className="mt-3 text-xs font-semibold text-gateway-text">
              No Requests Recorded for This Workspace
            </p>
            <p className="mt-1 max-w-sm text-[11px] leading-relaxed text-gateway-muted">
              Daily volume and completion trends will appear here after your first gateway request.
            </p>
            <Button
              type="button"
              size="sm"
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
              <AreaChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E8EDE9" vertical={false} />
                <XAxis
                  dataKey="date"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#77827B', fontSize: 11 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#77827B', fontSize: 11 }}
                  tickFormatter={(value: number) => `${Math.round(value / 1000)}k`}
                />
                <Tooltip
                  formatter={(value: number, name: string) => [
                    `${value.toLocaleString()} req`,
                    name,
                  ]}
                  contentStyle={{
                    backgroundColor: '#FFFFFF',
                    borderColor: '#E8EDE9',
                    borderRadius: '8px',
                    fontSize: '12px',
                    color: '#26332D',
                    boxShadow: '0 4px 12px rgba(38, 51, 45, 0.08)',
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="totalRequests"
                  name="Total Requests"
                  stroke="#397B61"
                  strokeWidth={2}
                  fill="#E5F1E9"
                  fillOpacity={0.6}
                />
                <Area
                  type="monotone"
                  dataKey="successfulRequests"
                  name="Successful Requests"
                  stroke="#6D9D82"
                  strokeWidth={1.75}
                  strokeDasharray="4 4"
                  fill="none"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-gateway-border pt-3 text-xs text-gateway-muted">
          <div className="flex flex-wrap items-center gap-5">
            <div className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full bg-gateway-primary" />
              <span>Total Requests</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="h-0.5 w-3.5 border-t-2 border-dashed border-gateway-secondary" />
              <span>Successful Requests</span>
            </div>
          </div>
          <span className="text-[11px] text-gateway-muted">Unit: requests / day</span>
        </div>
      </CardContent>
    </Card>
  );
}
