import { Alert, Box, Button, Card, CardContent, Divider, Slider, Stack, Typography } from "@mui/material";
import Grid from "@mui/material/Grid2";
import CheckRoundedIcon from "@mui/icons-material/CheckRounded";
import { useMemo, useState } from "react";
import { Link as RouterLink } from "react-router-dom";
import { CtaBand } from "../components/CtaBand";
import { LegalTable } from "../components/Legal";
import { PageHero, Section, SectionHeading } from "../components/Section";
import { usePageMeta } from "../components/usePageTitle";
import { HELP_FACTS as F } from "../content/facts";
import { REGISTER_URL } from "../content/site";
import { brand, fonts } from "../theme";

/** Illustrative only. SecurePay charges nobody; these numbers show how a gateway might price.
 *  They are the gateway's own fee rules (content/facts.ts), the same as the seller terms. */
const RATE = F.feePercent / 100;
const FIXED = F.feeFixed;

type Plan = {
  name: string;
  price: string;
  unit: string;
  blurb: string;
  features: string[];
  cta: string;
  highlight: boolean;
  /** A page on this site (default /contact), or an address elsewhere such as the sign-up page. */
  to?: string;
  href?: string;
};

const PLANS: Plan[] = [
  {
    name: "Sandbox",
    price: "S$0",
    unit: "always",
    blurb: "Sign up and use everything in test mode, against the simulated bank.",
    features: ["Payment links and QR codes", "Card and PayNow (Scan and Pay) checkout", "Fraud screening on every payment", "The API, signed webhooks and test cards"],
    cta: "Start free in test mode",
    highlight: true,
    href: REGISTER_URL,
  },
  {
    name: "Standard",
    price: F.fee,
    unit: "per payment you receive",
    blurb: "How a launched version might charge, using the fee in our seller terms. No setup or monthly fee.",
    features: [
      "Everything in Sandbox",
      "No charge for blocked or declined attempts",
      "No fee for refunds, payouts or payment links",
      `Daily payouts to Kopi Bank after ${F.payoutHour}, and monthly statements`,
    ],
    cta: "Talk to us",
    highlight: false,
  },
  {
    name: "Custom",
    price: "Let’s talk",
    unit: "volume pricing",
    blurb: "For high volumes or special fraud needs, in a launched version.",
    features: ["Everything in Standard", "Custom fraud rules and policy", "Dedicated review queue", "Volume-based rates"],
    cta: "Contact us",
    highlight: false,
  },
];

/** What each part costs, from the seller terms (/seller-terms#fees) and the gateway's rules. */
const FEE_ROWS: string[][] = [
  ["A card payment", `${F.fee}, taken before the money reaches your balance`],
  ["A PayNow payment (Scan and Pay)", `${F.fee}, the same as a card`],
  ["Payment links and QR codes", "No fee to make or share them. Each payment on a link pays the payment fee"],
  ["A payment in a currency other than SGD", `${F.fxFee} of its SGD amount, on top of the payment fee`],
  ["A refund", "No fee. The payment fee isn’t returned"],
  ["A dispute", `${F.disputeFee}, kept whatever the outcome`],
  ["Payouts to Kopi Bank", `No fee. Every day after ${F.payoutHour} Singapore time, from ${F.payoutMin}`],
  ["Reserve", `${F.reserve} of each payment, held for ${F.reserveDays} days, then added to your balance`],
  ["Personal sellers (no UEN)", `Up to ${F.personalCap} a calendar month; each payment waits ${F.personalWaitDays} days before it is paid out`],
];

