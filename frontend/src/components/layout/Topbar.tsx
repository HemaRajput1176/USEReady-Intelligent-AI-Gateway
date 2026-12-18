import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiClient, getActiveOrgId, setActiveOrgId } from '@/services/apiClient';
import {
  Bell,
  Building2,
  ChevronDown,
  ChevronRight,
  CreditCard,
  LogOut,
  Menu,
  RefreshCw,
  Search,
  User,
} from 'lucide-react';
import { findRouteContext, NAVIGATION_GROUPS } from '@/app/navigationConfig';
import { useGatewayHealth } from '@/hooks/useGatewayHealth';
import { useSaasSession } from '@/hooks/useSaasSession';
import { Badge } from '@/components/ui/Badge';
import { LogoMark } from './LogoMark';

interface TopbarProps {
  onOpenMobileMenu: () => void;
}

export function Topbar({ onOpenMobileMenu }: TopbarProps) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { groupTitle, itemLabel } = findRouteContext(pathname);
  const { data: health, isLoading, isError, refetch: refetchHealth } = useGatewayHealth();
  const { user, activeOrg, organizations, switchOrganization, logout } = useSaasSession();
  const queryClient = useQueryClient();
  const platformOrgsQuery = useQuery({
    queryKey: ['platform-orgs', user?.id],
    queryFn: async () => {
      const { data } = await apiClient.get<{
        items: Array<{ id: string; name: string; member_count: number; request_count: number }>;
      }>('/admin/demo-data/platform-orgs');
      return data.items;
    },
    enabled: Boolean(user?.is_platform_admin),
    staleTime: 30_000,
  });
  const currentInspectOrgId = getActiveOrgId() ?? activeOrg?.id ?? '';
  const demoStatusQuery = useQuery({
    queryKey: ['demo-data-status'],
    queryFn: async () => {
      const { data } = await apiClient.get<{ demo_mode_enabled: boolean; total_demo_users: number }>(
        '/admin/demo-data/status',
      );
      return data;
    },
    staleTime: 30_000,
  });

  const [searchQuery, setSearchQuery] = useState('');
  const [searchFocused, setSearchFocused] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const notificationsRef = useRef<HTMLDivElement>(null);
  const accountMenuRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
        setSearchFocused(true);
      } else if (e.key === 'Escape') {
        setNotificationsOpen(false);
        setAccountMenuOpen(false);
        setSearchFocused(false);
      }
    };
    const handleClickOutside = (e: MouseEvent) => {
      if (notificationsRef.current && !notificationsRef.current.contains(e.target as Node)) {
        setNotificationsOpen(false);
      }
      if (accountMenuRef.current && !accountMenuRef.current.contains(e.target as Node)) {
        setAccountMenuOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, []);

  const allRoutes = useMemo(
    () =>
      NAVIGATION_GROUPS.flatMap((group) =>
        group.items.map((item) => ({
          ...item,
          groupTitle: group.title,
        })),
      ),
    [],
  );

  const filteredRoutes = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return [];
    return allRoutes.filter(
      (route) =>
        route.label.toLowerCase().includes(query) ||
        route.groupTitle.toLowerCase().includes(query),
    );
  }, [allRoutes, searchQuery]);

  const statusBadge = useMemo(() => {
    if (isLoading) {
      return (
        <Badge tone="neutral" dot>
          Probing /health...
        </Badge>
      );
    }
    if (isError || !health) {
      return (
        <Badge tone="warning" dot>
          API Unreachable
        </Badge>
      );
    }
    if (health.status === 'healthy') {
      return (
        <Badge tone="success" dot>
          API Connected (/health)
        </Badge>
      );
    }
    return (
      <Badge tone="warning" dot>
        API Degraded (/health)
      </Badge>
    );
  }, [health, isError, isLoading]);

  return (
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center justify-between gap-3 border-b border-gateway-border bg-gateway-card/95 px-4 backdrop-blur-sm sm:px-6">
      {/* Left: Mobile Trigger + Product Identity + Breadcrumbs */}
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          onClick={onOpenMobileMenu}
          className="rounded-lg border border-gateway-border p-1.5 text-gateway-text transition-colors hover:bg-gateway-bg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30 lg:hidden"
          aria-label="Open navigation menu"
        >
          <Menu className="h-4 w-4" />
        </button>

        <div className="flex items-center gap-2 lg:hidden">
          <LogoMark className="h-7 w-7 shrink-0" />
          <span className="truncate text-sm font-semibold text-gateway-text">LLM Gateway</span>
        </div>

        <nav className="hidden min-w-0 items-center gap-1.5 text-xs sm:flex" aria-label="Breadcrumb">
          <Link
            to="/"
            className="truncate text-[11px] font-medium uppercase tracking-wider text-gateway-muted transition-colors hover:text-gateway-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
          >
            {groupTitle}
          </Link>
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-gateway-muted/70" />
          <span className="truncate font-semibold text-gateway-text">{itemLabel}</span>
        </nav>
      </div>

      {/* Right: Search, System Status, Notifications Placeholder, Profile Placeholder */}
      <div className="flex items-center gap-2.5 sm:gap-3">
        {/* Search Navigation */}
        <div className="relative hidden md:block">
          <div className="flex items-center gap-2 rounded-control border border-gateway-border bg-gateway-bg px-3 py-1.5 focus-within:border-gateway-primary focus-within:bg-gateway-card">
            <Search className="h-3.5 w-3.5 text-gateway-muted" />
            <input
              ref={searchInputRef}
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onFocus={() => setSearchFocused(true)}
              onBlur={() => setTimeout(() => setSearchFocused(false), 150)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && filteredRoutes.length > 0) {
                  navigate(filteredRoutes[0].path);
                  setSearchQuery('');
                  setSearchFocused(false);
                }
              }}
              placeholder="Search anything..."
              aria-label="Search gateway modules"
              className="w-40 bg-transparent text-xs text-gateway-text placeholder:text-gateway-muted focus:outline-none lg:w-52"
            />
            <kbd className="hidden rounded border border-gateway-border bg-gateway-card px-1.5 py-0.5 text-[10px] font-medium text-gateway-muted lg:inline-block">
              Ctrl + K
            </kbd>
          </div>

          {searchFocused && filteredRoutes.length > 0 && (
            <div className="absolute right-0 mt-1.5 w-64 rounded-card border border-gateway-border bg-gateway-card p-1.5 shadow-popover">
              {filteredRoutes.map((route) => {
                const Icon = route.icon;
                return (
                  <button
                    key={route.id}
                    type="button"
                    onMouseDown={() => {
                      navigate(route.path);
                      setSearchQuery('');
                    }}
                    className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs transition-colors hover:bg-gateway-bg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
                  >
                    <span className="flex items-center gap-2 font-medium text-gateway-text">
                      <Icon className="h-3.5 w-3.5 text-gateway-primary" />
                      {route.label}
                    </span>
                    <span className="text-[10px] text-gateway-muted">{route.groupTitle}</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Live System Status Pill */}
        <div className="hidden sm:block">{statusBadge}</div>

        {/* Platform Admin Organization Context Switcher */}
        {user?.is_platform_admin && (platformOrgsQuery.data?.length ?? 0) > 0 && (
          <select
            aria-label="Platform Admin Inspect Organization"
            value={currentInspectOrgId}
            onChange={(e) => {
              const nextId = e.target.value;
              if (nextId) {
                setActiveOrgId(nextId);
                void queryClient.invalidateQueries();
              }
            }}
            className="hidden h-8 max-w-[210px] rounded-md border border-[#E5EBE7] bg-white px-2 text-xs font-medium text-[#172B26] focus:border-[#16835D] focus:outline-none md:block"
            title="Platform Admin: Inspect any organization's telemetry"
          >
            {platformOrgsQuery.data?.map((o) => (
              <option key={o.id} value={o.id}>
                Inspect: {o.name} ({o.request_count} req)
              </option>
            ))}
          </select>
        )}

        {/* Global Demo Mode Indicator */}
        {demoStatusQuery.data?.demo_mode_enabled && (
          <Link
            to="/platform/demo-data"
            className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[#CBE6D6] bg-[#EAF5EF] px-2.5 py-1 text-[11px] font-medium text-[#105D45] hover:bg-[#DCF0E4]"
            title="Demo Mode is ON — click to manage Demo Data"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-[#16835D]" />
            Demo Mode ON · {demoStatusQuery.data.total_demo_users}
          </Link>
        )}

        {/* Live System Notifications */}
        <div className="relative" ref={notificationsRef}>
          <button
            type="button"
            onClick={() => {
              setNotificationsOpen((prev) => !prev);
              setAccountMenuOpen(false);
            }}
            className="relative flex h-8 w-8 items-center justify-center rounded-control border border-gateway-border bg-gateway-card text-gateway-muted transition-colors hover:bg-gateway-bg hover:text-gateway-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
            aria-label="System notifications"
            aria-expanded={notificationsOpen}
          >
            <Bell className="h-4 w-4" />
            <span
              className={`absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full ${
                isError ? 'bg-amber-500' : 'bg-gateway-primary'
              }`}
            />
          </button>

          {notificationsOpen && (
            <div className="absolute right-0 mt-2 w-80 rounded-card border border-gateway-border bg-gateway-card p-3 shadow-popover">
              <div className="flex items-center justify-between border-b border-gateway-border pb-2">
                <span className="text-xs font-semibold text-gateway-text">System Status & Notices</span>
                <button
                  type="button"
                  onClick={() => void refetchHealth()}
                  className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-gateway-primary transition-colors hover:bg-gateway-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
                >
                  <RefreshCw className={`h-3 w-3 ${isLoading ? 'animate-spin' : ''}`} />
                  Refresh
                </button>
              </div>
              <div className="mt-2.5 space-y-2 text-xs">
                <div className="rounded-lg bg-gateway-bg p-2.5">
                  <p className="font-medium text-gateway-text">
                    {isError
                      ? 'Gateway Health Unreachable'
                      : `Gateway ${health?.status ?? 'checking'}`}
                  </p>
                  <p className="mt-0.5 text-[11px] text-gateway-muted">
                    PostgreSQL: {health?.dependencies?.postgresql?.status ?? 'unknown'} · Redis:{' '}
                    {health?.dependencies?.redis?.status ?? 'unknown'}
                  </p>
                </div>
                <div className="rounded-lg bg-gateway-bg p-2.5">
                  <p className="font-medium text-gateway-text">Zero-Paid-API Policy Active</p>
                  <p className="mt-0.5 text-[11px] text-gateway-muted">
                    Monthly spend cap: $0.00 · Paid providers blocked.
                  </p>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Organization Switcher & Account Context */}
        {user && organizations.length > 0 && (
          <div className="hidden items-center gap-1.5 rounded-control border border-gateway-border bg-gateway-bg px-2.5 py-1 md:flex">
            <Building2 className="h-3.5 w-3.5 text-gateway-primary" />
            <select
              aria-label="Active Organization"
              value={activeOrg?.id ?? ''}
              onChange={(e) => {
                if (e.target.value) {
                  void switchOrganization(e.target.value);
                }
              }}
              className="max-w-[140px] bg-transparent text-xs font-medium text-gateway-text focus:outline-none"
            >
              {organizations.map((org) => (
                <option key={org.id} value={org.id}>
                  {org.name}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="relative" ref={accountMenuRef}>
          <button
            type="button"
            onClick={() => {
              setAccountMenuOpen((prev) => !prev);
              setNotificationsOpen(false);
            }}
            className="flex items-center gap-2 rounded-control border border-gateway-border bg-gateway-bg px-2.5 py-1 text-left transition-colors hover:bg-gateway-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
            aria-label="SaaS Account Menu"
            aria-expanded={accountMenuOpen}
          >
            <div className="flex h-6 w-6 items-center justify-center overflow-hidden rounded-full bg-gateway-primary text-[10px] font-semibold text-white">
              {user ? (
                <img
                  src="/profile-avatar.jpg"
                  alt={user.full_name}
                  className="h-full w-full object-cover"
                />
              ) : (
                <User className="h-3.5 w-3.5" />
              )}
            </div>
            <div className="hidden xl:block">
              <p className="text-[11px] font-semibold leading-none text-gateway-text">
                {user ? user.full_name : 'SaaS Sign In'}
              </p>
              <p className="mt-0.5 text-[10px] leading-none text-gateway-muted">
                {activeOrg ? `${activeOrg.role}` : 'Account & Session'}
              </p>
            </div>
            <ChevronDown className="hidden h-3 w-3 text-gateway-muted xl:block" />
          </button>

          {accountMenuOpen && (
            <div className="absolute right-0 mt-2 w-56 rounded-card border border-gateway-border bg-gateway-card p-1.5 shadow-popover">
              {user && (
                <div className="border-b border-gateway-border px-2.5 py-2">
                  <p className="truncate text-xs font-semibold text-gateway-text">{user.full_name}</p>
                  <p className="truncate text-[11px] text-gateway-muted">{user.email}</p>
                </div>
              )}
              <div className="py-1">
                <button
                  type="button"
                  onClick={() => {
                    setAccountMenuOpen(false);
                    navigate('/account');
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-gateway-text transition-colors hover:bg-gateway-bg"
                >
                  <User className="h-3.5 w-3.5 text-gateway-primary" />
                  Account & Session
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAccountMenuOpen(false);
                    navigate('/organizations');
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-gateway-text transition-colors hover:bg-gateway-bg"
                >
                  <Building2 className="h-3.5 w-3.5 text-gateway-primary" />
                  Organizations & Keys
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAccountMenuOpen(false);
                    navigate('/billing');
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-gateway-text transition-colors hover:bg-gateway-bg"
                >
                  <CreditCard className="h-3.5 w-3.5 text-gateway-primary" />
                  Billing & Sandbox
                </button>
              </div>
              {user && (
                <div className="border-t border-gateway-border pt-1">
                  <button
                    type="button"
                    onClick={() => {
                      setAccountMenuOpen(false);
                      void logout();
                    }}
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-red-700 transition-colors hover:bg-red-50"
                  >
                    <LogOut className="h-3.5 w-3.5" />
                    Sign Out
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
