import type { ReactNode } from 'react';
import { cn } from '@/utils/cn';
import type { StatusTone } from '@/types/gateway';

interface BadgeProps {
  children: ReactNode;
  tone?: StatusTone;
  dot?: boolean;
  className?: string;
}

const TONE_STYLES: Record<StatusTone, string> = {
  success: 'bg-[#ECFDF3] text-[#16A34A] border-[#BBF7D0]',
  warning: 'bg-[#FFFBEB] text-[#D97706] border-[#FDE68A]',
  error: 'bg-[#FEF2F2] text-[#DC2626] border-[#FECACA]',
  primary: 'bg-gateway-soft text-gateway-primary border-[#CFE3D6]',
  neutral: 'bg-[#F4F6F4] text-gateway-muted border-gateway-border',
};

const DOT_STYLES: Record<StatusTone, string> = {
  success: 'bg-gateway-success',
  warning: 'bg-gateway-warning',
  error: 'bg-gateway-error',
  primary: 'bg-gateway-primary',
  neutral: 'bg-gateway-muted',
};

export function Badge({ children, tone = 'neutral', dot = false, className }: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium leading-4',
        TONE_STYLES[tone],
        className,
      )}
    >
      {dot && <span className={cn('h-1.5 w-1.5 rounded-full', DOT_STYLES[tone])} />}
      {children}
    </span>
  );
}
