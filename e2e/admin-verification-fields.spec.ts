// Verification fields on Settings: each cross-verification rule says how it works, opens whole in
// an editor (its sources, how they are compared, over which years), and a new rule is added, checked
// and tried on an appraisal there, then reviewed and published with the screen's other changes.
import { expect, test, type Page } from "@playwright/test";
import { ADMIN, ANALYST, VF_CATALOGUE, VF_RULES } from "./fixtures/data";
import { MockApi, signedIn } from "./support/api";

async function openSettings(page: Page, user = ADMIN) {
  const api = new MockApi();
  api.verificationCatalogue = structuredClone(VF_CATALOGUE);
  api.settings = { ...api.settings, rules: structuredClone(VF_RULES) };
  await signedIn(page, api, user);
  await page.goto("/admin/settings");
  await expect(page.getByTestId("settings-rules")).toBeVisible();
  return api;
}

const sheet = (page: Page) => page.getByTestId("xv-field-sheet");

test("each rule says in one line what it reads and how it compares", async ({ page }) => {
  await openSettings(page);
  await expect(page.getByTestId("xv-field-summary-VF-02")).toHaveText(
    "GSTR-3B, Commercial bureau report · Must be identical",
  );
  await expect(page.getByTestId("xv-field-summary-VF-07")).toHaveText(
    "Audited financial statements, Income tax return · Amounts within a limit · the last 2 completed years · within 10% of Audited financial statements",
  );
});

test("a rule opens whole: its sources, and its comparison over the completed years", async ({
  page,
}) => {
  await openSettings(page);
  await page.getByTestId("xv-field-open-VF-07").click();
  await expect(sheet(page)).toBeVisible();
  await expect(page.getByTestId("xv-field-title")).toContainText("Profit before tax");
  const rows = sheet(page).getByTestId("xv-source-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0).getByTestId("xv-source-doc")).toHaveValue(
    "audited_financial_statements",
  );
  await expect(rows.nth(1).getByTestId("xv-source-doc")).toHaveValue("income_tax_return");
  await expect(page.getByTestId("xv-compare-years-method")).toHaveValue("amount");
  await expect(page.getByTestId("xv-compare-years-limit")).toHaveValue("profit_variance");
  // With years, the comparison is the years'; there is no separate one for the rule.
  await expect(page.getByTestId("xv-field-compare")).toHaveCount(0);
  await expect(page.getByTestId("xv-field-clean")).toBeVisible();
  // Nothing changed yet: nothing to keep.
  await expect(page.getByTestId("xv-field-keep")).toBeDisabled();
});

