export interface ApiKeySummary {
  key_id: string;
  name: string;
  key_prefix: string;
  role: 'gateway' | 'admin' | string;
  is_active: boolean;
  rpm_limit: number | null;
  tpm_limit: number | null;
  created_by: string;
  revoked_by: string | null;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface ApiKeyCreatePayload {
  name: string;
  role: 'gateway' | 'admin';
  rpm_limit?: number | null;
  tpm_limit?: number | null;
  expires_in_days?: number | null;
}

export interface ApiKeyCreateResponse {
  api_key: string;
  item: ApiKeySummary;
}

export interface ApiKeyListResponse {
  database_connected: boolean;
  total: number;
  items: ApiKeySummary[];
}

export interface ApiKeyRevokeResponse {
  revoked: boolean;
  audit_persisted: boolean;
  item: ApiKeySummary;
}

export interface AdminAuditLogItem {
  id: string;
  action: string;
  target_type: string;
  target_id: string;
  actor_subject: string;
  actor_key_id: string | null;
  request_id: string;
  detail: string | null;
  created_at: string;
}

export interface AdminAuditLogListResponse {
  database_connected: boolean;
  total: number;
  limit: number;
  offset: number;
  items: AdminAuditLogItem[];
}
