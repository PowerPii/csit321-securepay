// The signed-in staff member. The backend decides what each role may do; this only hides
// pages a role cannot use (with an "Access denied" message) and sends signed-out visitors to D1.
import { Button, CircularProgress, Stack, Typography } from "@mui/material";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, type ReactNode } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { api, ApiError, type Role, type Staff } from "./api/client";

const StaffContext = createContext<Staff | null>(null);

export function useStaff(): Staff {
  const staff = useContext(StaffContext);
  if (!staff) throw new Error("useStaff outside RequireStaff");
  return staff;
}

export function useMe() {
  return useQuery<Staff, ApiError>({
    queryKey: ["me"],
    queryFn: () => api<Staff>("/me"),
    retry: false,
    staleTime: 60_000,
  });
}

export function useSignOut() {
  const client = useQueryClient();
  return async (reason?: "idle") => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    client.clear();
    window.location.assign(`${import.meta.env.BASE_URL}login${reason ? `?ended=${reason}` : ""}`);
  };
}

export function RequireStaff({ children }: { children: ReactNode }) {
  const me = useMe();
  const location = useLocation();
  if (me.isPending) {
    return (
      <Stack alignItems="center" justifyContent="center" height="100vh">
        <CircularProgress />
      </Stack>
    );
  }
  if (me.isError || !me.data) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  return <StaffContext.Provider value={me.data}>{children}</StaffContext.Provider>;
}

/** Pages per role (URS 3.3 access control matrix). */
export const CAN: Record<string, Role[]> = {
  payments: ["merchant_operator", "fraud_analyst", "administrator"],
  reviews: ["fraud_analyst", "administrator"],
  alerts: ["fraud_analyst", "administrator"],
  reports: ["fraud_analyst", "administrator"],
  insights: ["fraud_analyst", "administrator"],
  redteam: ["fraud_analyst", "administrator"],
  stream: ["fraud_analyst", "administrator"],
  models: ["fraud_analyst", "administrator"],
  search: ["fraud_analyst", "administrator"],
  blocklist: ["fraud_analyst", "administrator"],
  rules: ["fraud_analyst", "administrator"],
  merchants: ["administrator"],
  audit: ["administrator"],
  security: ["administrator"],
  accounts: ["administrator"],
  limits: ["administrator"],
  integrity: ["administrator"],
  network: ["administrator"],
  keys: ["merchant_operator"],
  golive: ["merchant_operator"],
  webhooks: ["merchant_operator", "administrator"],
  balance: ["merchant_operator", "administrator"],
  cards: ["merchant_operator", "administrator"],
  links: ["merchant_operator"],
  disputes: ["merchant_operator", "administrator"],
  // v2 seller upgrade (24 Dec 2026)
  sales: ["merchant_operator", "administrator"],
  customers: ["merchant_operator"],
  apirequests: ["merchant_operator", "administrator"],
};

export function RoleGate({ page, children }: { page: keyof typeof CAN; children: ReactNode }) {
  const staff = useStaff();
  // UC-34 / UC-41: say that access is denied rather than moving the person elsewhere without
  // a word. The gateway refuses (403) and logs any API call from a role without the right.
  if (!CAN[page].includes(staff.role)) {
    return (
      <Stack gap={2} alignItems="flex-start" role="alert">
        <Typography variant="h5" component="h1">Access denied</Typography>
        <Typography color="text.secondary">
          Your role cannot use this page. Ask an administrator if you need access.
        </Typography>
        <Button component={Link} to="/payments" variant="outlined">Go to Payments</Button>
      </Stack>
    );
  }
  return <>{children}</>;
}
