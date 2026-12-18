import { apiClient } from './apiClient';
import type {
  DiscoveryRefreshResponse,
  DiscoveryRunItem,
  DiscoveryStatusResponse,
  ModelRegistryItem,
  ProviderRegistryItem,
  QuotaGuardrailItem,
  RegistryListResponse,
} from '@/types/registry';

export async function fetchRegisteredProviders(): Promise<
  RegistryListResponse<ProviderRegistryItem>
> {
  const { data } =
    await apiClient.get<RegistryListResponse<ProviderRegistryItem>>('/admin/providers');
  return data;
}

export async function fetchRegisteredModels(
  filters: { provider?: string; status?: string; include_deprecated?: boolean } = {},
): Promise<RegistryListResponse<ModelRegistryItem>> {
  const params = Object.fromEntries(
    Object.entries(filters).filter(([, val]) => val !== undefined && val !== ''),
  );
  const { data } = await apiClient.get<RegistryListResponse<ModelRegistryItem>>('/admin/models', {
    params,
  });
  return data;
}

export async function fetchDiscoveryHistory(
  limit = 20,
  offset = 0,
): Promise<RegistryListResponse<DiscoveryRunItem>> {
  const { data } = await apiClient.get<RegistryListResponse<DiscoveryRunItem>>(
    '/admin/discovery/history',
    { params: { limit, offset } },
  );
  return data;
}

export async function fetchDiscoveryStatus(): Promise<DiscoveryStatusResponse> {
  const { data } = await apiClient.get<DiscoveryStatusResponse>('/admin/discovery/status');
  return data;
}

export async function fetchQuotaGuardrails(): Promise<
  RegistryListResponse<QuotaGuardrailItem>
> {
  const { data } = await apiClient.get<RegistryListResponse<QuotaGuardrailItem>>('/admin/quotas');
  return data;
}

export async function triggerDiscoveryRefresh(): Promise<DiscoveryRefreshResponse> {
  const { data } = await apiClient.post<DiscoveryRefreshResponse>('/admin/discovery/refresh');
  return data;
}
