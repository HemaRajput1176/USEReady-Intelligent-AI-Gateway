import { apiClient } from './apiClient';
import type {
  GatewayRequestSummary,
  PaginatedObservabilityResponse,
  ProviderAttempt,
  RequestDetailResponse,
  RequestQueryFilters,
  UsageResponse,
} from '@/types/observability';

export async function fetchRequests(
  filters: RequestQueryFilters = {},
): Promise<PaginatedObservabilityResponse<GatewayRequestSummary>> {
  const params = Object.fromEntries(
    Object.entries(filters).filter(([, val]) => val !== undefined && val !== ''),
  );
  const { data } = await apiClient.get<
    PaginatedObservabilityResponse<GatewayRequestSummary>
  >('/v1/requests', { params });
  return data;
}

export async function fetchRequestDetail(
  requestId: string,
): Promise<RequestDetailResponse> {
  const { data } = await apiClient.get<RequestDetailResponse>(
    `/v1/requests/${encodeURIComponent(requestId)}`,
  );
  return data;
}

export async function fetchFailovers(
  limit = 25,
  offset = 0,
): Promise<PaginatedObservabilityResponse<ProviderAttempt>> {
  const { data } = await apiClient.get<
    PaginatedObservabilityResponse<ProviderAttempt>
  >('/v1/failovers', { params: { limit, offset } });
  return data;
}

export async function fetchUsageMetrics(
  filters: Pick<RequestQueryFilters, 'provider' | 'date_from' | 'date_to'> = {},
): Promise<UsageResponse> {
  const params = Object.fromEntries(
    Object.entries(filters).filter(([, val]) => val !== undefined && val !== ''),
  );
  const { data } = await apiClient.get<UsageResponse>('/v1/usage', { params });
  return data;
}
