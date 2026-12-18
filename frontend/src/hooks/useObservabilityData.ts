import { useQuery } from '@tanstack/react-query';
import {
  fetchFailovers,
  fetchRequestDetail,
  fetchRequests,
  fetchUsageMetrics,
} from '@/services/observabilityService';
import type { RequestQueryFilters } from '@/types/observability';

export function useRequestsList(filters: RequestQueryFilters) {
  return useQuery({
    queryKey: ['gateway-requests', filters],
    queryFn: () => fetchRequests(filters),
    retry: 1,
    staleTime: 10_000,
  });
}

export function useRequestDetail(requestId: string | null) {
  return useQuery({
    queryKey: ['gateway-request-detail', requestId],
    queryFn: () => fetchRequestDetail(requestId!),
    enabled: Boolean(requestId),
    retry: 1,
  });
}

export function useFailoversList(limit = 25, offset = 0) {
  return useQuery({
    queryKey: ['gateway-failovers', limit, offset],
    queryFn: () => fetchFailovers(limit, offset),
    retry: 1,
    staleTime: 10_000,
  });
}

export function useUsageMetrics(
  filters: Pick<RequestQueryFilters, 'provider' | 'date_from' | 'date_to'> = {},
) {
  return useQuery({
    queryKey: ['gateway-usage', filters],
    queryFn: () => fetchUsageMetrics(filters),
    retry: 1,
    staleTime: 10_000,
  });
}