test("a new rule is built from document fields, checked, kept and published", async ({ page }) => {
  const api = await openSettings(page);
  await page.getByTestId("xv-field-add").click();
  await expect(page.getByTestId("xv-field-title")).toContainText("VF-08");
  await page.getByTestId("xv-field-name").fill("Legal name (returns and bureau)");

  const rows = sheet(page).getByTestId("xv-source-row");
  await expect(rows).toHaveCount(2);
  // Unfilled, the sources are problems, and the rule cannot be kept.
  await expect(page.getByTestId("xv-field-problems")).toContainText("Source 1");
  await expect(page.getByTestId("xv-field-keep")).toBeDisabled();

  await rows.nth(0).getByTestId("xv-source-doc").selectOption("gstr_3b");
  await rows.nth(0).getByTestId("xv-source-reads").selectOption({ label: "Legal name" });
  await rows.nth(1).getByTestId("xv-source-doc").selectOption("commercial_bureau_report");
  await rows.nth(1).getByTestId("xv-source-reads").selectOption({ label: "Company name" });
  // Only the methods that suit names are offered.
  await expect(page.getByTestId("xv-compare-field-method").locator("option")).toHaveText([
    "Must be identical",
    "Names must match",
    "Names must match word by word",
    "Shown, not compared",
  ]);
  await page.getByTestId("xv-compare-field-method").selectOption("name");
  await page.getByTestId("xv-compare-field-limit").selectOption("name_match");
  await expect(page.getByTestId("xv-field-clean")).toBeVisible();
  await page.getByTestId("xv-field-keep").click();
  await expect(sheet(page)).toHaveCount(0);

  const row = page.getByTestId("rule-VF-08");
  await expect(row).toContainText("Legal name (returns and bureau)");
  await expect(row).toContainText("New");
  await expect(page.getByTestId("xv-field-summary-VF-08")).toHaveText(
    "GSTR-3B, Commercial bureau report · Names must match · names at least 90% alike",
  );
  await expect(page.getByTestId("settings-bar")).toContainText("1 change");

  await page.getByTestId("settings-review").click();
  await expect(page.getByTestId("settings-change")).toHaveText(
    "VF-08 Legal name (returns and bureau) · Added as a new verification field",
  );
  await page.getByTestId("settings-note").fill("Legal name across returns and the bureau report");
  await page.getByTestId("settings-publish").click();
  await expect(page.getByTestId("settings-published")).toBeVisible();

  const body = api.called("POST", "/api/admin/settings/publish")[0]!.body as {
    changes: {
      verification_fields: Record<string, { sources: { from: string }[]; compare: object }>;
    };
  };
  const added = body.changes.verification_fields["VF-08"]!;
  expect(added.sources.map((s) => s.from)).toEqual([
    "gstr_3b.legal_name",
    "commercial_bureau_report.company_name",
  ]);
  expect(added.compare).toMatchObject({ method: "name", tolerance: "name_match" });
});

test("a change to a published rule is reviewed value by value; a new rule can be discarded", async ({
  page,
}) => {
  const api = await openSettings(page);
  await page.getByTestId("xv-field-open-VF-07").click();
  await sheet(page).getByRole("spinbutton").first().fill("3");
  await page.getByTestId("xv-field-keep").click();
  await expect(page.getByTestId("rule-VF-07")).toContainText("Edited");
  await expect(page.getByTestId("xv-field-summary-VF-07")).toContainText(
    "the last 3 completed years",
  );

  // A new rule opened and discarded leaves nothing behind.
  await page.getByTestId("xv-field-add").click();
  await page.getByTestId("xv-field-discard").click();
  await expect(page.getByTestId("rule-VF-08")).toHaveCount(0);

  await page.getByTestId("settings-review").click();
  const change = page.getByTestId("settings-change");
  await expect(change).toHaveCount(1);
  await expect(change).toContainText("VF-07 Profit before tax");
  await expect(change).toContainText("2 → 3");
  expect(api.called("POST", "/api/admin/settings/preview").at(-1)!.body).toMatchObject({
    verification_fields: { "VF-07": { windows: { completed_years: { count: 3 } } } },
  });
});

test("a draft rule is tried on an appraisal: the values read and the result it would give", async ({
  page,
}) => {
  // Trying a rule reads an appraisal: the reader needs both publish and appraisal access.
  const api = await openSettings(page, {
    ...ADMIN,
    permissions: [...ADMIN.permissions, "data.read"],
  });
  await page.getByTestId("xv-field-open-VF-02").click();
  await page.getByTestId("xv-try-case").selectOption("BBG-2026-000021");
  await page.getByTestId("xv-try-run").click();
  await expect(page.getByTestId("xv-try-finding")).toContainText("Agrees");
  await expect(page.getByTestId("xv-try-finding")).toContainText("Values are consistent.");
  await expect(page.getByTestId("xv-try-value")).toHaveCount(2);
  await expect(page.getByTestId("xv-try-value").first()).toContainText("GSTR3B_Sep2026.pdf");
  expect(api.called("POST", "/api/admin/verification-fields/try")[0]!.body).toMatchObject({
    case_id: "BBG-2026-000021",
    field: { id: "VF-02" },
  });
});

test("the row filters and keys the rules share say what they do and which rules use them", async ({
  page,
}) => {
  await openSettings(page);
  await expect(page.getByTestId("xv-filter-directors_and_promoters")).toContainText(
    "Relationship contains director, promoter",
  );
  await expect(page.getByTestId("xv-filter-directors_and_promoters")).toContainText("Not used");
});