const FAQ = [
  {
    q: "Can I pay or get paid with SecurePay today?",
    a: "No. SecurePay is a university project. It runs against a simulated bank, accepts only test card numbers and moves no real money.",
  },
  {
    q: "Why show prices at all?",
    a: "A gateway’s pricing shapes its design: for example, not charging for blocked attempts means fraud screening must be cheap to run. The figures illustrate that; they aren’t an offer.",
  },
  {
    q: "Which currencies are supported?",
    a: `Through the API, a payment can be in eight currencies (SGD, USD, EUR, MYR, THB, IDR, PHP and JPY). Each is converted to Singapore dollars at a rate locked when the payment is made, with a ${F.fxFee} FX fee. Payment links and PayNow are in SGD. Every payment is ${F.minAmount} to ${F.maxAmount}, checked on its SGD amount.`,
  },
  { q: "Are refunds charged?", a: "There is no refund fee. Full and partial refunds are free, up to what the shopper paid, but the payment fee isn’t returned." },
  {
    q: "Can I sell without a registered business?",
    a: `Yes, as a personal seller: confirm who you are with Singpass and sell with payment links and QR codes, up to ${F.personalCap} a calendar month. Each payment waits ${F.personalWaitDays} days before it is paid out. Add a UEN later to move up to a business account.`,
  },
];

const FEE_TABLE = {
  color: "text.secondary",
  "& table": { width: "100%", minWidth: 480, borderCollapse: "collapse", fontSize: 15.5, lineHeight: 1.6 },
  "& th, & td": { textAlign: "left", verticalAlign: "top", py: 1.5, pr: 2, borderTop: `1px solid ${brand.line}` },
  "& th": { color: "text.primary", fontWeight: 600 },
  "& td:first-of-type": { color: "text.primary", fontWeight: 500 },
};

