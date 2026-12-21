// The case tabs a product shows (config/app.yaml `products`, `tabs`, served by GET /api/meta): a
// loan against property case hides the business-banking steps; a product with no list shows every
// tab. Everything that lists or links a case's tabs reads them from here.
import type { ProductTabs } from "@/components/shell/nav";
import { useMeta } from "./cases";

/** The tabs of a product, or undefined for every tab (also while the meta loads, so a business
 * banking case never flickers). */
export function useProductTabs(product: string | null | undefined): ProductTabs {
  const { data } = useMeta();
  const tabs = data?.products.find((p) => p.id === product)?.tabs;
  return tabs ?? undefined;
}