test("a reader without publish sees every rule whole, read-only", async ({ page }) => {
  await openSettings(page, ANALYST);
  await expect(page.getByTestId("xv-field-add")).toHaveCount(0);
  await page.getByTestId("xv-field-open-VF-07").click();
  await expect(sheet(page)).toBeVisible();
  await expect(sheet(page).locator("input, select, textarea, [role=switch]")).toHaveCount(0);
  await expect(sheet(page).getByTestId("xv-source-row")).toHaveCount(2);
  await expect(page.getByTestId("xv-field-keep")).toHaveCount(0);
  await expect(page.getByTestId("xv-try")).toHaveCount(0);
});

test("every choice says what it does, and each question explains its answers", async ({ page }) => {
  await openSettings(page);
  await page.getByTestId("xv-field-open-VF-07").click();
  const second = sheet(page).getByTestId("xv-source-row").nth(1);

  // The chosen answer's meaning sits under it, and follows a new choice.
  await expect(second.getByTestId("xv-source-combine-help")).toContainText(
    "should state the same value",
  );
  await second.getByTestId("xv-source-combine").selectOption("sum");
  await expect(second.getByTestId("xv-source-combine-help")).toContainText(
    "Values for the same period are added together",
  );

  // The question's help names every answer and what it does, the chosen one marked.
  await second.getByRole("button", { name: "What Documents combine means" }).click();
  const help = page.getByTestId("xv-about");
  await expect(help.getByTestId("xv-about-choice")).toHaveCount(4);
  await expect(help.locator("[data-chosen]")).toContainText("Added up");
  await expect(help).toContainText("the one read last is used");
  await page.keyboard.press("Escape");
  await expect(help).toHaveCount(0);

  // A source's own limit: only limits that suit amounts, each with its value and what it allows.
  await second.getByText("More").click();
  await expect(second.getByTestId("xv-source-limit").locator("option")).toHaveText([
    "The rule's limit · 10%",
    "Set for this source",
    "Profit variance between sources · 10%",
  ]);
  await expect(second.getByTestId("xv-source-limit-help")).toContainText(
    "Held to the rule's limit: up to 10% apart from Audited financial statements agrees.",
  );
  await second.getByTestId("xv-source-limit").selectOption("profit_variance");
  await expect(second.getByTestId("xv-source-limit-help")).toHaveText(
    "Values up to 10% apart agree; a wider gap is a difference.",
  );
  await second.getByRole("button", { name: "What Own limit means" }).click();
  await expect(page.getByTestId("xv-about")).toContainText("for this source only");
  await page.keyboard.press("Escape");

  // The source the others are measured against has no limit of its own to set.
  const first = sheet(page).getByTestId("xv-source-row").first();
  await first.getByText("More").click();
  await expect(first.getByTestId("xv-source-limit")).toHaveCount(0);
  await expect(first.getByTestId("xv-source-limit-unused")).toContainText(
    "The other sources are measured against this one (Audited financial statements)",
  );

  // Compared with each other, no source has a limit of its own.
  await page.getByTestId("xv-compare-years-base").selectOption("");
  await expect(second.getByTestId("xv-source-limit-unused")).toContainText(
    "compares its sources with each other",
  );
});

test("read-only, a rule still explains each of its choices", async ({ page }) => {
  await openSettings(page, ANALYST);
  await page.getByTestId("xv-field-open-VF-07").click();
  const first = sheet(page).getByTestId("xv-source-row").first();
  await expect(first.getByTestId("xv-source-combine-help")).toBeVisible();
  await first.getByRole("button", { name: "What Counts as means" }).click();
  await expect(page.getByTestId("xv-about").getByTestId("xv-about-choice")).toHaveCount(2);
});

