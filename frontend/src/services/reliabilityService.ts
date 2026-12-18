import { apiClient } from './apiClient';
import type {
  CircuitBreakerResetResponse,
  CircuitBreakersListResponse,
  RateLimitsOverviewResponse,
} from '@/types/reliability';

export async function fetchRateLimitsOverview(): Promise<RateLimitsOverviewResponse> {
  const { data } = await apiClient.get<RateLimitsOverviewResponse>('/admin/rate-limits');
  return data;
}

export async function fetchCircuitBreakers(): Promise<CircuitBreakersListResponse> {
  const { data } = await apiClient.get<CircuitBreakersListResponse>('/admin/circuit-breakers');
  return data;
}

export async function resetCircuitBreaker(
  providerId: string,
): Promise<CircuitBreakerResetResponse> {
  const { data } = await apiClient.post<CircuitBreakerResetResponse>(
    `/admin/circuit-breakers/${encodeURIComponent(providerId)}/reset`,
  );
  return data;
}
