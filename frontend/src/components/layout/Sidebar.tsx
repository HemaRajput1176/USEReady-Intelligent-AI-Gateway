import { useEffect, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  ChevronDown,
  ChevronRight,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  ShieldCheck,
  X,
} from 'lucide-react';
import { NAVIGATION_GROUPS } from '@/app/navigationConfig';
import { useSaasSession } from '@/hooks/useSaasSession';
import { cn } from '@/utils/cn';
import { LogoMark } from './LogoMark';

interface SidebarProps {
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function Sidebar({ mobileOpen, onCloseMobile }: SidebarProps) {
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('useready_sidebar_collapsed') === 'true';
    } catch {
      return false;
    }
  });
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useSaasSession();

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('useready_sidebar_collapsed', String(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };

  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>(() => {
    const initial: Record<string, boolean> = {};
    for (const group of NAVIGATION_GROUPS) {
      const hasActive = group.items.some((item) =>
        item.path === '/' ? pathname === '/' : pathname.startsWith(item.path),
      );
      initial[group.id] = hasActive || group.id === 'overview';
    }
    return initial;
  });

  useEffect(() => {
    for (const group of NAVIGATION_GROUPS) {
      const hasActive = group.items.some((item) =>
        item.path === '/' ? pathname === '/' : pathname.startsWith(item.path),
      );
      if (hasActive) {
        setOpenGroups((prev) => (prev[group.id] ? prev : { ...prev, [group.id]: true }));
      }
    }
  }, [pathname]);

  const toggleGroup = (groupId: string) => {
    setOpenGroups((prev) => ({ ...prev, [groupId]: !prev[groupId] }));
  };

  const navContent = (isMobile = false) => (
    <div className="flex h-full flex-col border-r border-gateway-border bg-gateway-card">
      {/* Brand Header */}
      <div className="flex h-16 shrink-0 items-center justify-between border-b border-gateway-border px-3">
        <div className={cn('flex items-center gap-2.5 min-w-0', !isMobile && collapsed && 'justify-center w-full')}>
          {!isMobile && collapsed ? (
            <LogoMark className="h-7 w-7 shrink-0" />
          ) : (
            <img
              src="/useready-logo.png"
              alt="USEReady"
              className="h-9 w-auto max-w-[155px] object-contain"
            />
          )}
        </div>

        {isMobile ? (
          <button
            type="button"
            onClick={onCloseMobile}
            className="rounded-lg p-1.5 text-gateway-muted transition-colors hover:bg-gateway-bg hover:text-gateway-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30 lg:hidden"
            aria-label="Close navigation menu"
          >
            <X className="h-4 w-4" />
          </button>
        ) : (
          <button
            type="button"
            onClick={toggleCollapsed}
            className="hidden rounded-lg p-1.5 text-gateway-muted transition-colors hover:bg-gateway-bg hover:text-gateway-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30 lg:inline-flex"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        )}
      </div>

      {/* Navigation Groups */}
      <nav className="flex-1 space-y-2.5 overflow-y-auto px-2 py-3" aria-label="Primary navigation">
        {NAVIGATION_GROUPS.map((group) => {
          const isOpen = collapsed || isMobile ? true : Boolean(openGroups[group.id]);
          return (
            <div key={group.id}>
              {(isMobile || !collapsed) && (
                <button
                  type="button"
                  onClick={() => toggleGroup(group.id)}
                  className="mb-1 flex w-full items-center justify-between rounded px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-gateway-muted hover:text-gateway-text"
                >
                  <span>{group.title}</span>
                  {isOpen ? (
                    <ChevronDown className="h-3 w-3" />
                  ) : (
                    <ChevronRight className="h-3 w-3" />
                  )}
                </button>
              )}
              {isOpen && (
                <ul className="space-y-0.5">
                  {group.items.map((item) => {
                    const Icon = item.icon;
                    return (
                      <li key={item.id}>
                        <NavLink
                          to={item.path}
                          end={item.path === '/'}
                          onClick={onCloseMobile}
                          title={!isMobile && collapsed ? item.label : undefined}
                          className={({ isActive }) =>
                            cn(
                              'group flex h-8 items-center gap-2 rounded-lg px-2 text-[12.5px] transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30',
                              !isMobile && collapsed && 'justify-center px-0',
                              isActive
                                ? 'bg-gateway-soft font-semibold text-gateway-primary'
                                : 'font-medium text-gateway-muted hover:bg-[#F3F6F4] hover:text-gateway-text',
                            )
                          }
                        >
                      {({ isActive }) => (
                        <>
                          <Icon
                            className={cn(
                              'h-4 w-4 shrink-0 transition-colors',
                              isActive
                                ? 'text-gateway-primary'
                                : 'text-gateway-muted group-hover:text-gateway-text',
                            )}
                          />
                          {(isMobile || !collapsed) && <span className="truncate">{item.label}</span>}
                        </>
                      )}
                    </NavLink>
                  </li>
                );
              })}
            </ul>
              )}
            </div>
          );
        })}
      </nav>

      {/* Policy & Control Plane Footer + Settings/Logout */}
      {(isMobile || !collapsed) && (
        <div className="shrink-0 space-y-2 border-t border-gateway-border p-3">
          <div className="rounded-lg border border-gateway-border bg-gateway-soft/60 px-3 py-2.5">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-[11px] font-semibold text-gateway-text">
                <ShieldCheck className="h-3.5 w-3.5 text-gateway-primary" />
                Zero-Paid Policy
              </span>
              <span className="rounded-full bg-gateway-soft px-2 py-0.5 text-[10px] font-semibold text-gateway-primary">
                Active
              </span>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-gateway-muted">
              No paid API calls. $0.00 cap.
            </p>
          </div>
          <div className="flex items-center justify-between gap-2 pt-0.5">
            <button
              type="button"
              onClick={() => {
                onCloseMobile();
                navigate('/settings');
              }}
              className="flex flex-1 items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium text-gateway-muted transition-colors hover:bg-gateway-bg hover:text-gateway-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
            >
              <Settings className="h-3.5 w-3.5" />
              <span>Settings</span>
            </button>
            {user && (
              <button
                type="button"
                onClick={() => {
                  onCloseMobile();
                  void logout();
                }}
                className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium text-gateway-muted transition-colors hover:bg-red-50 hover:text-red-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span>Logout</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );

  return (
    <>
      {/* Desktop persistent sidebar */}
      <aside
        className={cn(
          'hidden shrink-0 transition-[width] duration-200 lg:block',
          collapsed ? 'w-[60px]' : 'w-[208px]',
        )}
      >
        {navContent(false)}
      </aside>

      {/* Mobile / tablet drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true">
          <div
            className="fixed inset-0 bg-[#26332D]/25 backdrop-blur-[1px]"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 h-full w-72 max-w-[82vw] shadow-popover">
            {navContent(true)}
          </aside>
        </div>
      )}
    </>
  );
}
