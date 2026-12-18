import axios from 'axios';

const SESSION_KEY_STORAGE = 'ugw_session_bearer_token';
const ACTIVE_ORG_STORAGE = 'ugw_active_org_id';

const rawApiBaseUrl = import.meta.env.VITE_API_BASE_URL;
export const API_BASE_URL =
  rawApiBaseUrl === undefined
    ? 'http://localhost:8000'
    : rawApiBaseUrl === '/'
      ? ''
      : rawApiBaseUrl.replace(/\/+$/, '');

export function getSessionToken(): string {
  try {
    return window.sessionStorage.getItem(SESSION_KEY_STORAGE) ?? '';
  } catch {
    return '';
  }
}

export function setSessionToken(token: string): void {
  const cleaned = token.trim();
  try {
    if (!cleaned) {
      window.sessionStorage.removeItem(SESSION_KEY_STORAGE);
    } else {
      window.sessionStorage.setItem(SESSION_KEY_STORAGE, cleaned);
    }
  } catch {
    // Ignore storage access errors in restricted frames
  }
}

export function clearSessionToken(): void {
  setSessionToken('');
}

export function getActiveOrgId(): string {
  try {
    return window.sessionStorage.getItem(ACTIVE_ORG_STORAGE) ?? '';
  } catch {
    return '';
  }
}

export function setActiveOrgId(orgId: string): void {
  const cleaned = orgId.trim();
  try {
    if (!cleaned) {
      window.sessionStorage.removeItem(ACTIVE_ORG_STORAGE);
    } else {
      window.sessionStorage.setItem(ACTIVE_ORG_STORAGE, cleaned);
    }
  } catch {
    // Ignore storage access errors in restricted frames
  }
}

export function clearActiveOrgId(): void {
  setActiveOrgId('');
}

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json',
    Accept: 'application/json',
  },
});

apiClient.interceptors.request.use((config) => {
  const token = getSessionToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  const activeOrgId = getActiveOrgId();
  if (activeOrgId) {
    config.headers['X-Organization-ID'] = activeOrgId;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    return Promise.reject(error);
  },
);
