import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  clearActiveOrgId,
  clearSessionToken,
  getActiveOrgId,
  getSessionToken,
  setActiveOrgId,
  setSessionToken,
} from '@/services/apiClient';
import { saasService } from '@/services/saasService';
import type { SaasAuthResponse } from '@/types/saas';

export function useSaasSession() {
  const queryClient = useQueryClient();
  const token = getSessionToken();
  const isSaasToken = token.startsWith('usess_');

  const query = useQuery({
    queryKey: ['saas', 'me', token, getActiveOrgId()],
    queryFn: () => saasService.getMe(),
    enabled: isSaasToken,
    retry: false,
  });

  const applyAuthSession = (res: SaasAuthResponse) => {
    setSessionToken(res.access_token);
    if (res.active_organization?.id) {
      setActiveOrgId(res.active_organization.id);
    } else {
      clearActiveOrgId();
    }
    void queryClient.invalidateQueries();
  };

  const switchOrganization = async (orgId: string) => {
    const updated = await saasService.switchOrg(orgId);
    setActiveOrgId(updated.id);
    await queryClient.invalidateQueries();
    return updated;
  };

  const logout = async () => {
    try {
      if (getSessionToken().startsWith('usess_')) {
        await saasService.logout();
      }
    } finally {
      clearSessionToken();
      clearActiveOrgId();
      await queryClient.invalidateQueries();
    }
  };

  const activeOrg = query.data?.active_organization ?? null;

  return {
    ...query,
    isSaasToken,
    user: query.data?.user ?? null,
    activeOrg,
    organizations: query.data?.organizations ?? [],
    applyAuthSession,
    switchOrganization,
    logout,
  };
}
