import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  fetchDiscoveryHistory,
  fetchDiscoveryStatus,
  fetchQuotaGuardrails,
  fetchRegisteredModels,
  fetchRegisteredProviders,
  triggerDiscoveryRefresh,
} from '@/services/registryService';

export function useRegisteredProviders() {
  return useQuery({
    queryKey: ['registry-providers'],
    queryFn: fetchRegisteredProviders,
    retry: 1,
    staleTime: 15_000,
  });
}

export function useRegisteredModels(
  filters: { provider?: string; status?: string; include_deprecated?: boolean } = {},
) {
  return useQuery({
    queryKey: ['registry-models', filters],
    queryFn: () => fetchRegisteredModels(filters),
    retry: 1,
    staleTime: 15_000,
  });
}

export function useDiscoveryHistory(limit = 20, offset = 0) {
  return useQuery({
    queryKey: ['registry-discovery-history', limit, offset],
    queryFn: () => fetchDiscoveryHistory(limit, offset),
    retry: 1,
    staleTime: 15_000,
  });
}

export function useDiscoveryStatus() {
  return useQuery({
    queryKey: ['registry-discovery-status'],
    queryFn: fetchDiscoveryStatus,
    retry: 1,
    refetchInterval: 30_000,
    staleTime: 10_000,
  });
}

export function useQuotaGuardrails() {
  return useQuery({
    queryKey: ['registry-quotas'],
    queryFn: fetchQuotaGuardrails,
    retry: 1,
    staleTime: 15_000,
  });
}

export function useTriggerDiscoveryRefresh() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: triggerDiscoveryRefresh,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['registry-discovery-status'] });
      void queryClient.invalidateQueries({ queryKey: ['registry-discovery-history'] });
      void queryClient.invalidateQueries({ queryKey: ['registry-models'] });
      void queryClient.invalidateQueries({ queryKey: ['registry-providers'] });
    },
  });
}
