// v2 small-merchant revision (docs/v2/SIGN-UP.md): the getting-started checklist on the
// Overview page for merchant operators. The gateway works out each step from what happened
// (a link made, a test payment paid, approved to go live); the only step it cannot see is
// sharing the link, which the seller ticks off. The card can be hidden and shown again.
import { Box, Button, LinearProgress, Link as MuiLink, Stack, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, post, type ChecklistKey, type OwnMerchant } from "../api/client";
import { ErrorAlert, Section, SrOnly } from "./ui";

const STEPS: Record<ChecklistKey, { title: string; text: string; to?: string; action?: string }> = {
  verify_email: { title: "Confirm your email", text: "Done when you opened the link we emailed you." },
  create_link: { title: "Make a payment link", text: "Name what you sell and its price. You get a link and a QR code.", to: "/payment-links", action: "Make a link" },
  test_payment: { title: "Pay it once in test mode", text: "Open your link and pay with a test card. No real money moves.", to: "/payment-links", action: "Open my links" },
  share_link: { title: "Share your link", text: "Put it in your Instagram bio, a chat or print the QR code." },
  go_live: { title: "Go live", text: "Send your bank account once so we can pay you real money.", to: "/go-live", action: "Go live" },
};

function Tick({ done }: { done: boolean }) {
  return (
    <Box aria-hidden sx={{
      width: 22, height: 22, borderRadius: "50%", flexShrink: 0, mt: "2px",
      display: "grid", placeItems: "center", fontSize: 14, fontWeight: 700,
      bgcolor: done ? "#1F9D63" : "transparent", color: "#fff",
      border: done ? "none" : "2px solid #C9D1DC",
    }}>{done ? "✓" : ""}</Box>
  );
}

export function GetStarted() {
  const client = useQueryClient();
  const own = useQuery({ queryKey: ["own-merchant"], queryFn: () => api<OwnMerchant>("/merchant") });
  const mark = useMutation({
    mutationFn: (action: "shared" | "dismiss" | "show") => post<OwnMerchant>("/merchant/checklist", { action }),
    onSuccess: (merchant) => client.setQueryData(["own-merchant"], merchant),
  });
  const list = own.data?.checklist;
  // Says nothing when the gateway is older or cannot answer: the checklist is a helper, not a page.
  if (!list) return null;
  if (list.dismissed) {
    return (
      <Box>
        <Button size="small" onClick={() => mark.mutate("show")} disabled={mark.isPending}>Show getting started</Button>
        <ErrorAlert error={mark.error} />
      </Box>
    );
  }
  const steps = list.steps.filter((s) => s.available !== false);
  // Before payment links are installed there is no links page to send the seller to.
  const noLinks = list.steps.some((s) => s.key === "create_link" && s.available === false);
  const done = steps.filter((s) => s.done).length;
  return (
    <Section
      title={list.complete ? "You are all set" : "Get started"}
      action={<Button size="small" onClick={() => mark.mutate("dismiss")} disabled={mark.isPending}>Hide</Button>}
    >
      <Typography variant="body2" color="text.secondary">{done} of {steps.length} done</Typography>
      <LinearProgress variant="determinate" value={(100 * done) / steps.length} aria-label="Getting started progress"
        sx={{ my: 1.5, height: 6, borderRadius: 3 }} />
      <Stack component="ol" gap={1.5} sx={{ listStyle: "none", p: 0, m: 0 }}>
        {steps.map((s) => {
          const step = STEPS[s.key];
          return (
            <Stack component="li" key={s.key} direction="row" gap={1.5} alignItems="flex-start">
              <Tick done={s.done} />
              <Box flex={1}>
                <Typography fontWeight={600} sx={{ textDecoration: s.done ? "line-through" : "none" }}>
                  {step.title}<SrOnly>{s.done ? " (done)" : " (to do)"}</SrOnly>
                </Typography>
                {!s.done && <Typography variant="body2" color="text.secondary">{step.text}</Typography>}
              </Box>
              {!s.done && step.to && !(noLinks && step.to === "/payment-links") && (
                <MuiLink component={Link} to={step.to} variant="body2" sx={{ whiteSpace: "nowrap", mt: "2px" }}>
                  {step.action}
                </MuiLink>
              )}
              {!s.done && s.key === "share_link" && (
                <Button size="small" variant="outlined" onClick={() => mark.mutate("shared")} disabled={mark.isPending}>
                  I shared it
                </Button>
              )}
            </Stack>
          );
        })}
      </Stack>
      {mark.error && <ErrorAlert error={mark.error} />}
    </Section>
  );
}
