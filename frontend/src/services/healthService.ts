import { apiClient } from './apiClient';
import type { GatewayHealthResponse } from '@/types/gateway';

export async function fetchGatewayHealth(): Promise<GatewayHealthResponse> {
  const { data } = await apiClient.get<GatewayHealthResponse>('/health');
  return data;
}
