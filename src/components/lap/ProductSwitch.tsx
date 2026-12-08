// Test ids: product-switch, product-<id> (aria-current="page" on the product shown).
import { Link } from "@tanstack/react-router";
import { t } from "@/config/terminology";
import { useMeta } from "@/domain/cases";
import { cn } from "@/lib/utils";

/** The screen each form-created product starts on (config/app.yaml `products.options[].form`). */
const FORM_ROUTES = { lap: "/appraisals/new/lap" } as const;

/** Which product a new appraisal is for, above the start of New appraisal: business banking
 * starts from the sourcing message, a product with its own form from that form. Shown only when
 * some product has a form of its own. */
export function ProductSwitch({ form }: { form: string | null }) {
  const meta = useMeta();
  const products = meta.data?.products ?? [];
  if (!products.some((p) => p.form)) return null;
  return (
    <nav
      aria-label={t("productSwitch.label")}
      className="flex flex-wrap items-center gap-x-3 gap-y-1.5"
      data-testid="product-switch"
    >
      <span className="field-label">{t("productSwitch.label")}</span>
      <div className="inline-flex max-w-full flex-wrap gap-0.5 rounded border border-border bg-surface p-0.5">
        {products.map((p) => {
          const to = p.form ? FORM_ROUTES[p.form as keyof typeof FORM_ROUTES] : "/appraisals/new";
          if (!to) return null;
          const on = (p.form ?? null) === form;
          return (
            <Link
              key={p.id}
              to={to}
              aria-current={on ? "page" : undefined}
              data-testid={`product-${p.id}`}
              className={cn(
                "rounded-sm px-3 py-1 text-[12.5px] font-medium transition-colors",
                on
                  ? "bg-accent text-primary ring-1 ring-inset ring-primary/40"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {p.label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