test("a rule states its own limit: a percentage, a rupee amount, within either or both", async ({
  page,
}) => {
  const api = await openSettings(page);
  await page.getByTestId("xv-field-open-VF-07").click();
  const limit = page.getByTestId("xv-compare-years-limit");
  // The shared limits are offered apart from the rule's own.
  await expect(limit.locator("optgroup")).toHaveAttribute("label", "Shared limits");
  await expect(limit.locator("optgroup option")).toHaveText([
    "Profit variance between sources · 10%",
  ]);

  // Set for this rule, starting from the shared limit's numbers.
  await limit.selectOption("__own__");
  await expect(page.getByTestId("xv-compare-years-limit-percent")).toHaveValue("10");
  await page.getByTestId("xv-compare-years-limit-percent").fill("2");
  await expect(page.getByTestId("xv-compare-years-limit-pass-when")).toHaveCount(0);
  await page.getByTestId("xv-compare-years-limit-amount").fill("100000");
  await expect(page.getByTestId("xv-compare-years-limit-help")).toHaveText(
    "Values up to 2% or INR 1.00 lakh apart agree; a wider gap is a difference.",
  );
  await page.getByTestId("xv-compare-years-limit-pass-when").selectOption("both");
  await expect(page.getByTestId("xv-compare-years-limit-pass-when-help")).toContainText(
    "whichever is stricter",
  );
  await expect(page.getByTestId("xv-field-clean")).toBeVisible();
  await page.getByTestId("xv-field-keep").click();
  await expect(page.getByTestId("xv-field-summary-VF-07")).toContainText(
    "within 2% and INR 1.00 lakh",
  );

  await page.getByTestId("settings-review").click();
  const changes = page.getByTestId("settings-change");
  await expect(changes.filter({ hasText: "Own limit · Percentage" })).toContainText("2%");
  await expect(changes.filter({ hasText: "Own limit · Rupee amount" })).toContainText(
    "INR 1.00 lakh",
  );
  await expect(changes.filter({ hasText: "Shared limit" })).toContainText(
    "Profit variance between sources (10%)",
  );
  await page.getByTestId("settings-note").fill("Profit before tax held to 2% and INR 1 lakh");
  await page.getByTestId("settings-publish").click();
  await expect(page.getByTestId("settings-published")).toBeVisible();
  const body = api.called("POST", "/api/admin/settings/publish")[0]!.body as {
    changes: { verification_fields: Record<string, { windows: object }> };
  };
  expect(body.changes.verification_fields["VF-07"]!.windows).toMatchObject({
    completed_years: {
      compare: {
        tolerance: null,
        limit: { percent: 2, amount: 100000, pass_when: "both" },
      },
    },
  });
});

test("a name comparison's own limit is how alike the names must be", async ({ page }) => {
  await openSettings(page);
  await page.getByTestId("xv-field-add").click();
  const rows = sheet(page).getByTestId("xv-source-row");
  await rows.nth(0).getByTestId("xv-source-doc").selectOption("gstr_3b");
  await rows.nth(0).getByTestId("xv-source-reads").selectOption({ label: "Legal name" });
  await rows.nth(1).getByTestId("xv-source-doc").selectOption("commercial_bureau_report");
  await rows.nth(1).getByTestId("xv-source-reads").selectOption({ label: "Company name" });
  await page.getByTestId("xv-compare-field-method").selectOption("name");
  // No shared limit chosen: the rule's own, with nothing in it yet, cannot be kept.
  await expect(page.getByTestId("xv-compare-field-limit")).toHaveValue("__own__");
  await expect(page.getByTestId("xv-compare-field-limit-percent")).toHaveCount(0);
  await page.getByTestId("xv-compare-field-limit-similarity").fill("85");
  await expect(page.getByTestId("xv-compare-field-limit-help")).toHaveText(
    "Two names agree when they are at least 85% alike.",
  );
  await page.getByTestId("xv-field-name").fill("Legal name");
  await expect(page.getByTestId("xv-field-clean")).toBeVisible();
  await page.getByTestId("xv-field-keep").click();
  await expect(page.getByTestId("xv-field-summary-VF-08")).toContainText(
    "names at least 85% alike",
  );
});
