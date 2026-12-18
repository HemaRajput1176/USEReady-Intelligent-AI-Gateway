import { apiClient } from './apiClient';
import type {
  RoutingDiagnosticsResponse,
  RoutingPolicyDeleteResponse,
  RoutingPolicyItem,
  RoutingPolicyListResponse,
  RoutingPolicyWritePayload,
  RoutingSimulateRequest,
  RoutingSimulateResponse,
} from '@/types/routing';

export async function fetchRoutingPolicies(): Promise<RoutingPolicyListResponse> {
  const { data } = await apiClient.get<RoutingPolicyListResponse>('/admin/routing-policies');
  return data;
}

export async function createRoutingPolicy(
  payload: RoutingPolicyWritePayload,
): Promise<RoutingPolicyItem> {
  const { data } = await apiClient.post<RoutingPolicyItem>('/admin/routing-policies', payload);
  return data;
}

export async function updateRoutingPolicy(
  policyId: string,
  payload: RoutingPolicyWritePayload,
): Promise<RoutingPolicyItem> {
  const { data } = await apiClient.put<RoutingPolicyItem>(
    `/admin/routing-policies/${encodeURIComponent(policyId)}`,
    payload,
  );
  return data;
}

export async function deleteRoutingPolicy(
  policyId: string,
): Promise<RoutingPolicyDeleteResponse> {
  const { data } = await apiClient.delete<RoutingPolicyDeleteResponse>(
    `/admin/routing-policies/${encodeURIComponent(policyId)}`,
  );
  return data;
}

export async function simulateRoutingPolicy(
  payload: RoutingSimulateRequest,
): Promise<RoutingSimulateResponse> {
  const { data } = await apiClient.post<RoutingSimulateResponse>(
    '/admin/routing-policies/simulate',
    payload,
  );
  return data;
}

export async function fetchRoutingDiagnostics(): Promise<RoutingDiagnosticsResponse> {
  const { data } = await apiClient.get<RoutingDiagnosticsResponse>(
    '/admin/routing-policies/diagnostics',
  );
  return data;
}
