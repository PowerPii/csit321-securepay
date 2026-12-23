import { Box, Button, Card, CardActionArea, Container, Link, Stack, Typography } from "@mui/material";
import Grid from "@mui/material/Grid2";
import ArrowForwardRoundedIcon from "@mui/icons-material/ArrowForwardRounded";
import { Fragment, type ReactNode } from "react";
import { Link as RouterLink, useParams } from "react-router-dom";
import { PageHero, Section } from "../components/Section";
import { usePageMeta } from "../components/usePageTitle";
import { REGISTER_URL } from "../content/site";
import { AUDIENCE_LABEL, HELP_ARTICLES, HELP_BY_SLUG, type HelpArticle, type HelpAudience, type HelpBlock } from "../content/help";
import { brand } from "../theme";
import NotFound from "./NotFound";

/* The help centre: /help lists the articles for sellers and for shoppers, /help/<slug> shows
   one. The articles are in src/content/help.ts. */

/** Text with [label](/path) links: a path on this site is a router link, anything else opens
 *  in a new tab. */
export function RichText({ text }: { text: string }) {
  const parts: ReactNode[] = [];
  const pattern = /\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    const at = m.index ?? 0;
    if (at > last) parts.push(text.slice(last, at));
    const [, label, href] = m;
    parts.push(
      href.startsWith("/") ? (
        <Link key={at} component={RouterLink} to={href}>
          {label}
        </Link>
      ) : (
        <Link key={at} href={href} target="_blank" rel="noopener">
          {label}
        </Link>
      ),
    );
    last = at + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return <>{parts.map((p, i) => <Fragment key={i}>{p}</Fragment>)}</>;
}

function Block({ block }: { block: HelpBlock }) {
  switch (block.kind) {
    case "h":
      return (
        <Typography variant="h2" sx={{ fontSize: { xs: 21, md: 24 }, color: brand.navy, mt: 5, mb: 1.5 }}>
          {block.text}
        </Typography>
      );
    case "list":
    case "steps":
      return (
        <Box component={block.kind === "steps" ? "ol" : "ul"} sx={{ m: 0, mb: 2, pl: 3, "& li": { mb: 1, pl: 0.5 } }}>
          {block.items.map((item) => (
            <li key={item}>
              <RichText text={item} />
            </li>
          ))}
        </Box>
      );
    case "note":
      return (
        <Box sx={{ bgcolor: brand.mist, borderLeft: `3px solid ${brand.brass}`, borderRadius: "0 8px 8px 0", px: 2.5, py: 2, my: 3 }}>
          <RichText text={block.text} />
        </Box>
      );
    default:
      return (
        <Box component="p" sx={{ m: 0, mb: 2 }}>
          <RichText text={block.text} />
        </Box>
      );
  }
}

function ArticleCard({ article }: { article: HelpArticle }) {
  return (
    <Card variant="outlined" sx={{ height: "100%", borderColor: brand.line }}>
      <CardActionArea component={RouterLink} to={`/help/${article.slug}`} sx={{ height: "100%", p: 3, display: "flex", flexDirection: "column", alignItems: "stretch" }}>
        <Typography component="h3" sx={{ fontWeight: 600, fontSize: 18, color: brand.navy, mb: 1 }}>
          {article.title}
        </Typography>
        <Typography sx={{ color: "text.secondary", fontSize: 15.5, lineHeight: 1.6, flex: 1 }}>{article.summary}</Typography>
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, mt: 2, color: brand.navy, fontWeight: 600, fontSize: 14.5 }}>
          Read <ArrowForwardRoundedIcon fontSize="small" aria-hidden="true" />
        </Box>
      </CardActionArea>
    </Card>
  );
}

function AudienceSection({ audience, lead }: { audience: HelpAudience; lead: string }) {
  const articles = HELP_ARTICLES.filter((a) => a.audience === audience);
  return (
    <Box component="section" aria-labelledby={`help-${audience}`} id={audience} sx={{ scrollMarginTop: 96, mb: { xs: 7, md: 9 } }}>
      <Typography id={`help-${audience}`} variant="h2" sx={{ fontSize: { xs: 26, md: 32 }, color: brand.navy, mb: 1 }}>
        {AUDIENCE_LABEL[audience]}
      </Typography>
      <Typography sx={{ color: "text.secondary", mb: 3, fontSize: 16.5 }}>{lead}</Typography>
      <Grid container spacing={2.5}>
        {articles.map((a) => (
          <Grid key={a.slug} size={{ xs: 12, sm: 6, md: 4 }}>
            <ArticleCard article={a} />
          </Grid>
        ))}
      </Grid>
    </Box>
  );
}

