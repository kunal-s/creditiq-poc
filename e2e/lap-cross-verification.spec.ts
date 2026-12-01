// The Cross-verification tab on a loan against property case (engine/lap/crosschecks.py): the same board
// as business banking's, with LAP's areas and checks, each for an applicant or a property (the finding's
// scope), in LAP's words. Test ids: xv-overview, xv-area-card-<area>.
import { expect, test } from "@playwright/test";
import { XV_RUN, xvFinding, xvItem, xvView } from "./fixtures/data";
import { LAP_CASE, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, signedIn } from "./support/api";

const RULES: [string, "identity" | "income" | "accounts" | "property"][] = [
  ["LX-01", "identity"],
  ["LX-05", "income"],
  ["LX-07", "accounts"],
  ["LX-09", "property"],
];

function lapBoard(api: MockApi): MockApi {
  api.xvRules = RULES;
  api.boards.set(
    LAP_CASE,
    xvView(
      LAP_CASE,
      [
        xvItem(
          xvFinding({
            id: "fnd-pan",
            rule_id: "LX-01",
            title: "Applicant's PAN agrees across their documents · Nisha Kale",
            area: "identity",
            outcome: "fail",
            severity: "serious",
            blocking: false,
            explanation:
              "Identity proof (scan_0002.pdf) shows the PAN ZZZPZ9999Z for Nisha Kale; the application form gives ABCPK1234L.",
            scope: "Nisha Kale",
          }),
        ),
        xvItem(
          xvFinding({
            id: "fnd-income",
            rule_id: "LX-05",
            title: "Declared income against the income tax return · Nisha Kale",
            area: "income",
            outcome: "pass",
            severity: "serious",
            blocking: false,
            explanation: "The return's income is within 25% of the income declared.",
            scope: "Nisha Kale",
          }),
        ),
        xvItem(
          xvFinding({
            id: "fnd-bank",
            rule_id: "LX-07",
            title: "Bank statements are in an applicant's name",
            area: "accounts",
            outcome: "pass",
            severity: "moderate",
            blocking: false,
            explanation: "Every bank statement is in the name of an applicant.",
          }),
        ),
        xvItem(
          xvFinding({
            id: "fnd-deed",
            rule_id: "LX-09",
            title: "Owners on the sale deed are on the application · Property 1 (Pune 411038)",
            area: "property",
            outcome: "incomplete",
            severity: "serious",
            blocking: false,
            explanation: "Sale deeds are not read for values, so this check cannot run yet.",
            scope: "Property 1 (Pune 411038)",
          }),
        ),
      ],
      XV_RUN,
      RULES,
    ),
  );
  return api;
}

test("a loan against property case has the Cross-verification tab, with LAP's areas and checks", async ({
  page,
}) => {
  const api = lapBoard(withLapCase(new MockApi()));
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/cross-verification`);
  await expect(page.getByTestId("xv-overview")).toBeVisible();
  for (const [area, title] of [
    ["identity", "Identity consistency"],
    ["income", "Income"],
    ["accounts", "Bank accounts"],
    ["property", "Property"],
  ] as const) {
    await expect(page.getByTestId(`xv-area-card-${area}`)).toContainText(title);
  }
  // LAP's own words for an area business banking also has.
  await expect(page.getByTestId("xv-area-card-identity")).toContainText(
    "Whether each applicant's PAN, name and Aadhaar agree across their documents and the application.",
  );
  await expect(page.getByTestId("xv-area-card-income")).toContainText(
    "Whether each applicant's declared income is supported by their returns and salary credits.",
  );
});
