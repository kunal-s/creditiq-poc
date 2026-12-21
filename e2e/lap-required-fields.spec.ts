// Loan against property: the gate before credit review asks for the bare minimum each applicant and each
// property must show in the documents received (config/lap_required_fields.yaml; LAP FRD L-11, L-12), as
// business banking's asks for its required fields (readiness-panel.spec.ts). Each gap names the applicant or
// the property, and the case may still be sent to credit review with a reason. Every name here is fictional.
import { expect, test, type Page } from "@playwright/test";
import { LAP_CASE, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, scrollsSideways, signedIn } from "./support/api";

const PAN_CHECK = "Applicant's PAN agrees across their documents";

/** The LAP case's gate as the engine works it out: every login requirement met, two required fields
 * not shown in the documents received. */
function withGaps(api: MockApi, sent: { body: unknown }) {
  api.on("GET", new RegExp(`^/api/cases/${LAP_CASE}/progress$`), () => ({
    json: {
      ...api.progress(LAP_CASE),
      gate: {
        open: false,
        can_open: false,
        open_exceptions: 0,
        blocking_open: 0,
        score_pct: 90,
        gate_pct: 85,
        blockers: ["required_fields"],
        required_fields: [
          { field: "pan:a1", label: "Nisha Kale: PAN", stops: [PAN_CHECK] },
          { field: "owners:p1", label: "Property 1 (Pune 411038): owners", stops: [] },
        ],
      },
    },
  }));
  api.on("POST", new RegExp(`^/api/cases/${LAP_CASE}/assessment$`), (req) => {
    sent.body = req.postDataJSON();
    return { json: api.cases.find((c) => c.id === LAP_CASE) };
  });
  return api;
}

async function openReadiness(page: Page, sent = { body: null as unknown }) {
  const api = withGaps(withLapCase(new MockApi()), sent);
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/completeness`);
  await expect(page.getByTestId("create-case-panel")).toBeVisible();
  return sent;
}

test("each required field not shown is named for its applicant or property, and holds the case", async ({
  page,
}) => {
  await openReadiness(page);
  const panel = page.getByTestId("create-case-panel");
  const tile = panel.locator('[data-testid="gate-condition"][data-condition="required_fields"]');
  await expect(tile).toHaveAttribute("data-met", "false");
  await expect(tile).toContainText("Required fields");
  const gaps = tile.getByTestId("required-field-gap");
  await expect(gaps).toHaveCount(2);
  await expect(gaps.nth(0)).toHaveAttribute("data-field", "pan:a1");
  await expect(gaps.nth(0)).toHaveText(`Nisha Kale: PANNeeded for ${PAN_CHECK}`);
  await expect(gaps.nth(1)).toHaveText("Property 1 (Pune 411038): owners");
  await expect(panel.getByTestId("gate-progress")).toContainText("3 of 4 conditions met");
  await expect(panel.getByTestId("gate-progress")).toHaveAttribute(
    "title",
    /every required detail of each applicant and property/,
  );
  const send = panel.getByTestId("create-case");
  await expect(send).toHaveText("Send to credit review");
  await expect(send).toBeDisabled();
  await expect(send).toHaveAttribute("title", /2 required field\(s\) not found/);
});

test("the case goes to credit review with the gaps open only with a reason", async ({ page }) => {
  const sent = await openReadiness(page);
  await page.getByTestId("create-anyway-open").click();
  const submit = page.getByTestId("create-anyway-submit");
  await expect(submit).toBeDisabled();
  await page.getByTestId("create-anyway-reason").fill("PAN copy follows with the signed form.");
  await submit.click();
  await expect.poll(() => sent.body).toEqual({ reason: "PAN copy follows with the signed form." });
});

test.describe("at phone width", () => {
  test.use({ viewport: { width: 400, height: 860 }, isMobile: true, hasTouch: true });

  test("the required fields fit a phone", async ({ page }) => {
    await openReadiness(page);
    await expect(page.getByTestId("required-field-gap").first()).toBeVisible();
    expect(await scrollsSideways(page)).toBe(false);
  });
});
