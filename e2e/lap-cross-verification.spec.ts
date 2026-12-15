// The Cross-verification tab on a loan against property case (engine/lap/crosschecks/): the same board
// as business banking's, with LAP's areas and checks, each for an applicant or a property (the finding's
// scope), in LAP's words. Test ids: xv-overview, xv-area-card-<area>.
import { expect, test } from "@playwright/test";
import { XV_RUN, xvFinding, xvItem, xvView } from "./fixtures/data";
import { LAP_CASE, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, signedIn } from "./support/api";

const RULES: [string, "identity" | "income" | "accounts" | "obligations" | "property"][] = [
  ["XL-20", "identity"],
  ["XL-23", "income"],
  ["XL-24", "accounts"],
  ["XL-11", "obligations"],
  ["XL-13", "property"],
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
            rule_id: "XL-20",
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
            rule_id: "XL-23",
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
            rule_id: "XL-24",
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
            id: "fnd-emi",
            rule_id: "XL-11",
            title: "Declared instalments against the loans evidenced · Aditya Varma Pendyala",
            area: "obligations",
            outcome: "fail",
            severity: "serious",
            blocking: false,
            explanation:
              "Aditya Varma Pendyala declared instalments of INR 24,300 a month; the credit bureau report and the bank statements show INR 46,200.",
            scope: "Aditya Varma Pendyala",
          }),
        ),
        xvItem(
          xvFinding({
            id: "fnd-deed",
            rule_id: "XL-13",
            title: "Owners on the title document are on the application · Property 1 (Pune 411038)",
            area: "property",
            outcome: "incomplete",
            severity: "serious",
            blocking: false,
            explanation: "Property title not on file.",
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
    ["obligations", "Existing obligations"],
    ["property", "Property"],
  ] as const) {
    await expect(page.getByTestId(`xv-area-card-${area}`)).toContainText(title);
  }
  // LAP's own words for an area business banking also has.
  await expect(page.getByTestId("xv-area-card-identity")).toContainText(
    "Whether each applicant's PAN, name, date of birth, Aadhaar and residence agree across their documents and the application, and the field investigation bears them out.",
  );
  await expect(page.getByTestId("xv-area-card-income")).toContainText(
    "Whether each applicant's declared income is supported by their returns, salary slips, Form 16, rent agreements, GST returns and bank credits.",
  );
});
