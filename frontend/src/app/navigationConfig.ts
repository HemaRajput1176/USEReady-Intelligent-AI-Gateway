import {
  Activity,
  BarChart3,
  Boxes,
  Building2,
  Cpu,
  CreditCard,
  DollarSign,
  FileText,
  Gauge,
  GitBranch,
  KeyRound,
  LayoutDashboard,
  Mail,
  MessageSquare,
  Receipt,
  RefreshCw,
  Rocket,
  ServerCog,
  Settings,
  ShieldCheck,
  UserCircle2,
  Users,
} from 'lucide-react';
import type { NavGroup } from '@/types/navigation';

export const NAVIGATION_GROUPS: NavGroup[] = [
  {
    id: 'overview',
    title: 'OVERVIEW',
    items: [
      { id: 'dashboard', label: 'Dashboard', path: '/', icon: LayoutDashboard },
    ],
  },
  {
    id: 'saas-workspace',
    title: 'SAAS WORKSPACE',
    items: [
      { id: 'account', label: 'Account & Session', path: '/account', icon: UserCircle2 },
      { id: 'onboarding', label: 'Developer Onboarding', path: '/onboarding', icon: Rocket },
      { id: 'organizations', label: 'Organizations & Keys', path: '/organizations', icon: Building2 },
      { id: 'byok-providers', label: 'BYOK & Providers', path: '/saas/providers', icon: ServerCog },
      { id: 'team', label: 'Team & Roles', path: '/team', icon: Users },
      { id: 'plans', label: 'Plans & Subscriptions', path: '/plans', icon: CreditCard },
      { id: 'billing-overview', label: 'Billing & Sandbox', path: '/billing', icon: Receipt },
      { id: 'billing-invoices', label: 'Invoices', path: '/billing/invoices', icon: FileText },
      { id: 'saas-usage', label: 'Usage & Quotas', path: '/usage', icon: BarChart3 },
      { id: 'platform-plans', label: 'Platform Plan Admin', path: '/platform/plans', icon: ShieldCheck },
      { id: 'email-admin', label: 'Email Admin', path: '/platform/email', icon: Mail },
    ],
  },
  {
    id: 'gateway-management',
    title: 'GATEWAY MANAGEMENT',
    items: [
      { id: 'providers', label: 'Providers', path: '/providers', icon: Boxes },
      { id: 'models', label: 'Models', path: '/models', icon: Cpu },
      { id: 'routing-policies', label: 'Routing Policies', path: '/routing-policies', icon: GitBranch },
    ],
  },
  {
    id: 'operations',
    title: 'OPERATIONS',
    items: [
      { id: 'playground', label: 'Chat Playground', path: '/playground', icon: MessageSquare },
      { id: 'automation', label: 'Automation', path: '/automation', icon: GitBranch },
      { id: 'requests', label: 'Requests & Logs', path: '/requests', icon: FileText },
      { id: 'failover-history', label: 'Failover History', path: '/failover-history', icon: RefreshCw },
      { id: 'provider-health', label: 'Provider Health', path: '/provider-health', icon: Activity },
    ],
  },
  {
    id: 'analytics',
    title: 'ANALYTICS',
    items: [
      { id: 'usage-analytics', label: 'Usage Analytics', path: '/analytics/usage', icon: BarChart3 },
      { id: 'cost-analytics', label: 'Cost Analytics', path: '/analytics/cost', icon: DollarSign },
    ],
  },
  {
    id: 'security',
    title: 'SECURITY',
    items: [
      { id: 'api-keys', label: 'API Keys', path: '/security/api-keys', icon: KeyRound },
      { id: 'rate-limits', label: 'Rate Limits', path: '/security/rate-limits', icon: Gauge },
      { id: 'access-control', label: 'Access Control', path: '/security/access-control', icon: ShieldCheck },
    ],
  },
  {
    id: 'system',
    title: 'SYSTEM',
    items: [
      { id: 'settings', label: 'Settings', path: '/settings', icon: Settings },
    ],
  },
];

export function findRouteContext(pathname: string): {
  groupTitle: string;
  itemLabel: string;
} {
  for (const group of NAVIGATION_GROUPS) {
    for (const item of group.items) {
      if (item.path === '/' ? pathname === '/' : pathname.startsWith(item.path)) {
        return { groupTitle: group.title, itemLabel: item.label };
      }
    }
  }
  return { groupTitle: 'OVERVIEW', itemLabel: 'Dashboard' };
}
