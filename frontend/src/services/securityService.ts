import { apiClient } from './apiClient';
import type {
  AdminAuditLogListResponse,
  ApiKeyCreatePayload,
  ApiKeyCreateResponse,
  ApiKeyListResponse,
  ApiKeyRevokeResponse,
} from '@/types/security';

export async function fetchApiKeys(includeRevoked = true): Promise<ApiKeyListResponse> {
  const { data } = await apiClient.get<ApiKeyListResponse>('/admin/api-keys', {
    params: { include_revoked: includeRevoked },
  });
  return data;
}

export async function createApiKey(
  payload: ApiKeyCreatePayload,
): Promise<ApiKeyCreateResponse> {
  const { data } = await apiClient.post<ApiKeyCreateResponse>('/admin/api-keys', payload);
  return data;
}

export async function revokeApiKey(keyId: string): Promise<ApiKeyRevokeResponse> {
  const { data } = await apiClient.post<ApiKeyRevokeResponse>(
    `/admin/api-keys/${encodeURIComponent(keyId)}/revoke`,
  );
  return data;
}

export async function fetchAuditLogs(
  limit = 25,
  offset = 0,
): Promise<AdminAuditLogListResponse> {
  const { data } = await apiClient.get<AdminAuditLogListResponse>('/admin/audit-logs', {
    params: { limit, offset },
  });
  return data;
}