const fmt = (n: number) => `S$${n.toLocaleString("en-SG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default function Pricing() {
  usePageMeta(
    "Pricing",
    `Illustrative pricing for SecurePay, a student project that charges nobody: ${F.fee} per payment received, no fee for blocked attempts, refunds, payouts or payment links.`,
  );
  const [avg, setAvg] = useState(45);
  const [count, setCount] = useState(800);
  const fees = useMemo(() => count * (avg * RATE + FIXED), [avg, count]);

  return (
    <>
      <PageHero
        overline="Pricing"
        title="Example pricing"
        lead="SecurePay is a student project and charges nobody. The plans below show how a gateway like it could be priced if it were launched."
      />
      <Section>
        <Alert severity="warning" sx={{ mb: 5, borderRadius: 3, alignItems: "center" }}>
          <strong>Illustrative only.</strong> SecurePay is not a licensed payment provider. Nothing on this page is an offer of service.
        </Alert>
        <Grid container spacing={2.5}>
          {PLANS.map((p) => (
            <Grid key={p.name} size={{ xs: 12, md: 4 }}>
              <Card
                sx={{
                  height: "100%",
                  display: "flex",
                  flexDirection: "column",
                  ...(p.highlight ? { bgcolor: brand.navy, color: "#fff", borderColor: brand.navy } : {}),
                }}
              >
                <CardContent sx={{ p: 4, display: "flex", flexDirection: "column", flex: 1 }}>
                  <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 2 }}>
                    <Typography variant="h5" component="h2">{p.name}</Typography>
                    {p.highlight && (
                      <Box sx={{ bgcolor: brand.brassLight, color: brand.ink, px: 1.25, py: 0.25, borderRadius: 999, fontSize: 12.5, fontWeight: 700 }}>
                        Available now
                      </Box>
                    )}
                  </Stack>
                  <Typography sx={{ fontFamily: fonts.heading, fontWeight: 700, fontSize: 34, letterSpacing: "-0.02em", lineHeight: 1.1 }}>{p.price}</Typography>
                  <Typography sx={{ fontSize: 14, opacity: 0.7, mb: 2 }}>{p.unit}</Typography>
                  <Typography sx={{ opacity: 0.8, mb: 3, lineHeight: 1.6 }}>{p.blurb}</Typography>
                  <Divider sx={{ borderColor: p.highlight ? "rgba(255,255,255,0.15)" : undefined, mb: 2.5 }} />
                  <Stack spacing={1.25} sx={{ mb: 4, flex: 1 }}>
                    {p.features.map((f) => (
                      <Box key={f} sx={{ display: "flex", gap: 1.25 }}>
                        <CheckRoundedIcon sx={{ fontSize: 20, color: p.highlight ? brand.brassLight : brand.allow }} />
                        <Typography sx={{ fontSize: 15 }}>{f}</Typography>
                      </Box>
                    ))}
                  </Stack>
                  {p.href ? (
                    <Button href={p.href} target="_blank" rel="noopener" variant={p.highlight ? "contained" : "outlined"} color={p.highlight ? "secondary" : "primary"} size="large" fullWidth>
                      {p.cta}
                    </Button>
                  ) : (
                    <Button
                      component={RouterLink}
                      to={p.to ?? "/contact"}
                      variant={p.highlight ? "contained" : "outlined"}
                      color={p.highlight ? "secondary" : "primary"}
                      size="large"
                      fullWidth
                    >
                      {p.cta}
                    </Button>
                  )}
                </CardContent>
              </Card>
            </Grid>
          ))}
        </Grid>
      </Section>

      <Section tone="white" id="fees">
        <Grid container spacing={{ xs: 4, md: 8 }}>
          <Grid size={{ xs: 12, md: 5 }}>
            <SectionHeading
              overline="What each part costs"
              title="One fee per payment"
              lead="The same figures as our seller terms. Nothing is charged for a payment that is blocked, declined or never made."
            />
          </Grid>
          <Grid size={{ xs: 12, md: 7 }} sx={{ minWidth: 0 }}>
            <Box sx={FEE_TABLE}>
              <LegalTable head={["What", "Fee"]} label="What each part costs" rows={FEE_ROWS} />
            </Box>
            <Typography sx={{ color: "text.secondary", fontSize: 14, mt: 1 }}>
              Example figures, not an offer. The{" "}
              <Box component={RouterLink} to="/seller-terms" sx={{ color: brand.navy }}>
                seller terms
              </Box>{" "}
              set out the details.
            </Typography>
          </Grid>
        </Grid>
      </Section>

      <Section>
        <Grid container spacing={{ xs: 4, md: 8 }} alignItems="center">
          <Grid size={{ xs: 12, md: 5 }}>
            <SectionHeading
              overline="Fee calculator"
              title="What would a month cost?"
              lead="Move the sliders to see the illustrative Standard fee. Blocked and declined attempts are not counted."
            />
          </Grid>
          <Grid size={{ xs: 12, md: 7 }}>
            <Card>
              <CardContent sx={{ p: { xs: 3, md: 4 } }}>
                <Typography sx={{ fontWeight: 600, mb: 0.5 }}>Average payment: {fmt(avg)}</Typography>
                <Slider value={avg} min={1} max={500} onChange={(_, v) => setAvg(v as number)} aria-label="Average payment" sx={{ mb: 3 }} />
                <Typography sx={{ fontWeight: 600, mb: 0.5 }}>Successful payments a month: {count.toLocaleString("en-SG")}</Typography>
                <Slider value={count} min={10} max={10000} step={10} onChange={(_, v) => setCount(v as number)} aria-label="Payments a month" sx={{ mb: 3 }} />
                <Box
                  sx={{ p: 3, borderRadius: 3, bgcolor: brand.slate, display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 1 }}
                >
                  <Typography sx={{ color: "text.secondary" }}>Illustrative monthly fees</Typography>
                  <Typography sx={{ fontFamily: fonts.heading, fontWeight: 700, fontSize: 32 }}>{fmt(fees)}</Typography>
                </Box>
                <Typography sx={{ color: "text.secondary", fontSize: 13, mt: 1.5 }}>On {fmt(avg * count)} of sales. Example figures, not a quote.</Typography>
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      </Section>

      <Section tone="white">
        <SectionHeading overline="FAQ" title="Questions about pricing" />
        <Grid container spacing={4}>
          {FAQ.map((f) => (
            <Grid key={f.q} size={{ xs: 12, md: 6 }}>
              <Typography sx={{ fontWeight: 600, fontSize: 18, mb: 1 }}>{f.q}</Typography>
              <Typography sx={{ color: "text.secondary", lineHeight: 1.7 }}>{f.a}</Typography>
            </Grid>
          ))}
        </Grid>
      </Section>
      <CtaBand />
    </>
  );
}
