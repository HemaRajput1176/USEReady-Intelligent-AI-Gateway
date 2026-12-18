import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  fetchCircuitBreakers,
  fetchRateLimitsOverview,
  resetCircuitBreaker,
} from '@/services/reliabilityService';

export function useRateLimitsOverview() {
  return useQuery({
    queryKey: ['admin-rate-limits'],
    queryFn: fetchRateLimitsOverview,
    retry: 1,
    refetchInterval: 15_000,
    staleTime: 5_000,
  });
}

export function useCircuitBreakers() {
  return useQuery({
    queryKey: ['admin-circuit-breakers'],
    queryFn: fetchCircuitBreakers,
    retry: 1,
    refetchInterval: 15_000,
    staleTime: 5_000,
  });
}

export function useResetCircuitBreaker() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (providerId: string) => resetCircuitBreaker(providerId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-circuit-breakers'] });
    },
  });
}
