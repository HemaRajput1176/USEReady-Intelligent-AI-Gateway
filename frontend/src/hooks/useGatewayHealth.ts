import { useQuery } from '@tanstack/react-query';
import { fetchGatewayHealth } from '@/services/healthService';

export function useGatewayHealth() {
  return useQuery({
    queryKey: ['gateway-health'],
    queryFn: fetchGatewayHealth,
    retry: 1,
    refetchInterval: 30_000,
    staleTime: 10_000,
  });
}