export function HelpHome() {
  usePageMeta("Help centre", "Plain answers for sellers taking payments with SecurePay, from getting started and payment links to payouts, refunds and disputes, and for shoppers paying a shop that uses it.");
  return (
    <>
      <PageHero overline="Help centre" title="How can we help?" lead="Plain answers for sellers taking payments with SecurePay, and for shoppers paying a shop that uses it.">
        <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} sx={{ mt: 4 }}>
          <Button href={REGISTER_URL} target="_blank" rel="noopener" variant="contained" size="large">
            Start selling
          </Button>
          <Button component={RouterLink} to="/help/getting-started" size="large" sx={{ color: brand.navy }} endIcon={<ArrowForwardRoundedIcon />}>
            New here? Get started
          </Button>
        </Stack>
      </PageHero>
      <Section tone="white" py={{ xs: 6, md: 9 }}>
        <AudienceSection audience="sellers" lead="Setting up, taking payments, getting paid, and what to do when something goes wrong." />
        <AudienceSection audience="shoppers" lead="Paying, finding a payment, and getting your money back." />
        <Typography sx={{ color: "text.secondary", fontSize: 16 }}>
          Can’t find your answer? Check the{" "}
          <Link component={RouterLink} to="/status">
            status page
          </Link>{" "}
          to see if something isn’t working, or{" "}
          <Link component={RouterLink} to="/contact">
            contact us
          </Link>
          .
        </Typography>
      </Section>
    </>
  );
}

export function HelpArticlePage() {
  const { slug = "" } = useParams();
  const article = HELP_BY_SLUG[slug];
  usePageMeta(article ? article.title : "Page not found", article?.summary);
  if (!article) return <NotFound />;
  const related = (article.related ?? []).map((s) => HELP_BY_SLUG[s]).filter(Boolean);
  return (
    <>
      <Box sx={{ bgcolor: brand.slate, pt: { xs: 5, md: 8 }, pb: { xs: 5, md: 7 } }}>
        <Container maxWidth="lg">
          <Box component="nav" aria-label="Breadcrumb" sx={{ fontSize: 14.5, color: "text.secondary", mb: 2 }}>
            <Link component={RouterLink} to="/help" underline="hover" sx={{ color: "inherit" }}>
              Help centre
            </Link>
            {" / "}
            <Link component={RouterLink} to={`/help#${article.audience}`} underline="hover" sx={{ color: "inherit" }}>
              {AUDIENCE_LABEL[article.audience]}
            </Link>
          </Box>
          <Typography variant="h1" sx={{ fontSize: { xs: 34, md: 48 }, maxWidth: 820, mb: 2, color: brand.navy }}>
            {article.title}
          </Typography>
          <Typography sx={{ fontSize: { xs: 17, md: 19 }, color: "text.secondary", maxWidth: 680, lineHeight: 1.6 }}>{article.summary}</Typography>
        </Container>
      </Box>
      <Section tone="white" py={{ xs: 6, md: 8 }}>
        <Box component="article" sx={{ maxWidth: 720, color: "text.secondary", fontSize: 17, lineHeight: 1.75, "& strong": { color: "text.primary" } }}>
          {article.body.map((b, i) => (
            <Block key={i} block={b} />
          ))}
        </Box>
        {related.length > 0 && (
          <Box component="aside" aria-labelledby="related-help" sx={{ mt: 8 }}>
            <Typography id="related-help" variant="h2" sx={{ fontSize: 20, color: brand.navy, mb: 2 }}>
              Related articles
            </Typography>
            <Grid container spacing={2.5}>
              {related.map((a) => (
                <Grid key={a.slug} size={{ xs: 12, sm: 6, md: 4 }}>
                  <ArticleCard article={a} />
                </Grid>
              ))}
            </Grid>
          </Box>
        )}
        <Typography sx={{ color: "text.secondary", fontSize: 15.5, mt: 6 }}>
          Still stuck?{" "}
          <Link component={RouterLink} to="/contact">
            Contact us
          </Link>{" "}
          and we’ll help.
        </Typography>
      </Section>
    </>
  );
}
